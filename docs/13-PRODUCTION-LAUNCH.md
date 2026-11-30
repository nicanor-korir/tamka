# 13 — Production launch (M7-04)

**Status (2026-11-24): prepared, not deployed.** Everything up to the point where a server and a domain are needed is built, and CI rehearses a production deploy on every run (the **Production rehearsal** job: the whole stack with real TLS, the preflight, and backups to an S3 repository with a restore drill). What's left needs you: a server, a domain and three accounts. This page is the whole path, in order. Why it's built this way: [ADR 0007](adr/0007-production-on-its-own-server.md). The staging guide it mirrors: [docs/11 → Staging on one server](11-DEPLOYMENT.md#staging-on-one-server-m7-04-step-by-step).

Files: `deploy/production/compose.yml`, `Caddyfile`, `init-env.sh`, `preflight.sh`, `restore-drill.sh`, `test-stack.sh` (CI); `deploy/staging/backup.sh` (one backup script for both servers); `.github/workflows/deploy-production.yml`, `.github/workflows/build-images.yml` (the image build shared with staging).

## Your launch checklist (short)

1. **Decide** D1 (where reviewers and recordings live, [below](#d1-before-launch-where-reviewers-and-recordings-live)) and the production domain.
2. **Server:** a second Hetzner server, x86, 2 vCPU, 4 GB RAM, Ubuntu 24.04 (step 1), with the firewall (step 2).
3. **DNS:** two `A` records (step 3).
4. **Resend:** verify the production mail domain and make a sending key (step 5).
5. **Off-server backups:** a bucket (R2 or B2) or a Storage Box, with its key (step 6).
6. **On the server:** the deploy user, `.env` with `init-env.sh`, then `sh preflight.sh` all PASS (steps 4, 7, 8).
7. **GitHub:** environment `production` with you as required reviewer, 4 secrets, 1 variable (step 9).
8. **Deploy:** Actions → **Deploy production** with the sha staging runs, approve (step 10).
9. **Backups and admin:** `backup.sh init`, `nightly`, `install-cron`, `restore-drill.sh` (+ its cron); make yourself admin (steps 12, 13).
10. **Go live:** `sh preflight.sh go-live` all PASS, the [go-live checklist](#go-live-checklist), then open the site as a guest and finish a lesson. That ticks M7-04.

## What you provide

| What | Why | Notes |
| --- | --- | --- |
| **A server** | Production runs on its own machine, not next to staging | Hetzner Cloud, shared vCPU **x86** (the images are amd64 only), 2 vCPU, 4 GB RAM, 40 GB disk: a CX22 or its current equivalent (a CX32 with 8 GB if you want headroom). Ubuntu 24.04. Check current prices in the console. Optional: Hetzner's own server backups (+20%) as a second safety net |
| **The domain and DNS** | Where people open Tamka; Caddy needs both names to point at the server to get certificates | Two names, e.g. `tamka.example.com` (site) and `media.tamka.example.com` (audio). DNS only, no CDN proxy in front (grey cloud on Cloudflare) |
| **Resend: the production mail domain** | Sign-in links and reviewer emails | Verify a domain or subdomain (e.g. `mail.example.com`), make a key with sending access to it only. Can be the same Resend account as staging, with its own key |
| **Off-server backup target** | The backups must survive losing the server | One of: Cloudflare R2 bucket, Backblaze B2 bucket, Hetzner Storage Box (docs/11 → B4 compares them). Production refuses to back up to its own disk |
| **A password manager entry** | The restic password; without it nobody can read the backups | "Tamka production restic" |
| **GitHub environment `production`** | Every production deploy waits for your approval; its SSH key lives only there | Step 9: required reviewer (you), deployment branch `main`, secrets `PRODUCTION_SSH_HOST`, `PRODUCTION_SSH_USER`, `PRODUCTION_SSH_KEY`, `PRODUCTION_SSH_KNOWN_HOSTS`, variable `PRODUCTION_SITE_HOST` |
| Optional: a dead-man's switch | A failed nightly backup emails you | e.g. a free healthchecks.io check; `BACKUP_PING_URL` in `.env` |
| Optional: an error-tracking vendor | Errors also go to a vendor dashboard | Not needed to launch (self-hosted error log). If you choose one, it's one env variable (docs/DECISIONS.md A17) |
| Optional: an SMS provider | "Continue with phone number" on /save (M8-05) | Not needed to launch: phone sign-in is built and **off** until you set it up ([Phone sign-in](#phone-sign-in-m8-05-optional) below). Africa's Talking or Twilio; costs money per text |

## How production differs from staging

| | Staging | Production |
| --- | --- | --- |
| Server | Shared with eneza/remodl, behind their Caddy (shared-proxy mode) | Its own server; its own Caddy owns 80/443 |
| Deploys | Automatic after CI passes on main | **Manual only**, approved by you; the sha must have passed CI on main **and** be what staging runs |
| Images | Built per deploy | The same images staging built and runs (reused by sha), pinned in `releases.log` with their digests |
| Content | Every trust level (reviewers need the drafts); learners see verified only | **Verified items only** (`--only-verified`); no review queue |
| `ENV` / `SERVE_PENDING_CONTENT` | In `.env` | Fixed in `compose.yml` (`production` / `false`); `.env` can't change them |
| Third-party images | Version tags | Pinned by digest |
| Limits | Only the batch jobs | Memory and CPU limits on every service, healthchecks on every long-running one, `no-new-privileges` |
| Who sees secrets | Every service reads `.env` | Only the API and the release step; Caddy, web, Postgres and storage get just their own settings |
| Search engines | Indexable since A75 (it's the public site for now; `X-Robots-Tag: noindex` only on `/api/*` and media) | Indexable |
| Media host (S-01) | Only `GET`/`HEAD` of `/<bucket>/audio/*` reach storage; anything else `403` | The same, and writes `405` at the edge |
| Release step | Migrations, every trust level, eval results, analytics purge (M7-03) | Migrations, `--only-verified`, eval results, analytics purge (M7-03: events past 400 days, errors past 30) |
| Caddyfile change | Deploy staging recreates the edge proxy when a Caddyfile changed | `caddy reload` on every deploy |
| Backups | restic, repository on its own disk until B4 | restic, **off-server only** (`BACKUP_OFFSITE_ONLY=yes`), a backup before every deploy, a monthly restore drill |
| Plain nightly dumps on disk | Yes (7 days) | No (personal data stays encrypted) |

## D1. Before launch: where reviewers and recordings live

Production loads its content from git, verified items only. Two things are **not** in git: reviewer accounts with their decisions in progress, and **audio** (native recordings and approved Kakara clips live in staging's database and bucket). So on day one production serves the verified lessons and words **without audio**: the player skips listening items and says "Audio coming soon" (docs/05), until a clip exists in production.

| Option | What it means | Work |
| --- | --- | --- |
| **A. Reviewers stay on staging (as built, recommended for launch)** | The review loop stays as it is: bots and reviewers on staging, decisions reach git nightly, production gets them on its next deploy. For audio in production, you (and native speakers you trust) record **in production**: grant yourself `reviewer` there (`tamka.admin grant … reviewer --lang sw`), open `/reviewer/audio` ("Needs audio" lists the verified words without a clip) and record. Production's desk shows nothing else (no review tasks there) | None to launch. Recording twice gets old as the course grows; then build a nightly "promote audio" job (copy servable clips and their consents from staging, propagate deletions; about two days) |
| **B. Production becomes the review site** | One-time: restore a staging backup into production at launch (docs/11 → B5), change the release step to load every trust level (drop `--only-verified` in `compose.yml`), point Export reviews and TTS Kakara at production, and keep staging for rehearsals with test data. Learners still see verified only (`SERVE_PENDING_CONTENT=false` is enforced) | About half a day of changes, and every new batch of drafts then reaches reviewers only after a production deploy you approve. Changes the rule "production loads only verified items" (docs/07) |

Until you choose, A applies. Reviewer sign-ups on production's `/reviewers/join` land in production's `/reviewer/applications`; with A, invite people on staging (`/admin/people` → Grant, which emails them a sign-in link) and decline the production copy without an email.

## Step by step

Each step says where to run it: 💻 your laptop (in the repo), 🖥️ the server over SSH, 🌐 a website. Expect about an hour and a half the first time, most of it waiting for DNS and Resend.

### 0. Fill in your values

| Placeholder | Example | What it is |
| --- | --- | --- |
| `SERVER_IP` | `203.0.113.20` | The production server's public IPv4 |
| `SITE_HOST` | `tamka.example.com` | Where people open Tamka |
| `MEDIA_HOST` | `media.tamka.example.com` | Where browsers fetch audio |
| `YOUR_EMAIL` | `you@example.com` | Let's Encrypt notices, your admin account, sign-up notices |
| `MAIL_DOMAIN` | `mail.example.com` | The domain you verify in Resend for production email |

### 1. Create the server 🌐 + 🖥️

1. 🌐 Hetzner Cloud console → your project → **Add Server**: location Falkenstein or Nuremberg (Hetzner has no African location; Germany is the closest it offers to Kenya), image **Ubuntu 24.04**, type **shared vCPU, x86** (CX22 or bigger; not CAX/Arm), add your laptop's SSH key, name it `tamka-production`. Optional: tick **Backups**.
2. 🖥️ Log in and install Docker:
   ```sh
   ssh root@SERVER_IP
   apt-get update && apt-get -y upgrade
   curl -fsSL https://get.docker.com | sh
   docker compose version            # v2.x
   timedatectl set-timezone UTC      # the cron times below are UTC
   ```
3. Optional but recommended: automatic security updates (`apt-get install -y unattended-upgrades`), and SSH with keys only (`PasswordAuthentication no` in `/etc/ssh/sshd_config`, then `systemctl reload ssh`).

### 2. Firewall 🌐

Hetzner console → **Firewalls** → **Create Firewall** → inbound: TCP 22, TCP 80, TCP 443, UDP 443 (source any) → **Apply to** `tamka-production`. Use the cloud firewall: Docker bypasses `ufw`. Only Caddy publishes ports, so nothing else is reachable anyway.

### 3. DNS 🌐

At your DNS host, two records (and `AAAA` records only if you also want IPv6 and the server has it):

| Type | Name | Value |
| --- | --- | --- |
| `A` | `SITE_HOST` | `SERVER_IP` |
| `A` | `MEDIA_HOST` | `SERVER_IP` |

On Cloudflare: **DNS only** (grey cloud). Check from 💻: `dig +short SITE_HOST; dig +short MEDIA_HOST` both print `SERVER_IP`. Using the bare domain (`example.com`) as `SITE_HOST` works the same; a `www` redirect isn't set up (add a block to the Caddyfile if you want one).

### 4. The deploy user and its key 💻 + 🖥️

As for staging (docs/11 step 4), with a **new key** for production:

```sh
# 💻
ssh-keygen -t ed25519 -N "" -C tamka-production-deploy -f ~/.ssh/tamka_production_deploy
cat ~/.ssh/tamka_production_deploy.pub
```
```sh
# 🖥️ as root
adduser --disabled-password --gecos "" deploy
usermod -aG docker deploy
install -d -o deploy -g deploy -m 750 /opt/tamka
install -d -o deploy -g deploy -m 700 /home/deploy/.ssh
echo 'PASTE THE .pub LINE HERE' >> /home/deploy/.ssh/authorized_keys
chown deploy:deploy /home/deploy/.ssh/authorized_keys && chmod 600 /home/deploy/.ssh/authorized_keys
```
```sh
# 💻 check
ssh -i ~/.ssh/tamka_production_deploy deploy@SERVER_IP 'docker ps && ls -ld /opt/tamka'
```

### 5. Email with Resend 🌐

Resend → **Domains** → **Add domain** `MAIL_DOMAIN` → add the DNS records it shows → **Verify** (wait for **Verified**). **API Keys** → **Create API key**, sending access, domain `MAIL_DOMAIN` → copy `re_…` (shown once). The sender will be e.g. `Tamka <no-reply@MAIL_DOMAIN>`.

### 6. The off-server backup target 🌐

Make the bucket or box and its credentials (docs/11 → B4 has each provider's clicks). You need the lines for `.env` in step 7:

- **Cloudflare R2:** `RESTIC_REPOSITORY=s3:https://<ACCOUNT_ID>.r2.cloudflarestorage.com/tamka-production-backups`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION=auto`.
- **Backblaze B2:** `RESTIC_REPOSITORY=s3:https://s3.<region>.backblazeb2.com/tamka-production-backups`, the key id and key, `AWS_DEFAULT_REGION=<region>`.
- **Hetzner Storage Box:** `RESTIC_REPOSITORY=sftp://uXXXXXX@uXXXXXX.your-storagebox.de:23/tamka-production`, no `AWS_*`; after step 7 make the SSH key: `sudo -u deploy ssh-keygen -t ed25519 -N "" -C tamka-restic -f /opt/tamka/restic-ssh/id_ed25519`, then `ssh-keyscan -p 23 … > /opt/tamka/restic-ssh/known_hosts` and `install-ssh-key` as in docs/11 → B4.

Use a bucket or box for production only (not staging's).

### 7. The settings file (`.env`) 💻 + 🖥️

```sh
# 💻
scp -i ~/.ssh/tamka_production_deploy deploy/production/init-env.sh deploy@SERVER_IP:/opt/tamka/
ssh -i ~/.ssh/tamka_production_deploy deploy@SERVER_IP
# 🖥️ as deploy
cd /opt/tamka
sh init-env.sh SITE_HOST MEDIA_HOST YOUR_EMAIL
```

Expected:

```
wrote .env (mode 600).
Copy RESTIC_PASSWORD to your password manager now: grep ^RESTIC_PASSWORD= .env
Still to fill in (then run: sh init-env.sh check):
  FAIL RESEND_API_KEY must be a Resend key (re_…; docs/13 step 5)
  FAIL EMAIL_FROM must be an address on your Resend domain, e.g. "Tamka <no-reply@mail.example.org>"
  FAIL RESTIC_REPOSITORY '' must be off this server (s3:… for R2/B2, sftp:… for a Storage Box; docs/13 step 6)
```

1. Copy `RESTIC_PASSWORD` into your password manager **now** (`grep ^RESTIC_PASSWORD= .env`).
2. `nano .env`: fill in `RESEND_API_KEY`, `EMAIL_FROM`, `RESTIC_REPOSITORY` and, for R2/B2, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`. Optional: `BACKUP_PING_URL`. Every line is explained in the file.
3. `sh init-env.sh check` until it prints `OK: .env is complete`.

It generated the database password, the session secret, the analytics key (`ANALYTICS_SECRET`, M7-03), the storage key and the restic password on the server; they never leave it. It also writes S-01's rate limits (`GUEST_SESSIONS_PER_HOUR=120`, `ATTEMPTS_PER_HOUR=600`, `REPORTS_PER_DAY_PER_IP=60`), M7-03's observability settings (`ANALYTICS_ENABLED=true`, `ANALYTICS_KEY_ROTATION_DAYS=30`, `CLIENT_ERRORS_PER_HOUR=20`, empty `ERROR_TRACKING_DSN` and `METRICS_TOKEN`) and M8-03's `ACCOUNT_DELETION_FINAL_ACTION=retain`; `check` refuses a weak or reused `ANALYTICS_SECRET` and values these settings can't take. It refuses to overwrite an existing `.env`, and refuses weak values you pass in (e.g. rebuilding a server with the old backups: `RESTIC_PASSWORD=<from the password manager> sh init-env.sh …`). `ENV=production` and `SERVE_PENDING_CONTENT=false` aren't in `.env`: `compose.yml` fixes them.

### 8. Preflight 🖥️

```sh
scp -i ~/.ssh/tamka_production_deploy deploy/production/preflight.sh deploy@SERVER_IP:/opt/tamka/   # 💻
cd /opt/tamka && sh preflight.sh                                                                    # 🖥️
```

It checks the server (x86, CPUs, RAM, disk, clock, Docker), the settings (`init-env.sh check`), DNS (both names point at this server, no stray `AAAA`) and that ports 80/443 are free. Expected last line: `… passed, 0 warning(s), 0 failure(s)` (warnings are fine; failures say what to fix).

### 9. GitHub: the `production` environment 🌐 + 💻

```sh
ssh-keyscan -t ed25519 SERVER_IP          # 💻 the host key line
```

🌐 Repository → **Settings** → **Environments** → **New environment** → `production`:

1. **Required reviewers:** add yourself. Tick **Prevent self-review** only if someone else will approve. (Free on a public repository.)
2. **Deployment branches and tags:** **Selected branches and tags** → add `main`.
3. **Environment secrets** → **Add secret**, four times:

   | Name | Value |
   | --- | --- |
   | `PRODUCTION_SSH_HOST` | `SERVER_IP` |
   | `PRODUCTION_SSH_USER` | `deploy` |
   | `PRODUCTION_SSH_KEY` | `cat ~/.ssh/tamka_production_deploy` (the whole private key) |
   | `PRODUCTION_SSH_KNOWN_HOSTS` | the `ssh-keyscan` line |

4. **Environment variables** → `PRODUCTION_SITE_HOST` = `SITE_HOST`.

The workflow also reads the existing repository secrets `STAGING_SSH_*` (docs/11 step 7), read-only, to check which commit staging runs. Then delete the private key from your laptop if you like; GitHub keeps the only copy it needs.

### 10. The first deploy 🌐

1. Make sure staging runs the commit you want: Actions → **Deploy staging** → the newest green run → its summary ends with "To production: … sha `<full sha>`". Copy that sha.
2. Actions → **Deploy production** → **Run workflow** → branch `main`, **sha** = that full sha, leave **rollback** off and **backup_first** on → **Run workflow**.
3. **Check the commit** runs (on main, CI passed on main, staging runs it), then **Images** (reuses staging's images; builds only what's missing), then **Deploy to production** waits: **Review deployments** → tick `production` → **Approve and deploy**.
4. The deploy: settings check → backup (skipped on the first deploy, with a warning) → pull → release (migrations, **verified** content, eval results) → `up --wait` → Caddy reload → `releases.log` → `preflight.sh after-deploy` on the server → smoke test from GitHub. The first time Caddy gets the certificates (a minute).

A green run's summary: **Production deployed**, "https://SITE_HOST runs `abc1234` (was …)", and the rollback line for the previous release.

### 11. Check by hand 🖥️

```sh
cd /opt/tamka
docker compose ps                    # caddy, web, api, db, storage: running (healthy)
sh preflight.sh after-deploy         # all PASS (certificate days, headers, /metrics blocked …)
tail -n 3 releases.log
```

### 12. Backups and the restore drill 🖥️

```sh
cd /opt/tamka
sh backup.sh init                     # "repository created: s3:https://…" (or sftp://…)
sh backup.sh nightly                  # "…nightly backup OK"
sh backup.sh install-cron             # every night 03:30 UTC
sh restore-drill.sh                   # "…RESTORE TEST PASSED" then "restore drill PASSED"
sh restore-drill.sh install-cron      # the 1st of each month, 04:30 UTC
```

`init` refuses a repository on the server's own disk. The drill restores the newest snapshot's database into a scratch database (sha256 and the row count of every table) and one audio object (sha256 against the live bucket), changing nothing live, and records the result in `.last-restore-drill`. Once the cron exists, every production deploy takes a backup before migrating, and a failed backup stops the deploy.

### 13. Make yourself admin 🌐 + 🖥️

1. 🌐 `https://SITE_HOST` → **Sign in** with `YOUR_EMAIL` → the email link.
2. 🖥️ `cd /opt/tamka && docker compose exec api python -m tamka.admin grant YOUR_EMAIL admin`.
3. 🌐 `https://SITE_HOST/admin` opens. With option A (D1), also `… grant YOUR_EMAIL reviewer --lang sw --dialect standard` (and `kln-nandi`) to record audio in `/reviewer/audio`.

### 14. Go live 🖥️ + 🌐

`sh preflight.sh go-live` must end with `0 failure(s)`. It runs everything above plus: the nightly cron, a snapshot under 26 hours old in the off-server repository, the last nightly backup's own report to the API (ok, at most 36 hours old; C-01 ops heartbeats), a passed restore drill in the last 35 days (and its monthly cron), at least one admin, `REVIEWER_SIGNUP_NOTIFY`, `BACKUP_PING_URL`, the error-tracking choice, `/privacy`, `/terms` and `CONTACT_EMAIL`. Then work through the checklist below.

## Go-live checklist

- [ ] D1 decided (reviewers and audio) and, with A, the words you want heard are recorded in production.
- [ ] `sh preflight.sh go-live`: 0 failures.
- [ ] Backups: initialised off-server, nightly cron, a restore drill passed (`.last-restore-drill` says `ok`), the restic password in your password manager, `BACKUP_PING_URL` set (recommended).
- [ ] Admin account granted (`/admin` opens); nobody else has a role you didn't give.
- [ ] Reviewer sign-up notices: `REVIEWER_SIGNUP_NOTIFY` set to your address (each language's leads are emailed automatically since C-01; `REVIEWER_SIGNUP_NOTIFY_LEADS=false` stops that).
- [ ] Error tracking: decided (self-hosted log only, or a vendor's DSN in `.env`).
- [ ] Privacy notice and terms at `/privacy` and `/terms`: built as dated drafts in C-01 (written from docs/09 and the built behaviour; the contact is `CONTACT_EMAIL`, else the `EMAIL_FROM` address; preflight go-live checks both answer 200 and that `CONTACT_EMAIL` is set). Still to do: read and approve them, ideally have a qualified person review them (docs/09 → Legal context), name the off-server backup provider in the privacy notice's "Who else handles it", and update `LEGAL_UPDATED` in `apps/web/lib/legal.ts` when the text changes.
- [ ] Content: verified only (preflight's "no unreviewed items" PASS); `/quality` shows the measured numbers.
- [ ] Email: a sign-in link to a fresh address arrives (Resend → Logs shows it delivered).
- [ ] As a guest in a private window: the landing page loads, **Start** → a Kiswahili lesson → finish it. This is M7-04's acceptance test: tick M7-04 in docs/02 with the date and the Deploy production run id.

## Runbook (after launch)

### Deploy a new version

Every push to main still goes to staging automatically. When staging looks good: Actions → **Deploy production** → sha = the commit staging runs → approve. Nothing reaches production any other way.

### Roll back

- **The new version misbehaves:** the failed or green run's summary prints the previous release: Actions → **Deploy production** → **Run workflow** → that sha → tick **rollback** → approve. A rollback only swaps the API and web images (no migrations, no content load), and only to a sha in `releases.log`. The database keeps the newer migrations; they're backwards-compatible by rule (docs/11 → Running it day to day).
- **GitHub is down** (🖥️): `cd /opt/tamka && grep '<old sha>' releases.log && sed -i 's/^TAG=.*/TAG=<old sha>/' .env && docker compose up -d --wait caddy web api db storage`. Images older than 14 days are pruned; then `docker login ghcr.io` first (a GitHub token with `read:packages`), and log out after.
- **A migration damaged data:** restore the backup the deploy took just before it: `sh backup.sh snapshots`, then `sh backup.sh restore <id> --yes` (docs/11 → B5, including re-applying deletions since the snapshot), then roll back the code as above.

### Something is wrong

1. Look: `cd /opt/tamka && docker compose ps` and `sh preflight.sh after-deploy`; logs: `docker compose logs --tail=200 api web caddy`.
2. A service restarts in a loop: `docker compose logs <service>`. The API refuses to start on a bad `.env` and says why (`sh init-env.sh check`).
3. Disk full: `df -h /`, `docker system df`; `docker image prune -af --filter until=336h` is safe; never delete `backups/` while a backup runs.
4. Certificates: `docker compose logs caddy | grep -i acme` (DNS, ports 80/443, or Let's Encrypt rate limits after many retries).
5. Email: Resend → **Logs**.
6. If learners are affected for more than a few minutes, roll back first and investigate on staging.
7. A personal-data incident (a leaked secret, a lost backup password, data exposed): rotate the secret (below), and write down what was exposed, when and to whom. Kenya's Data Protection Act has breach-notification duties (to the Data Protection Commissioner, and to the people affected): check them straight away with someone qualified (docs/09 → Legal context; this isn't legal advice).

### Rotate secrets

| Secret | How (🖥️ in `/opt/tamka` unless noted) | Effect |
| --- | --- | --- |
| `SESSION_SECRET` | new value (`head -c 96 /dev/urandom \| base64 \| tr -dc A-Za-z0-9 \| head -c 64`), `docker compose up -d api` | Everyone is signed out |
| `RESEND_API_KEY` | 🌐 create the new key, put it in `.env`, `docker compose up -d api`, 🌐 delete the old key | None |
| `POSTGRES_PASSWORD` | `docker compose exec db psql -U tamka -c "ALTER USER tamka PASSWORD '<new>'"`, then the new value in **both** `POSTGRES_PASSWORD` and `DATABASE_URL`, `docker compose up -d` | A few seconds of errors while the API restarts |
| `S3_SECRET_ACCESS_KEY` | new value in `.env`, `docker compose up -d storage api` (the storage identity is rebuilt from `.env` on start) | Signed audio URLs already handed out stop working (they're short-lived anyway) |
| Backup provider key (`AWS_*`) | 🌐 new key for the bucket, put it in `.env`, `sh backup.sh check`, 🌐 delete the old key | None |
| `RESTIC_PASSWORD` | `docker compose run --rm restic key add` (asks for the new password), store it in the password manager, set it in `.env`, `sh backup.sh snapshots`, then `docker compose run --rm restic key list` and `… key remove <old id>` | The old password stops opening the backups |
| Deploy SSH key | 💻 new key pair, 🖥️ add the new `.pub` to `/home/deploy/.ssh/authorized_keys`, 🌐 replace `PRODUCTION_SSH_KEY`, run a deploy, 🖥️ remove the old line | None |

After any rotation: `sh init-env.sh check` and `sh preflight.sh after-deploy`.

### Restore after losing the server

New server, steps 1–9 (a new `.env`: pass the old `RESTIC_PASSWORD` from your password manager, and the same `RESTIC_REPOSITORY` and provider key), deploy the sha staging runs (step 10; `releases.log` went with the old server, but the Deploy production runs list every release), then `sh backup.sh restore latest --yes` and docs/11 → B5's re-apply list. If the snapshot is older than the deployed migrations, run Deploy production again.

## Phone sign-in (M8-05, optional)

Built and **off**: with `SMS_PROVIDER` empty (what `init-env.sh` writes) the API lists email only (`GET /api/v1/auth/methods` → `{"methods":["email"]}`) and /save shows no phone option. Turning it on is an account with a provider and four lines in `.env`; no deploy and no migration (migration `0024_phone_sign_in` is already applied). How it works: docs/05 → Phone sign-in; privacy: docs/09 → Phone numbers.

1. **Pick a provider** 🌐.

   | | Africa's Talking | Twilio |
   | --- | --- | --- |
   | Fit | Kenyan company; direct routes to Safaricom, Airtel and Telkom; pay in KES (M-Pesa or card) | Global; good tooling; a US processor (a transfer outside Kenya, docs/09) |
   | Price per text to Kenya | Low (well under KES 1 to Safaricom at the time of writing; their own API examples show KES 0.80) | Many times higher than Africa's Talking (check Twilio's Kenya SMS pricing page) |
   | Sender | A shared sender until you register your own ID | A Twilio number or Messaging Service; Kenya needs alphanumeric sender pre-registration |
   | `.env` | `SMS_PROVIDER=africastalking`, `AFRICASTALKING_USERNAME`, `AFRICASTALKING_API_KEY`, `AFRICASTALKING_SENDER_ID` (once registered) | `SMS_PROVIDER=twilio`, `TWILIO_ACCOUNT_SID` (AC…), `TWILIO_AUTH_TOKEN`, `TWILIO_FROM` (+… or MG…) |

   The default recommendation for a Kenya launch is **Africa's Talking** (price, local routes). Prices change: check the live price list before you top up.
2. **Make the account and the key** 🌐. Africa's Talking: create a team and an app (its name is the **username**), then Settings → API Key. Twilio: the Account SID and Auth Token on the console's front page, and a sending number or Messaging Service. Store the key in your password manager.
3. **Register a sender ID** 🌐 (so texts come from "TAMKA", not a random short code). Africa's Talking: SMS → Sender IDs → request one; each network approves it, which takes days and has a fee. Twilio: Kenya's alphanumeric sender pre-registration (their Kenya SMS guidelines). Until it's approved, Africa's Talking sends from its shared sender, which works.
4. **Try it on staging first** 🖥️ (`/opt/tamka/.env` on the staging server). Africa's Talking's sandbox (`AFRICASTALKING_USERNAME=sandbox` with the sandbox app's key) costs nothing and shows texts in their simulator instead of sending them; then switch to the live app. Same lines as below; `sudo -u deploy docker compose up -d --force-recreate api`.
5. **Production** 🖥️ in `/opt/tamka`: set the lines from the table in `.env` (they're already there, empty), then
   ```sh
   sh init-env.sh check          # refuses console, the sandbox, a missing key or a malformed Twilio SID/number
   docker compose up -d --force-recreate api
   curl -s https://<site>/api/v1/auth/methods   # {"methods":["email","phone"],"phone_countries":["254"]}
   ```
   Then on /save: **Continue with phone number** with your own number, enter the code, and check /settings shows it masked.
6. **Privacy notice:** name the provider as a processor (docs/09 → Phone numbers) before announcing it.

**Costs and abuse.** One sign-in is one text (plus any "Send a new code"). The API caps texts at 1 a minute, 5 an hour and 10 a day per number and `PHONE_CODES_PER_HOUR_PER_IP` (10) per IP, and only texts the countries in `PHONE_COUNTRIES` (Kenya only by default). Set a low balance or a spending limit with the provider anyway, and watch it the first weeks; a sudden jump means someone is sending codes to numbers they don't own. A text that fails at the provider is `503 sms_unavailable` and the learner can retry at once.

**Turning it off again:** empty `SMS_PROVIDER`, `docker compose up -d --force-recreate api`. Accounts keep their numbers, but an account that has **only** a phone number can't sign in until it's back on (it can't get a code): turn it off only if no such accounts exist, or tell them first (`SELECT count(*) FROM users WHERE phone IS NOT NULL AND email IS NULL AND deleted_at IS NULL`).

**Rotating the key:** a new key in the provider's console, put it in `.env`, `sh init-env.sh check`, `docker compose up -d --force-recreate api`, then delete the old key. Rotating `SESSION_SECRET` also invalidates codes in flight (they're HMACs with a key derived from it); people just ask for a new one.

## CI rehearsal

`deploy/production/test-stack.sh` runs in CI's **Production rehearsal** job (after Images, from its build cache) on every CI run, and Deploy staging's dispatch hop waits for it:

1. `init-env.sh` refuses a weak restic password, a local repository and a URL as a host; `check` fails until the owner's values are in, rejects the dev session secret and `SERVE_PENDING_CONTENT=true`, then passes.
2. The compose file has exactly caddy, web, api, db, storage and storage-init; only Caddy publishes ports; rule 1 and `--only-verified` are in it; the Caddyfile validates.
3. The deploy's server commands run as the workflow runs them. The hosts are `tamka.localhost` and `media.tamka.localhost`, so Caddy serves real TLS from its own local CA, which curl is told to trust.
4. `preflight.sh after-deploy` passes (it warns about the short-lived local certificate).
5. Only the API container can read `SESSION_SECRET`.
6. `backup.sh` refuses a repository on the server; then `init`, `nightly` and `restore-drill.sh` against an S3 repository (a bucket in the stack's SeaweedFS standing in for R2/B2), with a known audio object.

The Images job also validates the compose file with a dummy `.env` and shellchecks the scripts. Not rehearsed: real DNS, Let's Encrypt, Resend, the GitHub environment and the SSH steps of the workflow (actionlint-clean, run for real at the first deploy).

## Known limits

- **Signatures across databases.** A verified entry is signed for a revision number (docs/07 → Signatures). Production loads from scratch, so an entry a reviewer corrected on staging (signed for revision 2 or later) counts as unsigned there and stays out of production until it is signed again. None today (every signature in `content/` is revision 1). If it starts to matter: sign by content hash instead of revision number (a loader change).
- **Edits wait.** When a verified item is edited in git and the edit isn't signed yet, production keeps serving the last verified text. A rejection is applied at once (the item stops being served).
- **Audio:** see D1.
