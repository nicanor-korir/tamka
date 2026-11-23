# ADR 0005 — Staging on one server (Hetzner, Docker Compose)

**Status:** accepted · **Date:** 2026-11-23

## Context

`docs/11-DEPLOYMENT.md` planned staging on Vercel (web), Fly.io or Render (API), Neon (Postgres) and Cloudflare R2 (storage): four accounts, and a non-commercial clause on Vercel Hobby. The owner already runs a Hetzner server reachable over SSH and moved staging up the plan (M7-04, 2026-11-23) so external reviewers can start.

## Decision

Run the whole staging stack on that server with Docker Compose (`deploy/staging/`):

- **Caddy** terminates TLS (automatic Let's Encrypt) for the site host and a media host; it is the only service with published ports (80/443).
- **web**: the Next.js standalone server (`apps/web/Dockerfile`). It proxies `/api/*` to the API, as in dev, so cookies stay first-party.
- **api**: FastAPI (`apps/api/Dockerfile`); a one-shot **release** service runs migrations, loads `content/` (all trust levels: reviewers need the pending drafts) and imports eval results before each restart. `SERVE_PENDING_CONTENT=false`, so learners see verified items only.
- **db**: Postgres 16 + pgvector (the same image as local and CI), with a nightly `pg_dump` service keeping 7 days.
- **storage**: SeaweedFS's S3 gateway (ADR 0004). The API reaches it internally; browsers fetch audio through Caddy at the media host using URLs the API signs with `S3_PUBLIC_ENDPOINT_URL`.
- **Email**: Resend on the owner's domain (magic links).
- **Deploys**: `deploy-staging.yml` (manual) builds both images in GitHub Actions, pushes them to GHCR, then over SSH pulls them, runs the release step and restarts the stack. App secrets live only in `/opt/tamka/.env` on the server, generated there by `init-env.sh`.

## Consequences

- One bill and one place to look; no third-party database or storage accounts. Data stays on the owner's server.
- The server is a single point of failure, and backups sit on the same disk until they are copied off (docs/11 → Backups). Fine for staging; production needs at least off-server backups, and likely a managed database.
- Backups (P1, 2026-11-23): every night `backup.sh` puts a `pg_dump` and an S3-API mirror of the audio bucket into one encrypted, deduplicated restic snapshot (7 daily, 4 weekly, 6 monthly), with a weekly `restic check`, a restore drill (`restore-test`: scratch database + one audio object, sha256 and row counts) and a full `restore`; CI runs backup → wipe → restore on every run. The repository is on the same disk until the owner picks an off-server target (R2, B2 or a Hetzner Storage Box: `.env` lines only, docs/11 → B4), so until then the backups cover mistakes, not the loss of the server. The restic password must be kept off the server too.
- The web image bakes `API_ORIGIN=http://api:8000` in at build time (Next serialises rewrites into the build), so the same image only works inside this stack.
- If another app's proxy already owns ports 80/443 on the server, Tamka runs in shared-proxy mode (`compose.shared-proxy.yml`): no published ports, an internal `tamka-edge` Caddy, and two routes in the existing proxy, which terminates TLS (docs/11 → step 3a). Added 2026-11-23 for the owner's server.
- Production hosting is still open; this ADR covers staging only. Moving to the managed plan in docs/11 needs only env changes (`DATABASE_URL`, `S3_*`), not code changes.
