#!/usr/bin/env sh
# Production preflight (M7-04; docs/13-PRODUCTION-LAUNCH.md). Run it on the server, as the deploy
# user, in /opt/tamka. Prints PASS / WARN / FAIL per check and exits 1 if anything FAILs.
#
#   sh preflight.sh               before the first deploy: server, Docker, .env, DNS, ports
#   sh preflight.sh after-deploy  the running stack, verified-only content, HTTPS, health, pages,
#                                 headers, blocked paths, the media host (Deploy production runs it)
#   sh preflight.sh go-live       everything above, plus backups (off-server, recent, cron),
#                                 the restore drill, an admin account and the launch settings
#
# Read-only: it changes nothing (the HTTP checks are GETs, one refused PUT on the media host).
#
# `test && pass … || fail …` is safe here: pass/warn/fail only print and count, never fail.
# shellcheck disable=SC2015
set -eu

cd "$(dirname "$0")"
MODE=${1:-before}
case "$MODE" in before | after-deploy | go-live) ;; *) sed -n '2,12p' "$0"; exit 2 ;; esac

passes=0 warns=0 fails=0
pass() { printf '  PASS %s\n' "$*"; passes=$((passes + 1)); }
warn() { printf '  WARN %s\n' "$*"; warns=$((warns + 1)); }
fail() { printf '  FAIL %s\n' "$*"; fails=$((fails + 1)); }
note() { printf '  note %s\n' "$*"; }
section() { printf '\n%s\n' "$*"; }
has() { command -v "$1" >/dev/null 2>&1; }
# Seconds since the epoch for a date string (GNU date), or nothing if it can't be read.
epoch() { date -d "$1" +%s 2>/dev/null || true; }
NOW=$(date +%s)

get() {
  [ -f .env ] || return 0
  sed -n "s/^$1=//p" .env | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}
SITE=$(get SITE_HOST)
MEDIA=$(get MEDIA_HOST)
TAG=$(get TAG)

# HTTP status of a URL (000 = no answer). Extra curl options after the URL.
status() { u=$1; shift; curl -s -o /dev/null -m 15 -w '%{http_code}' "$@" "$u" || true; }

check_server() {
  section "Server"
  arch=$(uname -m)
  [ "$arch" = x86_64 ] && pass "architecture x86_64" \
    || fail "architecture $arch: the images are built for amd64 only (docs/13 step 1)"
  cpus=$(nproc 2>/dev/null || echo 0)
  [ "$cpus" -ge 2 ] && pass "$cpus CPUs" || warn "$cpus CPU: 2 or more recommended"
  mem=$(awk '/^MemTotal:/ { print int($2 / 1024) }' /proc/meminfo 2>/dev/null || echo 0)
  if [ "$mem" -ge 3500 ]; then pass "${mem} MB RAM"
  elif [ "$mem" -ge 1900 ]; then warn "${mem} MB RAM: 4 GB recommended (compose.yml limits add up to ~3.3 GB)"
  else fail "${mem} MB RAM: at least 4 GB needed"; fi
  free_gb=$(df -Pk . | awk 'NR == 2 { print int($4 / 1048576) }')
  if [ "$free_gb" -ge 15 ]; then pass "${free_gb} GB free disk"
  elif [ "$free_gb" -ge 5 ]; then warn "${free_gb} GB free disk: under 15 GB (images, database, audio, backup working copy)"
  else fail "${free_gb} GB free disk: under 5 GB"; fi
  if has timedatectl; then
    [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ] && pass "clock synchronised (NTP)" \
      || warn "clock not NTP-synchronised: certificates and backup times need a correct clock"
  fi
  if docker compose version >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    pass "Docker and Compose work for $(id -un) ($(docker compose version --short 2>/dev/null))"
  else
    fail "docker compose doesn't work for $(id -un): install Docker, add the user to the docker group (docs/13 step 4)"
  fi
}

check_settings() {
  section "Settings (.env)"
  if [ ! -f init-env.sh ]; then
    fail "init-env.sh is missing next to this script (copy deploy/production/*.sh to /opt/tamka)"
  elif out=$(sh init-env.sh check 2>&1); then
    pass ".env is complete and its secrets are strong"
  else
    printf '%s\n' "$out" | grep -E 'FAIL|note' || true
    fail ".env: fix the lines above (sh init-env.sh check)"
  fi
}

local_ips() {
  if has ip; then ip -o addr show scope global | awk '{ print $4 }' | cut -d/ -f1
  else hostname -I 2>/dev/null | tr ' ' '\n'; fi
}

