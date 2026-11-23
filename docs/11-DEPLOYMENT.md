# 11 — Environments, hosting and CI/CD

## Environments

| Env | Web | API | DB | Storage | Content served |
| --- | --- | --- | --- | --- | --- |
| local | `pnpm dev` (:3000) | uvicorn (:8000) | Docker Postgres + pgvector | SeaweedFS (S3 gateway, [ADR 0004](adr/0004-local-object-storage.md)) | all (`SERVE_PENDING_CONTENT=true`) |
| staging | Next standalone container | API container | Postgres + pgvector container | SeaweedFS container | `verified` only to learners; pending in `/reviewer` |
| production | Vercel | Fly.io / Render | Neon main (daily backups) | R2 `tamka-prod` + CDN | `verified` only |

Default hosting is free or low-tier. Confirm the budget with the owner (PRD open question 2). Any equivalent works (Supabase for the DB, Railway for the API); record the change in an ADR.

Staging runs on one server (the owner's Hetzner machine) with Docker Compose: see [ADR 0005](adr/0005-staging-on-one-server.md) and the runbook below. Production hosting is still open.

## Staging on one server (M7-04)

Files: `deploy/staging/compose.yml`, `deploy/staging/Caddyfile`, `deploy/staging/init-env.sh`, `apps/api/Dockerfile`, `apps/web/Dockerfile`, `.github/workflows/deploy-staging.yml`. CI builds both images and checks the Compose file on every push (`Images` job).

### One-time setup

1. **DNS.** Two `A` records (and `AAAA` if the server has IPv6) pointing at the server: the site host (e.g. `staging.tamka.example.com`) and a media host (e.g. `media.staging.tamka.example.com`).
2. **Server.** Docker Engine with the Compose plugin; ports 80 and 443 open, everything else closed except SSH:
   ```sh
   sudo ufw allow OpenSSH && sudo ufw allow 80,443/tcp && sudo ufw allow 443/udp && sudo ufw enable
   ```
   (Docker publishes ports through its own iptables rules; only Caddy publishes any.)
3. **Deploy user.** A user that can run Docker and owns `/opt/tamka`, with its own SSH key used only by GitHub Actions:
   ```sh
   sudo adduser --disabled-password --gecos "" deploy && sudo usermod -aG docker deploy
   sudo install -d -o deploy -g deploy -m 750 /opt/tamka
   ssh-keygen -t ed25519 -N "" -C tamka-staging-deploy -f tamka_deploy   # on your laptop
   # append tamka_deploy.pub to /home/deploy/.ssh/authorized_keys on the server
   ```
   Membership of the `docker` group is root-equivalent: keep this key only in GitHub secrets.
4. **Email.** In Resend, add and verify the sending domain (SPF and DKIM records), then create an API key with "sending access" only.
5. **The `.env`.** As `deploy` in `/opt/tamka`, after the first deploy has copied `init-env.sh` there (or copy it by hand):
   ```sh
   sh init-env.sh staging.tamka.example.com media.staging.tamka.example.com you@example.com
   nano .env   # set RESEND_API_KEY and EMAIL_FROM (an address on the verified domain)
   ```
   It generates the database password, session secret and storage key on the server; they never leave it. The API refuses to start with `EMAIL_PROVIDER=console` or a default session secret outside local/test.
6. **GitHub.** Repository secrets `STAGING_SSH_HOST`, `STAGING_SSH_USER` (`deploy`), `STAGING_SSH_KEY` (the private key), `STAGING_SSH_KNOWN_HOSTS` (`ssh-keyscan -t ed25519 <host>`); repository variable `STAGING_SITE_HOST`. The workflow uses a `staging` environment, which can require your approval before each deploy.

### Deploying

Actions → **Deploy staging** → Run workflow (on `main`). It builds the two images for that commit, pushes them to GHCR, and over SSH: copies the stack files, logs in to GHCR with the job's short-lived token (over stdin, logged out right after the pull), pulls, runs `release` (migrations → content load → eval results and calibration) and `up -d`. It ends with a smoke test of `/api/health`, `/` and a lesson page, and writes the URL to the job summary.

### Reviewers

Reviewers sign in on staging with their email (magic link), then an admin grants the role on the server:

```sh
cd /opt/tamka
docker compose exec api python -m tamka.admin grant reviewer@example.com reviewer --lang sw --dialect standard          # a reviewer
docker compose exec api python -m tamka.admin grant lead@example.com reviewer --lang kln-nandi --dialect standard --lead  # a lead (one approval counts as two)
docker compose exec api python -m tamka.admin grant you@example.com admin
docker compose exec api python -m tamka.admin list
docker compose exec api python -m tamka.admin revoke reviewer@example.com reviewer --lang sw
```

`grant` creates the account if the person hasn't signed in yet; they see `/reviewer` on their next page load. People who signed up through "Become a reviewer" are listed by `docker compose exec api python -m tamka.admin interest --lang ki`.

### Operating

- Logs: `docker compose logs -f --tail=200 api web caddy`.
- Status: `docker compose ps`; the API's readiness check is `/health/ready` (the database).
- Backups: the `backup` service writes `backups/tamka-YYYY-MM-DD.dump` nightly and keeps the newest 7. Copy them off the server (e.g. a Hetzner Storage Box with `rsync` from cron). Restore into a stopped stack: `docker compose exec -T db pg_restore -U tamka -d tamka --clean --if-exists < backups/tamka-….dump`.
- Rollback: re-run **Deploy staging** on an earlier commit (migrations must be backwards-compatible for this; Alembic downgrades are not run automatically).
- Audio: the TTS batch (`tts.yml`) uploads to S3. On this stack, point it at `https://<media host>` with the `S3_*` values from `.env` (follow-up: a staging target in `tts.yml`). Until then listening items have no synthetic audio on staging.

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
