# ADR 0001 — Stack

**Status:** accepted · **Date:** 2026-11-22

## Context

This is a solo portfolio project. It needs a polished web UI, a Python ML ecosystem (Hugging Face, sacrebleu, FSRS, speech), and cheap hosting.

## Decision

- **Web:** Next.js (App Router, TypeScript, strict), deployed to Vercel. It's mobile-first and installable as a PWA.
- **API:** FastAPI, pydantic v2, SQLAlchemy 2, Alembic, managed with uv. Deployed as a container to Fly.io or Render.
- **DB:** Postgres 16 with `pgvector`, `unaccent` and `pg_trgm`. Neon or Supabase in production; Docker locally.
- **Storage:** S3-compatible. Cloudflare R2 in production; SeaweedFS locally (MinIO originally; see ADR 0004).
- **ML:** a separate `ml/` uv project with PyTorch, transformers, sacrebleu and fsrs.
- **Monorepo:** pnpm workspaces. Python projects sit alongside with their own `pyproject.toml`.

## Consequences

- There are two languages (TS and Python). The API contract is the boundary, so generate a TS client from OpenAPI (`openapi-typescript`) to keep the two in sync.
- Python on the server lets grading, FSRS and evals share code with `ml/`.
