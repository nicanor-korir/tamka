#!/usr/bin/env sh
# Encrypted backups of the staging database and audio with restic (P1; docs/11 → Backups).
# Lives in /opt/tamka next to compose.yml and .env; run it as the deploy user.
# Production runs this same script (Deploy production copies it; docs/13 → Backups) with
# BACKUP_HOST_TAG=tamka-production and BACKUP_OFFSITE_ONLY=yes in its .env.
#
#   sh backup.sh init            once: add RESTIC_PASSWORD to .env if missing, create the repository
#   sh backup.sh install-cron     once: run `nightly` at 03:30 (server time) from deploy's crontab
#   sh backup.sh nightly          the daily account-deletion job (M8-03), then dump + audio mirror →
#                                 restic snapshot → retention; `check` on Sundays; then reports the
#                                 night to /admin (A8: python -m tamka.admin heartbeat backup …)
#   sh backup.sh finalise-deletions
#                                 only the daily job: finalise account deletions whose 30 days are
#                                 over (python -m tamka.admin finalise-deletions in the api container)
#   sh backup.sh check            verify the repository (structure + a 10% sample of the data)
#   sh backup.sh snapshots        list the snapshots
#   sh backup.sh restore-test [SNAPSHOT]
#                                 drill, changes nothing live: restore the dump into a scratch
#                                 database and one audio object, verify sha256 and row counts
#   sh backup.sh restore [SNAPSHOT] --yes
#                                 disaster recovery: REPLACES the database with the snapshot's and
#                                 copies its audio back into the bucket
#
# Snapshot layout: /backups/restic-src/db/{tamka.dump,tamka.dump.sha256,row-counts.tsv} and
# /backups/restic-src/audio/<object keys>. SNAPSHOT defaults to `latest`.
# Settings (in .env): RESTIC_REPOSITORY, RESTIC_PASSWORD, optional RESTIC_KEEP_DAILY (7),
# RESTIC_KEEP_WEEKLY (4), RESTIC_KEEP_MONTHLY (6), BACKUP_PING_URL (a dead-man's-switch URL:
# pinged on success, `<url>/fail` on failure), BACKUP_HOST_TAG (tamka-staging: the snapshots'
# host), BACKUP_OFFSITE_ONLY (yes = refuse a repository on this server's disk). The cron line sets
# BACKUP_LOG.
set -eu

cd "$(dirname "$0")"
HERE=$(pwd)
SRC=/backups/restic-src

log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }
dc() { docker compose "$@"; }

