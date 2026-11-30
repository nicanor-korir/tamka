#!/usr/bin/env sh
# Makes /opt/tamka/.env for staging, once (M7-04; docs/11-DEPLOYMENT.md → Staging on one server).
# Random secrets are generated here, on the server, and never leave it. Re-running refuses to
# overwrite an existing .env.
#
#   sh init-env.sh staging.tamka.example.com media.staging.tamka.example.com you@example.com
#
# Add --shared-proxy as a 4th argument when another proxy already uses ports 80/443 on this
# server (compose.shared-proxy.yml; docs/11).
#
# Then edit .env: RESEND_API_KEY and EMAIL_FROM (an address on the domain verified in Resend), and
# store a copy of RESTIC_PASSWORD off the server (docs/11 → Backups).
set -eu

SITE_HOST=${1:?usage: init-env.sh <site host> <media host> <acme email>}
MEDIA_HOST=${2:?usage: init-env.sh <site host> <media host> <acme email>}
ACME_EMAIL=${3:?usage: init-env.sh <site host> <media host> <acme email>}
OUT=${ENV_FILE:-.env}
MODE=${4:-}
case "$MODE" in
  "") HOPS=2; HOPS_NOTE="Browser -> Caddy -> Next -> API: two proxies append X-Forwarded-For."; COMPOSE_LINE="" ;;
  --shared-proxy)
    HOPS=3
    HOPS_NOTE="Browser -> server proxy -> tamka-edge -> Next -> API: three proxies append X-Forwarded-For."
    COMPOSE_LINE="COMPOSE_FILE=compose.yml:compose.shared-proxy.yml" ;;
  *) echo "unknown option: $MODE (expected --shared-proxy)" >&2; exit 2 ;;
esac

if [ -e "$OUT" ]; then
  echo "$OUT exists; edit it instead (secrets would change and break the database login)." >&2
  exit 1
fi

rand() { head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
DB_PASSWORD=$(rand 32)

umask 077
cat > "$OUT" <<EOF
# Tamka staging. Made by init-env.sh on $(date -u +%F). Never commit this file.

# ── Compose ─────────────────────────────────────────────────
$COMPOSE_LINE

# ── Hosts (Caddy) ───────────────────────────────────────────
SITE_HOST=$SITE_HOST
MEDIA_HOST=$MEDIA_HOST
ACME_EMAIL=$ACME_EMAIL

# ── Database (db, backup) ───────────────────────────────────
POSTGRES_USER=tamka
POSTGRES_PASSWORD=$DB_PASSWORD
POSTGRES_DB=tamka

# ── API ─────────────────────────────────────────────────────
ENV=staging
LOG_LEVEL=INFO
DATABASE_URL=postgresql+psycopg://tamka:$DB_PASSWORD@db:5432/tamka
WEB_ORIGINS=https://$SITE_HOST
SESSION_SECRET=$(rand 64)
# M7-03 product analytics: the key for pseudonymous actor keys (docs/09 → Product analytics).
ANALYTICS_SECRET=$(rand 64)
ANALYTICS_ENABLED=true
ANALYTICS_KEY_ROTATION_DAYS=30
# M7-03: an error-tracking vendor's DSN; empty = the log and /admin/errors only (docs/11).
ERROR_TRACKING_DSN=
SERVE_PENDING_CONTENT=false
WEB_BASE_URL=https://$SITE_HOST
# $HOPS_NOTE
TRUSTED_PROXY_HOPS=$HOPS
MAGIC_LINK_PER_HOUR=5
# S-01 rate limits (docs/05): new guests per hour per IP, answers per hour per learner, reports
# per day per IP.
GUEST_SESSIONS_PER_HOUR=120
ATTEMPTS_PER_HOUR=600
REPORTS_PER_DAY_PER_IP=60
# M8-03 (owner, 2026-11-24): 30 days after "Delete account": retain | anonymise (docs/09).
ACCOUNT_DELETION_FINAL_ACTION=retain

# Email (magic links). Fill these two in before the first deploy.
EMAIL_PROVIDER=resend
RESEND_API_KEY=
EMAIL_FROM="Tamka <no-reply@$SITE_HOST>"
# Reviewer sign-ups (P7): who is emailed about each new one (comma-separated). Empty = nobody;
# they still show on /reviewer/applications. The language's lead reviewers are emailed too
# (C-01, A3; REVIEWER_SIGNUP_NOTIFY_LEADS=false turns that off).
REVIEWER_SIGNUP_NOTIFY=$ACME_EMAIL
# The contact on /privacy and /terms (C-01). Empty = the address in EMAIL_FROM.
CONTACT_EMAIL=$ACME_EMAIL
# The owner's account for the release step's backfill-content-approvals: it becomes the Nandi
# lead and the words the owner verified by editing content/ get their approval decisions
# (docs/07 → Verifying words in bulk). Empty = skipped. The staging deploy also writes it from the
# repository variable OWNER_EMAIL when that is set.
OWNER_EMAIL=

# Phone number + SMS code sign-in (M8-05). OFF while SMS_PROVIDER is empty. To turn it on
# (docs/13 → Phone sign-in): africastalking (AFRICASTALKING_USERNAME, AFRICASTALKING_API_KEY,
# optional AFRICASTALKING_SENDER_ID) or twilio (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN,
# TWILIO_FROM), then recreate the api container. console is refused here (it logs live codes).
SMS_PROVIDER=
AFRICASTALKING_USERNAME=
AFRICASTALKING_API_KEY=
AFRICASTALKING_SENDER_ID=
TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_FROM=
PHONE_COUNTRIES=254
PHONE_CODES_PER_HOUR_PER_IP=10

# Storage (SeaweedFS in this stack; the API signs browser URLs for MEDIA_HOST)
S3_ENDPOINT_URL=http://storage:9000
S3_PUBLIC_ENDPOINT_URL=https://$MEDIA_HOST
S3_BUCKET=tamka-staging
S3_ACCESS_KEY_ID=tamka
S3_SECRET_ACCESS_KEY=$(rand 40)
S3_REGION=auto

# ── Web ─────────────────────────────────────────────────────
API_ORIGIN=http://api:8000
# A75: staging (tamka.nicanor.xyz) is the public site for now, so search engines may index it:
# public pages say index, robots.txt lists the sitemap. The public origin comes from WEB_BASE_URL.
# The deploy also writes this line on every run (deploy-staging.yml), so an older .env follows.
SITE_INDEXING=on

# ── Backups (restic; docs/11 → Backups) ────────────────────
# Where the encrypted backups go. /backups/restic is /opt/tamka/backups/restic: THIS server's disk,
# so NOT off-server. docs/11 → "Move the backups off the server" has the lines for R2, B2 and a
# Hetzner Storage Box.
RESTIC_REPOSITORY=/backups/restic
# The backups can't be read without this password. Keep a copy OFF this server (password manager).
RESTIC_PASSWORD=$(rand 40)
EOF
echo "wrote $OUT. Next: set RESEND_API_KEY and EMAIL_FROM in it, and copy RESTIC_PASSWORD off this server."