check_dns() {
  section "DNS"
  ips=$(local_ips)
  for host in "$SITE" "$MEDIA"; do
    [ -n "$host" ] || { fail "SITE_HOST/MEDIA_HOST not set in .env"; continue; }
    a=$(getent ahostsv4 "$host" 2>/dev/null | awk '{ print $1 }' | sort -u | tr '\n' ' ')
    if [ -z "$a" ]; then
      fail "$host has no A record yet (docs/13 step 3)"
      continue
    fi
    ok=""
    for addr in $a; do printf '%s\n' "$ips" | grep -qx "$addr" && ok=yes; done
    if [ -n "$ok" ]; then pass "$host -> $a(this server)"
    else fail "$host -> $a but this server has $(printf '%s' "$ips" | tr '\n' ' '): fix the A record; on Cloudflare use DNS only (grey cloud)"; fi
    if has dig; then
      aaaa=$(dig +short AAAA "$host" | tr '\n' ' ')
      if [ -n "$aaaa" ]; then
        ok6=""
        for addr in $aaaa; do printf '%s\n' "$ips" | grep -qix "$addr" && ok6=yes; done
        [ -n "$ok6" ] && pass "$host AAAA -> $aaaa" \
          || fail "$host has an AAAA record ($aaaa) that isn't this server: remove it or point it here"
      fi
    else
      note "dig not installed: AAAA records not checked (apt install dnsutils)"
    fi
  done
}

caddy_running() { docker compose ps --status running --services 2>/dev/null | grep -qx caddy; }

check_ports() {
  section "Ports"
  if caddy_running; then
    pass "80/443 are Tamka's (caddy is running)"
    return
  fi
  if has ss; then
    used=$(ss -Hltn 2>/dev/null | awk '{ print $4 }' | grep -E '[:.](80|443)$' | tr '\n' ' ' || true)
    [ -z "$used" ] && pass "ports 80 and 443 are free" \
      || fail "already listening: $used: production needs 80/443 for itself (stop that service; docs/13 step 1)"
  else
    note "ss not available: ports not checked"
  fi
  note "the cloud firewall (TCP 22, 80, 443 and UDP 443 in) can't be seen from here: check it in the Hetzner console"
}

