# 02 — MVP plan: milestones, tasks, acceptance criteria

Work top to bottom. Tick `[x]` when a task's acceptance criteria (AC) pass in CI. Each milestone ends with a **Definition of Done (DoD)** that must pass before the next one starts.

Rough effort for one developer working with Claude Code: M0–M2 in about 2 weeks, M3–M5 in about 2 weeks, M6–M7 in about 1 week.

---

## M0 — Foundations

- [x] **M0-01 Monorepo.** pnpm workspaces with `apps/web`, `apps/api` (uv project), `packages/ui`, `content`, `ml`. Root scripts: `dev`, `lint`, `typecheck`, `test`, `content:validate`.
  - AC: `pnpm install` and `uv sync` succeed on a clean clone. `pnpm dev` starts web on :3000 and api on :8000.
  - Notes: `ml/` and `content/` are also workspace packages (for `lint`/`test` scripts). TypeScript is pinned to 5.x because typescript-eslint doesn't support TS 7 yet. ESLint uses `eslint-config-next` flat config (Next 16 dropped `next lint`). `uv sync` is needed in both `apps/api` and `ml`.
- [x] **M0-02 Local infrastructure.** `docker-compose.yml` with Postgres 16 plus pgvector, and SeaweedFS (S3-compatible, [ADR 0004](adr/0004-local-object-storage.md); originally MinIO) for audio.
  - AC: `docker compose up -d` gives a healthy db and storage. The api connects using `DATABASE_URL`.
  - Notes: MinIO images are no longer published, so local storage is SeaweedFS's S3 gateway on :9000 (ADR 0004). Postgres extensions (pgcrypto, citext, unaccent, pg_trgm, vector) are created by `infra/postgres/init.sql`. The api exposes `/health` (liveness) and `/health/ready` (checks `DATABASE_URL`). `.env.example` added. Note: `docker compose up -d --wait` reports failure because `storage-init` is a one-shot; use plain `up -d`.
- [x] **M0-03 API skeleton.** FastAPI app with `GET /health`, settings via pydantic-settings, structured JSON logging, the error format from `docs/05-API.md`, and CORS for the web origin.
  - AC: `pytest` covers health and the error format. OpenAPI docs are served at `/docs`.
  - Notes: `create_app()` factory in `tamka/main.py`; `tamka/core/{settings,db,errors,logging,request_id}.py`. Request ids are ULIDs (`X-Request-ID`). Access logs are JSON with method, path (no query string), status, duration; uvicorn's access log (which includes client IPs) is disabled. Validation errors return 400 `validation_error` per the spec, not FastAPI's default 422. Documented 500 `internal_error` and `/health/ready` in `docs/05-API.md`.
- [x] **M0-04 Web skeleton and tokens.** Next.js App Router with TypeScript strict. `packages/ui` exports `design/tamka.css` (tokens plus `tk-*` components). Fonts load from Google Fonts: Bricolage Grotesque, Source Sans 3, JetBrains Mono. There's a theme toggle (`data-theme`).
  - AC: a `/styleguide` dev page renders every component from `docs/08-DESIGN-SYSTEM.md` in light and dark. Axe finds 0 violations.
  - Notes: Playwright + axe e2e passes in CI (light and dark). `packages/ui` (`@tamka/ui`) ships `tamka.css` = `design/tamka.css` minus the ignored late `@import` plus the `--text-*` type tokens from `Tamka-design-system-idea/tokens.css`; a drift test keeps it in sync with `design/tamka.css`. Fonts via `next/font/google` (latin-ext for ĩ/ũ). Typed server-safe React components for every docs/08 class. `/styleguide` 404s in production. Playwright pinned to 1.65.0. Without JS the theme is always light (tamka.css has no `prefers-color-scheme` block).
- [x] **M0-05 Content validator.** A JSON Schema check (`content/schema/*.json`) plus checks that:
  - all strings are NFC;
  - ids are unique;
  - every item has at least one lexeme;
  - every lexeme has a gloss.
  - A working starter is in `scripts/validate_content.py`. Wire it into `pnpm content:validate` and CI, and add fixture tests.
  - AC: `pnpm content:validate` passes on the seeds and fails with a clear message on a broken fixture.
  - Notes: `scripts/validate_content.py` is a self-contained uv script (PEP 723 header, `jsonschema>=4.23`) with `validate(root) -> Report`. Added checks: NFC on keys too, unique unit/lesson/item/lexeme ids, empty `gloss_en`, `verified` lexemes as well as items need `reviewed_by`, unit `lang` matches its folder, invalid JSON reported as file:line:col. Fixture tests in `scripts/tests` (`pnpm content:test`). Known gaps (not fixed): `format: date` isn't enforced, `speak_compare` has no prompt/answer rules, and prompt/answer are open objects.
- [x] **M0-06 CI.** GitHub Actions runs lint, typecheck, unit tests (web and api), content validation, and a Postgres service for api tests.
  - AC: a PR shows all checks green. Main is protected.
  - Notes: `.github/workflows/ci.yml` (jobs: web, api with a pgvector service, ml, content). Green on GitHub; `main` is protected (confirmed by the owner 2026-11-22).

**DoD M0:** clean clone → one command → web and api running against the local db; CI green.

---

## M1 — Data and content

- [x] **M1-01 Schema and migrations.** Alembic migrations that implement `db/schema.sql` (users, guests, languages, units, lessons, items, lexemes, audio, attempts, cards, review_logs, review_tasks, review_decisions, reports, eval_runs, eval_results).
  - AC: `alembic upgrade head` and `downgrade base` both run clean. SQLAlchemy models match.
  - Notes: models in `apps/api/tamka/models.py`, migration `alembic/versions/20261122_0001_initial_schema.py` (extensions, enums, append-only trigger on `attempts`). Tests: models vs migrated DB (`compare_metadata`, incl. server defaults), `db/schema.sql` vs migrations (same tables/columns/nullability), up→down→up round trip, trigger, role uniqueness. Schema additions for M1-02/M1-03: `lexemes.revision/content_hash/sources/reviewed_by`, `items.notes/content_hash/reviewed_by/audio_status`, `item_revisions`, `user_roles.granted_at`.
- [x] **M1-02 Content loader.** `python -m tamka.content.load <dir>` upserts languages, units, lessons, lexemes and items from JSON. It's idempotent, NFC-normalises, and keeps `trust_status` and the review history.
  - AC: running it twice makes no changes. An item's text change resets it to `pending_review` unless the change comes with a reviewer signature.
  - Notes: `apps/api/tamka/content/load.py` (`--dry-run`, `--only-verified`). "Reviewer signature" = non-empty `reviewed_by` plus optional `reviewed_revision` (default 1) equal to the new revision; new optional field in both content schemas, documented in `docs/07-CONTENT-GUIDE.md` → Loading. Reviewer decisions in the DB are never downgraded by unsigned JSON. Content changes snapshot into `item_revisions`. Nothing is deleted; stale rows are reported. Real seeds: first run 111 rows, second run 0.
- [x] **M1-03 Audio pipeline.** `ml/tts/batch.py` generates WAV→Opus (24 kbps mono) for items without native audio, using `facebook/mms-tts-swh` and `facebook/mms-tts-kik`, and uploads to S3 with `source='synthetic'`. Native recordings are uploaded with `source='native'` and take priority. Nandi: no TTS; native recordings only, otherwise `audio_status='missing'`.
  - AC: every verified sw and ki item has audio. The UI labels synthetic audio. Each file is ≤ 40 KB.
  - Notes: code in `ml/tamka_ml/tts/` (`batch plan|apply|run|status`, `synth`, `native`), storage in `apps/api/tamka/storage/`. Synthesis runs in a Linux container on Intel Macs (no macOS x86_64 PyTorch); commands in `docs/07-CONTENT-GUIDE.md` → Audio. "Every item has audio" means every item that needs it (`prompt.audio` or `listen_type`); dev run: all verified sw/ki items needing audio are `ready` (67 synthetic assets incl. lexemes, largest 5.7 KB); 3 Nandi items `missing` until native recordings. MMS revisions pinned. Native clips replace synthetic rows. UI: `AudioSourceLabel` / `SpeakerButton source` ("Synthetic voice"). Follow-up: `audio_assets.text_sha256` would let re-run checks skip S3 HEADs.
