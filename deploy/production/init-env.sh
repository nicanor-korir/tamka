#!/usr/bin/env sh
# Makes /opt/tamka/.env for PRODUCTION, once, and checks it (M7-04; docs/13-PRODUCTION-LAUNCH.md).
#
#   sh init-env.sh <site host> <media host> <your email>     write .env (refuses to overwrite one)
#   sh init-env.sh check                                      check .env; exit 1 on any problem
#
# Random secrets (database, session, storage, backup password) are generated here, on the server,
# and never leave it. Values you already have can be passed in the environment instead, e.g. on a
# rebuilt server that must read the existing backups:
#   RESTIC_PASSWORD=<from your password manager> sh init-env.sh tamka.example.com media.tamka.example.com you@example.com
# Accepted that way: RESEND_API_KEY, EMAIL_FROM, RESTIC_REPOSITORY, RESTIC_PASSWORD,
# AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_DEFAULT_REGION, BACKUP_PING_URL. A weak or
# malformed value is refused (secrets: at least 32 characters, letters, digits, `-` and `_` only).
#
# After writing, fill in what it lists as missing (RESEND_API_KEY, EMAIL_FROM, RESTIC_REPOSITORY
# and the backup provider's keys), then run `sh init-env.sh check` until it says OK.
# ENV=production and SERVE_PENDING_CONTENT=false are fixed in compose.yml, not here.
set -eu

OUT=${ENV_FILE:-.env}
DEV_SESSION_SECRET=dev-only-change-me
problems=0

say() { printf '%s\n' "$*"; }
bad() { say "  FAIL $*"; problems=$((problems + 1)); }
rand() { head -c 96 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c "$1"; }

# A value from the env file (last one wins), without surrounding quotes.
get() {
  [ -f "$OUT" ] || return 0
  sed -n "s/^$1=//p" "$OUT" | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}

