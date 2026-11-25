# 04 — Data model

The reference DDL is in `db/schema.sql`. The Alembic migrations in `apps/api` must implement it; update both together.

## Entity map

```
languages 1─* units 1─* lessons 1─* items *─* lexemes 1─* audio_assets
                                        │               ├─* lexeme_revisions (history, migration 0012)
                                        │               └─* review_tasks (kind lexeme | new_lexeme)
                                        ├─* item_revisions (immutable content history)
                                        │            │
                                        │            └─* cards (per learner) 1─* review_logs
                                        ├─* attempts (append-only event log, per learner; idempotency_key unique per learner, migration 0014)
                                        ├─* review_tasks 1─* review_decisions (reviewers)
                                        └─* reports (learners) ─► review_tasks

users 1─* user_roles (reviewer | admin; learner is implicit)
users 1─* reviewer_languages (lang, dialect)
guests ─(merge)─► users                    # settings too (guests.settings, M8-03, migration 0020)
users (deleted_at set) = a tombstone: what a deleted account leaves behind, anonymous (M8-03)
account_deletions (subject_sha256, recordings_deleted, created_at)   # append-only, no personal data
reviewer_interest (email, lang, note?, proficiency?, dialect?, can_record) ─► languages   # sign-ups to review; personal data, docs/09 (migrations 0010, 0019)
role_events (append-only: invited | declined | granted | revoked; role, lang, user_id?, actor_id?, emailed)   # P7, migration 0019; no email address
users 1─* voice_consents 1─* audio_assets (recorded_by, consent_id)   # reviewer recordings, M7-08 (migration 0013)
users 1─* voice_events (append-only: consent_given | consent_withdrawn | recording_uploaded | recording_deleted | recording_confirmed)
users 1─* audio_ratings (append-only listen checks of synthetic clips, P2; asset_id without FK: a rating outlives its clip)
eval_runs 1─* eval_results ;  model_routes (lang, task → system_id)
word_probe_runs (P6, migration 0018: imported word-knowledge probe records, the whole record as jsonb; immutable per id)
analytics_events (M7-03, migration 0021: product events, pseudonymous actor_key, no FK and no person; append-only but for the retention purge)
error_events (M7-03, migration 0021: caught API and browser errors, scrubbed, grouped by fingerprint; 30 days)
# eval_results: one metric per (run, system, pair, split, task); status 'unsupported' has no value (never 0) — migration 0008
```

**Learner identity:** progress tables hold either `user_id` or `guest_id` (a CHECK constraint requires exactly one). Where a table holds one row per learner (`cards` per lexeme, `enrolments` per language, `attempts` per `idempotency_key`), uniqueness uses two partial unique indexes, one per id column, because a plain `UNIQUE` treats NULLs as distinct. On sign-up, a merge transaction moves guest rows to the user:

- attempts, cards, enrolments and lesson_completions are re-owned (an attempt keeps its `idempotency_key`, so a retry from the same device after signing in is still a replay; keys are random UUIDs, so a guest key colliding with one of the user's doesn't happen in practice);
- duplicate cards are resolved by keeping the one with the later `last_review`;
- duplicate enrolments (same language) keep the user's existing row;
- settings (M8-03): the guest's keys fill in the ones the user hasn't set; the user's own win;
- then `guests.merged_into` is set.

## Settings (M8-03, migration `0020_account_data`)

`users.settings` and `guests.settings` (jsonb, default `{}`) hold only what the learner changed: `strict_tildes`, `show_translations`, `informal_sheng`, `native_audio_only`, `playback_rate`, `theme`, `reduce_motion`, `main_lang`. `tamka.account.settings` fills in the defaults and ignores unknown keys or values that no longer validate. The daily goal is not a setting: it is `enrolments.daily_min` (the settings page sets it on every enrolment). docs/05 → Settings.

## Account deletion (M8-03, migration `0020_account_data`)

A deleted account becomes a **tombstone**: a new `users` row with `email` NULL and `deleted_at` set (`users_tombstone_check`: `deleted_at IS NULL OR email IS NULL`). In one transaction (`tamka.account.erase`):

