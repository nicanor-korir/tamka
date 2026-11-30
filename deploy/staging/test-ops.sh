#!/usr/bin/env sh
# End-to-end test of the staging ops scripts (P1), run by CI (Images job) with Docker:
#
# 1. Bring up db + storage from compose.yml and run the release step (migrations + content).
# 2. Review export: make a reviewer decision in the database, run export-reviews.sh and merge its
#    output into a copy of content/ with scripts/merge_review_export.py; only that word changes.
# 3. Backup: put a known audio object in the bucket, `backup.sh init` + `nightly` + `check` to a
#    local restic repository, then `restore-test` (scratch database + one audio object). `nightly`
#    also runs the daily account-deletion job (M8-03): an account whose 30 days are over is
#    finalised (kept, deactivated: the default `retain`), one still in its grace period isn't.
# 4. Disaster: wipe the database and storage volumes, `restore --yes`, and check the row counts,
#    the decision and the audio object's sha256 survived.
# Both jobs report to the API (A8, C-01: `ops_heartbeats`): the export through
# `export-reviews.sh heartbeat`, the backup at the end of `nightly`, a failed night as failed.
#
# Needs the API image as $IMAGE_PREFIX/tamka-api:$TAG (CI: local/tamka-api:ci). Leaves the stack
# down. Uses a fresh .env (init-env.sh) if there is none.
set -eu
cd "$(dirname "$0")"
REPO=$(cd ../.. && pwd)
export TAG="${TAG:-ci}" IMAGE_PREFIX="${IMAGE_PREFIX:-local}"
TMP=$(mktemp -d)
step() { printf '\n== %s\n' "$*"; }
fail() { echo "FAILED: $*" >&2; exit 1; }
sql() { docker compose exec -T db psql -U tamka -d tamka -v ON_ERROR_STOP=1 -At -c "$1"; }

[ -f .env ] || sh init-env.sh staging.example.com media.staging.example.com ops@example.com
[ -f init.sql ] || cp "$REPO/infra/postgres/init.sql" init.sql
BUCKET=$(sed -n 's/^S3_BUCKET=//p' .env)

step "indexing (A75): staging is the indexable public site"
ENV_FILE="$TMP/fresh.env" sh init-env.sh staging.example.com media.staging.example.com ops@example.com >/dev/null
grep -qx 'SITE_INDEXING=on' "$TMP/fresh.env" || fail "init-env.sh must write SITE_INDEXING=on"
for f in Caddyfile Caddyfile.shared-proxy; do
  # Only the API (no robots meta of its own) and the media host say noindex; the pages don't.
  site=$(awk '/^(http:\/\/)?[{][$]SITE_HOST[}]/ { p = 1 } p { print } p && /^}/ { exit }' "$f")
  [ -n "$site" ] || fail "$f: no SITE_HOST block"
  printf '%s\n' "$site" | grep 'X-Robots-Tag' | grep -qv 'header /api/\*' \
    && fail "$f: X-Robots-Tag on the public pages (only /api/* may say noindex)"
  printf '%s\n' "$site" | grep -q 'header /api/\* X-Robots-Tag' || fail "$f: /api/* lost its noindex"
done
echo "ok: init-env writes SITE_INDEXING=on; pages carry no X-Robots-Tag"

step "stack: db + storage, release, api"
docker compose up -d --wait db storage
docker compose run --rm storage-init
docker compose run --rm release
docker compose up -d --wait --no-deps api

step "review export: one decision in the database reaches content/"
# Baseline: what an export writes before any decision. A database loaded from scratch can differ
# from content/ on purpose (e.g. words signed `reviewed_revision: 2` for staging/production, which
# a fresh load sees at revision 1 and keeps pending; docs/07 → Verifying words in bulk), so the
# decision's export is compared with this baseline, not with content/ itself.
sh -s < export-reviews.sh > "$TMP/baseline.tar"
mkdir "$TMP/baseline-export" && tar -C "$TMP/baseline-export" -xf "$TMP/baseline.tar"
cp -r "$REPO/content" "$TMP/baseline"
python3 "$REPO/scripts/merge_review_export.py" \
  --base "$TMP/baseline-export/base" --exported "$TMP/baseline-export/exported" "$TMP/baseline"
WORD=$(sql "SELECT id FROM lexemes WHERE trust = 'pending_review' ORDER BY id LIMIT 1")
[ -n "$WORD" ] || fail "no pending lexeme to decide on"
sql "UPDATE lexemes SET trust = 'verified',
     reviewed_by = ARRAY['user:00000000-0000-4000-8000-000000000001'] WHERE id = '$WORD'" >/dev/null
sh -s < export-reviews.sh > "$TMP/export.tar" # piped in, as the workflow does over SSH
mkdir "$TMP/export" && tar -C "$TMP/export" -xf "$TMP/export.tar"
cp -r "$REPO/content" "$TMP/main"
python3 "$REPO/scripts/merge_review_export.py" \
  --base "$TMP/export/base" --exported "$TMP/export/exported" "$TMP/main"