valid_host() {
  printf '%s' "$1" | grep -Eqx '([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}'
}
valid_email() {
  printf '%s' "$1" | grep -Eqx '[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,63}'
}
# Secrets: long enough, no dev defaults, and only characters that survive .env and compose
# interpolation unchanged.
strong() { # name value min
  case "$2" in
    "" | "$DEV_SESSION_SECRET" | tamka | tamka-local-secret | changeme | change-me | password | secret) return 1 ;;
  esac
  [ "${#2}" -ge "$3" ] && printf '%s' "$2" | grep -Eqx '[A-Za-z0-9_-]+'
}
offsite() { # a restic repository that is not a path on this server
  case "$1" in "" | /* | local:* | ./* | ../*) return 1 ;; esac
  case "$1" in s3:* | b2:* | sftp:* | rest:* | azure:* | gs:* | swift:* | rclone:*) return 0 ;; esac
  return 1
}

# M8-05 phone sign-in: off while SMS_PROVIDER is empty; when on, the chosen provider's keys must be
# there (the API refuses to start otherwise too) and console (it logs live codes) is refused.
check_sms() {
  countries=$(get PHONE_COUNTRIES)
  [ -z "$countries" ] || printf '%s' "$countries" | grep -Eqx '\+?[1-9][0-9]{0,2}([, ]+\+?[1-9][0-9]{0,2})*' \
    || bad "PHONE_COUNTRIES must be country calling codes, e.g. 254 or 254,255"
  case "$(get SMS_PROVIDER)" in
    "") say "  note: SMS_PROVIDER is empty: phone sign-in is off (docs/13 → Phone sign-in)" ;;
    africastalking)
      [ -n "$(get AFRICASTALKING_USERNAME)" ] || bad "SMS_PROVIDER=africastalking needs AFRICASTALKING_USERNAME"
      [ "$(get AFRICASTALKING_USERNAME)" != sandbox ] || bad "AFRICASTALKING_USERNAME=sandbox sends nothing real; use your live app's username"
      [ -n "$(get AFRICASTALKING_API_KEY)" ] || bad "SMS_PROVIDER=africastalking needs AFRICASTALKING_API_KEY"
      [ -n "$(get AFRICASTALKING_SENDER_ID)" ] || say "  note: AFRICASTALKING_SENDER_ID is empty: texts come from Africa's Talking's shared sender" ;;
    twilio)
      printf '%s' "$(get TWILIO_ACCOUNT_SID)" | grep -Eqx 'AC[0-9a-fA-F]{32}' || bad "TWILIO_ACCOUNT_SID must be your account SID (AC + 32 hex characters)"
      [ -n "$(get TWILIO_AUTH_TOKEN)" ] || bad "SMS_PROVIDER=twilio needs TWILIO_AUTH_TOKEN"
      printf '%s' "$(get TWILIO_FROM)" | grep -Eqx '\+[1-9][0-9]{7,14}|MG[0-9a-fA-F]{32}' \
        || bad "TWILIO_FROM must be a Twilio number (+…) or a Messaging Service SID (MG…)" ;;
    console) bad "SMS_PROVIDER=console logs live sign-in codes; use africastalking or twilio, or leave it empty" ;;
    *) bad "SMS_PROVIDER must be empty, africastalking or twilio" ;;
  esac
}

cmd_check() {
  [ -f "$OUT" ] || { say "FAIL $OUT not found: run 'sh init-env.sh <site host> <media host> <email>' first"; exit 1; }
  say "Checking $OUT"
  [ -n "$(find "$OUT" -prune -perm 600)" ] || bad "$OUT can be read by others; run: chmod 600 $OUT"

  # (RESEND_API_KEY, EMAIL_FROM and RESTIC_REPOSITORY have their own checks below.)
  for key in SITE_HOST MEDIA_HOST ACME_EMAIL POSTGRES_USER POSTGRES_PASSWORD POSTGRES_DB \
    DATABASE_URL WEB_ORIGINS SESSION_SECRET WEB_BASE_URL TRUSTED_PROXY_HOPS EMAIL_PROVIDER \
    S3_ENDPOINT_URL S3_PUBLIC_ENDPOINT_URL S3_BUCKET S3_ACCESS_KEY_ID S3_SECRET_ACCESS_KEY \
    RESTIC_PASSWORD BACKUP_HOST_TAG BACKUP_OFFSITE_ONLY ANALYTICS_SECRET; do
    [ -n "$(get "$key")" ] || bad "$key is empty"
  done

  site=$(get SITE_HOST) media=$(get MEDIA_HOST)
  valid_host "$site" || bad "SITE_HOST '$site' is not a host name (no https://, no path)"
  valid_host "$media" || bad "MEDIA_HOST '$media' is not a host name"
  [ "$site" != "$media" ] || bad "SITE_HOST and MEDIA_HOST must differ"
  valid_email "$(get ACME_EMAIL)" || bad "ACME_EMAIL is not an email address"

  strong SESSION_SECRET "$(get SESSION_SECRET)" 48 || bad "SESSION_SECRET is weak (48+ random letters/digits)"
  strong POSTGRES_PASSWORD "$(get POSTGRES_PASSWORD)" 24 || bad "POSTGRES_PASSWORD is weak (24+ random letters/digits)"
  strong S3_SECRET_ACCESS_KEY "$(get S3_SECRET_ACCESS_KEY)" 32 || bad "S3_SECRET_ACCESS_KEY is weak (32+ random letters/digits)"
  strong RESTIC_PASSWORD "$(get RESTIC_PASSWORD)" 32 || bad "RESTIC_PASSWORD is weak (32+ random letters/digits)"
  # M7-03: its own key, not one derived from SESSION_SECRET (docs/09 → Product analytics).
  strong ANALYTICS_SECRET "$(get ANALYTICS_SECRET)" 48 || bad "ANALYTICS_SECRET is weak (48+ random letters/digits)"
  [ "$(get ANALYTICS_SECRET)" != "$(get SESSION_SECRET)" ] || bad "ANALYTICS_SECRET must differ from SESSION_SECRET"
  case "$(get ANALYTICS_ENABLED)" in "" | true | false) ;; *) bad "ANALYTICS_ENABLED must be true or false" ;; esac
  rotation=$(get ANALYTICS_KEY_ROTATION_DAYS)
  case "$rotation" in
    "") ;;
    *[!0-9]*) bad "ANALYTICS_KEY_ROTATION_DAYS must be a number of days (0-400)" ;;
    *) [ "$rotation" -le 400 ] || bad "ANALYTICS_KEY_ROTATION_DAYS must be 0-400" ;;
  esac
  case "$(get ACCOUNT_DELETION_FINAL_ACTION)" in
    "" | retain | anonymise) ;;
    *) bad "ACCOUNT_DELETION_FINAL_ACTION must be retain or anonymise (docs/09 → User rights)" ;;
  esac
  for key in GUEST_SESSIONS_PER_HOUR ATTEMPTS_PER_HOUR REPORTS_PER_DAY_PER_IP CLIENT_ERRORS_PER_HOUR \
    PHONE_CODES_PER_HOUR_PER_IP; do
    case "$(get "$key")" in *[!0-9]*) bad "$key must be a whole number" ;; esac
  done
  check_sms
  [ -z "$(get ERROR_TRACKING_DSN)" ] || say "  note: ERROR_TRACKING_DSN is set: error reports also go to that vendor (docs/11 → Observability)"
  case "$(get DATABASE_URL)" in
    *":$(get POSTGRES_PASSWORD)@db:5432/$(get POSTGRES_DB)") ;;
    *) bad "DATABASE_URL doesn't use POSTGRES_PASSWORD and POSTGRES_DB (postgresql+psycopg://USER:PASSWORD@db:5432/DB)" ;;
  esac

  [ "$(get WEB_BASE_URL)" = "https://$site" ] || bad "WEB_BASE_URL must be https://$site"
  case ",$(get WEB_ORIGINS)," in *",https://$site,"*) ;; *) bad "WEB_ORIGINS must include https://$site" ;; esac
  [ "$(get S3_PUBLIC_ENDPOINT_URL)" = "https://$media" ] || bad "S3_PUBLIC_ENDPOINT_URL must be https://$media"
  case "$(get TRUSTED_PROXY_HOPS)" in
    2 | 3) ;; # browser -> Caddy -> Next -> API; 3 only behind one more proxy (e.g. a CDN)
    *) bad "TRUSTED_PROXY_HOPS must be 2 (Caddy -> Next -> API), or 3 behind a CDN" ;;
  esac

  [ "$(get EMAIL_PROVIDER)" = resend ] || bad "EMAIL_PROVIDER must be resend"
  key=$(get RESEND_API_KEY)
  case "$key" in re_?*) ;; *) bad "RESEND_API_KEY must be a Resend key (re_…; docs/13 step 5)" ;; esac
  from=$(get EMAIL_FROM)
  addr=$(printf '%s' "$from" | sed -n 's/.*<\(.*\)>.*/\1/p')
  [ -n "$addr" ] || addr=$from
  if ! valid_email "$addr"; then
    bad "EMAIL_FROM must be an address on your Resend domain, e.g. \"Tamka <no-reply@mail.example.org>\""
  else
    case "$addr" in *@localhost | *@"$site") bad "EMAIL_FROM must be on the domain verified in Resend, not $addr" ;; esac
  fi

  case "$(get SERVE_PENDING_CONTENT)" in "" | false) ;; *) bad "SERVE_PENDING_CONTENT must not be set (compose.yml fixes it to false)" ;; esac
  case "$(get ENV)" in "" | production) ;; *) bad "ENV must not be set (compose.yml fixes it to production)" ;; esac

  [ "$(get BACKUP_OFFSITE_ONLY)" = yes ] || bad "BACKUP_OFFSITE_ONLY must be yes"
  repo=$(get RESTIC_REPOSITORY)
  offsite "$repo" || bad "RESTIC_REPOSITORY '$repo' must be off this server (s3:… for R2/B2, sftp:… for a Storage Box; docs/13 step 6)"
  case "$repo" in
    s3:*)
      [ -n "$(get AWS_ACCESS_KEY_ID)" ] && [ -n "$(get AWS_SECRET_ACCESS_KEY)" ] \
        || bad "an s3: repository needs AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY (the bucket's key)" ;;
    sftp:*)
      [ -f restic-ssh/id_ed25519 ] || say "  note: an sftp: repository needs restic-ssh/id_ed25519 and known_hosts (docs/13 step 6)" ;;
  esac
  [ -n "$(get REVIEWER_SIGNUP_NOTIFY)" ] || say "  note: REVIEWER_SIGNUP_NOTIFY is empty: nobody is emailed about reviewer sign-ups"

  if [ "$problems" -gt 0 ]; then
    say "$problems problem(s) in $OUT. Fix them, then run: sh init-env.sh check"
    exit 1
  fi
  say "OK: $OUT is complete"
}