- **moved to the tombstone** (kept, anonymous): `attempts`, `cards` (and through them `review_logs`), `lesson_completions`, `review_sessions`, `reports`, `review_decisions.reviewer_id`, `lexemes.suggested_by`, `voice_consents`, `voice_events`, `audio_ratings`, `role_events.user_id` and `.actor_id`; `reviewed_by` tags `user:<id>` on `items` and `lexemes` are rewritten to the tombstone's id. One tombstone per account, so per-reviewer uniqueness (`review_decisions (task_id, reviewer_id)`) and approval counts stay right;
- **deleted**: reviewer recordings (objects and `audio_assets` rows, through the voice withdrawal), `enrolments`, `user_roles`, `reviewer_languages`, `magic_links` (by email and by merged guest), `reviewer_interest` (by email), the `guests` merged into the account, and the `users` row;
- **recorded**: an `account_deletions` row: `subject_sha256` = SHA-256 of `tamka-account:<old id>`, `recordings_deleted`, `created_at`. Append-only.

The append-only guards (`forbid_mutation()` on attempts, `voice_consents_guard()`, `forbid_any_mutation()` on voice_events, audio_ratings, role_events and account_deletions) allow exactly one extra change: inside a transaction that ran `SET LOCAL tamka.erasing = 'on'`, a row's person column (`user_id`, or `actor_id` on role_events) may move to a user for which `is_account_tombstone(id)` is true, with every other column unchanged. Everything else still raises "… is append-only". Sessions follow: `resolve_learner` treats a missing user or a tombstone as no session, and a guest merged into one as none either.

## Roles

