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
set -eu
cd "$(dirname "$0")"
docker compose exec -T api sh -ec '
  d=$(mktemp -d)
  trap "rm -rf \"$d\"" EXIT
  cp -r /srv/content "$d/base"
  cp -r /srv/content "$d/exported"
  python -m tamka.content.export "$d/exported" >&2
  tar -C "$d" -cf - base exported
' </dev/null