# An optional value from the caller's environment, checked before it is written.
given() { eval "printf '%s' \"\${$1:-}\""; }

cmd_init() {
  SITE_HOST=$1 MEDIA_HOST=$2 OWNER_EMAIL=$3
  if [ -e "$OUT" ]; then
    say "$OUT exists; edit it instead (new secrets would break the database login and the backups)." >&2
    exit 1
  fi
  valid_host "$SITE_HOST" || { say "not a host name: $SITE_HOST (e.g. tamka.example.com, no https://)" >&2; exit 2; }
  valid_host "$MEDIA_HOST" || { say "not a host name: $MEDIA_HOST" >&2; exit 2; }
  [ "$SITE_HOST" != "$MEDIA_HOST" ] || { say "the site and media hosts must differ" >&2; exit 2; }
  valid_email "$OWNER_EMAIL" || { say "not an email address: $OWNER_EMAIL" >&2; exit 2; }

  resend=$(given RESEND_API_KEY) from=$(given EMAIL_FROM) repo=$(given RESTIC_REPOSITORY)
  restic_pw=$(given RESTIC_PASSWORD)
  case "$resend" in "" | re_?*) ;; *) say "RESEND_API_KEY must start with re_" >&2; exit 2 ;; esac
  if [ -n "$repo" ] && ! offsite "$repo"; then
    say "RESTIC_REPOSITORY must be off this server (s3:…, sftp:…): $repo" >&2; exit 2
  fi
  if [ -n "$restic_pw" ]; then
    strong RESTIC_PASSWORD "$restic_pw" 32 || { say "RESTIC_PASSWORD is weak: 32+ letters, digits, - or _" >&2; exit 2; }
  else
    restic_pw=$(rand 48)
  fi
  db_password=$(rand 40)

  umask 077
  cat > "$OUT" <<EOF
