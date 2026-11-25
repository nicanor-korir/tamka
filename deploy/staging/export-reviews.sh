#!/usr/bin/env sh
# Prints (stdout, tar) the content/ the running staging API was loaded from (`base/`) and the
# same content after `python -m tamka.content.export` wrote the database's review decisions
# into it (`exported/`). Changes nothing on the server: the export writes into a temporary copy
# inside the API container. Used by the nightly `Export reviews` workflow
# (.github/workflows/export-reviews.yml; docs/11 → Nightly export of review decisions), which
# merges exported/ into main with scripts/merge_review_export.py. Progress goes to stderr.
#
#   sh export-reviews.sh > export.tar
# (stdin is closed for docker, so the script can also be piped in: ssh … 'cd /opt/tamka && sh -s' < export-reviews.sh)
#
#   sh export-reviews.sh heartbeat ok|failed "<summary>"
# A8 (C-01; docs/11 → Ops heartbeats): the workflow's last step reports how the night went
# (committed, nothing new, or where it failed) to the API, so /admin shows "last export, N hours
# ago". The summary is the workflow's own words (a commit sha, counts), never personal data.
set -eu
cd "$(dirname "$0")"
if [ "${1:-}" = heartbeat ]; then
  case "${2:-}" in ok | failed) ;; *) echo "usage: sh export-reviews.sh heartbeat ok|failed \"<summary>\"" >&2; exit 2 ;; esac
  docker compose exec -T api python -m tamka.admin heartbeat export "$2" "${3:-}" </dev/null
  exit 0
fi
docker compose exec -T api sh -ec '
  d=$(mktemp -d)
  trap "rm -rf \"$d\"" EXIT
  cp -r /srv/content "$d/base"
  cp -r /srv/content "$d/exported"
  python -m tamka.content.export "$d/exported" >&2
  tar -C "$d" -cf - base exported
' </dev/null