- [x] **M1-04 Lexicon API.** `GET /v1/lexicon?lang=&q=&verified=` searches lemma and gloss (accent-insensitive, via `unaccent` or a normalised column).
  - AC: searching "wega" finds "Nĩ wega". Searching "thank" finds the sw, ki and Nandi entries.
  - Notes: `apps/api/tamka/lexicon/`. "wega" → Nĩ wega; "thank" → sw (Asante, Asante sana), ki (Nĩ wega) and Nandi (Kongoi, Kongoi missing, added by the owner 2026-11-22). Search folds diacritics and case, ranks exact > prefix > trigram similarity; pending items only with `SERVE_PENDING_CONTENT`.

**DoD M1:** seeds load; every verified item has text, a gloss, audio (or a missing flag for Nandi) and a trust status; lexicon search works.

---

## M2 — Lesson core

- [x] **M2-01 Lesson API.** `GET /v1/lessons/{id}` returns the items to show (verified only, unless `SERVE_PENDING_CONTENT`), in order, with signed audio URLs. `POST /v1/attempts` grades and logs.
  - AC: contract tests match `docs/05-API.md`. Pending items never appear when the flag is off.
  - Notes: `apps/api/tamka/lessons/`, `tamka/auth/session.py`. Needed a minimal guest session now (`POST /v1/session/guest`, signed `tamka_session` + double-submit `tamka_csrf`); M3-03 adds persistence/expiry ACs on top. 22 contract tests against the real seeds loaded into a scratch DB. Spec changes in `docs/05-API.md`: no lexeme text/gloss before an attempt (it leaked answers), HMAC-shuffled options, `pairs` as `{left,right}`, `audio_status`, attempt response adds `explanation` and `lexemes`, new errors `csrf_failed` and `already_signed_in`. Old revisions are graded against their `item_revisions` snapshot.