check_stack() {
  section "Stack"
  [ -n "$TAG" ] && pass "deployed commit $TAG" || fail "no TAG in .env: run Deploy production (docs/13 step 10)"
  ps=$(docker compose ps --format '{{.Service}} {{.State}} {{.Health}} {{.Image}}' 2>/dev/null || true)
  for svc in caddy web api db storage; do
    line=$(printf '%s\n' "$ps" | awk -v s="$svc" '$1 == s')
    state=$(printf '%s' "$line" | awk '{ print $2 }')
    health=$(printf '%s' "$line" | awk '{ print $3 }')
    if [ "$state" != running ]; then fail "$svc is ${state:-not created}"
    elif [ "$health" != healthy ]; then fail "$svc is running but ${health:-has no health status}"
    else pass "$svc running, healthy"; fi
  done
  for svc in api web; do
    printf '%s\n' "$ps" | awk -v s="$svc" '$1 == s { print $4 }' | grep -q ":$TAG\$" \
      && pass "$svc runs tamka-$svc:${TAG:-?}" || fail "$svc doesn't run the image for TAG=$TAG"
  done
  env_pending=$(docker compose exec -T api printenv SERVE_PENDING_CONTENT 2>/dev/null || true)
  env_name=$(docker compose exec -T api printenv ENV 2>/dev/null || true)
  [ "$env_pending" = false ] && [ "$env_name" = production ] \
    && pass "API runs with ENV=production, SERVE_PENDING_CONTENT=false" \
    || fail "API runs with ENV=$env_name SERVE_PENDING_CONTENT=$env_pending (must be production/false)"
  pending=$(docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT count(*) FROM items WHERE trust IN ('"'pending_review', 'ai_generated'"')"' 2>/dev/null || echo '?')
  [ "$pending" = 0 ] && pass "content: no unreviewed items in the database (verified-only load)" \
    || fail "content: $pending unreviewed items in the database (production loads --only-verified)"
}

check_https() {
  section "HTTPS and health (https://$SITE)"
  body=$(curl -fsS -m 15 "https://$SITE/api/health" 2>&1 || true)
  case "$body" in *'"ok"'*) pass "/api/health: $body" ;; *) fail "/api/health: ${body:-no answer} (TLS, DNS or the stack; docs/13 → When something fails)" ;; esac
  body=$(curl -fsS -m 15 "https://$SITE/api/health/ready" 2>&1 || true)
  case "$body" in *'"db":"ok"'*) pass "/api/health/ready: database ok" ;; *) fail "/api/health/ready: ${body:-no answer}" ;; esac
  for path in / /start /lesson/sw.u01.l01 /quality; do
    code=$(status "https://$SITE$path")
    [ "$code" = 200 ] && pass "$path 200" || fail "$path answered $code"
  done
  code=$(status "http://$SITE/")
  case "$code" in 301 | 308) pass "http:// redirects to https:// ($code)" ;; *) fail "http://$SITE/ answered $code (expected a redirect)" ;; esac
  if has openssl; then
    end=$(echo | openssl s_client -servername "$SITE" -connect "$SITE:443" 2>/dev/null | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)
    end_s=$(epoch "$end")
    if [ -n "$end_s" ]; then
      days=$(( (end_s - NOW) / 86400 ))
      [ "$days" -ge 14 ] && pass "certificate valid for $days more days" \
        || warn "certificate expires in $days days (Caddy renews from 30 days before; check docker compose logs caddy)"
    else
      warn "couldn't read the certificate's expiry date"
    fi
  fi
  headers=$(curl -sSI -m 15 "https://$SITE/" 2>/dev/null | tr -d '\r' | tr '[:upper:]' '[:lower:]')
  for h in strict-transport-security x-content-type-options referrer-policy permissions-policy x-frame-options; do
    printf '%s\n' "$headers" | grep -q "^$h:" && pass "header $h" || fail "header $h missing (Caddyfile)"
  done
  printf '%s\n' "$headers" | grep -q '^server:' && fail "a Server header is sent (Caddyfile: -Server)" || pass "no Server header"
  printf '%s\n' "$headers" | grep -q '^x-robots-tag:' && fail "X-Robots-Tag is set: production must be indexable" || pass "indexable (no X-Robots-Tag)"
  robots=$(curl -fsS -m 15 "https://$SITE/robots.txt" 2>/dev/null | tr -d '\r')
  printf '%s\n' "$robots" | grep -qx "Sitemap: https://$SITE/sitemap.xml" \
    && pass "robots.txt lists https://$SITE/sitemap.xml" \
    || fail "robots.txt has no 'Sitemap: https://$SITE/sitemap.xml' line (SITE_INDEXING=on, SITE_URL=https://$SITE?)"
  curl -fsS -m 15 "https://$SITE/sitemap.xml" 2>/dev/null | grep -q "<loc>https://$SITE/quality</loc>" \
    && pass "sitemap.xml lists the public pages with https://$SITE URLs" \
    || fail "sitemap.xml doesn't list https://$SITE/quality (SITE_URL?)"
  for path in /metrics /api/metrics; do
    code=$(status "https://$SITE$path")
    [ "$code" = 404 ] && pass "$path blocked (404)" || fail "$path answered $code: it must stay internal (Caddyfile)"
  done
  code=$(status "https://$MEDIA/")
  case "$code" in 000 | 5*) fail "https://$MEDIA/ answered $code (DNS, TLS or storage)" ;; *) pass "media host answers over HTTPS ($code; unsigned requests are refused)" ;; esac
  code=$(status "https://$MEDIA/probe" -X PUT --data x)
  [ "$code" = 405 ] && pass "media host refuses writes (405)" || fail "media host answered $code to a PUT (expected 405)"
}

