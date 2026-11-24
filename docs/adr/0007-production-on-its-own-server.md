# ADR 0007 — Production on its own server, promoted from staging by hand

**Status:** accepted (auto, under the owner's blanket approval of 2026-11-24; prepared, not deployed) · **Date:** 2026-11-24

## Context

`docs/11-DEPLOYMENT.md` planned production on Vercel, Fly.io or Render, Neon and R2. Staging went to one Hetzner server instead ([ADR 0005](0005-staging-on-one-server.md)) and has run well since 2026-11-23, with encrypted restic backups, a restore drill and a nightly review export. Production hosting was paused; on 2026-11-24 the owner approved completing the roadmap, but servers, domains and paid accounts still need the owner.

## Decision

Production uses the staging recipe on a **second, dedicated server** (`deploy/production/`), with these differences:

- **Own server, own Caddy** on 80/443 (no shared-proxy mode), automatic Let's Encrypt, security headers, `/metrics` blocked at the edge, a read-only media host.
- **Promotion, not a second build.** Deploy production (`deploy-production.yml`) is manual only and runs in the GitHub environment `production` with required reviewers. The sha must be on main, have passed CI on main and be what staging runs (checked over SSH, read-only). The images come from the shared reusable build (`build-images.yml`) with `reuse_existing`, so production runs the exact images staging tested; their digests go into `releases.log` on the server.
- **Verified content only** (`--only-verified`), no review queue; `ENV=production` and `SERVE_PENDING_CONTENT=false` are fixed in `compose.yml`, not `.env`. Reviewers keep working on staging (docs/13 → D1 lists the alternative).
- **Hardening:** third-party images pinned by digest, memory/CPU limits for a 2 vCPU / 4 GB server, healthchecks, `no-new-privileges`, log rotation; only the API and the release step read the whole `.env`.
- **Backups off-server only** (`BACKUP_OFFSITE_ONLY=yes` in the shared `backup.sh`), a backup before every deploy once the cron exists, a monthly restore drill (`restore-drill.sh`), and no plain dumps on disk.
- **Rollback** redeploys an earlier sha from `releases.log`, images only (no migrations or content load), so migrations stay backwards-compatible as on staging.
- **Checks:** `init-env.sh check` before every deploy, `preflight.sh` before the first deploy, after each deploy and before go-live, and a CI rehearsal of the whole stack (`test-stack.sh`).

## Consequences

- One recipe for both environments, one bill per server, data on the owner's servers, encrypted backups with the provider the owner picks.
- Still a single server: a hardware failure means restoring from the off-server backups onto a new server (docs/13 → Restore after losing the server). Acceptable for launch; a managed database would be the next step if uptime matters more.
- Audio and reviewer work live on staging, so production has no audio until it is recorded there or promoted (docs/13 → D1). A promote-audio job is the follow-up if recording twice gets heavy.
- Every production deploy needs the owner's approval, by design.
- Revisit Vercel/managed hosting only if traffic outgrows one server; the app needs env changes only (`DATABASE_URL`, `S3_*`), except the web image, which bakes `API_ORIGIN` in at build time.