- `user_roles(user_id, role)`, PK `(user_id, role)`: at most one row per role per user. Every user is a learner; rows are stored for `reviewer` and `admin` (a `learner` row is allowed but not required).
- `reviewer_languages(user_id, lang, dialect, is_lead)`, PK `(user_id, lang, dialect)`, `dialect NOT NULL DEFAULT 'standard'`, `is_lead NOT NULL DEFAULT false`: the languages and dialects a reviewer may review. A lead's approval counts as two for that language (migration 0007). A reviewer can hold several (e.g. `kln-nandi/nandi` and `sw/standard`). Rows are only meaningful while the user holds the `reviewer` role; the app enforces this when granting and revoking.
- The reviewer queue filters tasks by `lang` in the reviewer's `reviewer_languages`; the dialect is shown and preselected on decisions.
- Roles are granted with the admin CLI (`python -m tamka.admin grant …`), since P7 by inviting a sign-up on `/reviewer/applications` (an admin, or a lead for that language; only admins invite leads), and since A-01 in the admin console (`/admin/people`, admins only). All three use `tamka.auth.grants`, which also keeps at least one admin (the last admin can't be removed) and stops an admin removing their own admin role in the console.
- `role_events` (P7, migration `0019_reviewer_signup`): an append-only audit (row and truncate triggers, `forbid_any_mutation()`, like `voice_events`) of `invited`, `declined`, `granted` and `revoked`, with `role` (`reviewer | lead | admin`), `lang` (NULL for admin, or a revoke of every language), `user_id` (the person; NULL for a declined applicant, who has no account), `actor_id` (who did it: the inviting lead or admin, the admin in the console; NULL = the admin CLI), `emailed` (the invitation or decline email went out) and `created_at`. No email address: the person's address lives only in `users` (and, until handled, `reviewer_interest`). Account deletion (M8-03) moves its `user_id` and `actor_id` to the tombstone, like `voice_events`, and logs a `revoked` event for each role the account held.

## Reviewer interest

`reviewer_interest(id, email citext, lang → languages, note?, created_at, contacted_at?, proficiency?, dialect?, can_record)`, one row per `(email, lang)` (migration 0010; P7 added `proficiency` (`native | fluent`, CHECK; NULL on rows from before P7, required by the API since), `dialect` (free text, at most 80 characters, CHECK: the area for Nandi, the city or estate for Sheng) and `can_record` (boolean, default false) in migration `0019_reviewer_signup`). Personal data: docs/09 → Reviewer interest.

## IDs

Content ids are human-readable and stable, so content JSON can reference them:

- `units.id` = `{lang}.u{NN}`, e.g. `ki.u02`
- `lessons.id` = `{unit}.l{NN}`, e.g. `ki.u02.l03`
- `items.id` = `{lesson}.i{NN}`
- `lexemes.id` = `{lang}.{slug}`, where the slug is ASCII snake_case of the text, e.g. `ki.ni_wega`, `kln-nandi.chamgei`

Changing the text of an existing item or lexeme bumps `revision` and resets `trust` to `pending_review` (unless the change is signed by a reviewer; see `docs/07-CONTENT-GUIDE.md` → Loading). Change detection uses `content_hash` (sha256 of the authored fields). Every item revision is snapshotted in `item_revisions`, every lexeme revision in `lexeme_revisions` (text, glosses, pos, dialect, register, notes, content_hash; PK `(lexeme_id, revision)`, migration 0012, backfilled with each lexeme's current revision). `reviewed_by` holds the reviewer ids that signed the current revision. `items.audio_status` is `not_needed | missing | ready`, maintained by the audio pipeline (M1-03).

**Lexeme review (M7-07, migration 0012).** `review_tasks.kind` adds `lexeme` (a pending lexeme from content/, or a reviewer's corrected revision) and `new_lexeme` (a word suggested in the reviewer desk); a lexeme task has `lexeme_id` set and `item_id` null, and a partial unique index keeps at most one open task per lexeme (as for items). For lexeme tasks, `review_decisions.item_revision` holds the *lexeme's* revision (the column is "the revision of the task's target"). `lexemes.suggested_by` (uuid, `REFERENCES users ON DELETE SET NULL`) records who suggested a word in the app: that reviewer doesn't decide its tasks, unless they're a lead for its language (owner decision 2026-11-23). Suggested words get `sources = {contributor}` and an id per the convention above (slug of the folded text, `_2`, `_3`, … on a collision; `word` when the text has no ASCII letters).

**Candidate words (P3, migration `0017_lexeme_provenance`).** `lexemes.provenance` (jsonb, default `{}`) holds where an AI-proposed word came from: `{source: "ai-candidate", system_id, model, model_revision?, prompt_template_sha256, topic, run_id, confidence, created, needs_lead?}`, loaded from the lexicon line's `provenance` and written back by the export. Like `items.provenance` it is not part of `content_hash` (changing it never bumps the revision or resets trust). Such words list `ai-candidate` in `sources` (origin `ai_generated`), and `needs_lead: true` (Nandi candidates) means only an approval by a lead for the language verifies the word.

The migrations live in `apps/api/alembic/versions/`; `tests/test_migrations.py` asserts the migrated database matches the SQLAlchemy models (`tamka/models.py`).

## Language codes

| Code | Display name | Status (MVP) | Colour token | Notes |
| --- | --- | --- | --- | --- |
| `sw` | Kiswahili | core | `lang-swahili` | Kenyan usage |
| `ki` | Gĩkũyũ | core | `lang-kikuyu` | ISO 639-1 `ki` / 639-3 `kik` |
| `kln-nandi` | Nandi | beta | `lang-nandi` | Kalenjin macrolanguage `kln`; Nandi `niq`. Always tag `dialect` |
| `sheng` | Sheng | coming_soon | `lang-sheng` | No ISO code (proposal rejected in 2017) |
| `en-KE` | Kenyan English | coming_soon | `lang-english` | |

## The JSON shape of `items.prompt` and `items.answer` per exercise type

| type | prompt | answer |
| --- | --- | --- |
| `choose_meaning` | `{ "text": "Nĩ wega", "audio": true }` | `{ "options": ["Good morning","Thank you","How much?","Goodbye"], "correct": 1 }` |
| `choose_target` | `{ "text_en": "Are you well?" }` | `{ "options": ["Nĩ wega","Wĩ mwega?","Tigwo na wega"], "correct": 1 }` |
| `listen_type` | `{ "audio": true, "hint_en": "Are you well?" }` | `{ "accepted": ["Wĩ mwega?"], "strict_diacritics": false }` |
| `match_pairs` | `{ "instruction": "Match the pairs" }` | `{ "pairs": [["ĩmwe","one"],["igĩrĩ","two"],["ithatũ","three"],["inya","four"]] }` |
| `speak_compare` (M8) | `{ "text": "Habari ya asubuhi", "audio": true }` | `{}` (self-assessed; nothing is graded server-side) |

The content JSON format, which is the authoring source, is defined in `docs/07-CONTENT-GUIDE.md` and `content/schema/course.schema.json`. The loader maps it onto these tables.

## Derived values

- **Memory strength** = FSRS retrievability `R(t)` at the request time:
  - Strong ≥ 0.85;
  - Fading 0.60–0.85;
  - Weak < 0.60.
- **Streak:** consecutive local days (user timezone) with at least one completed lesson (`lesson_completions`) or review session (`review_sessions`) (owner decision 2026-11-23).
- **Daily goal:** today's lesson and review minutes (`duration_ms`) against `enrolments.daily_min`; shown as a ring on /learn, separate from the streak.
- **Cards:** written when a lesson is completed, one review per lexeme of the run rated by its first attempt; review answers update them one by one. Attempts are logged either way (append-only).
- **XP:** see M3-05 in the MVP plan.
- **Progress (M8-02, `/progress`):** derived only, no table of its own (docs/05 → Progress). Calendar days and the week are local days; a day is *practised* like a streak day and *goal met* when its minutes reach the daily goal. Words learned = the learner's cards with a servable word; "new this month" = cards whose first `review_logs` row is this month. Skills come from `attempts` by item type (reading, recall, listening, spelling, matching).

## Retention and deletion

- Attempts and review logs are kept for as long as the account exists; on deletion they move to the account's tombstone (anonymous; see *Account deletion* above and `docs/09-DATA-ETHICS-PRIVACY.md`).
- Magic-link tokens are purged 24 h after they expire.
- `reviewer_interest` rows are deleted once the person has been invited (the invitation email went out) or declined on `/reviewer/applications` (P7), or on request (`python -m tamka.admin interest-delete <email>`; docs/09 → Reviewer interest). What stays is the `role_events` row (no email) and, for an invited person, their account.
- No learner audio is stored in the MVP.
- Product analytics (`analytics_events`, M7-03, migration `0021_observability`): 400 days, caught errors (`error_events`) 30 days, both deleted by `python -m tamka.admin purge-analytics` (the deploy's release step runs it). `analytics_events` has a trigger (`analytics_events_guard()`) that refuses UPDATE, TRUNCATE and DELETE, except a DELETE inside a transaction that ran `SET LOCAL tamka.purging = 'on'` (the purge). Its CHECKs keep `lang`, `unit_id`, `lesson_id`, `item_id`, `item_type` and `reason` id-shaped (no spaces, no `@`) and `actor_key` 32 hex characters; no column holds a person's id (docs/09 → Product analytics).
- Reviewer recordings (M7-08) carry `audio_assets.item_revision` (migration `0014_clip_revision`, owner decision 2026-11-23): the item revision the clip was recorded or last confirmed for (backfilled from `item_revisions.created_at`). A clip pinned to an earlier revision than the item's is stale and not served until it's confirmed; NULL (TTS, the offline uploader, lexeme clips) is never stale. A check (`audio_assets_pin_check`) keeps pins on item clips.
- P2 (migration `0016_p2_audio`): `audio_assets.lexeme_revision` pins a word clip (a reviewer's word recording, or a Kakara draft) to the lexeme revision, like `item_revision` (`audio_assets_lexeme_pin_check`); one recording per reviewer and word (`audio_assets_one_per_recorder_lexeme`). `audio_assets.listen_status` is NULL for native clips and `pending | approved | rejected | retired` for synthetic ones (`audio_assets_listen_status_check`): learners hear only native or `approved` clips (`tamka.voice.clips`); MMS-TTS clips are `retired` (owner 2026-11-24). `audio_ratings` (append-only, trigger) holds each listen check: reviewer, verdict `sounds_right | doesnt_sound_right`, optional note, language, item or word id and revision, the text and the voice (`speaker`). `voice_events.lexeme_id` records word recordings.
- Reviewer recordings (M7-08) are kept until the reviewer deletes them or withdraws consent; both delete the object and the `audio_assets` row. `voice_consents` rows are never deleted (withdrawing sets `withdrawn_at` and clears `credit_name`; a trigger allows nothing else), and `voice_events` is append-only (no audio, no personal data beyond the user id). Account deletion (M8-03) moves both to the account's tombstone (the one narrow exception, above).