# Tamka PRODUCTION. Made by init-env.sh on $(date -u +%F). Never commit or copy this file off the
# server; keep RESTIC_PASSWORD in your password manager. Check it with: sh init-env.sh check
# Fixed in compose.yml (don't add them here): ENV=production, SERVE_PENDING_CONTENT=false.
# The deploy appends TAG (the git sha) and IMAGE_PREFIX (the image registry); don't edit those.

# ── Hosts (Caddy) ───────────────────────────────────────────
# Where people open Tamka, and where browsers fetch audio. DNS A records for both point here.
SITE_HOST=$SITE_HOST
MEDIA_HOST=$MEDIA_HOST
# Let's Encrypt account (certificate expiry notices).
ACME_EMAIL=$OWNER_EMAIL

# ── Database (Postgres in this stack) ───────────────────────
POSTGRES_USER=tamka
POSTGRES_PASSWORD=$db_password
POSTGRES_DB=tamka

# ── API ─────────────────────────────────────────────────────
LOG_LEVEL=INFO
DATABASE_URL=postgresql+psycopg://tamka:$db_password@db:5432/tamka
# CORS allow-list and the base of sign-in links: the public site.
WEB_ORIGINS=https://$SITE_HOST
WEB_BASE_URL=https://$SITE_HOST
# Signs session cookies. Rotating it signs everyone out (docs/13 → Rotate secrets).
SESSION_SECRET=$(rand 64)
# Browser -> Caddy -> Next -> API: two proxies append X-Forwarded-For (3 behind a CDN).
TRUSTED_PROXY_HOPS=2
# Rate limits (docs/05): sign-in links per hour per IP and email; reviewer sign-ups per day;
# "Download my data" per hour; S-01: new guest sessions per hour per IP, answers per hour per
# learner, reports per day per IP; M7-03: browser error reports per hour per IP.
MAGIC_LINK_PER_HOUR=5
REVIEWER_INTEREST_PER_DAY=5
DATA_EXPORT_PER_HOUR=5
GUEST_SESSIONS_PER_HOUR=120
ATTEMPTS_PER_HOUR=600
REPORTS_PER_DAY_PER_IP=60
CLIENT_ERRORS_PER_HOUR=20
# M8-03 (owner, 2026-11-24): 30 days after "Delete account", retain (keep everything,
# deactivated) or anonymise (remove the email, delete the recordings); docs/09 → User rights.
ACCOUNT_DELETION_FINAL_ACTION=retain

# ── Observability (M7-03; docs/09 → Product analytics, docs/11 → Observability) ────
# First-party, pseudonymous product events; the key of their actor keys, which change every
# ANALYTICS_KEY_ROTATION_DAYS days. Rotating ANALYTICS_SECRET only breaks continuity of the stats.
ANALYTICS_ENABLED=true
ANALYTICS_SECRET=$(rand 64)
ANALYTICS_KEY_ROTATION_DAYS=30
# An error-tracking vendor's DSN (Sentry/GlitchTip); empty = errors stay in the log and /admin/errors.
ERROR_TRACKING_DSN=
# Optional bearer token for GET /metrics (internal to the Docker network either way).
METRICS_TOKEN=