changed=$(diff -rq "$TMP/baseline" "$TMP/main" || true)
echo "$changed"
[ "$(echo "$changed" | grep -c .)" = 1 ] || fail "expected exactly one changed file"
LANG_OF=${WORD%%.*}
grep -F "\"id\": \"$WORD\"" "$TMP/main/lexicon/$LANG_OF.jsonl" | grep -qF '"trust": "verified"' \
  || fail "$WORD isn't verified in the merged content"
if grep -rqE '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' "$TMP/export/exported/lexicon"; then
  fail "the export contains an email address"
fi
echo "ok: $WORD verified in content/lexicon/$LANG_OF.jsonl, nothing else changed"
sh -s heartbeat ok "committed 0123abc: 1 entry updated" < export-reviews.sh # as the workflow does
[ "$(sql "SELECT ok::text || ' ' || detail FROM ops_heartbeats WHERE job = 'export' ORDER BY id DESC LIMIT 1")" = "true committed 0123abc: 1 entry updated" ] \
  || fail "the export heartbeat didn't reach ops_heartbeats"
if sh export-reviews.sh heartbeat maybe "x" 2>/dev/null; then fail "export-reviews.sh accepted a bad status"; fi
echo "ok: the export reported its run"

step "backup: known audio object, init, nightly, check"
head -c 65536 /dev/urandom > "$TMP/known.ogg"
KNOWN_SHA=$(sha256sum "$TMP/known.ogg" | cut -d' ' -f1)
docker compose run --rm -T rclone rcat "storage:$BUCKET/ci/known.ogg" < "$TMP/known.ogg"
COUNTS_BEFORE=$(sql "SELECT (SELECT count(*) FROM items), (SELECT count(*) FROM lexemes),
                       (SELECT version_num FROM alembic_version)")
sh backup.sh init
sh backup.sh init # idempotent: password kept, repository kept
[ "$(grep -c '^RESTIC_PASSWORD=' .env)" = 1 ] || fail "init added a second RESTIC_PASSWORD"
sql "INSERT INTO users (email, deletion_requested_at, deletion_due_at) VALUES
     ('due@example.com', now() - interval '31 days', now() - interval '1 day'),
     ('grace@example.com', now() - interval '2 days', now() + interval '28 days')" >/dev/null
sh backup.sh nightly
[ "$(sql "SELECT count(*) FROM users WHERE email = 'due@example.com' AND deleted_at IS NOT NULL")" = 1 ] \
  || fail "the nightly job didn't finalise the account whose 30 days were over"
[ "$(sql "SELECT count(*) FROM users WHERE email = 'grace@example.com' AND deleted_at IS NULL")" = 1 ] \
  || fail "the nightly job finalised an account still in its grace period"
echo "ok: the daily account-deletion job ran with the backup"
[ "$(sql "SELECT ok FROM ops_heartbeats WHERE job = 'backup' ORDER BY id DESC LIMIT 1")" = t ] \
  || fail "the nightly backup didn't report ok to ops_heartbeats"
sql "SELECT detail FROM ops_heartbeats WHERE job = 'backup' ORDER BY id DESC LIMIT 1" | grep -q '^database + audio snapshot' \
  || fail "the backup heartbeat has no summary"
echo "ok: the nightly backup reported its run"
sh backup.sh check
sh backup.sh snapshots

step "restore test (drill)"
sh backup.sh restore-test

step "disaster: wipe the database and the storage, then restore"
docker compose down -v
docker compose up -d --wait db storage
docker compose run --rm storage-init
[ "$(sql "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")" = 0 ] || fail "db not wiped"
sh backup.sh restore latest --yes

COUNTS_AFTER=$(sql "SELECT (SELECT count(*) FROM items), (SELECT count(*) FROM lexemes),
                      (SELECT version_num FROM alembic_version)")
echo "before: $COUNTS_BEFORE"
echo "after:  $COUNTS_AFTER"
[ "$COUNTS_BEFORE" = "$COUNTS_AFTER" ] || fail "row counts differ after the restore"
[ "$(sql "SELECT trust FROM lexemes WHERE id = '$WORD'")" = verified ] || fail "decision lost"
RESTORED_SHA=$(docker compose run --rm -T rclone cat "storage:$BUCKET/ci/known.ogg" | sha256sum | cut -d' ' -f1)
echo "audio sha256 before: $KNOWN_SHA"
echo "audio sha256 after:  $RESTORED_SHA"
[ "$KNOWN_SHA" = "$RESTORED_SHA" ] || fail "audio object differs after the restore"

docker compose down -v >/dev/null 2>&1
rm -rf "$TMP"
step "PASSED: export merge, backup, restore test and full restore"