check_go_live() {
  section "Backups"
  if crontab -l 2>/dev/null | grep -q 'backup.sh nightly'; then pass "nightly backup in $(id -un)'s crontab"
  else fail "no nightly backup cron: sh backup.sh install-cron (docs/13 step 12)"; fi
  json=$(docker compose run --rm -T restic snapshots --latest 1 --json --host "$(get BACKUP_HOST_TAG)" 2>/dev/null || true)
  # restic's time is RFC 3339 with nanoseconds and an offset; GNU date wants no fraction.
  when=$(printf '%s' "$json" | sed -n 's/.*"time":"\([^"]*\)".*/\1/p' | sed 's/\.[0-9]*//' | tail -n 1)
  when_s=$(epoch "$when")
  if [ -z "$when" ]; then
    fail "no snapshot in $(get RESTIC_REPOSITORY): sh backup.sh init && sh backup.sh nightly"
  elif [ -z "$when_s" ]; then
    warn "couldn't read the newest snapshot's time ($when): sh backup.sh snapshots"
  else
    age=$(( (NOW - when_s) / 3600 ))
    [ "$age" -le 26 ] && pass "newest snapshot $age h old (off-server: $(get RESTIC_REPOSITORY | cut -d/ -f1-3)…)" \
      || fail "newest snapshot is $age h old: check backup.log"
  fi
  if [ -f .last-restore-drill ]; then
    drill_at="" drill_result=""
    read -r drill_at drill_result < .last-restore-drill || true
    drill_s=$(epoch "$drill_at")
    drill_days=$(( (NOW - ${drill_s:-0}) / 86400 ))
    if [ "$drill_result" != ok ]; then fail "the last restore drill failed ($drill_at): sh restore-drill.sh"
    elif [ "$drill_days" -le 35 ]; then pass "restore drill passed $drill_days day(s) ago"
    else warn "the last restore drill was $drill_days days ago: sh restore-drill.sh"; fi
  else
    fail "no restore drill yet: sh restore-drill.sh (docs/13 step 12)"
  fi
  crontab -l 2>/dev/null | grep -q 'restore-drill.sh' && pass "monthly restore drill in crontab" \
    || warn "no monthly restore drill: sh restore-drill.sh install-cron"
  # A8 (C-01): the night's own report to the API, as /admin shows it.
  beat=$(docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -AtF " " -c "SELECT ok, floor(extract(epoch FROM now() - finished_at) / 3600)::int FROM ops_heartbeats WHERE job = '"'backup'"' ORDER BY id DESC LIMIT 1"' 2>/dev/null || true)
  case "$beat" in
    "") warn "no backup heartbeat yet: the next nightly run reports one (/admin → Operations)" ;;
    "t "*) [ "${beat#t }" -le 36 ] 2>/dev/null && pass "the last nightly backup reported ok ${beat#t } h ago" \
      || fail "the last good backup report is ${beat#t } h old: check backup.log" ;;
    *) fail "the last nightly backup reported a failure: check backup.log (/admin → Operations)" ;;
  esac

  section "Launch settings"
  admins=$(docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT count(*) FROM user_roles WHERE role = '"'admin'"'"' 2>/dev/null || echo 0)
  [ "${admins:-0}" -ge 1 ] 2>/dev/null && pass "$admins admin account(s)" \
    || fail "no admin yet: sign in, then docker compose exec api python -m tamka.admin grant <email> admin (docs/13 step 13)"
  [ -n "$(get REVIEWER_SIGNUP_NOTIFY)" ] && pass "REVIEWER_SIGNUP_NOTIFY is set" \
    || warn "REVIEWER_SIGNUP_NOTIFY is empty: nobody hears about reviewer sign-ups"
  [ -n "$(get BACKUP_PING_URL)" ] && pass "BACKUP_PING_URL is set (a missed backup alerts you)" \
    || warn "BACKUP_PING_URL is empty: a failed night is only in backup.log (docs/13 → Go-live checklist)"
  if [ -n "$(get ERROR_TRACKING_DSN)" ]; then pass "error tracking vendor configured"
  else note "no ERROR_TRACKING_DSN: errors go to the self-hosted log only (a choice; docs/13 → Go-live checklist)"; fi
  code=$(status "https://$SITE/privacy")
  [ "$code" = 200 ] && pass "/privacy is published (have it reviewed before launch)" || warn "/privacy answered $code: publish the privacy notice before launch (docs/13 → Go-live checklist)"
  code=$(status "https://$SITE/terms")
  [ "$code" = 200 ] && pass "/terms is published (have it reviewed before launch)" || warn "/terms answered $code: publish the terms before launch (docs/13 → Go-live checklist)"
  [ -n "$(get CONTACT_EMAIL)" ] && pass "CONTACT_EMAIL is set (the privacy notice's contact)" \
    || warn "CONTACT_EMAIL is empty: /privacy and /terms show the EMAIL_FROM address as the contact"
}

printf 'Tamka production preflight: %s (%s)\n' "$MODE" "$(date -u +%FT%TZ)"
case "$MODE" in
  before)
    check_server; check_settings; check_dns; check_ports ;;
  after-deploy)
    check_settings; check_stack; check_https
    section "Disk"
    free_gb=$(df -Pk . | awk 'NR == 2 { print int($4 / 1048576) }')
    [ "$free_gb" -ge 5 ] && pass "${free_gb} GB free disk" || warn "only ${free_gb} GB free disk" ;;
  go-live)
    check_server; check_settings; check_dns; check_ports; check_stack; check_https; check_go_live ;;
esac

printf '\n%s passed, %s warning(s), %s failure(s)\n' "$passes" "$warns" "$fails"
[ "$fails" -eq 0 ] || exit 1
