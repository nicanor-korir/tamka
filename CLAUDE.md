# CLAUDE.md — working agreement for Tamka

Read this file first, then `docs/02-MVP-PLAN.md`. Every task you pick up is defined there with acceptance criteria.

## What Tamka is

A voice-first, Duolingo-style web app for learning Kenyan languages: **Kiswahili, Gĩkũyũ (Kikuyu), Nandi (Kalenjin), Sheng and Kenyan English**. It is also a portfolio piece that has to show advanced AI/ML engineering. Its core idea:

> AI is unreliable in low-resource languages, so Tamka **measures** that unreliability, **grounds** every AI output in verified data, and **routes** everything through native-speaker review before a learner sees it.

## Non-negotiable product rules

1. **No unreviewed AI text in core lessons.** Learners only see items with `trust_status = 'verified'`. Pending items appear only in dev (`SERVE_PENDING_CONTENT=true`) or in clearly badged "practice extras".
2. **Every item shows its provenance.** Use the TrustBadge: Native-verified, Pending review or AI-generated.
3. **Unicode is NFC everywhere.** Normalise on input, before storage and before comparison. Never strip ĩ/ũ from stored data.
4. **Diacritic-tolerant grading.** By default, an answer that differs only in diacritics is accepted with a tip ("Almost: mind the tilde"). Strict mode makes it wrong. See `docs/05-API.md` → Grading.
5. **Privacy by default.** Never store learner audio unless they explicitly opted in to voice donation (that's post-MVP). Telemetry carries no raw PII.
6. **Licences matter.** Every dataset and model has a row in `docs/06-ML-AND-EVALS.md` → Licence register. Don't add one without a licence entry. CC BY-NC models must not be used in anything commercial.
7. **Accessibility.** Text contrast ≥ 4.5:1, focus rings on every control, real `<button>`/`<a>`/`<label>`, `aria-live` for feedback, `prefers-reduced-motion` respected, touch targets ≥ 44px.
8. **Server-side grading is the source of truth.** The server never trusts the client's verdict. The client may grade provisionally for instant/offline feedback; every attempt sends the raw answer (for match_pairs, the full ordered tap log), and the server re-grades it against its own answer and logs only its own verdict.

## Repository layout (target)

```
apps/web        Next.js (App Router, TypeScript) — learner app, landing, reviewer UI
apps/api        FastAPI (Python 3.12, uv) — lessons, attempts, FSRS, reviews, auth
packages/ui     Design tokens + CSS components (from design/tamka.css)
content/        Course content as JSON (source of truth), validated by schema
ml/             Eval harness, generation pipeline, TTS batch, fine-tuning scripts
db/             schema.sql (reference); real migrations live in apps/api/alembic
scripts/        validate_content.py, reference_grading.py (port into apps/api)
docs/           Specs (this kit)
design/         tokens.json, tamka.css, screen inventory
```

## Commands (create these as you scaffold, then keep them working)

| Task | Command |
| --- | --- |
| Install everything | `pnpm install && (cd apps/api && uv sync) && (cd ml && uv sync)` |
| Run web + api + db | `docker compose up -d db && pnpm dev` (runs web on :3000, api on :8000) |
| Migrate DB | `cd apps/api && uv run alembic upgrade head` |
| Load content | `cd apps/api && uv run python -m tamka.content.load ../../content` |
| Validate content | `pnpm content:validate` (wraps `python scripts/validate_content.py content`) |
| Web tests | `pnpm --filter web test` and `pnpm --filter web e2e` |
| API tests | `cd apps/api && uv run pytest` |
| Lint / types | `pnpm lint && pnpm typecheck && (cd apps/api && uv run ruff check . && uv run mypy .)` |
| Run evals | `cd ml && uv run python -m tamka_ml.evals.run --config configs/eval.v1.yaml` |

## How to work

- Work milestone by milestone (`docs/02-MVP-PLAN.md`). Don't start a later milestone until the current one meets its Definition of Done.
- For each task, write tests first where practical. A task is done when its acceptance criteria pass in CI.
- **Never commit to `main`.** One branch per task: `feat/<task-id>-<slug>` (e.g. `feat/M7-01-a11y-audit`), `fix/<slug>` or `chore/<slug>`. Push it and open a PR with `gh pr create`.
- **PR description:** the task id(s), what changed, how to test it locally, screenshots for any UI change (captured with Playwright: `apps/web/e2e/screenshots.spec.ts` runs in CI and uploads the `screenshots` artifact), and any decision the owner needs to make. Keep PRs small: one task, or a few related ones.
- **The owner reviews and merges (squash).** Wait for the merge before starting work that depends on it; independent work can go on a separate branch meanwhile.
- **If CI fails on a PR, fix it on the same branch.**
- Update docs when you change a contract (API, schema, content format). The docs are the spec.
- Use the design tokens. **Never hard-code colours**; use the CSS variables from `design/tamka.css`. The screens in `design/SCREENS.md` are the visual spec.
- When unsure about language content (spelling, meaning, dialect), **don't invent it.** Mark it `pending_review` and add a TODO for a native reviewer.
- Ask before adding a paid service, a new dataset or a new model.

## Code style

- TypeScript strict mode. React Server Components by default; `"use client"` only where needed (the lesson player, the orb, forms).
- Python: ruff and mypy strict on `tamka/`, pydantic v2 models for every API schema, SQLAlchemy 2.x.
- Name things in the domain's words: `Item`, `Lexeme`, `Attempt`, `Card` (FSRS), `ReviewDecision`, `TrustStatus`.
- No secrets in code. Read config from env (`.env.example` lists them all).

## Glossary

- **Item**: one exercise instance (e.g. choose-meaning for "Nĩ wega").
- **Lexeme**: a word or phrase in the lexicon; items reference lexemes.
- **Card**: the FSRS memory state for (user, lexeme).
- **Attempt**: one answer to one item, logged immutably (the event log).
- **Trust status**: `verified | pending_review | rejected | ai_generated`.
- **Router**: picks the best model per language and task from the eval leaderboard.
