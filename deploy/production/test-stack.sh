#!/usr/bin/env sh
# CI rehearsal of a production deploy (M7-04; docs/13 → CI rehearsal), run by CI's "Production
# rehearsal" job with Docker on the runner:
#
# 1. init-env.sh refuses weak or local values, writes .env, and `check` fails until the owner's
#    values are filled in (dummies here), then passes.
# 2. The compose file: the services, published ports, rule 1 fixed in compose; the Caddyfile
#    validates with the pinned Caddy.
# 3. The deploy's server-side commands (as in deploy-production.yml): db + storage, storage-init,
#    the release step (migrations, VERIFIED content only, eval results), `up --wait`, Caddy reload.
#    SITE_HOST/MEDIA_HOST are *.localhost names, so Caddy serves them over real TLS from its own
#    local CA (no ACME); curl trusts that CA through CURL_CA_BUNDLE.
# 4. `preflight.sh after-deploy` passes: healthy services, ENV=production, no unreviewed items,
#    HTTPS, health, pages, headers, /metrics blocked, the media host refusing writes.
# 5. Secrets stay with the API: web and Caddy don't get SESSION_SECRET.
# 6. Backups: backup.sh refuses a repository on the server; then init, nightly and the restore
#    drill against an S3 repository (a bucket in the stack's SeaweedFS stands in for R2/B2).
#
# Needs $IMAGE_PREFIX/tamka-api:$TAG and $IMAGE_PREFIX/tamka-web:$TAG (CI: local/…:ci) and ports
# 80/443 free. Leaves the stack down.
set -eu
cd "$(dirname "$0")"
REPO=$(cd ../.. && pwd)
export TAG="${TAG:-ci}" IMAGE_PREFIX="${IMAGE_PREFIX:-local}"
TMP=$(mktemp -d)
SITE=tamka.localhost
MEDIA=media.tamka.localhost
step() { printf '\n== %s\n' "$*"; }
fail() { echo "FAILED: $*" >&2; exit 1; }
# sed on .env in place, keeping its mode (GNU and BSD sed differ on -i).
edit_env() { sed "$@" .env > "$TMP/env.new" && cat "$TMP/env.new" > .env; }
cleanup() {
  docker compose down -v --remove-orphans >/dev/null 2>&1 || true
  # backups/ is written by root inside the containers; CI's runner is thrown away anyway.
  rm -rf "$TMP" .env init.sql backup.sh backups restic-ssh .last-restore-drill .backup.lock 2>/dev/null || true
}
trap cleanup EXIT

step "init-env.sh: weak values are refused"
rm -f .env
if RESTIC_PASSWORD=short sh init-env.sh "$SITE" "$MEDIA" ops@example.com; then fail "a weak RESTIC_PASSWORD was accepted"; fi
if RESTIC_REPOSITORY=/backups/restic sh init-env.sh "$SITE" "$MEDIA" ops@example.com; then fail "a local repository was accepted"; fi
if sh init-env.sh "https://$SITE" "$MEDIA" ops@example.com; then fail "a URL was accepted as a host"; fi
[ ! -e .env ] || fail "a refused init-env.sh wrote .env"

step "init-env.sh: write, check fails until the owner's values are in, then passes"
sh init-env.sh "$SITE" "$MEDIA" ops@example.com
[ "$(find .env -prune -perm 600)" = .env ] || fail ".env is not mode 600"
if sh init-env.sh check; then fail "check passed without RESEND_API_KEY, EMAIL_FROM and RESTIC_REPOSITORY"; fi
if sh init-env.sh "$SITE" "$MEDIA" ops@example.com; then fail "init-env.sh overwrote .env"; fi
S3_KEY=$(sed -n 's/^S3_SECRET_ACCESS_KEY=//p' .env)
edit_env \
  -e 's/^RESEND_API_KEY=.*/RESEND_API_KEY=re_ci_not_a_real_key/' \
  -e 's/^EMAIL_FROM=.*/EMAIL_FROM="Tamka <no-reply@mail.example.org>"/' \
  -e 's#^RESTIC_REPOSITORY=.*#RESTIC_REPOSITORY=s3:http://storage:9000/tamka-restic-ci#' \
  -e 's/^AWS_ACCESS_KEY_ID=.*/AWS_ACCESS_KEY_ID=tamka/' \
  -e "s/^AWS_SECRET_ACCESS_KEY=.*/AWS_SECRET_ACCESS_KEY=$S3_KEY/" \
  -e 's/^AWS_DEFAULT_REGION=.*/AWS_DEFAULT_REGION=us-east-1/'
