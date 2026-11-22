# 11 — Environments, hosting and CI/CD

## Environments

| Env | Web | API | DB | Storage | Content served |
| --- | --- | --- | --- | --- | --- |
| local | `pnpm dev` (:3000) | uvicorn (:8000) | Docker Postgres + pgvector | SeaweedFS (S3 gateway, [ADR 0004](adr/0004-local-object-storage.md)) | all (`SERVE_PENDING_CONTENT=true`) |
| staging | Vercel preview | Fly.io / Render (small) | Neon branch | R2 bucket `tamka-staging` | all, with badges |
| production | Vercel | Fly.io / Render | Neon main (daily backups) | R2 `tamka-prod` + CDN | `verified` only |

Default hosting is free or low-tier. Confirm the budget with the owner (PRD open question 2). Any equivalent works (Supabase for the DB, Railway for the API); record the change in an ADR.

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
