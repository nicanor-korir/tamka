# 11 — Environments, hosting and CI/CD

## Environments

| Env | Web | API | DB | Storage | Content served |
| --- | --- | --- | --- | --- | --- |
| local | `pnpm dev` (:3000) | uvicorn (:8000) | Docker Postgres + pgvector | SeaweedFS (S3 gateway, [ADR 0004](adr/0004-local-object-storage.md)) | all (`SERVE_PENDING_CONTENT=true`) |
| staging | Next standalone container | API container | Postgres + pgvector container | SeaweedFS container | `verified` only to learners; pending in `/reviewer` |
| production | Vercel | Fly.io / Render | Neon main (daily backups) | R2 `tamka-prod` + CDN | `verified` only |

Default hosting is free or low-tier. Confirm the budget with the owner (PRD open question 2). Any equivalent works (Supabase for the DB, Railway for the API); record the change in an ADR.

Staging runs on one server (the owner's Hetzner machine) with Docker Compose: see [ADR 0005](adr/0005-staging-on-one-server.md) and the step-by-step guide below. Production hosting is still open.

## Staging on one server (M7-04): step by step

This sets up staging on one Linux server (written for Hetzner; any VPS with Ubuntu or Debian works the same). When you finish, `https://<site host>` serves Tamka, reviewers can sign in by email, and every deploy is one button in GitHub Actions. Expect about an hour the first time.

The files involved: `deploy/staging/compose.yml`, `deploy/staging/Caddyfile`, `deploy/staging/init-env.sh`, `apps/api/Dockerfile`, `apps/web/Dockerfile`, `.github/workflows/deploy-staging.yml`. Why one server: [ADR 0005](adr/0005-staging-on-one-server.md).

**What runs on the server** (all in Docker, started by Compose): Caddy (HTTPS, the only thing listening on the internet), the web app, the API, Postgres with pgvector, a nightly database backup, and SeaweedFS (S3-compatible file storage for audio). You don't need Supabase, Neon or any other database service: Postgres runs on the server.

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

GitHub → **Actions** → **Deploy staging** → **Run workflow** (branch `main`). It takes about 10 minutes the first time:

1. **Build images:** builds the API and web images for this commit and pushes them to GHCR.
2. **Deploy to the server:** copies `compose.yml`, `Caddyfile`, `init-env.sh` and `init.sql` to `/opt/tamka`, pulls the images, runs the **release** step (database migrations → load `content/` → load eval results) and starts everything.
3. **Smoke test:** waits for `https://SITE_HOST/api/health`, then checks the landing page and a lesson page.

A green run ends with the URL in the job summary. If it fails, open the failed step; the commonest causes are in "When something fails" below. Share the log output with the developer if it isn't one of those.

🖥️ Check by hand:

```sh
cd /opt/tamka && docker compose ps     # caddy (or tamka-edge in shared-proxy mode), web, api, db, backup, storage: "running"/"healthy"
curl -s https://SITE_HOST/api/health   # {"status":"ok",…}
```

### 9. Make yourself admin, then add reviewers 🌐 + 🖥️

1. 🌐 Open `https://SITE_HOST`, choose **Sign in**, enter `YOUR_EMAIL`, click the link in the email. (No email? See below.)
2. 🖥️ Grant roles. `grant` also works for people who haven't signed in yet; they see `/reviewer` on their next page load:

```sh
cd /opt/tamka
docker compose exec api python -m tamka.admin grant YOUR_EMAIL admin
docker compose exec api python -m tamka.admin grant YOUR_EMAIL reviewer --lang sw --dialect standard
docker compose exec api python -m tamka.admin grant reviewer@example.com reviewer --lang sw --dialect standard            # a reviewer
docker compose exec api python -m tamka.admin grant lead@example.com reviewer --lang kln-nandi --dialect standard --lead    # a lead: one approval counts as two
docker compose exec api python -m tamka.admin list
docker compose exec api python -m tamka.admin revoke reviewer@example.com reviewer --lang sw
docker compose exec api python -m tamka.admin interest --lang ki     # people who used "Become a reviewer"
```

3. 🌐 Open `https://SITE_HOST/reviewer`. The pending items (including the four generated Kiswahili drafts) and pending words are in the queue.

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

- **Deploy a new version:** run **Deploy staging** again. To roll back, run it on an earlier commit (Actions → Deploy staging → Run workflow → pick the commit's branch or tag). Migrations must stay backwards-compatible for that; Alembic downgrades are never run automatically.
- **Status:** `docker compose ps`; the API's readiness check is `/health/ready` (the database).
- **Backups:** the `backup` service writes `/opt/tamka/backups/tamka-YYYY-MM-DD.dump` every night and keeps the newest 7. They're on the same disk, so copy them off the server (e.g. a Hetzner Storage Box with `rsync` from cron). Restore into a stopped stack: `docker compose exec -T db pg_restore -U tamka -d tamka --clean --if-exists < backups/tamka-….dump`.
- **Image version:** each deploy writes `TAG` (the git sha) and `IMAGE_PREFIX` into `.env`, so `docker compose …` commands you run by hand use the deployed images. Don't edit those two lines.
- **Restart one service after editing `.env`:** `docker compose up -d api` (or `web`, `caddy`).
- **Synthetic audio:** the TTS batch (`tts.yml`) can't upload to this server yet (follow-up: a staging target that uses `https://MEDIA_HOST` and the `S3_*` values from `.env`). Until then, listening items on staging only have audio that reviewers recorded (M7-08).

## CI/CD (GitHub Actions)

- `ci.yml` (every PR): install → lint → typecheck → unit tests (web, api, ml) → content validate → build → e2e smoke (Playwright, against a docker-compose stack) → axe → bundle budget.
- `deploy.yml`:
  - on merge to `main`: build the API image → push → run `alembic upgrade head` as a release step → deploy the API → Vercel deploys the web automatically → load content (`tamka.content.load --only-verified` in production) → smoke test the production URL.
- `evals.yml` (nightly + manual): run evals on the small sets → upload the results artifact → import into the DB (staging) → comment the deltas on open PRs that touch `ml/`.
- `tts.yml` (manual, pick `staging` or `production`): `uv run python -m tamka_ml.tts.batch run` in `ml/` with the `tts` extra → synthesise missing sw/ki audio → upload to R2 → register `audio_assets` and `items.audio_status`. Idempotent. See `docs/07-CONTENT-GUIDE.md` → Audio.

## Secrets

Store them in GitHub Actions secrets and in the host's secret stores. Never commit them. See `.env.example` for the full list.

- **Email (M3-06):** production uses Resend (`EMAIL_PROVIDER=resend`, `RESEND_API_KEY`, `EMAIL_FROM` on a verified sending domain, `WEB_BASE_URL` = the public web URL). Local and CI use `EMAIL_PROVIDER=console`; set `EMAIL_OUTBOX_DIR` to have emails written as JSON (the e2e reads links from there).
- **Startup safety checks:** with `ENV=staging` or `ENV=production` the API refuses to start if `EMAIL_PROVIDER=console` (it would log live sign-in links), if `SESSION_SECRET` is the dev default, or (production only) if `SERVE_PENDING_CONTENT=true`.
- **Client IPs for rate limits:** learners reach the API through the Next proxy (and possibly the host's load balancer), so set `TRUSTED_PROXY_HOPS` to the number of proxies that append `X-Forwarded-For` (Next = 1, + a load balancer = 2). With the default 0 every learner shares the proxy's IP, and the magic-link limit (5/h per IP) would apply to everyone at once. Verify the header chain on staging before launch.

## Domains

- `tamka.<your-domain>` for the web; `api.tamka.<your-domain>` for the API. The cookie domain is set to the parent domain, so the session works across both.
- CORS: the API allows only the web origin(s).

## Backups and recovery

- Neon point-in-time restore (7 days on the free tier, at the time of writing; check the plan).
- Content is reproducible from git (`content/`) plus the review decision export (nightly JSON committed by a bot).
- Audio: R2 with versioning on, or regenerate synthetic audio from content.