sh init-env.sh check
cp .env "$TMP/env.good"
edit_env -e 's/^SESSION_SECRET=.*/SESSION_SECRET=dev-only-change-me/'
if sh init-env.sh check; then fail "check accepted the dev SESSION_SECRET"; fi
cp "$TMP/env.good" .env
echo "SERVE_PENDING_CONTENT=true" >> .env
if sh init-env.sh check; then fail "check accepted SERVE_PENDING_CONTENT=true"; fi
cp "$TMP/env.good" .env
# What the deploy adds and copies.
printf 'TAG=%s\nIMAGE_PREFIX=%s\n' "$TAG" "$IMAGE_PREFIX" >> .env
cp "$REPO/infra/postgres/init.sql" init.sql
cp "$REPO/deploy/staging/backup.sh" backup.sh

step "compose file and Caddyfile"
docker compose config --quiet
services=$(docker compose config --services | sort | tr '\n' ' ')
[ "$services" = "api caddy db storage storage-init web " ] || fail "unexpected services: $services"
config=$(docker compose config)
[ "$(printf '%s\n' "$config" | grep -c 'published:')" = 3 ] || fail "only Caddy may publish ports (80, 443, 443/udp)"
printf '%s\n' "$config" | grep -q 'SERVE_PENDING_CONTENT: "false"' || fail "compose doesn't fix SERVE_PENDING_CONTENT=false"
docker compose --profile release config | grep -q -- '--only-verified' || fail "the release step doesn't load --only-verified"
if docker compose --profile release --profile backup config --services | grep -qx tts; then fail "production has a tts service"; fi
docker compose run --rm --no-deps -T --entrypoint caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile

step "deploy: db + storage, storage-init, release (verified only), up --wait, Caddy reload"
docker compose up -d --wait db storage
docker compose run --rm storage-init
docker compose run --rm release
docker compose up -d --wait --wait-timeout 300 --remove-orphans caddy web api db storage
docker compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
docker compose ps

step "secrets stay with the API"
[ -n "$(docker compose exec -T api printenv SESSION_SECRET)" ] || fail "the API has no SESSION_SECRET"
for svc in web caddy storage db; do
  if docker compose exec -T "$svc" printenv SESSION_SECRET >/dev/null 2>&1; then fail "$svc can read SESSION_SECRET"; fi
done
echo "ok: only api (and release) read the whole .env"

step "preflight after-deploy (curl trusts Caddy's local CA)"
for _ in $(seq 1 30); do
  docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt "$TMP/caddy-root.crt" >/dev/null 2>&1 && break
  sleep 1
done
[ -s "$TMP/caddy-root.crt" ] || fail "Caddy made no local CA"
for _ in $(seq 1 30); do
  curl -fsS --cacert "$TMP/caddy-root.crt" "https://$SITE/api/health" >/dev/null 2>&1 && break
  sleep 2
done
CURL_CA_BUNDLE="$TMP/caddy-root.crt" sh preflight.sh after-deploy

step "backups: a repository on this server is refused"
if RESTIC_REPOSITORY=/backups/restic sh backup.sh init; then fail "backup.sh accepted a local repository"; fi
if RESTIC_REPOSITORY=/backups/restic sh backup.sh nightly; then fail "backup.sh nightly accepted a local repository"; fi

step "backups: S3 repository, init, nightly, restore drill"
bucket=$(sed -n 's/^S3_BUCKET=//p' .env)
head -c 65536 /dev/urandom > "$TMP/known.ogg"
docker compose run --rm -T rclone rcat "storage:$bucket/ci/known.ogg" < "$TMP/known.ogg"
sh backup.sh init
sh backup.sh nightly
sh backup.sh snapshots | grep -q tamka-production || fail "snapshots aren't tagged with host tamka-production"
# A8 (C-01): the night reported itself to the API (/admin shows it).
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT ok FROM ops_heartbeats WHERE job = '"'backup'"' ORDER BY id DESC LIMIT 1"' \
  | grep -qx t || fail "the nightly backup didn't report ok to ops_heartbeats"
sh restore-drill.sh
grep -q ' ok$' .last-restore-drill || fail "the drill didn't record a pass"

step "PASSED: production rehearsal (init-env, compose, release, TLS, preflight, backups, drill)"
