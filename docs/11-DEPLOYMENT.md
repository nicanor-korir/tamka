# 11 — Environments, hosting and CI/CD

## Environments

| Env | Web | API | DB | Storage | Content served |
| --- | --- | --- | --- | --- | --- |
| local | `pnpm dev` (:3000) | uvicorn (:8000) | Docker Postgres + pgvector | SeaweedFS (S3 gateway, [ADR 0004](adr/0004-local-object-storage.md)) | all (`SERVE_PENDING_CONTENT=true`) |
| staging | Next standalone container | API container | Postgres + pgvector container | SeaweedFS container | `verified` only to learners; pending in `/reviewer` |
| production (prepared, not deployed) | Next standalone container | API container | Postgres + pgvector container | SeaweedFS container | `verified` items only, no review queue ([docs/13](13-PRODUCTION-LAUNCH.md)) |

Staging runs on one server (the owner's Hetzner machine) with Docker Compose: see [ADR 0005](adr/0005-staging-on-one-server.md) and the step-by-step guide below. **Production** uses the same recipe on its own server, deployed by hand from what staging runs: [docs/13-PRODUCTION-LAUNCH.md](13-PRODUCTION-LAUNCH.md) (the owner's launch checklist, step by step, go-live checklist and runbook) and [ADR 0007](adr/0007-production-on-its-own-server.md). Prepared 2026-11-24; it waits for a server and a domain.

## Staging on one server (M7-04): step by step

This sets up staging on one Linux server (written for Hetzner; any VPS with Ubuntu or Debian works the same). When you finish, `https://<site host>` serves Tamka, reviewers can sign in by email, and every deploy is one button in GitHub Actions. Expect about an hour the first time.

The files involved: `deploy/staging/compose.yml`, `deploy/staging/Caddyfile`, `deploy/staging/init-env.sh`, `apps/api/Dockerfile`, `apps/web/Dockerfile`, `.github/workflows/deploy-staging.yml`. Why one server: [ADR 0005](adr/0005-staging-on-one-server.md).

