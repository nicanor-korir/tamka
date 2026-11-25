# 03 — Architecture

## 1. Overview

```
                    ┌──────────────────────────── apps/web (Next.js) ─────────────────────────────┐
 Learner / reviewer │ Landing · Onboarding · Home · Lesson player · Review · Lexicon · /quality   │
   (browser, PWA)   │ Server Components fetch from the API; the player is a client component      │
                    └───────────────┬──────────────────────────────────────────────┬──────────────┘
                                    │ REST (JSON), cookie session                  │ audio (signed URLs)
                    ┌───────────────▼────────────── apps/api (FastAPI) ────────────┐ │
                    │ auth · courses · lessons · grading · attempts · fsrs · review│ │
                    │ queue · reports · lexicon · evals (read)                     │ │
                    └───────┬─────────────────────────────┬────────────────────────┘ │
                            │ SQLAlchemy                  │ S3 API                   │
                    ┌───────▼────────┐            ┌───────▼────────┐◄────────────────┘
                    │ Postgres 16    │            │ Object storage │  audio/*.opus
                    │ + pgvector     │            │ (R2 / Seaweed) │
                    └───────▲────────┘            └───────▲────────┘
                            │ load / import               │ upload
                    ┌───────┴─────────────────────────────┴────────────────────────┐
                    │ ml/ (offline, batch)                                          │
                    │ content loader · TTS batch (MMS) · eval harness · generation  │
                    │ CLI (RAG + LLM/NLLB + auto-checks) · fine-tuning (later)      │
                    └───────────────────────────────────────────────────────────────┘
```

**Key principle:** learner requests never call a generative model in the MVP. All AI runs offline, and its outputs go through review before being served. This keeps the product safe, cheap and fast, and makes the ML work show up as measurable artifacts: eval runs, provenance, review rates.

## 2. Components

### apps/web (Next.js App Router, TypeScript)

- **Routes:**
  - `/`, `/start` (onboarding), `/learn` (home), `/lesson/[id]`, `/review`, `/review/session`, `/lexicon`, `/quality`;
  - `/reviewer` (queue), `/auth/callback`;
  - `/progress` (M8-02, `GET /v1/me/progress`), `/settings` (M8).
- **Data:** server components fetch from the API with the session cookie forwarded. The lesson player and review session are client components using a small reducer state machine (below).
- **Styling:** `packages/ui` provides `tamka.css` (tokens plus `tk-*` classes). No CSS-in-JS. Tailwind is optional, for layout only, and must map to the tokens.
- **PWA:** a service worker caches the app shell plus the current and next lesson payloads and audio. Offline attempts are queued in IndexedDB and synced when back online.

**Lesson player state machine:**

```
loading → answering ──select──► answering(selected) ──check──► feedback(correct|almost|incorrect)
   ▲                                                               │
   └───────────── next item (wrong items re-queued at end) ◄───────┘
                                    └── queue empty ──► complete
```

### apps/api (FastAPI, Python 3.12)

- **Modules** (`tamka/`): `auth`, `courses`, `lessons`, `grading`, `attempts`, `srs` (FSRS), `review` (queue, decisions), `reports`, `lexicon`, `evals`, `content` (loader), `storage` (S3), `core` (settings, db, errors, logging, scrubbing), `analytics` (product events, the usage queries; M7-03), `observability` (request metrics, error capture; M7-03).
- **Sessions:** a signed cookie (`itsdangerous`) holds the `guest_id` or `user_id`. A magic-link token is stored hashed with an expiry.
- **FSRS:** the `fsrs` package (py-fsrs). Parameters are global in the MVP; per-user optimisation comes later, once there are enough review logs.
- **Background jobs:** none are needed in the MVP. Email is sent inline through the provider API. Add a queue (RQ or Arq) only when needed.

### Postgres + pgvector

- This is the system of record for content, learners and reviews.
- pgvector stores lexeme embeddings for RAG in the generation CLI (M8). Embedding model: `intfloat/multilingual-e5-small` (MIT). Verify its licence before use; see the licence register.
- Extensions: `pgvector`, `unaccent`, `pg_trgm`.

### Object storage

