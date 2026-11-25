#!/usr/bin/env sh
# Production restore drill (docs/13 → Backups). Proves the off-server backups can be read back:
# verifies the repository, then `backup.sh restore-test` restores the newest snapshot's database
# dump into a scratch database (sha256 + row counts) and one audio object (sha256 against the live
# bucket). Changes nothing live. Records the result in .last-restore-drill, which
# `preflight.sh go-live` reads (a drill older than 35 days is a warning).
#
#   sh restore-drill.sh                 run the drill now (as the deploy user, in /opt/tamka)
#   sh restore-drill.sh install-cron    once: run it monthly (the 1st, 04:30 server time, after the
#                                       nightly backup); output in restore-drill.log
#
# Needs backup.sh next to it and a repository with at least one snapshot (backup.sh init, nightly).
set -eu

cd "$(dirname "$0")"
HERE=$(pwd)
log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }

cmd_install_cron() {
  line="30 4 1 * * DRILL_LOG=$HERE/restore-drill.log sh $HERE/restore-drill.sh"
  { crontab -l 2>/dev/null | grep -v 'restore-drill.sh' || true; echo "$line"; } | crontab -
  log "crontab of $(id -un):"
  crontab -l | grep -E 'backup.sh nightly|restore-drill.sh' || true
}

cmd_drill() {
  if [ -n "${DRILL_LOG:-}" ]; then
    if [ -f "$DRILL_LOG" ] && [ "$(wc -l < "$DRILL_LOG")" -gt 2000 ]; then
      tail -n 500 "$DRILL_LOG" > "$DRILL_LOG.tmp" && mv "$DRILL_LOG.tmp" "$DRILL_LOG"
    fi
    exec >> "$DRILL_LOG" 2>&1
  fi
  [ -f backup.sh ] || { log "ERROR: backup.sh not found in $HERE (run Deploy production once)"; exit 1; }
  log "restore drill start"
  # The repository's structure and a sample of its data, then the drill itself.
  sh backup.sh check
  if sh backup.sh restore-test latest; then
    printf '%s ok\n' "$(date -u +%FT%TZ)" > .last-restore-drill
    log "restore drill PASSED; recorded in $HERE/.last-restore-drill"
  else
    printf '%s failed\n' "$(date -u +%FT%TZ)" > .last-restore-drill
    log "restore drill FAILED: see the lines above, then docs/13 → Runbook → Backups"
    exit 1
  fi
}

case "${1:-}" in
  install-cron) cmd_install_cron ;;
  "") cmd_drill ;;
  *) sed -n '2,13p' "$0"; exit 2 ;;
esac
