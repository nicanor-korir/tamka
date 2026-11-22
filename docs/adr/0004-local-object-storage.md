# ADR 0004 — Local object storage: SeaweedFS instead of MinIO

**Status:** accepted · **Date:** 2026-11-22

## Context

ADR 0001 and `docker-compose.yml` used MinIO as the local S3-compatible store. MinIO no longer publishes community container images: `minio/minio` on Docker Hub and `quay.io/minio/minio` both refuse pulls, so `docker compose up` failed on a clean machine (M0-02).

## Decision

Use **SeaweedFS** (`chrislusf/seaweedfs`, Apache-2.0, pinned to 4.54) with its S3 gateway on port 9000 for local dev and CI. The API talks plain S3 (endpoint, bucket, key, secret from env), so nothing in application code is SeaweedFS-specific. Staging and production stay on Cloudflare R2.

- Credentials are defined in `infra/seaweedfs/s3.json` (local-only values, mirrored in `.env.example`).
- `storage-init` creates the `tamka-local` bucket idempotently via `weed shell`.

## Consequences

- No web console on :9001 (MinIO had one). Use any S3 client against `http://localhost:9000`.
- If we ever need MinIO-specific features, revisit; alternatives considered: Garage (AGPL, needs a layout step), LocalStack (heavier), RustFS (young).