# ── Email (Resend; docs/13 step 5) ──────────────────────────
EMAIL_PROVIDER=resend
# A key with sending access to your verified production mail domain (re_…).
RESEND_API_KEY=$resend
# The sender, on that verified domain, e.g. "Tamka <no-reply@mail.example.org>".
EMAIL_FROM="$from"
# Who is emailed about each new reviewer sign-up (comma-separated). Empty = nobody. The
# language's lead reviewers are emailed too (C-01, A3; REVIEWER_SIGNUP_NOTIFY_LEADS=false: not).
REVIEWER_SIGNUP_NOTIFY=$OWNER_EMAIL
# The contact on /privacy and /terms for questions and data requests (C-01). Empty = the
# address in EMAIL_FROM.
CONTACT_EMAIL=$OWNER_EMAIL
# The owner's account for the release step's backfill-content-approvals: it becomes the Nandi
# lead and the words the owner verified by editing content/ get their approval decisions
# (docs/07 → Verifying words in bulk). Empty = skipped. Set it to the owner's sign-in email.
OWNER_EMAIL=

# ── Phone sign-in by SMS (M8-05; docs/13 → Phone sign-in) ───
# OFF while SMS_PROVIDER is empty. To turn it on: africastalking (with AFRICASTALKING_USERNAME,
# AFRICASTALKING_API_KEY and, once registered, AFRICASTALKING_SENDER_ID) or twilio (with
# TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM), then run: sh init-env.sh check
SMS_PROVIDER=
AFRICASTALKING_USERNAME=
AFRICASTALKING_API_KEY=
AFRICASTALKING_SENDER_ID=
TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_FROM=
# Country calling codes that can get a code (each text costs money; Kenya only by default).
PHONE_COUNTRIES=254
# Codes asked for per IP per hour (per number: 5 an hour, 10 a day, fixed).
PHONE_CODES_PER_HOUR_PER_IP=10

# ── Storage (SeaweedFS in this stack; ADR 0004) ─────────────
S3_ENDPOINT_URL=http://storage:9000
# The API signs browser audio URLs for this host.
S3_PUBLIC_ENDPOINT_URL=https://$MEDIA_HOST
S3_BUCKET=tamka-production
S3_ACCESS_KEY_ID=tamka
S3_SECRET_ACCESS_KEY=$(rand 48)
S3_REGION=auto

# ── Backups (restic, OFF this server; docs/13 step 6 and → Backups) ────
# backup.sh refuses a repository on this server's disk (BACKUP_OFFSITE_ONLY=yes).
BACKUP_HOST_TAG=tamka-production
BACKUP_OFFSITE_ONLY=yes
# R2/B2: s3:https://<endpoint>/<bucket>; Hetzner Storage Box: sftp://uXXXXXX@uXXXXXX.your-storagebox.de:23/tamka-production
RESTIC_REPOSITORY=$repo
# The backups can't be read without this. Copy it to your password manager NOW.
RESTIC_PASSWORD=$restic_pw
# The bucket's key (R2/B2 only; leave empty for a Storage Box).
AWS_ACCESS_KEY_ID=$(given AWS_ACCESS_KEY_ID)
AWS_SECRET_ACCESS_KEY=$(given AWS_SECRET_ACCESS_KEY)
AWS_DEFAULT_REGION=$(given AWS_DEFAULT_REGION)
# Retention: 7 daily, 4 weekly, 6 monthly snapshots. Keep 6 months: /settings tells learners
# that encrypted backups keep a deleted account for up to 6 months (docs/09 → Backups).
RESTIC_KEEP_DAILY=7
RESTIC_KEEP_WEEKLY=4
RESTIC_KEEP_MONTHLY=6
# Optional dead-man's switch (e.g. a healthchecks.io URL): pinged after each good night,
# <url>/fail after a bad one.
BACKUP_PING_URL=$(given BACKUP_PING_URL)
EOF
  say "wrote $OUT (mode 600)."
  say "Copy RESTIC_PASSWORD to your password manager now: grep ^RESTIC_PASSWORD= $OUT"
  problems=0
  if (cmd_check) >/dev/null 2>&1; then say "It is complete."; return; fi
  say "Still to fill in (then run: sh init-env.sh check):"
  (cmd_check) | grep FAIL || true
}

case "${1:-}" in
  check) cmd_check ;;
  "" | -h | --help) sed -n '2,19p' "$0"; exit 2 ;;
  *)
    [ $# -eq 3 ] || { sed -n '2,19p' "$0"; exit 2; }
    cmd_init "$1" "$2" "$3" ;;
esac