# A value from .env (shell environment first), without surrounding quotes.
setting() {
  eval "v=\${$1:-}"
  # shellcheck disable=SC2154
  if [ -z "$v" ] && [ -f .env ]; then
    v=$(sed -n "s/^$1=//p" .env | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/")
  fi
  printf '%s' "${v:-$2}"
}

restic() { dc run --rm -T restic "$@"; }
rclone() { dc run --rm -T rclone "$@"; }
# A shell script in the backup service (Postgres client tools, PGHOST=db, ./backups at /backups).
pg() { dc run --rm --no-deps -T backup "export PGPASSWORD=\"\$POSTGRES_PASSWORD\" PGUSER=\"\$POSTGRES_USER\"; $1"; }

rand() { head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c "$1"; }

HOST_TAG=$(setting BACKUP_HOST_TAG tamka-staging)

# Production (BACKUP_OFFSITE_ONLY=yes): a repository on this server's disk would be lost with it.
check_offsite() {
  [ "$(setting BACKUP_OFFSITE_ONLY '')" = yes ] || return 0
  repo=$(setting RESTIC_REPOSITORY '')
  case "$repo" in
    "" | /* | local:* | ./* | ../*)
      die "RESTIC_REPOSITORY='$repo' is not off this server (BACKUP_OFFSITE_ONLY=yes; docs/13 step 6)" ;;
  esac
}

ensure_env() {
  [ -f .env ] || die ".env not found in $HERE (docs/11 step 6)"
  if grep -q '^RESTIC_PASSWORD=.' .env; then
    log ".env already has RESTIC_PASSWORD"
    return
  fi
  cat >> .env <<EOF

# ── Backups (restic; docs/11 → Backups) ────────────────────
# Where the encrypted backups go. /backups/restic is /opt/tamka/backups/restic: THIS server's disk,
# so NOT off-server. docs/11 → "Move the backups off the server" has the lines for R2, B2 and a
# Hetzner Storage Box.
RESTIC_REPOSITORY=/backups/restic
# The backups can't be read without this password. Keep a copy OFF this server (password manager).
RESTIC_PASSWORD=$(rand 40)
EOF
  log "added RESTIC_REPOSITORY and a new RESTIC_PASSWORD to .env"
  log "NOW copy the password off this server: grep ^RESTIC_PASSWORD= $HERE/.env"
}

check_password() {
  [ -n "$(setting RESTIC_PASSWORD '')" ] || die "RESTIC_PASSWORD is not set: run 'sh backup.sh init' first"
  check_offsite
}

cmd_init() {
  ensure_env
  check_offsite
  mkdir -p restic-ssh && chmod 700 restic-ssh
  if restic cat config >/dev/null 2>&1; then
    log "repository already initialised: $(setting RESTIC_REPOSITORY /backups/restic)"
  else
    restic init
    log "repository created: $(setting RESTIC_REPOSITORY /backups/restic)"
  fi
}

cmd_install_cron() {
  line="30 3 * * * BACKUP_LOG=$HERE/backup.log sh $HERE/backup.sh nightly"
  { crontab -l 2>/dev/null | grep -v 'backup.sh nightly' || true; echo "$line"; } | crontab -
  log "crontab of $(id -un):"
  crontab -l | grep 'backup.sh nightly'
}

cmd_backup() {
  STEP="backup settings"
  check_password
  bucket=$(setting S3_BUCKET '')
  [ -n "$bucket" ] || die "S3_BUCKET is not set in .env"
  mkdir -p restic-ssh
  restic unlock >/dev/null 2>&1 || true # removes stale locks only

  STEP="database dump"
  log "database: pg_dump"
  pg "set -eu
    mkdir -p $SRC/db && cd $SRC/db
    pg_dump -Fc \"\$POSTGRES_DB\" > tamka.dump.tmp && mv tamka.dump.tmp tamka.dump
    sha256sum tamka.dump > tamka.dump.sha256
    # Row counts per table, read from the dump itself (one COPY line per row).
    pg_restore --data-only -f - tamka.dump | awk '
      /^COPY / { t = \$2; n = 0; on = 1; next }
      on && /^\\\\\\.\$/ { printf \"%s\\t%d\\n\", t, n; on = 0; next }
      on { n++ }' | sort > row-counts.tsv
    echo \"  \$(wc -l < row-counts.tsv) tables, \$(du -h tamka.dump | cut -f1) dump\""

  STEP="audio mirror"
  log "audio: mirror bucket $bucket"
  rclone sync "storage:$bucket" "$SRC/audio" --use-server-modtime --fast-list \
    --transfers 2 --checkers 4
  rclone size "$SRC/audio"

  STEP="restic snapshot"
  log "restic: backup"
  restic backup --host "$HOST_TAG" --tag nightly "$SRC"

  STEP="retention"
  log "restic: retention"
  restic forget --host "$HOST_TAG" --prune \
    --keep-daily "$(setting RESTIC_KEEP_DAILY 7)" \
    --keep-weekly "$(setting RESTIC_KEEP_WEEKLY 4)" \
    --keep-monthly "$(setting RESTIC_KEEP_MONTHLY 6)"
}

cmd_check() {
  check_password
  STEP="repository check"
  log "restic: check (structure + 10% of the data)"
  restic check --read-data-subset=10%
  CHECKED=yes
}

ping_url() {
  url=$(setting BACKUP_PING_URL '')
  [ -n "$url" ] && command -v curl >/dev/null && curl -fsS -m 10 --retry 3 -o /dev/null "$url$1" || true
}

# A8 (C-01; docs/11 → Ops heartbeats): tell the API how the night went, so /admin shows "last
# backup, N hours ago" (red after 36 hours without a good one). The summary has no personal data.
# Never fails the run: if the api container is down, the missing report is what /admin shows.
heartbeat() {
  dc exec -T api python -m tamka.admin heartbeat backup "$1" "$2" </dev/null \
    || log "couldn't report the night to the API (is the api container running?)"
}

nightly_done() {
  rc=$?
  if [ "$rc" -eq 0 ]; then
    ping_url ""
    log "nightly backup OK"
    heartbeat ok "database + audio snapshot ($HOST_TAG); repository check: ${CHECKED:-not tonight}"
  else
    ping_url /fail
    log "nightly backup FAILED (exit $rc)"
    heartbeat failed "failed at: ${STEP:-start} (exit $rc)"
  fi
}

# The daily account-deletion job (M8-03; docs/11 → Daily jobs): accounts whose 30-day grace
# period is over are finalised with ACCOUNT_DELETION_FINAL_ACTION. It runs here because this is
# the server's one nightly cron, before the dump so the snapshot has the result. Its failure
# doesn't stop the backup, but the night ends FAILED (and pings /fail) so it gets noticed.
cmd_finalise_deletions() {
  log "account deletions: finalise the ones now due"
  dc exec -T api python -m tamka.admin finalise-deletions
}

cmd_nightly() {
  if [ -n "${BACKUP_LOG:-}" ]; then
    # Keep the log short, then append this run to it.
    if [ -f "$BACKUP_LOG" ] && [ "$(wc -l < "$BACKUP_LOG")" -gt 5000 ]; then
      tail -n 2000 "$BACKUP_LOG" > "$BACKUP_LOG.tmp" && mv "$BACKUP_LOG.tmp" "$BACKUP_LOG"
    fi
    exec >> "$BACKUP_LOG" 2>&1
  fi
  if command -v flock >/dev/null; then
    exec 9> "$HERE/.backup.lock"
    flock -n 9 || die "another backup is running"
  fi
  trap nightly_done EXIT
  log "nightly backup start"
  deletions=0
  STEP="account deletions"
  cmd_finalise_deletions || deletions=$?
  cmd_backup
  if [ "$(date -u +%u)" = 7 ] || [ "${BACKUP_CHECK:-}" = always ]; then cmd_check; fi
  STEP="account deletions (the backup itself is OK)"
  [ "$deletions" -eq 0 ] || die "the account-deletion job failed (exit $deletions); the backup itself is OK"
}

# Restores SNAPSHOT's db/ (and, with $2 = all, the audio too; else the files listed in $3) to
# /backups/$1-dir. Prints nothing; paths are under /backups/<dir>$SRC.
restore_files() {
  dir=$1 snap=$2 what=$3
  pg "rm -rf /backups/$dir"
  if [ "$what" = all ]; then
    restic restore "$snap" --target "/backups/$dir"
  else
    # shellcheck disable=SC2086
    restic restore "$snap" --target "/backups/$dir" --include "$SRC/db" $what
  fi
}

# Restores the dump in /backups/<dir> into database $2 (dropped first) and compares row counts.
restore_db() {
  dir=$1 db=$2
  pg "set -eu
    cd /backups/$dir$SRC/db
    sha256sum -c tamka.dump.sha256
    dropdb --force --if-exists $db
    createdb $db
    pg_restore --no-owner --exit-on-error -d $db tamka.dump
    psql -d $db -v ON_ERROR_STOP=1 -AtF \"\$(printf '\\t')\" -c \"
      SELECT quote_ident(table_schema) || '.' || quote_ident(table_name),
             (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM %I.%I',
               table_schema, table_name), false, true, '')))[1]::text
      FROM information_schema.tables
      WHERE table_schema = 'public' AND table_type = 'BASE TABLE'\" | sort > /tmp/restored.tsv
    if ! diff row-counts.tsv /tmp/restored.tsv; then
      echo 'row counts differ (< in the dump, > restored)'; exit 1
    fi
    echo \"row counts match the dump: \$(wc -l < row-counts.tsv) tables, \$(awk -F'\\t' '{ s += \$2 } END { print s }' row-counts.tsv) rows\"
    grep -E '\\.(users|items|lexemes|attempts|review_decisions|audio_assets)\\b' row-counts.tsv | sed 's/^/  /' || true"
}

cmd_restore_test() {
  check_password
  snap=${1:-latest}
  bucket=$(setting S3_BUCKET '')
  log "restore test of snapshot $snap (nothing live is changed)"
  restic snapshots --host "$HOST_TAG" --latest 1 >/dev/null || die "no snapshots"

  # Up to 10 audio objects from the snapshot; the first one still in the bucket is compared.
  objects=$(restic ls --json --recursive "$snap" "$SRC/audio" | grep '"type":"file"' |
    sed -n 's/.*"path":"\([^"]*\)".*/\1/p' | head -n 10)
  includes=""
  for o in $objects; do includes="$includes --include $o"; done
  restore_files restore-test "$snap" "$includes"

  log "database: restore into scratch database tamka_restore_test"
  restore_db restore-test tamka_restore_test
  pg "dropdb --if-exists tamka_restore_test"

  if [ -z "$objects" ]; then
    log "audio: the snapshot has no audio objects (empty bucket); nothing to compare"
  else
    checked=""
    for o in $objects; do
      key=${o#"$SRC/audio/"}
      live=$(rclone cat "storage:$bucket/$key" 2>/dev/null | sha256sum | cut -d' ' -f1)
      [ "$live" = "$(printf '' | sha256sum | cut -d' ' -f1)" ] && continue # gone from the bucket
      restored=$(pg "sha256sum '/backups/restore-test$o'" | cut -d' ' -f1)
      log "audio: $key"
      log "  sha256 restored $restored"
      log "  sha256 live     $live"
      [ "$restored" = "$live" ] || die "audio object differs from the live bucket"
      checked=$key
      break
    done
    [ -n "$checked" ] || die "none of the snapshot's first audio objects is in the bucket any more"
  fi
  pg "rm -rf /backups/restore-test"
  log "RESTORE TEST PASSED (snapshot $snap)"
}

cmd_restore() {
  check_password
  snap=latest confirm=""
  for a in "$@"; do
    case "$a" in --yes) confirm=yes ;; *) snap=$a ;; esac
  done
  [ "$confirm" = yes ] || die "this REPLACES the live database: add --yes (docs/11 → B5)"
  bucket=$(setting S3_BUCKET '')
  running=$(dc ps --status running --services 2>/dev/null | grep -xE 'api|web' || true)
  log "restore of snapshot $snap; stopping: ${running:-nothing}"
  # shellcheck disable=SC2086
  [ -z "$running" ] || dc stop $running
  restore_files restore "$snap" all

  log "database: replace $(setting POSTGRES_DB tamka) with the snapshot's dump"
  restore_db restore "$(setting POSTGRES_DB tamka)"

  log "audio: copy the snapshot's objects back into bucket $bucket (nothing is deleted)"
  dc run --rm storage-init >/dev/null
  if pg "test -d /backups/restore$SRC/audio"; then
    rclone copy "/backups/restore$SRC/audio" "storage:$bucket" --transfers 2
    rclone size "storage:$bucket"
  fi
  pg "rm -rf /backups/restore"
  # shellcheck disable=SC2086
  [ -z "$running" ] || dc up -d $running
  log "RESTORE DONE (snapshot $snap). Re-apply deletions made since the snapshot (docs/11 → B5)."
}

case "${1:-}" in
  init) cmd_init ;;
  install-cron) cmd_install_cron ;;
  nightly) cmd_nightly ;;
  finalise-deletions) cmd_finalise_deletions ;;
  backup) cmd_backup ;;
  check) cmd_check ;;
  snapshots) check_password; restic snapshots --host "$HOST_TAG" ;;
  restore-test) shift; cmd_restore_test "$@" ;;
  restore) shift; cmd_restore "$@" ;;
  *) sed -n '2,25p' "$0"; exit 2 ;;
esac