- **Backends:** Cloudflare R2 in staging and production; SeaweedFS's S3 gateway locally and in CI ([ADR 0004](adr/0004-local-object-storage.md)). Application code only speaks S3 (`S3_*` settings).
- **Paths:** `audio/{lang}/{lexeme_or_item_id}/{source}-{hash}.{ext}`, `{hash}` = the first 12 hex characters of the file's SHA-256. Everything stored since P2 is `.opus` (Ogg Opus 24 kbps mono 24 kHz, `audio/ogg; codecs=opus`): the TTS batch, the offline native uploader, Kakara drafts, and reviewer recordings, which the API transcodes with ffmpeg on upload (`tamka.voice.transcode`: WebM/Opus, Ogg/Opus or Safari's MP4/AAC in; one ffmpeg at a time per API process, one thread, 20 s timeout, at most 15 s of audio). Recordings stored before P2 as `.webm`/`.ogg`/`.m4a` are converted in place by `python -m tamka.admin transcode-clips`.
- **Which clip learners hear** (`tamka.voice.clips`, P2): servable clips only (native, or synthetic with `listen_status = 'approved'`), current ones only, native before synthetic, the item's own before its word's. An item whose audio says exactly one of its words plays that word's clip (fan-out at serve time); a word page plays an item's clip when the word has none (`courses.phrases`). `items.audio_status` follows the same rule (recomputed after recordings, listen checks, revisions and every content load).
- **Stale reviewer clips:** a reviewer recording is pinned to the item revision (`audio_assets.item_revision`) or word revision (`audio_assets.lexeme_revision`) it was recorded for; a clip pinned to an earlier revision isn't served until the recorder or a lead confirms it (owner decision 2026-11-23). Kakara drafts are pinned the same way.
- **Deletes:** only reviewer recordings are ever deleted (`ObjectStore.delete`, by the recorder, an admin, or a consent withdrawal); generated audio is content-addressed and left alone.
- **Access:** private bucket with signed URLs (1 h). The CDN caches by hash.

### ml/ (Python, uv project)

- `tamka_ml/evals`: harness, metrics, system adapters (NLLB, LLM, dictionary baseline), results writer.
- `tamka_ml/gen` (M8): retrieval, prompting, drafting, auto-checks, export to the review queue.
- `tamka_ml/tts`: MMS-TTS batch synthesis (its clips are `retired`: Kiswahili is native-only, owner 2026-11-24), the offline native uploader, and `kakara` (P2): Kakara draft clips for Nandi words and items without native audio, run on the staging server by the `TTS Kakara` workflow in `ml/Dockerfile.kakara` (the API image + onnxruntime), never served until a Nandi reviewer approves them.
- `configs/*.yaml`: everything that defines a run (systems, sets, seeds), which keeps runs reproducible.

### research/ (Python, one uv project per experiment)

- Experiments that never reach learners: model bake-offs, listening tests, fine-tuning trials ([research/README.md](../research/README.md)). Outputs go to git-ignored `out/` folders, never to the database or the bucket.
- `research/voices`: stock TTS on verified lesson text, checked by ASR ([docs/12](12-OWN-VOICES.md)). Its GPU dependencies are an optional extra; model runs happen on a rented GPU ([ADR 0006](adr/0006-own-voices-on-rented-gpu.md)).

## 3. Key flows

### Answer an item

1. The client sends `POST /v1/attempts {item_id, answer, latency_ms, hints_used, client_ts, idempotency_key}` (a UUID per answer, the same on every retry).
2. If this learner already logged an attempt with that key, the API returns that attempt's result and stops (a retry; `409 idempotency_key_reused` if the answer differs). Otherwise it loads the item and its accepted answers, grades it (`grading.grade()`) and inserts the attempt.
3. The API updates the FSRS card for each lexeme the item practises (rating mapping in M4-01).
4. The API returns `{verdict, correct_answer, tip, xp_delta, card_updates[]}`.

### Content lifecycle

```
author JSON / generation CLI ──► loader ──► items(trust_status=pending_review)
        ──► review_tasks ──► reviewer decisions (approve ×2 | edit → new revision | reject)
        ──► trust_status=verified ──► served in lessons
learner report ──► review_task(priority=high) ──► same loop
```

### Evals

```
evals/sets (frozen, hashed) + configs/eval.v1.yaml ──► run.py ──► results/{run_id}.json
        ──► import into eval_runs/eval_results ──► /quality page + router table
```

The **router** is a table `model_routes(lang, task, system_id, run_id)` that admins update from the latest run. The generation CLI reads it to choose a model.

## 4. Non-functional requirements

| Area | Requirement |
| --- | --- |
| Performance | Lesson route JS ≤ 150 KB gzipped; API p95 < 200 ms; audio ≤ 40 KB per item |
| Availability | Best effort (portfolio). Health checks. The DB is backed up daily |
| Security | httpOnly SameSite=Lax cookies; CSRF token on mutating requests; rate limits on auth and reports; signed audio URLs; OWASP top-10 checklist |
| Privacy | No learner audio stored in the MVP; analytics without PII; export and delete endpoints (M8) |
| i18n | UI strings in `apps/web/messages/{en,sw}.json`; content language is separate from UI language |
| Observability | JSON logs with a request id, scrubbed of personal data; errors kept first-party (`/admin/errors`) behind a pluggable reporter (no vendor yet); request metrics per route template (`/metrics`, internal only); pseudonymous product events in Postgres (`/admin/usage`). M7-03; docs/11 → Observability |

## 5. Decisions

See `docs/adr/`:

- 0001: stack;
- 0002: no runtime LLM in learner flows, and grounded offline generation;
- 0003: FSRS for scheduling;
- [0004](adr/0004-local-object-storage.md): SeaweedFS replaces MinIO for local object storage.