**What runs on the server** (all in Docker, started by Compose): Caddy (HTTPS, the only thing listening on the internet), the web app, the API, Postgres with pgvector, a nightly database dump, and SeaweedFS (S3-compatible file storage for audio). Once a night, for a few minutes, restic and rclone make an encrypted backup of the database and the audio (see [Backups and restore](#backups-and-restore-p1)). You don't need Supabase, Neon or any other database service: Postgres runs on the server.

### 0. Fill in your values

Every step below uses these placeholders. Write yours down first.

| Placeholder | Example | What it is |
| --- | --- | --- |
| `SERVER_IP` | `203.0.113.10` | The server's public IPv4 (Hetzner console → your server → IP) |
| `SITE_HOST` | `staging.tamka.example.com` | Where people open Tamka |
| `MEDIA_HOST` | `media.staging.tamka.example.com` | Where browsers fetch audio files |
| `YOUR_EMAIL` | `you@example.com` | For Let's Encrypt expiry notices and your admin account |
| `MAIL_DOMAIN` | `example.com` | The domain you verify in Resend to send sign-in emails |

Each step says **where** to run it: 💻 your laptop (in the repo), 🖥️ the server over SSH, or 🌐 a website.

### 1. Check the server 🖥️

```sh
ssh root@SERVER_IP          # or your usual user
uname -m; . /etc/os-release && echo "$PRETTY_NAME"; nproc; free -h | head -2; df -h / | tail -1
docker --version; docker compose version
sudo ss -ltnp | grep -E ':(80|443)\b' || echo "80/443 free"
```

You need:

- `x86_64`. The images are built for amd64 only. If it prints `aarch64` (Hetzner CAX/Arm), stop and tell the developer: the deploy workflow then needs `platforms: linux/arm64`.
- At least 2 CPUs, 4 GB RAM and 20 GB free disk (Hetzner CX22 or bigger).
- Ubuntu 22.04/24.04 or Debian 12.
- `80/443 free`. If something else already uses ports 80 or 443 (e.g. `docker-proxy` for another app's Caddy), don't stop it: follow step 3a after DNS, and Tamka will run behind that proxy instead.

If `docker` isn't found, install Docker Engine and the Compose plugin (official script):

```sh
curl -fsSL https://get.docker.com | sudo sh
docker compose version      # should print v2.x
```

### 2. Firewall 🌐 + 🖥️

Allow only SSH (22), HTTP (80) and HTTPS (443 TCP and UDP).

- **Hetzner Cloud server:** console → **Firewalls** → **Create Firewall** → inbound rules: TCP 22, TCP 80, TCP 443, UDP 443 (source: any) → **Apply to** your server. Use this one: Docker writes its own iptables rules and bypasses `ufw`, so a cloud firewall is the one that really holds. (Only Caddy publishes ports in this stack, so nothing else is exposed anyway.)
- **Hetzner dedicated server (Robot):** Robot → your server → **Firewall**, the same rules.
- Optionally also on the server:
  ```sh
  sudo ufw allow OpenSSH && sudo ufw allow 80,443/tcp && sudo ufw allow 443/udp && sudo ufw enable
  ```

### 3. DNS 🌐

At the company where your domain's DNS is hosted (registrar, Cloudflare, Hetzner DNS…), add two records:

| Type | Name | Value |
| --- | --- | --- |
| `A` | `staging.tamka` (→ `SITE_HOST`) | `SERVER_IP` |
| `A` | `media.staging.tamka` (→ `MEDIA_HOST`) | `SERVER_IP` |

Add matching `AAAA` records only if the server has IPv6 and you want it. On Cloudflare, set both to **DNS only** (grey cloud), not proxied, so Caddy can get its certificates.

Check from 💻 (it can take a few minutes):

```sh
dig +short SITE_HOST; dig +short MEDIA_HOST     # both print SERVER_IP
```

### 3a. Only if ports 80/443 are already taken: share the existing proxy 🖥️

Skip this step if step 1 printed `80/443 free`.

Another app's proxy owns 80/443 (below: a Caddy container named `eneza-caddy-1`; use your own name from `docker ps --format '{{.Names}}  {{.Image}}  {{.Ports}}' | grep -E ':(80|443)->'`). Tamka then runs in **shared-proxy mode** (`deploy/staging/compose.shared-proxy.yml`):

- Tamka publishes no ports, and its own Caddy is off.
- A small internal Caddy, `tamka-edge`, routes both Tamka hosts to the web app and the storage.
- Your existing proxy gets two new routes to `tamka-edge` and handles HTTPS for them, as it already does for its own sites. Nothing else about your other apps changes.

1. Create the network that the two proxies share. Only `tamka-edge` and your proxy join it, so service names like `web` or `api` can't clash between the apps.
   ```sh
   docker network create tamka-edge
   ```
2. Connect your proxy to it now, without a restart:
   ```sh
   docker network connect tamka-edge eneza-caddy-1
   ```
   To make that survive a recreate of the proxy, also add the network to its Compose file. In the other app's folder (e.g. `~/eneza`), edit the Compose file: under the proxy service, list its current networks plus `tamka-edge` (if it has no `networks:` key yet, it's on `default`), and declare the network as external at the bottom:
   ```yaml
   services:
     caddy:
       # …everything that's already there…
       networks: [default, tamka-edge]
   networks:
     tamka-edge:
       external: true
   ```
3. Find your proxy's Caddyfile on the host:
   ```sh
   docker inspect eneza-caddy-1 --format '{{range .Mounts}}{{.Source}} -> {{.Destination}}{{"\n"}}{{end}}' | grep -i caddyfile
   ```
   Add this block to that file. Use your two hosts from step 0; keep the rest of the file as it is:
   ```
   SITE_HOST, MEDIA_HOST {
   	reverse_proxy tamka-edge:80
   }
   ```
4. Check the file, then reload it. A reload doesn't drop your other sites:
   ```sh
   docker exec eneza-caddy-1 caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
   docker exec eneza-caddy-1 caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
   ```
   Your proxy now requests the HTTPS certificates for both hosts. Until the first deploy (step 8), they answer `502`, which is expected.
5. In step 6, add `--shared-proxy` to the `init-env.sh` command. That writes `COMPOSE_FILE=compose.yml:compose.shared-proxy.yml` and `TRUSTED_PROXY_HOPS=3` into `.env`, and the deploy uses them automatically.

### 4. A deploy user and its SSH key 💻 + 🖥️

GitHub Actions logs in as a dedicated `deploy` user with its own key. 💻 Make the key (no passphrase; it lives only in GitHub secrets):

```sh
ssh-keygen -t ed25519 -N "" -C tamka-staging-deploy -f ~/.ssh/tamka_deploy
cat ~/.ssh/tamka_deploy.pub        # copy this line
```

🖥️ Create the user, give it Docker and `/opt/tamka`, and install the public key:

```sh
sudo adduser --disabled-password --gecos "" deploy
sudo usermod -aG docker deploy
sudo install -d -o deploy -g deploy -m 750 /opt/tamka
sudo install -d -o deploy -g deploy -m 700 /home/deploy/.ssh
echo 'PASTE THE .pub LINE HERE' | sudo tee -a /home/deploy/.ssh/authorized_keys
sudo chown deploy:deploy /home/deploy/.ssh/authorized_keys && sudo chmod 600 /home/deploy/.ssh/authorized_keys
```

💻 Check it works:

```sh
ssh -i ~/.ssh/tamka_deploy deploy@SERVER_IP 'docker ps && ls -ld /opt/tamka'
```

Being in the `docker` group is as powerful as root, so keep this private key only in GitHub secrets.

### 5. Email with Resend 🌐

Reviewers sign in with a link sent by email, so staging needs a real sender.

1. resend.com → sign up → **Domains** → **Add domain** → `MAIL_DOMAIN` (your own domain, or a subdomain such as `mail.example.com`).
2. Resend shows DNS records (SPF `TXT`, DKIM `TXT`/`CNAME`, and an `MX` for bounces). Add each one at your DNS host exactly as shown, then press **Verify** in Resend. Wait until the domain says **Verified**.
3. **API Keys** → **Create API key** → permission **Sending access**, domain `MAIL_DOMAIN`. Copy the key (`re_…`); it's shown once.

You'll use the key in step 6. The sender address must be on `MAIL_DOMAIN`, e.g. `Tamka <no-reply@MAIL_DOMAIN>`.

### 6. Create the server's settings file (`.env`) 💻 + 🖥️

💻 Copy the generator to the server:

```sh
scp -i ~/.ssh/tamka_deploy deploy/staging/init-env.sh deploy@SERVER_IP:/opt/tamka/
```

🖥️ As `deploy`, generate `.env` (random database password, session secret and storage key are made on the server and never leave it):

```sh
ssh -i ~/.ssh/tamka_deploy deploy@SERVER_IP
cd /opt/tamka
sh init-env.sh SITE_HOST MEDIA_HOST YOUR_EMAIL                  # Tamka has ports 80/443 to itself
sh init-env.sh SITE_HOST MEDIA_HOST YOUR_EMAIL --shared-proxy   # or: behind another proxy (step 3a)
nano .env
```

In `nano`, change exactly two lines, then save (Ctrl+O, Enter) and exit (Ctrl+X):

```sh
RESEND_API_KEY=re_your_key_from_step_5
EMAIL_FROM="Tamka <no-reply@MAIL_DOMAIN>"
```

Leave everything else as generated. In particular `SERVE_PENDING_CONTENT=false` (learners see verified content only). Never copy `.env` off the server or commit it. Running `init-env.sh` again refuses to overwrite it.

### 7. Tell GitHub how to reach the server 🌐 + 💻

💻 Get the server's host key line (this stops a fake server from receiving deploys):

```sh
ssh-keyscan -t ed25519 SERVER_IP
```

🌐 On GitHub, open the repository → **Settings**:

- **Secrets and variables → Actions → Secrets → New repository secret**, four times:

  | Name | Value |
  | --- | --- |
  | `STAGING_SSH_HOST` | `SERVER_IP` |
  | `STAGING_SSH_USER` | `deploy` |
  | `STAGING_SSH_KEY` | the whole private key: `cat ~/.ssh/tamka_deploy` (from `-----BEGIN` to `END … KEY-----`) |
  | `STAGING_SSH_KNOWN_HOSTS` | the line printed by `ssh-keyscan` |

- **Secrets and variables → Actions → Variables → New repository variable:** `STAGING_SITE_HOST` = `SITE_HOST`.
- Optional: **Environments → staging → Required reviewers** → add yourself, so every deploy waits for your click.

Nothing else is needed for the images: the workflow pushes them to your GitHub Container Registry (GHCR) and logs the server in with a short-lived token for each deploy.

### 8. Deploy 🌐

**Automatic:** every push to `main` deploys once CI has passed on that commit (owner, 2026-11-24). A commit whose CI fails is never deployed. Bot commits (**Candidates**, **Units**, **Export reviews**) push with the job's token and then start CI on `main`; GitHub sends no `workflow_run` event for runs started by that token, so CI's last job, **Deploy staging (dispatched CI on main)**, starts Deploy staging itself with the exact commit CI tested (the `sha` input), and only when every CI job passed. **By hand:** GitHub → **Actions** → **Deploy staging** → **Run workflow** (branch `main`), e.g. for the first deploy or to redeploy. It takes about 10 minutes the first time:

1. **Build images:** builds the API and web images for this commit and pushes them to GHCR.
2. **Deploy to the server:** copies `compose.yml`, `Caddyfile`, `init-env.sh`, `backup.sh`, `export-reviews.sh` and `init.sql` to `/opt/tamka`, pulls the images, runs the **release** step (database migrations → load `content/` → load eval results) and starts everything.
3. **Smoke test:** waits for `https://SITE_HOST/api/health`, then checks the landing page and a lesson page.

A green run ends with the URL in the job summary. If it fails, open the failed step; the commonest causes are in "When something fails" below. Share the log output with the developer if it isn't one of those.

🖥️ Check by hand:

```sh
cd /opt/tamka && docker compose ps     # caddy (or tamka-edge in shared-proxy mode), web, api, db, backup, storage: "running"/"healthy"
curl -s https://SITE_HOST/api/health   # {"status":"ok",…}
```

### 9. Make yourself admin, then add reviewers 🌐 + 🖥️

1. 🌐 Open `https://SITE_HOST`, choose **Sign in**, enter `YOUR_EMAIL`, click the link in the email. (No email? See below.)
2. 🖥️ Make yourself admin, **once**, with the CLI (the console needs an admin to open it): `docker compose exec api python -m tamka.admin grant YOUR_EMAIL admin`. From then on, grant and revoke roles in the browser: see [Admin console (A-01)](#admin-console-a-01). The CLI below still works as the fallback. `grant` also works for people who haven't signed in yet; they see `/reviewer` on their next page load:

```sh
cd /opt/tamka
docker compose exec api python -m tamka.admin grant YOUR_EMAIL admin
docker compose exec api python -m tamka.admin grant YOUR_EMAIL reviewer --lang sw --dialect standard
docker compose exec api python -m tamka.admin grant reviewer@example.com reviewer --lang sw --dialect standard            # a reviewer
docker compose exec api python -m tamka.admin grant lead@example.com reviewer --lang kln-nandi --dialect standard --lead    # a lead: one approval counts as two
docker compose exec api python -m tamka.admin list
docker compose exec api python -m tamka.admin revoke reviewer@example.com reviewer --lang sw
docker compose exec api python -m tamka.admin interest --lang ki     # people who used "Become a reviewer" (or use the page below)
```

3. 🌐 Open `https://SITE_HOST/reviewer`. The pending items (including the four generated Kiswahili drafts) and pending words are in the queue.
4. 🌐 From then on, new reviewers come through the sign-up: see *Reviewer sign-ups (P7)* below. Everything else (roles, the audit log, content health, audio) is in `https://SITE_HOST/admin`. No terminal needed.
5. 🌐 **Signing off template lessons (R-14, leads).** After a Units build, a lead opens `https://SITE_HOST/reviewer/lessons?lang=<code>` (or **Sign off lessons** on the desk), opens each waiting lesson, drops anything wrong and approves the rest in one step (docs/07 → Signing off a lesson). Each item is still its own decision by the lead, so the nightly export writes the signatures back to content/ as usual.

### When something fails

| Symptom | Cause and fix |
| --- | --- |
| Workflow: `set the STAGING_SSH_* secrets…` | A secret or the `STAGING_SITE_HOST` variable is missing or misspelt (step 7). |
| Workflow: `Permission denied (publickey)` | The public key isn't in `/home/deploy/.ssh/authorized_keys`, or `STAGING_SSH_KEY` isn't the whole private key (step 4, 7). |
| Workflow: `Host key verification failed` | `STAGING_SSH_KNOWN_HOSTS` doesn't match; run `ssh-keyscan` again (step 7). |
| Workflow stops right after the pull, no error text | `/opt/tamka/.env` doesn't exist (step 6). |
| `exec format error` in `docker compose logs` | An Arm server; see step 1. |
| Smoke test times out; `docker compose logs caddy` mentions ACME or challenge | DNS doesn't point at the server yet, or ports 80/443 are blocked (steps 2, 3). On Cloudflare, use DNS only. |
| API keeps restarting; logs say `EMAIL_PROVIDER=console` or session secret | `.env` was edited wrongly; compare with step 6. |
| Shared-proxy mode: `502` from your proxy after a green deploy | The proxy isn't on the `tamka-edge` network (step 3a.2; `docker network inspect tamka-edge` lists both containers), or the Caddyfile block wasn't reloaded (3a.4). |
| No sign-in email | Resend → **Logs**. The domain must be **Verified**, and `EMAIL_FROM` must be on that domain (step 5, 6). After changing `.env`: `docker compose up -d api`. |

Logs: `cd /opt/tamka && docker compose logs -f --tail=200 api web caddy`.

### Running it day to day

- **Deploy a new version:** push to `main`; it deploys after CI passes (or run **Deploy staging** by hand). A CI run that a bot workflow starts on `main` after its own commit (**Candidates**, **Units**, **Export reviews**) deploys too when it passes, through CI's dispatch hop above (owner approved, 2026-11-24); a CI run dispatched on any other branch never deploys. To roll back, run it on an earlier commit (Actions → Deploy staging → Run workflow → pick the commit's branch or tag, or paste its full sha into **sha**). Migrations must stay backwards-compatible for that; Alembic downgrades are never run automatically.
- **Status:** `docker compose ps`; the API's readiness check is `/health/ready` (the database).
- **Backups:** see [Backups and restore](#backups-and-restore-p1) below: an encrypted nightly backup of the database and the audio with a restore drill. Separately, the `backup` service still writes a plain `/opt/tamka/backups/tamka-YYYY-MM-DD.dump` every night and keeps the newest 7 (same disk, unencrypted: handy for a quick look, not a backup on its own).
- **Review decisions to git:** the nightly **Export reviews** workflow; see [Nightly export of review decisions](#nightly-export-of-review-decisions-p1).
- **Account deletions (M8-03):** finalised by the nightly cron; see [Daily jobs](#daily-jobs-m8-03).
- **Is the night OK?** `/admin` → Operations shows the last backup and the last review export, N hours ago, red after 36 hours without a good run; see [Ops heartbeats](#ops-heartbeats-c-01).
- **New words for reviewers:** the **Candidates** workflow; see [Candidate words](#candidate-words-p3).
- **Image version:** each deploy writes `TAG` (the git sha) and `IMAGE_PREFIX` into `.env`, so `docker compose …` commands you run by hand use the deployed images. Don't edit those two lines.
- **Restart one service after editing `.env`:** `docker compose up -d api` (or `web`, `caddy`).
- **After a deploy that changes `Caddyfile` / `Caddyfile.shared-proxy`:** nothing to do. Deploy staging compares the two files on the server before and after copying them and, when either changed, recreates the edge proxy (`tamka-edge` in shared-proxy mode, as on staging, else `caddy`) right after the restart, so it reads the new file (Caddy reads it only at start; integration 2026-11-25). Only Tamka blips, for a second; the server's own proxy isn't touched. By hand, if ever needed: `docker compose up -d --no-deps --force-recreate tamka-edge`. S-01 changed both files (the media host only passes `GET`/`HEAD` of `/<bucket>/audio/*`); check with `curl -sI https://MEDIA_HOST/` → `403`, and that a lesson still plays audio. Production reloads its Caddyfile on every deploy (`caddy reload`, docs/13).
- **Audio:** Kiswahili is native-only (owner, 2026-11-24): `tts.yml` (MMS-TTS) is not wired to staging and won't be. Nandi gets reviewer-gated Kakara drafts: see [Kakara drafts on staging](#kakara-drafts-on-staging-p2). Reviewer recordings are transcoded to Opus by the API (ffmpeg is in the API image); recordings stored before P2 are converted once on `/admin/audio` (or with `transcode-clips`, same section).
- **The owner's console:** `https://SITE_HOST/admin`; see [Admin console (A-01)](#admin-console-a-01).
- **Logs, usage, errors, metrics:** `/admin/usage`, `/admin/errors` and `docker compose logs api`; see [Observability](#observability-m7-03).

## Admin console (A-01)

`https://SITE_HOST/admin` is how you run Tamka day to day, from the browser. It opens for admins only (every `/v1/admin` call is checked on the server; anyone else gets "The admin console is for admins"). The reviewer desk has an **Admin** button for admins. API: docs/05 → Admin. Who sees what: docs/09 → Who sees what.

| Page | What it's for |
| --- | --- |
| **Overview** (`/admin`) | Per language: words and lesson items by trust status, open review tasks (items and words), AI-proposed words waiting, lead and other reviewers, decisions in the last 7 days, sign-ups waiting (links to the applications), and audio coverage of verified items (native, approved synthetic, none). **Operations:** the deployed commit (`TAG`, linked to GitHub), API version, database migration, the newest eval run and word probe, and (C-01) **Last backup** and **Last review export to git** as the jobs reported them: OK, Failed or **Overdue** (red: no good run in 36 hours, or never), N hours ago, with the job's summary and links to [Backups and restore](#backups-and-restore-p1) and the **Export reviews** runs ([Ops heartbeats](#ops-heartbeats-c-01)) |
| **People and roles** (`/admin/people`) | Everyone with a role (admins first); search any account by email. **Grant a role** by email: Reviewer, Lead reviewer or Admin, with the language and dialect (`standard` unless you know better). An email with no account gets one. With **Email them a sign-in link** ticked (the default, C-01) they get "You can now review <language> on Tamka" (or "You're now an admin") with a sign-in link valid 72 hours, as an invitation; untick it to grant quietly (they sign in at `/save`). The box applies to a row's "Make lead" and "Make admin" too. **Change roles** on a row: make or remove a lead, remove a language (their last one takes the reviewer role with it, C-01; the confirm says so), remove the reviewer role, make or remove an admin; each asks first. Under each language: the dialect or area they gave when they signed up ("Area: Kapsabet", C-01). You can't remove your own admin role, and Tamka never removes its last admin |
| **Audit log** (`/admin/audit`) | Every invitation, decline, grant and revoke (applications page, console and CLI), newest first, filtered by language, action and role; "Admin CLI" when it came from the terminal |
| **Reviewer quality** (`/admin/reviewers`) | Per reviewer and language: decisions, approvals, approvals someone else later rejected or corrected (a hint, not a rule), last active |
| **Audio** (`/admin/audio`) | Clips by source and listen status; **Import studio recordings** (R-11): upload the zip `export-clips` wrote on your Mac (research/voices/studio/README → 10); each word take becomes a native clip recorded by you, credited with your voice consent's name (the panel asks for the consent first, with credit). Words with a reviewer's recording are skipped unless you tick **Replace existing native clips**; the same zip twice changes nothing; the report lists imported, replaced and skipped (with why). 100+ takes can take a minute; recordings still not Opus with **Check first (dry run)** and **Transcode to Opus** (1–20 per click, oldest first, safe to repeat) |
| **Usage** (`/admin/usage`, M7-03) | Product analytics for the last 7 or 30 days: lessons started and completed per day, language and lesson (completion rate), answer accuracy per exercise, review sessions, reports per 100 lessons, learners; and the API's requests per route (count, 4xx, 5xx, p50, p95) since the worker started. See [Observability](#observability-m7-03) |
| **Errors** (`/admin/errors`, M7-03) | Unhandled API errors and browser error reports of the last 7 or 30 days, grouped, newest first, scrubbed, with the request id to find the log line |
| **Scheduled deletions** (on `/admin/people`, M8-03) | Accounts closed by "Delete account", with the date the nightly job deletes them and their roles; **Restore** reopens one before then (as the person can by signing in). What the job does on the date (`retain` or `anonymise`) is shown above the table |
| **Applications** (header) | `/reviewer/applications`, P7: invite or decline sign-ups for every language |

Studio import on the server (R-11), if the browser upload fails: copy the zip to the server, then `sudo -u deploy docker compose cp clips.zip api:/tmp/clips.zip && sudo -u deploy docker compose exec api python -m tamka.admin import-clips /tmp/clips.zip --speaker <your-email>` (add `--replace-existing` to replace reviewers' clips of those words).

**The CLI is the fallback** (e.g. the console is down, or to make the first admin), with the same rules: `docker compose exec api python -m tamka.admin grant|revoke|list|interest|interest-contacted|interest-delete|transcode-clips|import-clips` (step 9 and the sections above). `revoke … admin` refuses the last admin there too.

## Observability (M7-03)

Everything runs on the server; no third-party service (adding one is the owner's call, below). What's collected and why: docs/09 → Product analytics, Error tracking. Endpoints: docs/05 → Observability.

**Logs.** The API writes one JSON object per line to stdout, with a `request_id` on every line (also in the `X-Request-ID` response header and on `/admin/errors`), and scrubs every string first (emails, tokens, signed cookies, IP addresses). Docker keeps 5 × 10 MB per container.

```sh
docker compose logs --since 1h api | grep '"level": "error"'          # errors of the last hour
docker compose logs api | grep 01JDQ0Z6Y8D6KXG3W0K3T8S2QF               # one request, by its id
```

**Product analytics** go to `analytics_events` in Postgres and show on `/admin/usage`. The dashboard queries are documented in `apps/api/tamka/analytics/queries.sql` (the page runs them as written); to run one by hand, replace `:since` and `:until`:

```sh
docker compose exec db psql -U tamka -d tamka
```

Retention: the release step of every deploy runs `python -m tamka.admin purge-analytics --older-than 400d` (events older than about 13 months, caught errors older than 30 days). By hand, with a dry run first:

```sh
docker compose run --rm release python -m tamka.admin purge-analytics --dry-run
docker compose run --rm release python -m tamka.admin purge-analytics --older-than 400d
```

**Request metrics** (`GET /metrics`, Prometheus text format) are **internal only**: the API answers them only for a direct request from inside the Docker network or the container (no proxy headers, a private or loopback address), and Caddy answers `404` for `/api/metrics` on the public site (both Caddyfiles; the deploy's smoke test checks the 404). They are kept in memory per API worker (staging runs 2) and reset on every deploy; `/admin/usage` shows a summary. To read them:

```sh
docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/metrics').read().decode())"
```

Set `METRICS_TOKEN` in `.env` to also require `Authorization: Bearer <token>` (for a Prometheus scraper you add to the Docker network later).

**Settings** (`.env`, then `docker compose up -d api`):

| Variable | Default | What it does |
| --- | --- | --- |
| `ANALYTICS_SECRET` | derived from `SESSION_SECRET` | The key of the pseudonymous actor keys. `init-env.sh` generates one for a new server; on the existing staging server, add a random 64-character value once (`head -c 48 /dev/urandom \| base64`). Changing it later only starts new keys |
| `ANALYTICS_KEY_ROTATION_DAYS` | `30` | Actor keys change every N days (0 = never) |
| `ANALYTICS_ENABLED` | `true` | `false` stops recording product events |
| `ERROR_TRACKING_DSN` | empty | Empty = no vendor. See below before setting it |
| `CLIENT_ERRORS_PER_HOUR` | `20` | Browser error reports per IP per hour |
| `METRICS_TOKEN` | empty | Optional bearer token for `/metrics` |

The web image is built with `RELEASE` = the git sha (`apps/web/Dockerfile`, the deploy passes it), so browser error reports name the release.

**Caddy after this change.** The deploy recreates the edge proxy when a Caddyfile changed (see *Running it day to day* above), so `/api/metrics` is refused at the edge too (the API already refuses it), and the deploy's smoke test checks it:

```sh
curl -s -o /dev/null -w "%{http_code}\n" https://SITE_HOST/api/metrics   # expect 404
```

**Turning on an error-tracking vendor later** (owner decision: Sentry's free tier, or a self-hosted GlitchTip, which speaks Sentry's protocol):

1. Add the SDK (`sentry-sdk`) to `apps/api/pyproject.toml` and its licence to docs/06 → Licence register.
2. Write an adapter in `apps/api/tamka/observability/errors.py` (the `ErrorReporter` protocol: `name`, `report(report, exc)`) and return it from `reporter_for` when the DSN is set. Initialise the SDK with `send_default_pii=False`, `traces_sample_rate=0` and a `before_send` that drops the request and user and runs `tamka.core.scrub.scrub` over the message and exception values; send `capture_exception(exc)` for API errors and `capture_message(report.message)` for browser ones (they are scrubbed already).
3. Put `ERROR_TRACKING_DSN=…` in `.env` and restart the API. `/admin/errors` keeps working and names the vendor; errors still go to the log and the table.
4. Add the vendor to the privacy notice as a processor (docs/09 → Error tracking).

Without step 2, a DSN only logs a warning and changes nothing.

## Reviewer sign-ups (P7)

Native speakers offer to review at `https://SITE_HOST/reviewers/join` (linked as "Speak Kiswahili / Nandi / Sheng? Help review it" from the landing page, /learn, word pages, /quality and the reviewer gate). You, or a lead for the language, invite or decline them in the app. Privacy: docs/09 → Reviewer interest.

**Once: who hears about new sign-ups** 🖥️. Servers set up after P7 have `REVIEWER_SIGNUP_NOTIFY=YOUR_EMAIL` from `init-env.sh`. On the existing staging server, add the line (your address, and any leads' addresses, separated by commas), then restart the API:

```sh
cd /opt/tamka
sudo -u deploy sh -c 'echo "REVIEWER_SIGNUP_NOTIFY=you@example.com" >> .env'
sudo -u deploy docker compose up -d api
```

Leave it out (or empty) and only the language's leads are emailed; sign-ups still wait on the page. **Leads hear too (C-01, A3):** each lead reviewer of the sign-up's language (open accounts) gets the same notice, once per address even if it is also in `REVIEWER_SIGNUP_NOTIFY`, with the applicant's email masked unless the lead is an admin (as on the page). `REVIEWER_SIGNUP_NOTIFY_LEADS=false` in `.env` turns that off. The email's subject is "New reviewer sign-up for <language>"; the applicant's email is only in the body. The migration (`0019_reviewer_signup`) runs with the next deploy.

**Every time** 🌐:

1. The email arrives (or you look): open `https://SITE_HOST/reviewer/applications` (the reviewer desk has an **Applications** button for admins and leads). Each card shows the language, "Native speaker" or "Fluent, not native", the dialect or area, "Can record audio", the note and the date. As admin you see every language and the whole email; a lead sees their languages only, with the email masked.
2. **Invite** (as admin, pick **Reviewer** or **Lead reviewer** in "Invite as" first): Tamka creates their account, makes them a reviewer for that language (dialect `standard`, with the dialect or area they gave kept on the grant: C-01, shown on `/admin/people` and on their desk), and emails them "You're invited to review <language> on Tamka" with a sign-in link (valid 72 hours) that opens `/reviewer` with a short welcome. The card goes and the sign-up is deleted. If the page says the email didn't go out, the reviewer role is granted already and the card stays: press Invite again later (Resend → **Logs** shows why).
3. **Decline…**: leave "Send them a polite email" ticked (or untick it), then **Decline and delete**.
4. Below the cards, **Reviewers** lists each reviewer of the language with "N of M approvals later rejected or corrected": approvals that someone else later rejected or corrected. It's a hint for leads, not a rule (two approvals still verify; a lead's counts as two).

An invited reviewer whose link expired signs in at `https://SITE_HOST/save?intent=login` with the same email, then opens `/reviewer`. Every invite, decline, grant and revoke (app or CLI) is in `role_events`, without email addresses. Revoking a reviewer or making an existing reviewer a lead is on `/admin/people` (A-01); the CLI (`grant`, `revoke`, `interest`, `interest-delete`) still works as the fallback.

## Ops heartbeats (C-01)

The two nightly jobs run outside the API, so each reports its run to it (A8): one row in `ops_heartbeats` (job, when it finished, ok or failed, a short summary without personal data), written with the admin CLI inside the API container:

```sh
docker compose exec -T api python -m tamka.admin heartbeat backup ok "database + audio snapshot (tamka-staging); repository check: not tonight"
docker compose exec -T api python -m tamka.admin heartbeat export failed "failed at: Export on staging (run 123)"
```

- **The backup** (`backup.sh nightly`) reports when the night ends: `ok` with what it did, or `failed` with the step that failed (`failed at: audio mirror (exit 1)`, or `account deletions (the backup itself is OK)`). On production too (Deploy production copies the same `backup.sh`).
- **The review export** ([Nightly export](#nightly-export-of-review-decisions-p1)) reports from the workflow's last step over the same SSH (`export-reviews.sh heartbeat ok|failed "<summary>"`): `committed <sha>: N updated, M added, K skipped`, `no new review decisions (staging runs <sha>)`, or `failed at: <step> (run <id>)`. Only runs that could commit report (the schedule, or a run by hand on main without dry run).
- **`/admin` → Operations** shows each as **OK**, **Failed** (the last run failed, the one before was fine) or **Overdue** in red: no successful run in 36 hours (two missed nights with slack for a late GitHub schedule) or never. `GET /v1/admin/status` → `jobs` (docs/05 → Admin). The production preflight (`preflight.sh go-live`) checks the backup's last report too.
- **Never fails a job:** if the API container is down the report is skipped (the log says so) and the overview turns red the next day, which is the point. The summary is scrubbed (no email, token or public IP address) and cut to 200 characters; each report prunes that job's rows older than 90 days.
- **No server step:** the deploy copies the new `backup.sh` and `export-reviews.sh`, the existing cron line and workflow run them, and the migration (`0023_cleanup`) runs in the release step. The first reports appear after the next night.
- **CI:** `deploy/staging/test-ops.sh` checks both land (and a bad status is refused); the production rehearsal checks the backup's.

## Daily jobs (M8-03)

The server has one nightly cron line, the backup's (B3 below: `backup.sh nightly` at 03:30 server time as `deploy`). It first runs the **account-deletion job**, then the backup, so the night's snapshot already has the result:

```sh
docker compose exec -T api python -m tamka.admin finalise-deletions
```

It finalises every account whose 30-day grace period is over (owner, 2026-11-24: "grace period, within 30 days. only soft deletion. no user is ever permanently deleted"), one commit per account, and prints a line per account (a subject hash, never an email) and a summary such as `1 account deletion(s) finalised (retain)`. What it does is `ACCOUNT_DELETION_FINAL_ACTION` in `.env`: `retain` (default; the account stays closed and everything is kept, email included) or `anonymise` (the email is removed and the voice recordings deleted); docs/09 → User rights. Change it with `ACCOUNT_DELETION_FINAL_ACTION=anonymise` in `/opt/tamka/.env` and `docker compose up -d api`.

- **No server step:** the deploy copies the new `backup.sh`, and the existing crontab line runs it. Nothing to install.
- **If it fails** (the API container is down, say), the backup still runs, but the night ends `nightly backup FAILED` (and pings `BACKUP_PING_URL/fail`), so you notice; the next night retries (it is safe to run twice). Run it by hand any time: `sudo -u deploy sh backup.sh finalise-deletions`, or `… finalise-deletions --dry-run` through `docker compose exec api python -m tamka.admin` to see what is due.
- **CI** (`deploy/staging/test-ops.sh`) runs it inside `nightly`: an account past its date is finalised, one still in its grace period isn't.
- **By hand, for a request by email:** `docker compose exec api python -m tamka.admin delete-account <email>` schedules a deletion as /settings does (`--now` finalises it at once, if the person asks for that); `restore-account <email>` restores one; the console's **Scheduled deletions** shows them.

## Phone sign-in (M8-05; off until you choose a provider)

Built and switched off: staging's `.env` has no `SMS_PROVIDER` (or an empty one), so `/save` offers email only. Turning it on needs a paid SMS account; the steps, the provider choice (Africa's Talking or Twilio), sender ID registration in Kenya and the cost note are in [docs/13 → Phone sign-in](13-PRODUCTION-LAUNCH.md#phone-sign-in-m8-05-optional). On staging:

```sh
# 🖥️ in /opt/tamka, as deploy: add (or fill in) these lines in .env. Africa's Talking's sandbox
# (username "sandbox" and the sandbox app's key) shows texts in their simulator and costs nothing.
SMS_PROVIDER=africastalking
AFRICASTALKING_USERNAME=sandbox
AFRICASTALKING_API_KEY=<the sandbox app's key>
# then
sudo -u deploy docker compose up -d --force-recreate api
curl -s https://<site>/api/v1/auth/methods     # {"methods":["email","phone"],"phone_countries":["254"]}
```

- `SMS_PROVIDER=console` is refused outside local/test (the API won't start): it logs live codes. Locally and in e2e it's how codes are read (`SMS_OUTBOX_DIR`).
- The API checks the credentials at startup; a missing key fails the start instead of the first sign-in. Staging's `init-env.sh` writes the lines empty (new servers); an existing `.env` needs them added.
- To turn it off: empty `SMS_PROVIDER` and recreate the api container. Accounts that have only a phone number can't sign in while it's off.
- Nothing to migrate or deploy: migration `0024_phone_sign_in` comes with the normal deploy.

## Backups and restore (P1)

What's backed up, every night at 03:30 server time, by `deploy/staging/backup.sh` from the `deploy` user's crontab:

| What | How | Where it ends up |
| --- | --- | --- |
| The database | a fresh `pg_dump` (custom format), its sha256 and the row count of every table | `db/` in the snapshot |
| The audio bucket (synthetic and reviewer recordings) | mirrored through the S3 API with rclone, incrementally (only new or changed objects are copied) | `audio/<object key>` in the snapshot |
| Both together | one **restic** snapshot: encrypted (AES-256) with `RESTIC_PASSWORD`, deduplicated, checked | the restic repository, `RESTIC_REPOSITORY` |

- **Retention:** 7 daily, 4 weekly and 6 monthly snapshots (`RESTIC_KEEP_DAILY`, `RESTIC_KEEP_WEEKLY`, `RESTIC_KEEP_MONTHLY` in `.env` change it). Older snapshots are pruned after each backup.
- **Checks:** every Sunday `restic check --read-data-subset=10%` verifies the repository's structure and re-reads a tenth of the data. The restore drill (`restore-test`) proves the whole path end to end; run it after any change and every month or so.
- **Where the repository is:** by default `RESTIC_REPOSITORY=/backups/restic`, which is `/opt/tamka/backups/restic` on **this same server**. That protects against mistakes (a bad migration, a deleted bucket) but **not against losing the server or its disk**. Moving it off the server is only `.env` lines; the options are in B4 and none is chosen yet.
- **Why the audio goes through the S3 API, not the SeaweedFS volume files:** SeaweedFS keeps objects inside large append-only volume files plus an index that lives partly in memory, and compacts them in the background. Copying those files while the server runs can capture a half-written or half-compacted volume, and they only restore into a compatible SeaweedFS. Reading through the S3 API gets each object whole, exactly as the app stores it, and the copy is plain files that go back into any S3 store (SeaweedFS today, R2 later) with one `rclone copy`.
- **Cost on the server:** restic and rclone don't run during the day; `docker compose run --rm` starts them for a few minutes each night (memory capped at 512 MB and 256 MB). Disk: the dump plus a mirror of the bucket in `backups/restic-src`, and, while the repository is local, the encrypted repository on top (roughly two to three times the database dump plus the audio). Check with `sudo du -sh /opt/tamka/backups`.
- **What's in it:** everything in the database (emails, attempts, reviewer decisions, voice consents…) and every audio file, including reviewer recordings. Deleted data stays in older snapshots until retention drops them, up to about 6 months. See docs/09 → Backups.

### B1. Turn the backups on (once) 🌐 + 🖥️

1. 🌐 Run **Deploy staging** on `main` (step 8) once, so the server gets `backup.sh`, `export-reviews.sh` and the new `compose.yml`.
2. 🖥️ As root on the server; everything below runs as the `deploy` user. Create the password and the repository:

   ```sh
   cd /opt/tamka
   sudo -u deploy sh backup.sh init
   ```

   Expected (the restic image is downloaded the first time):

   ```
   2026-11-24T09:00:01Z added RESTIC_REPOSITORY and a new RESTIC_PASSWORD to .env
   2026-11-24T09:00:01Z NOW copy the password off this server: grep ^RESTIC_PASSWORD= /opt/tamka/.env
    Container tamka-staging-restic-run-9b6bd70ae5f2 Creating
    Container tamka-staging-restic-run-9b6bd70ae5f2 Created
   created restic repository 8a24ab6b63 at /backups/restic

   Please note that knowledge of your password is required to access
   the repository. Losing your password means that your data is
   irrecoverably lost.
   2026-11-24T09:00:09Z repository created: /backups/restic
   ```

   Running it again is safe: it says `.env already has RESTIC_PASSWORD` and `repository already initialised`. (Servers set up after P1 already get both lines from `init-env.sh`.)
3. 🖥️ + 💻 **Store the password off the server now.** Without it nobody, including you, can read the backups.

   ```sh
   sudo -u deploy grep ^RESTIC_PASSWORD= /opt/tamka/.env
   ```

   Copy the value into your password manager, labelled e.g. "Tamka staging restic". Don't paste it into GitHub, chat or email.

### B2. First backup and the restore drill 🖥️

1. Back up now instead of waiting for the night:

   ```sh
   sudo -u deploy sh backup.sh nightly
   ```

   Expected, with your numbers (a few minutes at most; `Container … Creating/Created` lines left out here and below):

   ```
   …Z nightly backup start
   …Z database: pg_dump
     31 tables, 1.1M dump
   …Z audio: mirror bucket tamka-staging
   Total objects: 14
   Total size: 212.6 KiB (217702 Byte)
   …Z restic: backup
   no parent snapshot found, will read all files
   Files:          17 new,     0 changed,     0 unmodified
   …
   snapshot 8d2e4b71 saved
   …Z restic: retention
   Applying Policy: keep 7 daily, 4 weekly, 6 monthly snapshots
   keep 1 snapshots:
   …
   …Z nightly backup OK
   ```

2. Run the drill. It changes nothing live: it restores the snapshot's dump into a scratch database `tamka_restore_test`, checks the dump's sha256 and that every table has the row count the dump recorded, restores one audio object and compares its sha256 with the same object in the live bucket, then cleans up.

   ```sh
   sudo -u deploy sh backup.sh restore-test
   ```

   Expected:

   ```
   …Z restore test of snapshot latest (nothing live is changed)
   restoring snapshot 8d2e4b71 of [/backups/restic-src] at … by root@tamka-staging to /backups/restore-test
   Summary: Restored 9 / 5 files/dirs (1.3 MiB / 1.3 MiB) in 0:00
   …Z database: restore into scratch database tamka_restore_test
   tamka.dump: OK
   NOTICE:  database "tamka_restore_test" does not exist, skipping
   row counts match the dump: 31 tables, 4821 rows
     public.attempts	311
     public.items	96
     public.lexemes	39
     public.review_decisions	12
     public.users	7
   …Z audio: sw/…/….ogg
   …Z   sha256 restored 5be0…
   …Z   sha256 live     5be0…
   …Z RESTORE TEST PASSED (snapshot latest)
   ```

   If the bucket has no audio yet, it says `the snapshot has no audio objects (empty bucket)`; record one clip in `/reviewer` (M7-08), back up again and repeat the drill.
3. List what you have at any time: `sudo -u deploy sh backup.sh snapshots`.

### B3. Every night 🖥️

```sh
sudo -u deploy sh backup.sh install-cron
```

Expected:

```
…Z crontab of deploy:
30 3 * * * BACKUP_LOG=/opt/tamka/backup.log sh /opt/tamka/backup.sh nightly
```

The next morning, `tail -n 3 /opt/tamka/backup.log` ends with `nightly backup OK`. The log trims itself. A failed night ends with `nightly backup FAILED`; the next night starts again from scratch.

Optional, so a silent failure gets noticed: put a dead-man's-switch URL in `.env` as `BACKUP_PING_URL=…` (for example a free healthchecks.io check, which emails you when a ping doesn't arrive). The script pings it after a good night and `<url>/fail` after a bad one. Not set up: it's a third-party account, the owner's call.

### B4. Move the backups off the server (not chosen yet)

The owner hasn't picked a destination ("decide later"), and nothing below is set up. Each option is a few lines in `/opt/tamka/.env` plus `init`. The backups are encrypted on the server before upload, so the provider only ever sees ciphertext. Cheapest first for the current size (well under 1 GB); check each provider's current prices before choosing:

| Option | Cost at this size | Notes |
| --- | --- | --- |
| **Cloudflare R2** (S3-compatible) | Free tier (10 GB) | No egress fees, so restores cost nothing. Needs a Cloudflare account with a payment method on file. |
| **Backblaze B2** (S3-compatible) | Free tier (10 GB) | Cheap beyond that; downloads are free up to a multiple of what's stored. |
| **Hetzner Storage Box** (sftp) | Smallest box, a few euros a month | Same provider and bill as the server, but separate hardware. 1 TB is far more than needed. |

When one is chosen, on the server as root:

1. 🌐 Make the bucket (R2/B2) or the box (Storage Box) and its credentials in the provider's console.
2. 🖥️ `sudo -u deploy nano /opt/tamka/.env`, and replace the `RESTIC_REPOSITORY=/backups/restic` line with the lines of your choice. Keep `RESTIC_PASSWORD` as it is.

   **Cloudflare R2** (R2 → Create bucket `tamka-backups`; R2 → Manage API tokens → "Object Read & Write" on that bucket only):
   ```sh
   RESTIC_REPOSITORY=s3:https://<ACCOUNT_ID>.r2.cloudflarestorage.com/tamka-backups
   AWS_ACCESS_KEY_ID=<access key id>
   AWS_SECRET_ACCESS_KEY=<secret access key>
   AWS_DEFAULT_REGION=auto
   ```

   **Backblaze B2** (Buckets → Create a private bucket `tamka-backups` and note its S3 endpoint, e.g. `s3.eu-central-003.backblazeb2.com`; Application Keys → a key for that bucket only):
   ```sh
   RESTIC_REPOSITORY=s3:https://s3.eu-central-003.backblazeb2.com/tamka-backups
   AWS_ACCESS_KEY_ID=<keyID>
   AWS_SECRET_ACCESS_KEY=<applicationKey>
   AWS_DEFAULT_REGION=eu-central-003
   ```

   **Hetzner Storage Box** (console → your box → enable **SSH support**; note the user `uXXXXXX`):
   ```sh
   RESTIC_REPOSITORY=sftp://uXXXXXX@uXXXXXX.your-storagebox.de:23/tamka-restic
   ```
   and give the backup its own SSH key (the restic container reads `/opt/tamka/restic-ssh`):
   ```sh
   sudo -u deploy ssh-keygen -t ed25519 -N "" -C tamka-restic -f /opt/tamka/restic-ssh/id_ed25519
   sudo -u deploy sh -c 'ssh-keyscan -p 23 uXXXXXX.your-storagebox.de > /opt/tamka/restic-ssh/known_hosts'
   sudo -u deploy sh -c 'cat /opt/tamka/restic-ssh/id_ed25519.pub | ssh -p 23 uXXXXXX@uXXXXXX.your-storagebox.de install-ssh-key'
   ```
   The last command asks for the Storage Box password once.
3. 🖥️ Create the repository there, back up, and run the drill **from the off-server copy** (the P1 acceptance test):
   ```sh
   sudo -u deploy sh backup.sh init           # "repository created: s3:https://…" (or sftp://…)
   sudo -u deploy sh backup.sh nightly        # "…nightly backup OK"
   sudo -u deploy sh backup.sh restore-test   # "…RESTORE TEST PASSED"
   ```
4. The old local repository stays in `/opt/tamka/backups/restic` until you remove it (`sudo rm -rf /opt/tamka/backups/restic`) once the off-server one has had a few good nights.

### B5. Restore after a disaster 🖥️

**Something broke, the server is fine** (a bad migration, deleted rows or audio):

```sh
cd /opt/tamka
sudo -u deploy sh backup.sh snapshots                # pick one, or use `latest`
sudo -u deploy sh backup.sh restore 8d2e4b71 --yes
```

It stops `api` and `web`, restores the whole snapshot, **replaces the database** with the snapshot's dump (drop, create, `pg_restore`, then the same sha256 and row-count checks as the drill), copies the snapshot's audio back into the bucket (objects added since stay; nothing is deleted), and starts `api` and `web` again. Expected ending: `…Z RESTORE DONE (snapshot 8d2e4b71). Re-apply deletions made since the snapshot (docs/11 → B5).`

Then re-apply what was deleted after the snapshot was taken, so the restore doesn't bring it back: reviewer recordings deleted or voice consents withdrawn since then (the restored `voice_events` stops at the snapshot; compare with the reviewer's request or the API logs), reviewer-interest rows deleted on request, and **account deletions** (M8-03): for each `account deletion …` line since the snapshot, in order, from the API log (`docker compose logs api | grep 'account deletion'`) and the nightly job's (`grep 'account deletion' /opt/tamka/backup.log`); each carries a `subject` hash, never an email:
  - `account deletion scheduled` (with `due`): `sudo -u deploy docker compose exec api python -m tamka.admin reapply-deletion <subject> --due <the due date, YYYY-MM-DD>` schedules it again with the same date (finalised at once if the date has passed);
  - `account deletion restored`: `… python -m tamka.admin restore-account <subject>`;
  - `account deletion finalised` (with `action`), or an `account deleted` line from before 2026-11-25 (immediate deletions; use `--action anonymise`): `… python -m tamka.admin reapply-deletion <subject> --action <action>`.

  (If you can still read the database you are replacing, `SELECT subject_sha256, event, due_at, final_action, created_at FROM account_deletions WHERE created_at > '<snapshot time>' ORDER BY id` lists the same steps; save them before restoring.) The commands find the restored account whose id hashes to the subject, skip the last-admin rule (the deletion already happened), and say so if none matches. Container logs don't survive the container being recreated, so after a deploy since the snapshot, check the journal or wherever the logs are shipped. If the snapshot is older than the deployed code's migrations, run **Deploy staging** again.

**The server is gone:** you need the off-server repository (B4) and the restic password from your password manager. On a new server, follow steps 1–8 (a new `.env` with new secrets is fine: the dump restores without owners), add the backup lines to `.env` (`RESTIC_PASSWORD` from the password manager and the B4 lines of your provider), then `sudo -u deploy sh backup.sh restore latest --yes`.

**CI:** `deploy/staging/test-ops.sh` (Images job) runs this whole path on every CI run: real content and a known audio object go in; `init`, `nightly`, `check` and `restore-test` run; then both volumes are wiped and `restore --yes` must bring back the same row counts, a reviewer decision and the object's sha256.

## Kakara drafts on staging (P2)

Owner decision 2026-11-24: Nandi words and lesson items without a native recording get a **draft** clip in Kakara's male voice. A draft is never played to learners until a Nandi reviewer says "Sounds right" in the desk (`/reviewer/audio`, docs/07 → Listen check).

The **TTS Kakara** workflow (`.github/workflows/tts-kakara.yml`, manual only) does it without the storage keys ever leaving the server:

1. It reads the deployed `TAG` from `/opt/tamka/.env` and builds `ml/Dockerfile.kakara` from the repository at that commit, on top of the deployed API image (`tamka-api:TAG`), adding hash-pinned `onnxruntime` and `numpy` (roughly 100 MB on top of the API image; the CI images job prints both sizes) and the `tamka_ml` package, then pushes `ghcr.io/<owner>/tamka-tts:TAG`.
2. Over SSH as `deploy` it logs the server in to GHCR with the job's token (logged out right after the pull) and runs `docker compose --profile tts run --rm tts` in `/opt/tamka`. The `tts` service (compose.yml, profile `tts`, never started by `up`) uses `.env` for the database and storage, is capped at **1 CPU and 1200 MB**, and keeps the model in the `kakara-models` volume.
3. The first real run downloads Kakara's pinned files from huggingface.co (public; about 330 MB, `kakara.onnx` is most of it) and checks every sha256 against `ml/tamka_ml/tts/kakara.lock.json`; later runs reuse them. It voices each word or item (Kakara is small: expect around a second of CPU per short phrase; not measured on the server yet), uploads the Opus clip and registers it as a pending draft, committing one by one.

**Run it** 🌐: GitHub → **Actions** → **TTS Kakara** → **Run workflow**. Leave **Dry run** ticked the first time; the log lists what would be voiced:

```
5 Nandi words/items need a Kakara draft (KalenjinAI/kakara@0d9262cc…, male voice)
  lexeme kln-nandi.chamgei: Chamgei
  …
```

Then run it again with **Dry run** unticked (optionally a **limit**). Expected end of the log (sizes and durations vary):

```
draft lexeme kln-nandi.chamgei (850 ms, 3100 B): Chamgei
…
made 5 drafts, 0 failed, of 5
Nandi reviewers can now listen to them in /reviewer/audio.
```

A word or item that already has a native recording, or a draft (pending, approved or rejected) for its current text, is never voiced again; after a text change it is. Prerequisites: staging deployed from a commit that has this section (the workflow stops with "staging runs a commit without P2's Kakara runner" otherwise) and the four `STAGING_SSH_*` secrets. By hand on the server (🖥️, as root): `cd /opt/tamka && sudo -u deploy docker compose --profile tts run --rm tts --dry-run` (needs the image pulled first, as the workflow does).

**Old recordings to Opus (once)** 🌐 (or 🖥️). Recordings made before P2 were stored as the browser made them (WebM, Ogg or MP4). Convert them in place (each clip: upload the Opus file, switch the row and commit, then delete the old object). In the browser: `/admin/audio` → **Check first (dry run)**, then **Transcode to Opus** (a few clips per click; repeat until the list is empty). Or on the server:

```sh
cd /opt/tamka
sudo -u deploy docker compose exec api python -m tamka.admin transcode-clips --dry-run
sudo -u deploy docker compose exec api python -m tamka.admin transcode-clips
```

Expected: one `would transcode …` / `transcoded <id> audio/…/native-….webm (41234 B) -> audio/…/native-….opus (5212 B)` line per old recording, or `every clip is Opus already`.

## Nightly export of review decisions (P1)

Reviewers decide in the app on staging; `content/` in git is the source of truth. The **Export reviews** workflow (`.github/workflows/export-reviews.yml`) brings their decisions into git every night at 01:17 UTC:

1. Over SSH as `deploy`, it runs `deploy/staging/export-reviews.sh` (sent with the command, so the server's copy can't be stale). In the API container, `python -m tamka.content.export` writes the database's trust, reviewers, corrections and suggested words (docs/07 → Review workflow) into a **temporary copy** of the content the deployed image was loaded from, and both copies come back as a tar. Nothing on the server changes.
2. `scripts/merge_review_export.py` merges only what the export changed into `content/` on main, one item or word at a time (a three-way merge with the deployed content as the base).
3. `python scripts/validate_content.py content` must pass.
4. If anything changed, `github-actions[bot]` commits `Export review decisions from staging (YYYY-MM-DD)` to main and starts CI on main (pushes made with the job's token don't start workflows on their own). The job summary lists what was updated, added and skipped. Since P3, a passing CI run started this way on main also deploys staging (CI's last job dispatches Deploy staging with the tested commit; see [8. Deploy](#8-deploy-)).

**Why a merge, and its limits.** Staging usually runs an older commit than main. Copying the exported files over main would undo everything committed since the deploy (new words, fixes, generated drafts). So:

- An entry whose text changed on main since the deploy is **skipped**: the reviewers decided on the old text. "Text" means the fields the loader hashes: an item's type, prompt, answer, explanation and lexemes; a word's text, glosses, part of speech, dialect, register and dates. After the next deploy the loader sends the new text back to review, and a later export picks up that decision.
- Otherwise field by field: a field only staging changed takes staging's value; a field only main changed keeps main's; a field both changed differently skips the whole entry (a conflict).
- Words suggested in the app are appended to `content/lexicon/<lang>.jsonl` unless main already has that id.
- Entries deleted from main are skipped. Untouched files, and untouched lines of the lexicon files, keep their exact bytes.
- Skipped entries aren't lost: the staging database keeps them, the job summary lists them, and the run shows a warning. Resolve them by hand if they matter (edit `content/` to match the decision and commit).
- If staging runs a commit that isn't on main (deployed from a branch), the run warns and still merges with the same rules.
- If main moves while the job runs, it merges again onto the new main (up to three times) instead of rebasing, so the rules above always hold.
- **No personal data:** the export only writes content fields. Reviewers appear as `user:<uuid>` in `reviewed_by`, as the content format already allows (no emails, no names), and the merge refuses to write any changed value that looks like an email address (say, one typed into a word's notes). Decision history, comments and who suggested a word stay in the database.
- `main` must accept pushes from `github-actions[bot]`. If `main` ever requires pull requests, let the bot bypass the rule or change the last step to open a PR.

**Run it by hand** 🌐: GitHub → **Actions** → **Export reviews** → **Run workflow**. Tick **Dry run** to see the diff in the log without committing; a run from any branch other than `main` never commits. Expected job summary when there are decisions:

```
Review decisions from staging
Staging runs `6d6a512…`. Commit: true, changed: true.
- entries updated: 3
- suggested words added: 1
- skipped: 0
- files changed: 2
  - `lexicon/sw.jsonl`
  - `sw/unit-02-market.json`
```

and a new commit on main by `github-actions[bot]`. With nothing new the log says `No new review decisions.` and nothing is committed. Secrets: the four `STAGING_SSH_*` of **Deploy staging**. Permissions: `contents: write` (the commit) and `actions: write` (starting CI), nothing else. Since C-01 the last step reports the run to staging's API for `/admin` ([Ops heartbeats](#ops-heartbeats-c-01)).

**Does it really commit? (checked 2026-11-25, C-01).** Yes, nothing to add. The push uses the job's own `GITHUB_TOKEN` with `contents: write`; `main` has no branch protection and no rulesets (`GET /repos/…/branches/main/protection` → 404 "Branch not protected", `GET /repos/…/rules/branches/main` → `[]`), and the **Candidates** workflow pushes to main the same way (its `github-actions[bot]` commits are on main). So no deploy key and no personal token are needed. The only scheduled run so far (2026-11-24, run 45379451728) reached staging over SSH, exported, merged and validated, and found `No new review decisions` (no reviewer had decided anything yet), so there was nothing to commit. If `main` ever gets branch protection, either allow `github-actions[bot]` to bypass it, or give the workflow a fine-grained token with `contents: write` (a repository secret, used in `actions/checkout`'s `token:`) from an account that may push, or change the step to open a pull request.

## Candidate words (P3)

AI-proposed words for native reviewers (owner direction 2026-11-23: Kiswahili 300 verified words in 10 units, Nandi 100). The **Candidates** workflow (`.github/workflows/candidates.yml`, manual only) runs `python -m tamka_ml.candidates` (docs/06 §4 → Candidate words) with Claude Haiku 5.5 and commits the result to `main`; staging then deploys it, and the words appear in `/reviewer` as word tasks. Learners never see them until reviewers verify them.

**Once** 🌐: the repository secret `ANTHROPIC_API_KEY` must exist (Settings → Secrets and variables → Actions; the Generate and Evals workflows use the same one). Optional: a repository **variable** `CANDIDATES_MODEL` to use another model than `claude-haiku-5-5` (it needs a price row in `ml/configs/candidates.v1.yaml`, or the run stops). `main` must accept pushes from `github-actions[bot]` (as for Export reviews).

**Run a batch** 🌐: GitHub → **Actions** → **Candidates** → **Run workflow**, branch `main`:

- **lang**: `sw` or `kln-nandi`;
- **topic**: one of the 16 unit topics: greetings, introductions, numbers, market, food, family, directions, time, work, feelings, body, animals, nature, home, describing, actions;
- **max**: up to `30`;
- **max_cost_usd**: leave empty (the config's $0.50 cap; a 30-word batch costs a fraction of a cent);
- **dry_run**: tick it the first time to read the proposals and their filters in the log without committing anything.

Expected log (counts and costs vary):

```
[sw.…] “…” = “…” (noun, neutral, confidence 0.9)
[dropped] “…” = “…” (…)
    - [duplicate] duplicates sw.…
…
27 of 30 candidates accepted for sw / greetings; run 2026-11-24T1200Z-ab12cd; $0.0021 spent of $0.50 (1 API calls, 0 cache hits)
appended 27 pending_review words to …/content/lexicon/sw.jsonl
added 27 lines (topic greetings) to …/content/topics/sw.yaml
run record: …/ml/generated/candidates/2026-11-24T1200Z-ab12cd.jsonl
```

Without dry run, on `main`, the job then:

1. validates the content (`scripts/validate_content.py`) and runs the ML check that every word has a line in `content/topics/<lang>.yaml` with a topic of the outline (`tests/test_units.py::test_every_real_word_has_a_topic_of_the_outline`, the test CI's ML job runs). The CLI writes those lines itself (the batch topic, docs/07 → Topics), so this only fails if something else broke the topic file; then nothing is committed and main stays green;
2. commits `content/lexicon/<lang>.jsonl`, `content/topics/<lang>.yaml` and the run record as `github-actions[bot]`: **`Candidates: sw greetings (27 pending)`** (if main moved meanwhile it rebases and retries, up to three times);
3. starts **CI** on main (a push made with the job's token doesn't start workflows on its own);
4. when CI passes, **Deploy staging** runs automatically for that commit and the release step loads the content: each new word gets a `lexeme` task. Open `/reviewer`, filter by **Words**, and the batch is there (Nandi words say a lead must approve them).

The job summary shows the run id, the number accepted and whether it was committed; the artifact `candidates` has the log, the run record and the lexicon file. From another branch, or with dry run, nothing is committed. Re-running the same request is free (the LLM response cache), but a new run id writes a new record; the exclusion list grows with every batch, so a second batch on the same topic proposes different words.

**By hand** 💻 (for a look at the prompt and filters; needs `ANTHROPIC_API_KEY` in your shell, and it spends money unless the response is cached): `cd ml && uv sync --extra llm && uv run python -m tamka_ml.candidates --lang sw --topic greetings --max 30 --dry-run`.

## Units (P4)

Fills the 16-unit outline from **verified** words (docs/06 §4 → Unit builder). The **Units** workflow (`.github/workflows/units.yml`, manual only) runs `python -m tamka_ml.units` and commits the result to `main`; staging then deploys it and the new items appear in `/reviewer`. Learners see nothing until reviewers verify the items (and every word in them).

**Once** 🌐: the repository variable `STAGING_SITE_HOST` (already set for Deploy staging) is how the workflow finds out which words have a recording (`https://<site host>/api/v1/lexicon`, public). For sentence drafts, the secret `ANTHROPIC_API_KEY` and the variable `LLM_MODEL` (the same ones as the Generate workflow). `main` must accept pushes from `github-actions[bot]` (as for Candidates).

**Before the first run** 💻: read `content/topics/<lang>.yaml` (docs/07 → Topics). Each word has a suggested unit topic; change the ones that are wrong, set `null` for words that belong in no unit, commit. The workflow adds lines for new words on every run but never changes yours.

**Owner verification file** 💻 (Nandi, 2026-11-24): edit `content/verify/kln-nandi-words.yaml` (on GitHub: open the file → ✏️ → set `verified: yes` / `reject`, fill `fix_text` / `fix_gloss` if needed → **Commit changes** to `main`), then run the workflow with **lang** `kln-nandi`. Its first step applies the file to `content/lexicon/kln-nandi.jsonl` and refreshes the studio script; the log and the commit message say how many words were verified, rejected or skipped (docs/07 → Owner verification file).

**Run it** 🌐: GitHub → **Actions** → **Units** → **Run workflow**, branch `main`:

- **lang**: `sw` or `kln-nandi`;
- **units**: `1-16` (all; or a few, e.g. `3,5`);
- **sentences**: leave it off for template items only (free, no AI text). Tick it to also ask the LLM for sentence drafts, one call per lesson of each unit with at least 6 verified words;
- **max_cost_usd**: empty = $0.50 for the whole run (the run stops cleanly at the cap; what's done is kept). Run `plan` first (below) to see the estimate;
- **audio**: leave it ticked (listen_type items only for words with a recording on staging);
- **dry_run**: tick it the first time: the build runs in a scratch copy, and the log shows what it would write.

Expected log (counts vary):

```
Unit plan for sw: 23 verified words; audio known
unit          topic         file       words  new wait pending lessons items listen sent.
sw.u01        greetings     existing      11    0    1       0       1     8      7     2
…
  + sw.u01.l03 “Listening practice” (sw.nzuri, …): 7 listen_type, 1 match_pairs
  … sw.u01 waits for one more verified word: sw.habari
Template items: 15 (pending_review; no LLM call)
Sentence drafts (--sentences): 4 calls with claude-opus-5-5: estimated $0.1627, worst case $0.3704; cap $0.50

Build 2026-11-24T1200Z-ab12cd: 15 template items in 2 new lessons; 5 sentence drafts accepted from 4 calls; $0.1400 spent of $0.50 (4 API calls, 0 cache hits)
run record: …/ml/generated/units/2026-11-24T1200Z-ab12cd.json
```

Without dry run, on `main`, the job then validates the content, commits `content/`, `ml/generated/` and the studio scripts as `github-actions[bot]` (**`Units: sw 1-10 (15 template items, 5 sentence drafts, pending)`**), and starts **CI** on main; when CI passes, **Deploy staging** loads the content. Open `/reviewer`: the template items and sentence drafts are item tasks of the new lessons. The job summary shows the log; the artifact `units` has the log, the patch and the run record. Re-running is safe: words already taught and lessons that already have sentence drafts are skipped, so only newly verified words add lessons.

**Plan by hand** 💻 (free, writes nothing): `cd ml && uv run python -m tamka_ml.units plan --lang sw --audio-from https://<site host>/api` prints the units, words per unit, the words waiting for a topic or a second word, the items a build would make and the estimated LLM cost. `uv run python -m tamka_ml.units topics --lang sw` adds missing topic lines locally.

## Measure (P6)

The public held-out eval and the word-knowledge probe (docs/06 §3 → Public held-out run, Word-knowledge probe). The **Measure** workflow (`.github/workflows/measure.yml`, manual only, **dry run by default**) runs them and commits the results to `evals/results/` on `main`; CI then runs, Deploy staging imports them, and `/quality` shows them.

**Once** 🌐: the secret `ANTHROPIC_API_KEY` and the variable `LLM_MODEL` (as for Evals and Generate). The probe uses the variable `CANDIDATES_MODEL` if set, else `claude-haiku-5-5`. `main` must accept pushes from `github-actions[bot]` (as for Candidates).

**Run it** 🌐: GitHub → **Actions** → **Measure** → **Run workflow**, branch `main`:

- **measure**: `both` (default), `public-heldout` or `probe`;
- **systems**: `dict-baseline,nllb-600m-zs,llm-fewshot-rag` (NLLB has no Kalenjin: "not supported");
- **eval_model**: empty = the `LLM_MODEL` variable (Opus 5.5: about $0.77 for the 200 lines; `claude-haiku-5-5`: about $0.02);
- **eval_max_cost_usd**: empty = $2 (the eval config's cap);
- **probe_lang**: `all`, `sw` or `kln-nandi`;
- **probe_max_cost_usd**: empty = $0.50 (owner, 2026-11-24; today's 28 words cost well under a cent);
- **dry_run**: on by default: no API call, no secret needed; the log shows each system's line count and estimated cost and the words the probe would ask about. Untick it for the real run.

Without dry run, on `main`, the job commits `evals/results/<run_id>.json`, `probe-<run_id>.json` and their `.md` summaries as `github-actions[bot]` (**`Measure: both (<run ids>)`**) and starts **CI** on main; when CI passes, **Deploy staging** imports them (`tamka.evals.load` reads `evals/results/`). The job summary shows the summaries; the artifact `measure` has the logs and results. A re-run is free for answers already in the LLM response cache, and makes new, immutable run ids.

## CI/CD (GitHub Actions)

- `ci.yml` (every PR): install → lint → typecheck → unit tests (web, api, ml) → content validate → build → e2e smoke (Playwright, against a docker-compose stack) → axe → bundle budget; the Images job builds both images and runs the staging ops test; the **Production rehearsal** job runs the production stack (docs/13 → CI rehearsal).
  - **Security** job (S-01, blocking; CI's Deploy staging hop needs it, as it needs Production rehearsal): `gitleaks git` over the whole history (`.gitleaks.toml` allowlists sha256 pins and example UUIDs), `pip-audit` on the API and ML lockfiles, `pnpm audit --prod --audit-level high` (`package.json` → `pnpm.auditConfig.ignoreGhsas` lists false positives with the reason in docs/security), and `caddy validate` on both staging Caddyfiles and the production one. When a new advisory turns it red: upgrade the package, or add an ignore for a false positive and say why. Every action in `.github/workflows` is pinned to a commit SHA (the version is in a comment); to update one, resolve the new tag's commit and replace both. Workflow inputs reach `run:` scripts through `env:`, never `${{ }}` inside the script.
- `build-images.yml` (reusable): builds and pushes `tamka-api` and `tamka-web` for one sha; Deploy staging and Deploy production both call it.
- `deploy-staging.yml`: after CI passes on main (or by hand); see [8. Deploy](#8-deploy-).
- `deploy-production.yml` (**manual only**, approved in the `production` environment): the sha staging runs, with migrations and verified content in the release step, a smoke test and a rollback path; see [docs/13](13-PRODUCTION-LAUNCH.md).
- `export-reviews.yml` (nightly + manual): review decisions from staging into `content/` on main; see [Nightly export of review decisions](#nightly-export-of-review-decisions-p1).
- `candidates.yml` (manual): AI candidate words for reviewers, committed to main, then CI and Deploy staging; see [Candidate words](#candidate-words-p3).
- `evals.yml` (nightly + manual): run evals on the small sets → upload the results artifact → import into the DB (staging) → comment the deltas on open PRs that touch `ml/`. The LLM runs on smoke sets only there (P6).
- `measure.yml` (manual, dry run by default): the public held-out eval and the word-knowledge probe, committed to main, then CI and Deploy staging; see [Measure](#measure-p6).
- `tts.yml` (manual): the MMS-TTS batch. Not wired to staging or production (owner, 2026-11-24: Kiswahili is native-only); its clips are registered `retired` and never served. See `docs/07-CONTENT-GUIDE.md` → Audio.
- `tts-kakara.yml` (manual, dry run by default): Kakara drafts for Nandi on the staging server; see [Kakara drafts on staging](#kakara-drafts-on-staging-p2).
- `demo.yml` (manual, M7-05): records the README walkthrough (`apps/web/e2e/demo.spec.ts`) against the CI stack and uploads `demo-video` (MP4, GIF, WebM) and `demo-stills`; commits nothing. Refreshing the README's copies: [docs/assets/README.md](assets/README.md).
- `links.yml` (weekly + manual, M7-05): fetches the external links in the README and docs and lists the dead ones as warnings; never fails. Relative links are checked in `ci.yml` (Content job).

## Secrets

Store them in GitHub Actions secrets and in the host's secret stores. Never commit them. See `.env.example` for the full list.

- **Email (M3-06):** production uses Resend (`EMAIL_PROVIDER=resend`, `RESEND_API_KEY`, `EMAIL_FROM` on a verified sending domain, `WEB_BASE_URL` = the public web URL). Local and CI use `EMAIL_PROVIDER=console`; set `EMAIL_OUTBOX_DIR` to have emails written as JSON (the e2e reads links from there). P7: `REVIEWER_SIGNUP_NOTIFY` (comma-separated addresses told about each new reviewer sign-up; empty = nobody) and `REVIEWER_INTEREST_PER_DAY` (default 5; e2e raises it). Not secrets, but they live in the same `.env`.
- **Observability (M7-03):** `ANALYTICS_SECRET` (the key of the pseudonymous analytics actor keys; random, like `SESSION_SECRET`), optional `METRICS_TOKEN`, and `ERROR_TRACKING_DSN` only once a vendor is chosen. See [Observability](#observability-m7-03).
- **Production** (docs/13 step 9): the `production` environment holds `PRODUCTION_SSH_HOST`, `PRODUCTION_SSH_USER`, `PRODUCTION_SSH_KEY`, `PRODUCTION_SSH_KNOWN_HOSTS` and the variable `PRODUCTION_SITE_HOST`; app secrets live only in the production server's `/opt/tamka/.env`, made and checked by `deploy/production/init-env.sh`.
- **Startup safety checks:** with `ENV=staging` or `ENV=production` the API refuses to start if `EMAIL_PROVIDER=console` (it would log live sign-in links), if `SESSION_SECRET` is the dev default, or (production only) if `SERVE_PENDING_CONTENT=true`.
- **Client IPs for rate limits:** learners reach the API through the Next proxy (and possibly the host's load balancer), so set `TRUSTED_PROXY_HOPS` to the number of proxies that append `X-Forwarded-For` (Next = 1, + a load balancer = 2). With the default 0 every learner shares the proxy's IP, and the magic-link limit (5/h per IP) would apply to everyone at once. Verify the header chain on staging before launch.

## Security headers (S-01)

- **The web app sets them** (`apps/web/next.config.ts`), so every deployment gets them whatever proxy is in front: an enforced CSP limited to what can't break the app (`frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'`), the full policy as `Content-Security-Policy-Report-Only` (watch the browser console before enforcing it; scripts still need `'unsafe-inline'` until nonces are wired in), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy` (microphone for this site only: Speak and the reviewer recorder), `Cross-Origin-Opener-Policy: same-origin`, no `X-Powered-By`.
- **Caddy adds** HSTS (it terminates TLS) and repeats some of the above with the same values; `X-Robots-Tag: noindex` only on `/api/*` and the media host (staging is indexable since A75; the deploy writes `SITE_INDEXING=on` into the server's `.env` on every run). The web app's own indexing switch (`SITE_INDEXING`, `SITE_URL`; robots.txt, sitemap, link previews) is in `docs/brand.md` (L-02).
- **Media host:** only `GET`/`HEAD` of `/<bucket>/audio/*` reach SeaweedFS (signed URLs); every other method or path is `403` at Caddy, so the S3 API (writes, listing) isn't reachable from the internet even with leaked keys. Production on R2: a private bucket with signed URLs and no public listing gives the same.
- Findings, fixes and open items: `docs/security/2026-11-24-audit.md`.

## Domains

- Two names per environment: the site (e.g. `tamka.<your-domain>`) and the media host for signed audio URLs (e.g. `media.tamka.<your-domain>`). The API has no public name: the web server proxies `/api/*` to it, so cookies are first-party.
- CORS: the API allows only the web origin(s).

## Backups and recovery

- Content is reproducible from git (`content/`) plus the review decision export (the nightly **Export reviews** bot commit, above).
- Staging (one server): the encrypted restic backups and the restore drill in [Backups and restore](#backups-and-restore-p1).
- Production: the same `backup.sh`, off-server only, a backup before every deploy and a monthly restore drill (docs/13 step 12).