- [x] **M2-02 Grading service.** Implements the rules in `docs/05-API.md` → Grading: NFC; case, punctuation and whitespace folding; a diacritic mismatch gives `almost` (accepted with a tip) unless strict mode is on; accepted alternatives per item.
  - Port `scripts/reference_grading.py`; its 10 table cases pass today.
  - AC: table-driven tests including "Wi mwega?" vs "Wĩ mwega?" → `almost`, "nĩ wega" vs "Nĩ wega" → `correct`, and strict mode → `incorrect`.
  - Notes: done before M2-01, which needs it. `apps/api/tamka/grading.py`, 29 table tests in `tests/test_grading.py` (all docs/05 rows, the reference script's extras, NFD, mixed-case ĩ, smart quotes, typo length rule, alternatives). Resolved two doc conflicts: apostrophes inside words are kept (Kiswahili spelling), and the tips are "Mind the tilde: …" / "Check your spelling: …".
- [x] **M2-03 Attempt log.** Every attempt row records user or guest, item, answer, verdict, latency_ms, hints used, client timestamp and app version. Append-only.
  - AC: rows are written. An UPDATE or DELETE is rejected by a DB trigger or by permissions.
  - Notes: row trigger `attempts_no_update` (UPDATE/DELETE, migration 0001) plus statement trigger `attempts_no_truncate` (migration 0002; row triggers don't fire on TRUNCATE ... CASCADE). Tests check every recorded field and all three rejections; a drift test now also compares triggers between `db/schema.sql` and the migrations. Heads-up for M3-06: the guest→user merge must re-own attempts, which the trigger blocks; do it in a dedicated SECURITY DEFINER function rather than weakening the trigger.
- [x] **M2-04 Lesson player UI.** One client component that renders the four exercise types. It has:
  - a progress bar;
  - select ≠ submit (Check button);
  - keyboard keys 1–4 to choose and Enter to check;
  - a feedback sheet (correct / almost / incorrect, using `role="status"`);
  - wrong items re-queued at the end of the lesson;
  - quit confirmation.
  - AC: Playwright e2e completes a lesson by keyboard only. Visual match with the Lesson, Type and Match artboards in `design/SCREENS.md`.
- [x] **M2-05 listen_type extras.** An ĩ/ũ/Ĩ/Ũ key row that inserts at the cursor, a 0.7× replay, and "Can't listen now", which skips listening items for 15 minutes.
  - AC: e2e covers typing "Wĩ" via the helper key. Skipping removes listening items from the queue.
- [x] **M2-06 Lesson complete.** XP, accuracy, time, new words with their next review date (from FSRS), and Continue.
  - AC: numbers match the attempts. Next-review dates come from the scheduler.
  - Notes: API `POST /v1/lessons/{id}/complete` (FSRS replay of the run; `tamka/srs/scheduler.py` holds the M4-01 rating mapping) and `/lesson/[id]/done`. M2-04..06 confirmed by the owner after green CI on ad465d3 (keyboard-only lesson, tilde key, skip listening, match_pairs tap log, axe light/dark).

**DoD M2:** a guest can play Kiswahili Unit 1, Lesson 1 end to end on a phone and on desktop; attempts are logged; grading tests pass.

---

## M3 — Learner journey

- [x] **M3-01 Landing page.** Per the Main artboard: Nandi hero card (Iamunee?), how it works, language cards, AI-you-can-check, reviewer CTA, footer (Saisere!).
  - AC: Lighthouse ≥ 90 for performance and accessibility on mobile. Works without JavaScript except the theme toggle.
  - Status: built. The no-JS e2e hit a strict-mode ambiguity ("Iamunee?" is on the hero card and the Nandi language card); the hero card is now a `Sample lesson` region and the assertions are scoped (unit mirror in `apps/web/test/landing.test.tsx`). Ticked 2026-11-23: Lighthouse in CI (production build, mobile, median of 3, run 45107875509 on aaa4ad3). `/`: performance 100, accessibility 100, best practices 96, SEO 100. `/lesson/sw.u01.l01`: performance 91, accessibility 100, best practices 96, SEO 100. Accessibility ≥ 0.9 fails the job; performance ≥ 0.9 is a warning until the owner promotes it.
- [x] **M3-02 Onboarding.** Steps: language, goal and daily minutes, then level. Nandi shows "beta"; Gĩkũyũ and Kiswahili are core. A choice is required before Continue. The result is a guest session plus the course enrolment.
  - AC: e2e goes from landing to the first lesson in ≤ 6 clicks.
  - Notes: `/start` (API: `GET /v1/languages`, `POST /v1/enrolments`, `GET /v1/me`). Level defaults to "I'm new" (as in the artboard), so the e2e path is 6 clicks. Green CI on ad465d3.
- [x] **M3-03 Guest sessions.** A signed httpOnly cookie with the guest id. Progress is stored server-side under that guest id.
  - AC: progress survives a reload and a new tab. Clearing cookies starts fresh.
  - Notes: signed httpOnly cookie; API tests plus browser e2e (reload, new tab, cleared cookies). Green CI on ad465d3.
- [x] **M3-04 Home and path.** Unit banner, nodes (done / current / locked, with an unlock rule: finish the previous lesson), reviews-due card, streak and XP. Desktop uses the sidebar; mobile uses the tab bar.
  - AC: matches the Home and MobileHome artboards. Locked nodes explain why on tap.
  - Notes: `/learn` + `GET /v1/courses/{lang}/path`. Unit banner uses the full language colour with surface-raised text (owner decision 2026-11-22; docs/08 exception, contrast-tested for all five tokens in both themes). Green CI on ad465d3.
- [x] **M3-05 Streaks and XP.** XP = 10 per lesson + 1 per correct answer + 5 for a perfect lesson. A streak day is any local day with at least one completed lesson or review session (owner decision 2026-11-23); the user's timezone is used. The daily-minutes goal is a separate progress ring on /learn (today's lesson and review minutes vs `daily_min`). Missed days never produce shame copy.
  - AC: unit tests cover timezone edges (Africa/Nairobi and Europe/Berlin).
  - Notes: `apps/api/tamka/progress/streaks.py`, `tests/test_streaks.py` (23:50/00:10 Nairobi, Berlin DST both ways); guests got a `timezone` column (migration 0003); no-shame copy on /learn.
  - Owner decision 2026-11-23: the streak no longer needs `daily_min` minutes; one completed lesson or review session makes the day. Path stats add `practised_today` and `minutes_today`; `goal_met_today` now means the ring is full. Tests: a review session alone, a lesson just after local midnight, the same instants on different days in Nairobi and Berlin.
- [x] **M3-06 Save progress (auth).** Email magic link (signed, 15-minute expiry) that creates the user and merges guest progress (attempts, cards, enrolments, streak). Rate-limited.
  - AC: e2e: guest does a lesson → signs up → the same progress is on a second browser.
  - Notes: `apps/api/tamka/auth/magic.py` + `/save`, `/auth/callback`. Resend in production (owner decision), console + JSON outbox in dev/CI; the attempts trigger allows only a pure guest→user re-own during a merge (migration 0004); `TRUSTED_PROXY_HOPS` gives per-learner rate limits behind the proxy. Second-browser e2e green on ad465d3.

**DoD M3:** the full first-lesson journey works in under 60 s; progress persists; an account can be created and merged.

- Evidence (2026-11-22): CI journey timing 1,239 ms landing → first item and 5,655 ms landing → lesson complete (scripted, so this bounds app latency, not the human p50); persistence (reload/new tab/cleared cookies) and second-browser merge e2e green. Open: M3-01 Lighthouse.

---

## M4 — Memory (FSRS)

- [x] **M4-01 Cards.** When a lesson is completed, create or update the card for (user, lexeme) of every word the lesson practised, in one batch (owner decision 2026-11-23: an unfinished lesson creates no cards; reopening it resumes where the learner left off). Review answers keep updating cards one by one. Each attempt maps to an FSRS rating:
  - incorrect → Again;
  - almost or hint used → Hard;
  - correct → Good;
  - correct with low latency → Easy (under 2 s for choose, under 5 s for type).

  Use the `fsrs` Python package, with desired retention 0.9 from config.
  - AC: unit tests for each rating mapping. Card state survives a reload.
  - Notes: `apps/api/tamka/srs/cards.py` (+ `scheduler.py` mapping). Lessons: `apply_lesson_run` from `POST /v1/lessons/{id}/complete`; each word gets one review, rated by its *first* attempt in the run (the honest recall signal; re-queued retries come right after seeing the answer), logged against that attempt. Reviews: `POST /v1/attempts` with `context: "review"` (`card_updates`), where a card is created on a word's first accepted answer. Lesson answers return `card_updates: []`. Resume: `GET /v1/lessons/{id}` → `resume.done_item_ids`. (Before 2026-11-23 a card was created on the first accepted lesson answer.) Review logs store rating, elapsed and scheduled days, and retrievability before the review. Lesson-complete `next_review_at` now reports the stored card's due date. Tests: 13-row rating table, Again<Hard<Good<Easy monotonic dues, creation, logs, JSON round trip.
- [x] **M4-02 Review session.** `GET /v1/reviews/session?lang=` returns due cards (lowest retrievability first, max 20) rendered as items. It reuses the lesson player.
  - AC: an e2e review session updates due dates. Review logs are written.
  - Status: API done (`apps/api/tamka/reviews/api.py`: `GET /v1/reviews/session`, `POST /v1/reviews/complete`; review minutes count toward streaks via a new `review_sessions` table, migration 0005, as docs/04 says). API tests show due dates move and logs are written. UI: `/review/session` runs the same `LessonPlayer` with a review source (context "review", `/reviews/complete`); e2e `apps/web/e2e/review.spec.ts` ages cards with the dev-only `tamka.dev.age_cards` CLI. Ticked by the owner 2026-11-23 (green CI on 40495f8).
- [x] **M4-03 Review hub and counts.** Due-now list with memory strength (Strong ≥ 0.85, Fading 0.6–0.85, Weak < 0.6), counts for tomorrow and this week, and a "why now" explainer. Due counts appear in the nav.
  - AC: matches the ReviewHub artboard. Counts equal the API.
  - Owner decision 2026-11-23: one source of truth for due counts. The nav badge and the hub headline both show `due_now` (= due_fading + due_learning); a breakdown line says "N fading · M still learning" (a zero part left out). Mixed headline "N words to review"; all fading "N words are fading"; all learning "Still learning: practise again". /learn's reviews card says "N words to review".
  - Status: API done (`GET /v1/reviews/summary`, `GET /v1/lexemes/{id}/memory`; path `reviews_due` now per language). UI: `/review` hub (amber hero, Mixed/Listening, strength bars with text labels, Tomorrow/This week tiles, "Why now?" SVG chart with a text summary and data table), live Review nav badge. e2e compares every count with the API. Ticked by the owner 2026-11-23 (green CI on 40495f8).

**DoD M4:** finishing lessons creates cards; reviews come due and can be completed; memory strength is shown.

---

## M5 — Trust loop

- [x] **M5-01 Trust badges everywhere.** Lesson header, lexicon cards and the feedback sheet show Native-verified, Pending review or AI-generated. Tapping one opens an explainer and "Report a problem".
  - AC: every rendered item has a badge. Snapshot tests cover all three states.
  - Status: badge + explainer (modal sheet, Escape/focus return) in the lesson header, feedback sheet, lexicon cards and reviewer task card; inline-HTML snapshots of all three states. Ticked by the owner 2026-11-23 (green CI on 40495f8).
- [x] **M5-02 Roles.** `learner | reviewer | admin` in `user_roles` (one row per user and role; learner is implicit). A reviewer's languages and dialects live in `reviewer_languages` (one row per user, language and dialect). Admins can grant roles and reviewer languages from a CLI.
  - AC: reviewer endpoints return 403 for learners. Reviewers see only their languages.
  - Notes: `apps/api/tamka/auth/roles.py` (`require_reviewer`), admin CLI `python -m tamka.admin grant|revoke|list`. Tests: 403 for guests and plain users, language scoping on queue/detail/decision, dialect scoping, CLI. API-only task.
- [x] **M5-03 Review queue.** Per the Review artboard: the source, the proposed text, auto-check results (if any), a dialect select, an optional correction, reject reasons, and keys A / E / R / S. Two approvals are needed to verify, except for owner-seeded content, which needs one.
  - AC: after two approvals the item becomes verified and appears in lessons. A correction creates a new revision. A reject removes the item from lessons.
  - Status: API done (`apps/api/tamka/trust/`; loader opens/resolves tasks; one open task per item, migration 0006; owner-seeded = all lexemes sourced from the owner → 1 approval). Tests cover two approvals → served in lessons, edit → revision 2 + new task with the editor's approval, reject → never served, skip, 409s, and the loader not reverting a correction. Reviewer UI: `/reviewer` (role gate, queue, task card per item type, correction editor, A/E/R/S keys). Ticked by the owner 2026-11-23 (green CI on 40495f8).
- [x] **M5-04 Report a problem.** A sheet (per the Report artboard) creates a review task linked to the item. The learner gets an in-app note when it's resolved.
  - AC: a report shows up at the top of the reviewer queue. Three or more open reports on a verified item auto-flag it.
  - Status: API done (`POST /v1/reports`, `GET/POST /v1/notifications`). "Three or more" counts distinct reporters. UI: report sheet from the feedback sheet and the badge explainer (lessons and reviews), dismissible notes on /learn and /review. Ticked by the owner 2026-11-23 (green CI on 40495f8).
- [x] **M5-05 Lexicon page.** Search, language chips, a "Verified only" toggle, word cards with audio, tags (dialect, region) and badges.
  - AC: matches the Lexicon artboard (the Sheng drift panel is omitted in the MVP).
  - Status: `/lexicon` (works without JS: chips are links, GET form, `?cursor=` load more), signed audio with the synthetic label, tags and badges. Ticked by the owner 2026-11-23 (green CI on 40495f8).

**DoD M5:** a reviewer can turn pending content into verified content, and learners can report problems that land in the queue.
  - Met (2026-11-23): `e2e/trust.spec.ts` in CI. Two reviewer approvals put a pending sw unit 2 item into its lesson; a learner's report tops the queue, and once resolved the learner sees the note on /learn.

---

## M6 — Evals and the model-quality page

- [x] **M6-01 Eval set format.** `evals/sets/{lang_pair}/{task}.jsonl` with fields in `evals/README.md`. Sets are frozen: a SHA256 manifest is committed, and the loader refuses mismatches.
  - AC: the manifest check runs in CI.
  - Status: `ml/tamka_ml/evals/sets.py` (`load_sets`): files are `{lang_pair}/{split}[.vN].jsonl` with split `smoke | public-heldout | clean`; refuses a hash mismatch, a set missing from the manifest and a listed file that's gone, unless `--allow-unfrozen` (the run is then marked unfrozen). Lines are checked for required fields, NFC, known languages, a dialect for kln-*, unique ids and a licence in the register. CI: "Eval sets match their frozen manifest" in the ML job; tests in `ml/tests/test_eval_sets.py`. Tick after green CI.
- [x] **M6-02 Harness.** `ml/tamka_ml/evals/run.py` runs the configured systems over the sets and computes chrF++ (sacrebleu) and an exact-match rate. It writes `evals/results/{run_id}.json` and a markdown summary.
  - Systems: NLLB-200-distilled-600M zero-shot, an LLM few-shot with lexicon RAG (Anthropic API, model from env), and a dictionary-lookup baseline.
  - AC: runs locally on the sample sets in under 10 minutes on CPU (NLLB, with batching). Results are reproducible with the seed.
  - Status: harness `ml/tamka_ml/evals/run.py` + `ml/configs/eval.v1.yaml` (paths relative to the config, splits `[smoke]`). Writes `{run_id}.json` (git SHA and dirty flag, config SHA-256 and resolved systems, manifest SHA, frozen flag, hardware, timings, every output) and `{run_id}.md`; never overwrites. Metrics in `metrics.py`: chrF++ (sacrebleu CHRF word_order=2, 0 to 100, best of several refs), exact match (NFC, casefold, no punctuation; diacritics kept), seeded bootstrap 95% CI (1,000 samples). A pair a system can't translate is `status: unsupported` with no value, never 0. `dict-baseline` done (verified lexicon from content/, longest-match, pivot through English glosses for sw→kln-nandi); each row records `ref_in_lexicon`, and the summary flags lookups. On smoke, every reference is a lexicon entry, so dict-baseline scores 100: lookup, not skill. `nllb-600m-zs` done (`systems/nllb.py`, `nllb` extra; HF revision `f8d333a0…` pinned; beam 4, no sampling; sw-kln-nandi unsupported); it runs in the `Evals` workflow (dispatch; HF_HOME cached by revision), since PyTorch has no macOS x86_64 wheels. `llm-fewshot-rag` done (`systems/llm.py`, `llm` extra, anthropic 2.6.0): model from `LLM_MODEL` (recorded), prompt template `configs/prompts/llm-fewshot-rag.v1.txt` (SHA-256 recorded), 5 retrieved verified lexicon examples plus a glossary of the source words, effort low, no temperature (current models reject it), no refusal fallbacks (a fallback would score another model under this name; refusals are counted). Per-run cost cap $2 (`max_cost_usd`, `EVAL_MAX_COST_USD`): each uncached call's worst case is checked first, and a model without a price row is refused. Responses cached on disk by (model, template SHA, request). Refuses to run when `GITHUB_EVENT_NAME=pull_request`. Waiting for the owner's `ANTHROPIC_API_KEY` secret (and an `LLM_MODEL` repo variable) for its first run.
- [ ] **M6-03 Results in the database and on the web.** A loader imports the results JSON into `eval_runs` and `eval_results`. The web `/quality` page renders the leaderboard per the Quality artboard: chrF++, router pick, run id and date, known limits, methodology.
  - AC: the page shows the real numbers from the latest run. Brackets are only allowed for metrics not yet measured.
  - Also (owner, 2026-11-22): show the number of lead and regular reviewers per language (from `reviewer_languages.is_lead`; counts only, no names).
  - Status: API (migration 0008: `split` in the eval_results key, `status` unsupported with no value; `python -m tamka.evals.load ../../evals/results` imports runs once and refuses unfrozen ones; routes only from clean/public-heldout, never smoke or dict-baseline; `GET /v1/evals/latest`, `/v1/evals/runs/{id}`, `/v1/quality`). Web `/quality`: hero + run tag; the "Layout preview: values fill from the eval harness" banner stays until a clean split exists; KPI tiles (verified items and reported share are live; κ and auto-checks bracketed as not measured); leaderboard per split with the smoke label "Harness check, not a benchmark", 95% CIs, "Not supported" rows, a lookup footnote, adequacy bracketed; lead/regular reviewers per language; known limits and how we measure (code SHA, manifest, model revisions). CI imports `evals/results` before e2e (`e2e/quality.spec.ts`: API numbers on the page, axe light/dark). Waiting for the first committed run JSON to show real numbers.
- [x] **M6-04 CI job.** `workflow_dispatch` plus a nightly evals job on the small sets, which uploads results as an artifact and comments the change versus the last run on a PR when `ml/` changes.
  - AC: a PR that touches `ml/` gets a comment with the deltas.
  - Status: `.github/workflows/evals.yml`. Nightly (02:00 UTC, main) and workflow_dispatch: dict-baseline + NLLB, plus llm-fewshot-rag on the schedule when the `ANTHROPIC_API_KEY` secret and `LLM_MODEL` variable exist; results and the markdown summary are the `eval-results` artifact (90 days). Pull requests touching `ml/`, `evals/` or the workflow: dict-baseline + NLLB only, run on the PR head and on its base commit in the same job (same machine, same systems), then `python -m tamka_ml.evals.compare` posts or updates one comment with the chrF++/exact deltas (`<!-- tamka-evals -->`). The LLM never runs on pull_request (workflow and code guard). HF_HOME is cached by the pinned NLLB revision. AC met 2026-11-23: PR #3 (docstring in ml/) got the delta comment from github-actions (all Δ 0.0; dict-baseline en-ki "not supported" since the Gĩkũyũ audit).

**DoD M6:** a recruiter can open `/quality` and see real, reproducible numbers with a methodology.

---

## Owner product review (2026-11-23): before M7

Screenshots of /quality, /learn, /review and /lexicon. Done in this order, before M7 continues. All built; ticked by the owner on 2026-11-23 (with M6-01/02).

- [x] **R-01 Trust audit.** List every verified lexeme and item per language with `reviewed_by`. For Gĩkũyũ and Kiswahili, the owner says who verified them; anything not verified by a native speaker of that language goes back to `pending_review` through a reviewer-decision record, not by editing JSON.
- [x] **R-02 "Checked by N reviewer(s) · <language> speaker"** in the trust explainer and on lexicon cards (no names unless the reviewer opted in); /quality shows verified items and reviewer counts per language.
- [x] **R-03 /quality polish.** "Not measured yet" (muted) instead of bracket placeholders; one Router note when no route exists; a link back to the app in the header.
- [x] **R-04 Review hub states.** FSRS learning/relearning cards ("Still learning: practise again") are separate from review-state cards whose retrievability dropped ("fading"); header copy and counts follow; new/learning cards show the predicted curve (dashed) and the next interval; singular/plural copy fixed.
- [x] **R-05 /learn progress bug.** Find why /learn showed lesson 1 current, 0 XP and a 0-day streak while a word was due (completion not reaching path/stats, guest/user mix-up, or the dev backdate). e2e: after a lesson, its node is done, the next is current, XP > 0.
- [x] **R-06 Responsive.** Tab bar only below 768 px; visual e2e at 1440 and 390.
- [x] **R-07 Lexicon polish.** Hide default tags (standard, neutral); part of speech only in detail; "Synthetic voice" as a small label by the play button; exact word count; languages without content as a disabled "Soon" chip; Verified-only toggle only in dev.
- [x] **R-08 /learn.** The next unit as a locked preview; the Guidebook link back (units with `guidebook_md`).

## Owner direction (2026-11-23, third update): make the product real

The machine is built; now make the product real. **Depth over breadth:**

- **Kiswahili:** 300 verified words across 10 units.
- **Nandi:** 100 verified words, every one with native audio.
- **Paused:** Sheng, Kenyan English, production hosting, M8-02, M8-03, M8-05. (Sheng reviewers can still sign up, P7.)

Order: finish **M8-06**, then P1 → P7. Report to the owner after each step; CI green on main after every push.

- [ ] **P1 Ops.**
  - Nightly off-server backup of both the Postgres dump and the SeaweedFS audio bucket. The cheapest target is proposed to the owner first; any paid service needs the owner's yes.
  - A nightly automated export of review decisions to git.
  - docs/06 §8 no longer points at N-tasks that don't exist.
  - AC: a restore test from the off-server copy (DB + one audio object); a bot commit of the export appears on main after a nightly run.
- [x] **P2 Audio.**
  - ~~`tts.yml` targets staging (Kiswahili).~~ Dropped (owner, 2026-11-24): **Kiswahili is native-only.** Sauti TTS passed 2 of 23 clips in the owner's listening test, even clips Whisper scored CER 0.0 were "no" (docs/12 → Listening results), and MMS-TTS is non-commercial. No synthetic Kiswahili in lessons; the MMS code stays ("to be replaced"), its clips are `retired` and never served.
  - Word-level recording in the reviewer desk, plus a "Needs audio" queue (Nandi first).
  - Every upload is transcoded to Opus 24 kbps (Safari MP4 included).
  - **Nandi: Kakara drafts, reviewer-gated** (owner, 2026-11-24). Kakara's male voice passed 4 of 5 Nandi texts, so it voices verified Nandi words and items with no native recording as drafts; a Nandi reviewer's "Sounds right" in the desk makes one servable ("Synthetic voice" label), "Doesn't sound right" rejects it. Native always wins. These listen checks are stored as the human audio ratings (counted on /quality in P6).
  - The landing hero sample plays audio when a clip exists (native or approved synthetic, never a draft).
  - The owner is granted kln-nandi lead.
  - AC (updated 2026-11-24): a reviewer can record a word from the "Needs audio" queue and learners hear it (in the lesson items that say the word too); stored clips are Opus; a Kakara draft is never served until a Nandi reviewer approves it, and approvals/rejections are stored. ~~Verified Kiswahili items on staging have synthetic audio.~~
  - Built on branch `p2-audio`: migration `0016_p2_audio` (`audio_assets.lexeme_revision`, `audio_assets.listen_status`, `audio_ratings`, `voice_events.lexeme_id`; MMS clips retired); word recordings pinned to the lexeme revision; word fan-out at serve time (`tamka.voice.clips`); `POST /v1/reviewer/{tasks|items|lexemes}/{id}/recording` transcoded to Ogg Opus by ffmpeg (bounded: one at a time, one thread, 20 s, ≤ 15 s audio); `python -m tamka.admin transcode-clips`; `/reviewer/audio` ("Needs audio" with counts); listen checks (`POST /v1/reviewer/clips/{id}/listen`); `python -m tamka_ml.tts.kakara` and the `TTS Kakara` workflow (docs/11 → Kakara drafts on staging). The owner's ratings are in `research/voices/ratings/2026-11-24-owner.csv`.
  - Done 2026-11-24 (main CI 45348319647 and Deploy staging 45351687875 on acf9f01): word recording, the Needs audio queue (`/reviewer/audio`, Nandi first), every upload transcoded to Opus 24 kbps, Kakara male-voice drafts for Nandi behind a reviewer listen check (`tts-kakara.yml`), native > approved synthetic > none. Kiswahili is native-only (owner, after the stock-voice listening test: Sauti 2/23; MMS retired). Checked live on staging: all 23 Kiswahili and 5 Nandi words have native Opus recordings by the owner, and every lesson item that needs audio plays one. No Kakara drafts were needed yet. Open owner decisions: lead-only or two checks for Kakara drafts; synthetic clips on /quality before P6.
- [ ] **P3 Candidate-word queue.**
  - A CLI plus a workflow propose candidate lexemes per topic of the unit outline: greetings, introductions, numbers, market, food, family, directions, time, work, feelings.
  - Candidates are `pending_review` with provenance, at most 30 per batch per language, from a cheap model.
  - Reviewer reject reasons for words: made-up word, wrong meaning, wrong dialect, other-language leak, spelling.
  - Nandi candidates need a lead's approval.
  - AC: a batch lands as pending word tasks; `/quality` shows the per-language rejection rate with n and a 95% CI once n ≥ 50 ("Not measured yet" before).
  - Built on branch `p3-candidates`: `python -m tamka_ml.candidates --lang sw|kln-nandi --topic <outline topic> --max 30 [--dry-run]` (Claude Haiku 5.5 by default, `CANDIDATES_MODEL`; $0.10 / $0.50 per million tokens, checked on Anthropic's pricing page 2026-11-24; $0.50 cost cap per run; cached; never on pull_request; prompt `ml/configs/prompts/candidates.v1.txt`, config `ml/configs/candidates.v1.yaml`); strict JSON parsing and tagged filters (`malformed_draft`, `empty`, `too_long`, `bad_characters`, `same_as_gloss`, `duplicate`, `over_limit`); accepted words appended to `content/lexicon/<lang>.jsonl` as `pending_review` with `sources: ["ai-candidate"]` and a `provenance` (Nandi: `needs_lead`), run records in `ml/generated/candidates/`; migration `0017_lexeme_provenance` (`lexemes.provenance`); lead-only verification for `needs_lead` words; reviewer word reasons `made_up_word`, `wrong_meaning`, `other_language_leak` (with `wrong_dialect`, `spelling`) on every word card; `/quality` "AI-proposed words" (`candidate_rejection`: rate, n, 95% Wilson interval, reasons; "Not measured yet" below 50 decided); the **Candidates** workflow commits a batch to main and starts CI, and Deploy staging now also runs after a CI dispatched on main (docs/11 → Candidate words). Docs: 04, 05, 06 §4, 07, 11.
  - Owner decisions (2026-11-24): (1) a candidate word a reviewer corrected before verifying it counts as bad, like an edited generated draft: the `/quality` rate is "Rejected or corrected" = (rejected + corrected) ÷ decided, with rejected and corrected still shown separately (docs/05, docs/06 §4); (2) the model's confidence stays unfiltered for now; a threshold is added later, once calibrated against reviewer outcomes; (3) staging deploys after a successful CI dispatched on main by the bot workflows (Candidates, Export reviews) — approved (docs/11); (4) order: run the Kiswahili batches first; Nandi batches only after the owner has approved the Hollis Nandi words (better grounding).
- [ ] **P4 Sentences and units.**
  - Generator v2 fills the 10-unit outline from verified words.
  - `listen_type` items are added wherever audio exists.
  - AC: each Kiswahili unit has pending sentence items for review; no item uses an unverified word.
  - Built on branch `p4-units`: the unit builder `python -m tamka_ml.units plan|topics|build --lang sw|kln-nandi [--units 1-10] [--sentences] [--dry-run] [--max-cost 0.50] [--audio-from URL | --audio-ids FILE]` (config `ml/configs/units.v1.yaml`: the 10-topic outline, English titles, topic → unit number per language; Kiswahili keeps unit 1 greetings and unit 2 market, then numbers, introductions, food, family, directions, time, work, feelings; Nandi keeps unit 1 greetings). Each word's topic comes from the owner-editable `content/topics/<lang>.yaml` (pre-filled by `topics` with a deterministic English-gloss heuristic, no AI), else a P3 candidate's `provenance.topic`. **Template items** with no AI text (choose_meaning, choose_target, match_pairs, and listen_type only for words with a servable clip, read from staging's public `/v1/lexicon`), built only from verified words, 2–3 new words per lesson, distractors never homographs or same-gloss words, appended as new lessons (existing files keep every byte before them), `pending_review` with provenance `{source: "template", template, lexeme_ids, distractor_ids, run_id}`; a "Listening practice" lesson for taught words with a clip and no listen_type item. **Sentence drafts**: the M8-06 generator in sentence mode, one call per lesson of a unit with ≥ 6 verified words, scoped to that unit's words, under one cost cap for the whole build. Idempotent (only verified words no item teaches yet get lessons; lessons with sentence drafts are skipped). Run records `ml/generated/units/<run_id>.json`. The **Units** workflow (`units.yml`, manual only) commits to main and starts CI (docs/11 → Units). /learn: a unit or lesson without servable items isn't on the path (tested with a pending template unit, `apps/api/tests/test_units_p4.py`). Docs: 06 §4, 07, 11.
  - Owner decisions (2026-11-24): (1) **template items do not skip review** (owner: "no, everything still needs to be verified"): `--auto-verify-templates` stays off and is not offered in the Units workflow; every template item needs a reviewer's approval in `/reviewer` before learners see it; (3) a word corrected through the owner verification file verifies on staging but stays pending on a database loaded from scratch (its signature is for revision 2) until approved in `/reviewer`: accepted (owner: "yes"). ~~(2) the topic suggestions in `content/topics/*.yaml` (161 of 280 Nandi words, body parts, animals and nature, fit no outline topic and are `null`).~~ Decided 2026-11-24, below.
  - Done 2026-11-24 (owner: "put the correct topic for each in nandi and swahili"; "put it in new file for me to verify then it should appear on user learn, review and studio"; branch `nandi-verify-file`): **six new topics** after the ten (`body`, `animals`, `nature`, `home`, `describing`, `actions`; units 11–16 in both languages), and every Kiswahili and Nandi word has a topic chosen from its English gloss (no `null` left; wrong keyword guesses fixed, e.g. door → home, hill and mountain → nature, hunger → body, person and people → introductions; the 27 new Kiswahili greeting candidates → greetings). `topics` suggests the new topics (keywords, then adjective → describing, verb → actions). **Owner verification file** `content/verify/kln-nandi-words.yaml`: the 275 pending Hollis words grouped by topic, `verified: yes | no | reject` with optional `fix_text` / `fix_gloss`; `python -m tamka_ml.units verify` (run by the Units workflow before each build) signs `yes` words `reviewed_by: ["owner"]` with a `verification` record, rejects `reject` words, and writes the studio script `research/voices/studio/scripts/kln-nandi/20-verify-words.tsv` (the 274 Hollis word lines moved there from `10-owner-candidates.tsv`, same ids, so takes stay tied). The deploy's content load applies the decisions; the nightly export keeps them. docs/07 → Topics and → Owner verification file.
  - Owner decisions (2026-11-24), decided: (4) **sentence drafts are built a few units at a time**, under the **$0.50 cap per run** (the Units workflow's default `max_cost_usd`; a full 10-unit build would need ~$1.50–2, docs/06 §4 → Unit builder → Cost); (5) **the Kiswahili unit order stays as built**: u01 greetings, u02 market, u03 numbers, then introductions, food, family, directions, time, work, feelings (then units 11–16).
- [x] **P5 M7-06 Speak** (self-compare; record, play next to the native clip, nothing uploaded). AC as in M7-06.
  - Done 2026-11-24 (branch `p5-speak`, CI run 45410393599 green on c152c10): see M7-06 below. Lesson route 148.8 KB gz first-load JS (was 149.8).
  - Owner decision (2026-11-24; owner: "mostly native recordings, but to scale we shall have to use something other than just recorded once"): **Speak keeps working on approved synthetic clips**, labelled "(synthetic voice)"; native recordings come first wherever they exist (native > approved synthetic > none, as everywhere).
- [x] **P6 Measurement.**
  - Run and commit the `sw-kln` public-heldout eval.
  - A word-knowledge probe: ask the model the meaning of each verified word and score it against the gloss, never in the same run as drafting.
  - The format and loader for a 150-line Nandi clean set that the owner writes.
  - AC: /quality shows the public-heldout numbers and the probe score per language; the clean-set loader validates an owner-written file.
  - Built 2026-11-24 on branch `p6-measurement` (ticked once the owner had seen the real numbers, below):
    - **Public held-out run**: the harness takes `--splits`, `--sets` and a no-call `--dry-run` cost estimate; `llm-fewshot-rag` runs on smoke only by default (the nightly never pays for the 200 lines), and `kln` (Kalenjin, dialect not recorded) reads the verified Nandi lexicon in `dict-baseline` and the LLM, so sw→kln gets scores instead of "unsupported" everywhere (NLLB stays unsupported). Estimated LLM cost for the 200 lines: ~$0.77 on Opus 5.5 ($2 cap), ~$0.02 on Haiku 5.5. docs/06 §3 → Public held-out run.
    - **Word-knowledge probe** `python -m tamka_ml.evals.probe`: the English meaning of every verified sw and kln-nandi word, gloss never shown, "I don't know" allowed; deterministic scoring (`probe_score.py`: senses, word recall, correct / partial / wrong / abstained, the rule and an explanation per word; no LLM judge); Claude Haiku 5.5 through `CachedLlm` (cache, **$0.50 cap per run**, owner-approved 2026-11-24; never on pull_request; ~$0.003 for today's 28 words); optional owner labels (`ml/generated/labels/probe/`); its own run id `probe-…`, never in a drafting run. The record (`evals/results/probe-<id>.json`) also carries the P3 candidate runs: **Nandi greetings, 0 words proposed by claude-haiku-5-5** (run `2026-11-24T1316Z-e338e1`) vs **Kiswahili greetings, 27** (run `2026-11-24T1314Z-614ff1`). docs/06 §3 → Word-knowledge probe.
    - **Nandi clean set**: template `evals/templates/kln-nandi-clean.tsv` (one row per Nandi sentence with its Kiswahili and English, so one file gives `sw-kln-nandi/clean.jsonl` and `en-kln-nandi/clean.jsonl`), schema `evals/schema/clean-line.schema.json`, `python -m tamka_ml.evals.clean_set check|build|normalize` (every problem with line and column: NFC, required fields, topic, 2–25 words, 200 characters, charset, duplicates, already-public text in content/, the studio scripts or other sets, 150–300 lines unless `--draft`). Kept out of git under `evals/private/` until its first run. docs/06 §8.2 → Clean set format.
    - **/quality**: public held-out rows from their own newest runs with "Public data: models may have seen it"; "Does the AI know the words?" (per language n and the four verdict counts; shares with 95% Wilson intervals from n ≥ 20); the candidate runs. API: migration `0018_word_probe_runs`, `GET /v1/quality` → `public_heldout`, `word_probe`, `candidate_runs` (docs/05). Lesson route JS untouched.
    - **Measure** workflow (`measure.yml`, manual, dry run by default): either or both runs, committed to `evals/results/` on main, then CI and Deploy staging (docs/11 → Measure).
  - Owner decisions (P6, asked): (1) the eval model for the public held-out run: `LLM_MODEL` (Opus 5.5, ~$0.77) or Haiku 5.5 (~$0.02, the same model as the probe); (2) running the clean set in Actions needs the file there unpublished (e.g. a base64 repository secret), or the owner runs it locally with `--sets`; and whether to publish the set after its first run; (3) the probe's 20-word bar for shares (Nandi has 5 verified words today, so it shows counts only); (4) human audio ratings on /quality (P2 note) wait for the first Kakara listen checks (none yet).
  - Owner decisions (2026-11-24), decided (the owner's answers verbatim, then what was done):
    1. "no": the public held-out run is **not** repeated on Opus 5.5; the Haiku 5.5 results stay (run `2026-11-24T154352Z-3f3a452`: chrF++ `llm-fewshot-rag` 13.6, 95% CI 12.9–14.3; `dict-baseline` 11.3; NLLB unsupported).
    2. "yes to all, should be on git and published": the owner-written Nandi clean set stays private (out of git, `evals/private/`) **until its first run**, then is committed and published (the repository is public). Built on branch `p6-followups`: `python -m tamka_ml.evals.clean_set publish <private sets dir>` refuses unless a frozen run in `evals/results/*.json` scored the set (same name and SHA-256), then copies it byte for byte into `evals/sets/` (manifest updated, `{pair}/clean.published.json` with `published_after_run`, `NOTICE.md`). Once published it is **seen data**: the harness refuses to score it as `clean` again, and each later measurement round needs a fresh owner-written set (`build --set-version 2`). The first run is run locally with `--sets` (the Actions path through a repository secret is not built). docs/06 §8.2 → Clean set format, steps 5–6.
    3. "no, 20 words is minimal, we will need like 100 as we continue. 20 is okay for now only": the bar stays at 20 for now; it is one constant (`MIN_PROBED` in `apps/api/tamka/evals/probe.py`, sent as `min_n`) with the target beside it (`TARGET_PROBED` = 100, sent as `target_n`), and /quality reads both: "for now: we will raise this to 100 as more words are verified". docs/06 §3 → Word-knowledge probe, docs/05.
    4. "yes, this is the right style/order": human audio ratings on /quality wait until reviewers have done listen checks (no code now).
  - Done 2026-11-24 (Measure run 45428742278; main CI on 6bb92e6): the owner answered every P6 decision and said "proceed to P7". AC met: /quality shows the public held-out numbers (above) and the probe per language (`probe-2026-11-24T1555Z-49e0e8`: Kiswahili 23 words, 22 correct and 1 partial; Nandi 5 words, 1 wrong and 4 "I don't know", counts only below the 20-word bar), and the clean-set loader validates an owner-written file (`clean_set check`, tested with placeholder rows). The Nandi clean set itself is the owner's to write; its first run is the headline once it exists.
- [ ] **P7 Reviewer sign-up** for sw, kln-nandi and sheng via `/reviewers/join`.
  - Built 2026-11-24 on branch `p7-reviewer-signup` (not ticked: the owner ticks P7 after trying it on staging). From "I want to help" to reviewing in `/reviewer` without a terminal:
    - **Entry points:** "Speak Kiswahili / Nandi / Sheng? Help review it" → `/reviewers/join?lang=…` on the landing page (reviewer card), /learn (a "Help check <language>" card for a returning learner of sw or Nandi), word pages, `/quality` (under the reviewer counts) and the reviewer gate. Sheng is selectable (it's in `languages` as coming soon; the API accepts any language there). Lesson route untouched.
    - **Form:** how well they speak it (native / fluent; "Still learning" is thanked and nothing is sent), an optional dialect or area (≤ 80; the area for Nandi, the city or estate for Sheng), "I can record audio", the optional note, consent. No name or phone. A honeypot field; rate limit 5 a day per learner, per IP and (new) per email (`REVIEWER_INTEREST_PER_DAY`). Migration `0019_reviewer_signup` (`reviewer_interest.proficiency`, `.dialect`, `.can_record`; `role_events`).
    - **Emails** (Resend, fail soft): the applicant gets "Thanks for offering to review <language>" (no links); `REVIEWER_SIGNUP_NOTIFY` gets "New reviewer sign-up for <language>" (no applicant email in the subject) with a link to the page; Invite sends a 72-hour sign-in link that opens `/reviewer?welcome=1`; Decline optionally sends a polite no.
    - **`/reviewer/applications`** (admins: every language, whole emails; leads: their languages, masked emails), linked from the reviewer desk: Invite (creates or finds the account, grants `reviewer`; admins may grant `lead`), Decline…, and each reviewer's "N of M approvals later rejected or corrected" (agreement figure; verification rules unchanged). API: `GET /v1/reviewer/applications`, `POST …/{id}/invite`, `POST …/{id}/decline` (docs/05 → Reviewer applications). Every invite, decline, grant and revoke (app or CLI) goes to the append-only `role_events`, without email addresses. A sign-up is deleted once invited (email sent) or declined (docs/09).
    - **Welcome:** the invitation link signs the person in and opens `/reviewer` with "Welcome to the reviewer desk" (approve / correct / reject / skip, A/E/R/S, "Never approve something you're unsure of").
    - Tests: `apps/api/tests/test_reviewer_interest.py`, `test_reviewer_applications.py`, `test_reviewer_emails.py`; web `test/reviewers.test.tsx`, `test/reviewer/applications.test.tsx`, `test/auth.test.tsx`; e2e `e2e/reviewer-signup.spec.ts` (sign up for Sheng → owner notice → a Sheng lead invites → the email link → welcome; a Nandi lead declines), axe light and dark on the page with data; screenshots `reviewers-join-*`, `reviewer-applications-*`, `reviewer-welcome-*`. Docs: 04, 05, 09, 11 (→ Reviewer sign-ups (P7)), `.env.example`, `deploy/staging/init-env.sh`.
  - Owner decisions (P7, open): (1) **leads see applicants' emails masked** (`wa•••@example.com`) and admins in full; leads don't need the address because Invite emails the person (say if leads should see it); (2) **invitation links last 72 hours** (sign-in links: 15 minutes); after that the person signs in at `/save` with the same email; (3) **an applicant is thanked only once per language** (sending the form again updates the row but emails nobody), and the owner notice goes to `REVIEWER_SIGNUP_NOTIFY` only, not to the language's leads automatically (add their addresses there); (4) invited reviewers get dialect `standard`; the applicant's free-text area is shown to the lead but not stored on the grant (a lead or the CLI can add a dialect later); (5) the agreement figure counts an approval as overturned when someone else later rejected or corrected the same item or word at the same revision; it shows a percentage from 10 approvals and isn't used by any rule.

**Defaults for open decisions (owner, 2026-11-23):**

| Decision | Default |
| --- | --- |
| Idempotency key on `POST /attempts` | yes |
| Clear offline caches and the queue on sign-out | yes |
| Edited drafts count as "bad" for calibration | yes |
| The "vitunguu" back-translation rejection | label it a false rejection |
| Suggester can't review their own word | keep, except a lead |
| A corrected word spelling re-sends its items for review | yes |
| A clip after its item's text changes | stays hidden until re-confirmed |
| Second-person check on reviewer clips | not yet |
| M7-01 | tick only after the owner's screen-reader pass |
| M6-01, M6-02, R-01…R-08 | ticked |

Implemented (branch `decisions-trust-audio`): a lead may approve their own suggested word (docs/05 → Words); a word spelling correction sends its verified items back to review with a `revision` task and a "word spelling changed: <old> → <new>" entry in their history (docs/05 → Words gate their items); reviewer clips are pinned to an item revision (migration `0014_clip_revision`) and a stale clip is hidden until the recorder or a lead confirms it (`POST /reviewer/recordings/{id}/confirm`, `recording_confirmed`); edited drafts count as bad from the moment of the edit (docs/06 §4); the "vitunguu" rejection is labelled a false rejection (`ml/generated/labels/2026-11-23-owner.jsonl`).

---

## M7 — Hardening and launch

Order (owner, 2026-11-23, second update; M7-02 and M8-01 are done):

1. **M7-04 Deploy, staging first** (moved up so external reviewers can start).
2. **M7-07 Lexeme review in the reviewer desk.**
3. **M7-08 Reviewer audio recording.**
4. **M8-06 Generator v2** (short sentences, tagged rejection reasons).
5. Then M7-01, M7-03, M7-05, M7-06.

Each lettered step ends with CI green on main and a report to the owner.

- [ ] **M7-01 Accessibility audit.** Axe in e2e on every page. Manual screen-reader pass (VoiceOver, TalkBack) of the lesson flow. Focus order. Reduced motion.
  - AC: 0 critical or serious violations. A checklist is recorded in `docs/10-TESTING-QA.md`.
- [x] **M7-02 Performance.** Lesson route JS ≤ 150 KB gzipped. Audio preloaded per item. Images optimised. Service worker caches the current lesson for offline use.
  - AC: Lighthouse mobile ≥ 90. Offline e2e can finish a cached lesson.
  - Note (owner, 2026-11-22): for offline, port grading to TypeScript with a shared test table (one JSON table run by both pytest and Vitest), grade provisionally on the client, and re-grade every queued attempt on the server when it syncs (CLAUDE.md rule 8).
  - Done 2026-11-23 (main CI run 45152401188 on 1e1791e): lesson route **149.6 KB** gz first-load JS (budget 150; React + Next ≈ 132 KB of it), Lighthouse mobile **90** on the lesson and 100 on `/`, `e2e/offline.spec.ts` green (finish a cached lesson offline; on reconnect the server re-grades every queued attempt and completes the lesson), audio preloaded per item (current + next, skipped with Save-Data), no raster images (inline SVG only). Offline code is loaded on demand; the service worker registers from an inline script. Not covered by e2e: reloading a cached lesson offline (manual production-build check in docs/10). Open decisions for the owner: clear the lesson caches and the queue on sign-out (shared devices); a visible "Available offline" mark in the player (today only `data-offline-ready`); an idempotency key on `POST /attempts` so a retried sync can't log an answer twice.
- [ ] **M7-03 Observability.** Error tracking (Sentry or similar, free tier), request metrics, and privacy-safe product analytics events (`lesson_started`, `lesson_completed`, `answer_checked`, `review_completed`, `report_sent`).
  - AC: events have no PII. A dashboard query for lesson completion rate exists.
- [ ] **M7-04 Deploy.** Staging and production per `docs/11-DEPLOYMENT.md`. Migrations run in the deploy job. Seeded content loads.
  - AC: the production URL serves the landing page, and a guest can finish a lesson.
  - Staging first (owner, 2026-11-23): web + API + DB + storage, `SERVE_PENDING_CONTENT=false`, reviewer sign-in working, and the admin grant command documented, so external reviewers can start. Production follows.
  - Staging done 2026-11-23: https://tamka.nicanor.xyz (Deploy staging run 45257387026 on fff4b1d). One Hetzner server shared with other apps, so Tamka runs in shared-proxy mode behind the existing Caddy (docs/11 step 3a, ADR 0005); Resend email; `SERVE_PENDING_CONTENT=false` checked live (the generated drafts aren't served to learners); owner granted admin and Kiswahili lead. Left open until production is up.
- [x] **M7-07 Lexeme review in the reviewer desk** (owner, 2026-11-23). Approve, edit or reject lexemes in the app with the same two-approval and lead rules as items, plus "Suggest a word" (per the artboard), which creates `pending_review` lexemes.
  - AC: a lexeme task can be approved, edited (new revision, back to pending) or rejected in `/reviewer`; two approvals or one lead approval verify it; a suggested word appears as a pending lexeme task and never reaches learners until verified.
  - Done 2026-11-23 (main CI run 45176471671 on e8c1c30; DB tests, migration 0012 and e2e green): lexeme tasks (`lexeme`, `new_lexeme`; migration 0012: `lexeme_revisions`, `lexemes.suggested_by`, one open task per lexeme) decided with the item rules; the loader opens a task per pending lexeme and keeps reviewer corrections; `POST /v1/reviewer/lexemes` (reviewers only) and `/reviewer/suggest`; word card and a Items/Words filter in `/reviewer`; items are served only when all their words are verified; export round-trips corrected and suggested words. DB tests and e2e run in CI only. Owner decisions pending: see the M7-07 report (suggester can't review their own word; reviewers-only suggestions; items keep their text after a word correction).
- [x] **M7-08 Reviewer audio recording** (owner, 2026-11-23). A record button on the reviewer task card, with one-time consent per the "Donate your voice" artboard: 18+, training use required, open dataset and credit optional. Uploads are `source=native`, with per-recording delete. Native audio takes priority over synthetic.
  - AC: no upload without recorded consent; a reviewer can record, replay, upload and delete their recording; learners hear the native clip instead of TTS once one exists for the item; consent and deletion are logged.
  - Done 2026-11-23 (main CI run 45209349309 on a11ede8; DB tests, migration 0013, e2e with Chromium's fake microphone and real SeaweedFS green): one-time voice consent (`voice_consents`, append-only; 18+ and training required, open dataset and credit optional, nothing pre-ticked), `voice_events` audit log (consent given/withdrawn, recording uploaded/deleted; no audio), `POST /v1/reviewer/tasks/{id}/recording` (raw body, webm/ogg/mp4 by magic bytes, ≤ 512 KB, 200/day, one per reviewer per item, `source=native`, speaker only with credit), `DELETE /v1/reviewer/recordings/{id}`, withdrawal deletes every file and row. Recorder on the item card (lazy; lesson route still 149.5 KB). Learners get the native clip, and TTS again after a delete. Owner decisions pending: see the M7-08 report (second-person check on clips, stale clips after a text change, limits, Safari mp4 vs Opus, open dataset use, account deletion, word recordings).
- [ ] **M7-05 Portfolio polish.** README with an architecture diagram, a 90-second demo GIF or video, a link to `/quality`, and model cards for anything fine-tuned.
  - AC: the README renders well on GitHub, and the links work.
- [x] **M7-06 Speak (self-compare)** (was M8-04; pulled into the MVP by the owner, 2026-11-23: Tamka is voice-first). Record in the browser, play the recording back next to the native audio. Nothing is uploaded or stored (CLAUDE.md rule 5).
  - AC: on a listening or speaking item, a learner can record, stop, play their take and the native clip; no network request carries audio (e2e checks it); works with keyboard only; microphone denied shows a clear message.
  - Done 2026-11-24 (branch CI run 45410393599 on c152c10; 235/235 e2e green): a "Speak" button on choose_meaning and listen_type items that have a clip opens "Say it yourself" (`app/lesson/[id]/SpeakPanel.tsx`): the orb records (10 s auto-stop), Stop releases the mic at once, then "Play your take" next to "Play the native clip" ("Play the clip (synthetic voice)" for an approved synthetic clip). The take is a Blob behind an object URL in memory, revoked on re-record or the next item; nothing goes to storage, no attempt is sent, grading is unchanged. Privacy line on the panel: "Your recording stays on this device. Tamka never uploads or keeps it." Mic blocked: a "Microphone is blocked" alert and the lesson goes on; no MediaRecorder: no Speak button. The recording core is shared with the reviewer recorder (`lib/voice/recorder.ts`: state machine and `useRecorder`; reviewer upload unchanged). The recorder's code loads on the first tap. To make room in the budget, the lesson route's `next/dynamic` uses (quit dialog, review done, trust and report sheets) became `lazyComponent` (`lib/lazy.tsx`, React.lazy + Suspense): lesson route **148.8 KB** gz first-load JS, down from 149.8. Tests: `test/voice/recorder.test.ts`, `test/lesson/speak.test.tsx`, `e2e/speak.spec.ts` (a sw reviewer records `sw.u01.l02.i01` as setup; the learner part checks every request for audio), screenshots `lesson-speak-*`. Docs: 08, 09 (data inventory), 10, `design/SCREENS.md`.
  - Owner decisions: (1) Speak also shows on items whose clip is an approved synthetic voice (labelled as such). **Decided 2026-11-24**: keep it ("mostly native recordings, but to scale we shall have to use something other than just recorded once"); native first (P5 above). (2) There's no `speak_compare` item type in the player yet (Speak is an extra on existing items); authoring dedicated "Say it" items is still v2.

**DoD MVP:** everything above is ticked. The four PRD journeys work in production. CI is green. `/quality` shows a real run.

---

## M8 — MVP+ (only after the MVP DoD)

- [x] **M8-01 Generation CLI** (pulled forward: right after M7-01/02, owner 2026-11-23)**:** RAG → draft (LLM or NLLB) → auto-checks (lexicon coverage, back-translation chrF++, confidence) → `pending_review` items with stored provenance (model, prompt hash, retrieved ids, scores).
  - Done 2026-11-23 (calibration green in main CI run 45164369987): `python -m tamka_ml.generate` (choose_meaning, choose_target) and the workflow_dispatch-only `Generate` workflow; lexical retrieval of verified entries and items, LLM drafts through the shared cost cap and cache, checks (a)–(d) plus grounding and novelty, `pending_review` items with item `provenance` (the loader stores it, origin `ai_generated`, export keeps it), every draft in `ml/generated/<run_id>.jsonl`. First real run (Generate run 45161379850, $0.03): 4 of 5 Kiswahili drafts for `sw.u02.l02` accepted and committed as pending; 1 rejected by back-translation (NLLB read *vitunguu* as "garlic"). See docs/06 §4.
  - Owner decisions (2026-11-23): **embeddings: no for now**; revisit at ≥ 500 verified lexemes and licence-check `multilingual-e5-small` then. **Nandi:** drafts go to review with back-translation recorded as "unavailable" (not passed) and need a lead reviewer's approval; the reviewer card says "Back-translation: unavailable for Nandi". **Thresholds:** a calibration report (`ml/tamka_ml/generate/calibrate.py`) once ≥ 50 drafts are reviewed, which also feeds "Caught by auto-checks" on `/quality`.
- [ ] **M8-02 Progress page** (per the Progress artboard).
- [ ] **M8-03 Settings** (daily goal, strict tildes, playback speed, theme, reduce motion, export and delete data).
- ~~M8-04 Speak (self-compare)~~ moved into the MVP as **M7-06** (owner, 2026-11-23).
- [x] **M8-06 Generator v2** (owner, 2026-11-23; before M7-01/03/05/06). Short sentence items: choose_meaning and choose_target with 2–5-word sentences built only from verified lexemes. Each rejection reason is tagged, and an "agreement/grammar" reason category that only reviewers can assign, so `/quality` can show what the auto-checks miss.
  - AC: sentence drafts pass the same checks plus a length check; every auto-rejection carries a reason tag; reviewers can reject with "agreement/grammar"; `/quality` shows reviewer-only reasons on drafts that passed the auto-checks.
  - Done 2026-11-23 (main CI run 45270351796 on 1548b82): `--mode sentence` with `ml/configs/generate.v2.yaml` (2–5 words; every token must split into whole verified entries, exact NFC/casefold match, no morphology), tagged auto-rejections (`checks.RejectionTag`, 13 tags, docs/06 §4), reviewer-only `agreement_grammar` (learner reports get 400), /quality "What the auto-checks miss" (null until ≥ 50 reviewed drafts). No LLM call made. Owner decisions pending: exact token matching vs adding verified word forms; length bounds; sentence distractors; agreement/grammar on multi-word lexemes; calibration report version.
- [ ] **M8-05 Phone number + SMS code sign-in** behind a provider interface (Africa's Talking or Twilio).

## After that (v2): see `docs/01-PRD.md` §4 and `docs/06-ML-AND-EVALS.md` §6.
