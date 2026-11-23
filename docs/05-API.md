# 05 — API

Base URL `/v1`, JSON only. Auth is a session cookie `tamka_session` (signed, httpOnly, SameSite=Lax) holding a guest or user id. Mutating requests need the `X-CSRF-Token` header, which echoes the `tamka_csrf` cookie. FastAPI generates OpenAPI at `/openapi.json`; the web client types are generated from it (`pnpm api:types`).

## Error format

```json
{ "error": { "code": "item_not_found", "message": "Item ki.u01.l01.i09 does not exist", "request_id": "01J..." } }
```

| HTTP | code examples |
| --- | --- |
| 400 | `invalid_answer`, `validation_error`, `invalid_cursor`, `no_attempts`, `invalid_lesson_session`, `language_not_available`, `invalid_token`, `consent_required` |
| 401 | `auth_required` |
| 403 | `forbidden_role`, `language_not_assigned`, `own_suggestion`, `csrf_failed` |
| 404 | `*_not_found` |
| 409 | `already_decided`, `revision_conflict`, `already_signed_in`, `duplicate_lexeme` (with `lexeme_id`), `idempotency_key_reused` |
| 429 | `rate_limited` |
| 503 | `email_unavailable` |
| 500 | `internal_error` (details are logged, never returned) |

Some errors carry one extra field in `error` (e.g. `lexeme_id` on `409 duplicate_lexeme`). `request_id` is a ULID. It's also returned in the `X-Request-ID` response header; a well-formed incoming `X-Request-ID` is reused, anything else is replaced. Unknown routes return `not_found`.

## Health (unversioned)

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/health` | Liveness: `{status: "ok", version}` |
| GET | `/health/ready` | Readiness: `{status, checks: {db}}`; `503` if the database is unreachable |

## Session and auth

| Method | Path | Body / query | Returns |
| --- | --- | --- | --- |
| POST | `/session/guest` | — | Sets `tamka_session` and `tamka_csrf`. `{guest_id}`. Idempotent for an existing guest; `409 already_signed_in` for a user. No CSRF header needed (it's how a client gets the token) |
| GET | `/me` | — | `{kind: "guest"\|"user", id, email?, roles[], timezone, settings, enrolments[]}`. `401` without a session |
| POST | `/auth/magic-link` | `{email}` | Session + CSRF. Always `204` (no account enumeration). Emails a one-time link `{WEB_BASE_URL}/auth/callback?token=…` valid 15 min; only its SHA-256 is stored. `429 rate_limited` after 5 per hour per IP or per email (in-process limiter in the MVP). `503 email_unavailable` if the provider fails |
| POST | `/auth/verify` | `{token}` | No CSRF header (the token is the credential; the link is often opened in another browser). Creates the user if needed, merges the guest that requested the link *and* this browser's guest, sets a user session. `{user:{id,email}}`. `400 invalid_token` if unknown, used or expired |
| POST | `/auth/logout` | — | CSRF. `204`, clears `tamka_session` and `tamka_csrf`. The web client (Sign out on /learn) sends queued offline answers first and clears the device's offline data once this succeeds (docs/09 → On the device) |
| PATCH | `/me/settings` | partial settings | `{settings}` |

## Courses and lessons

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/languages` | `[{code, name, status, color_token}]` |
| POST | `/enrolments` | body `{lang, goal: family\|travel\|work\|culture, daily_min: 5\|10\|15\|20, level: new\|some, timezone?}` → `{enrolment}`. Session + CSRF. One enrolment per learner and language (posting again updates it). `timezone` (IANA, e.g. from `Intl.DateTimeFormat().resolvedOptions().timeZone`) is stored on the learner for streak days. `400 language_not_available` for coming-soon languages |
| GET | `/courses/{lang}/path` | `{units:[{id,title,subtitle,has_guidebook,word_count,lessons:[{id,title,state:"done"\|"current"\|"locked",est_minutes,key_phrase}]}], stats:{streak_days, xp_week, reviews_due, practised_today, minutes_today, goal_met_today, daily_min}}`. Works without a session (first lesson current, the rest locked). Exactly one `current` lesson: the first one not done. Lessons with no servable items are hidden. Streak days are local days in the learner's time zone with at least one completed lesson or review session (owner decision 2026-11-23); the streak counts back from today, or from yesterday while the learner hasn't practised yet today (`practised_today`). The daily goal is separate: `minutes_today` = whole lesson + review minutes today, `goal_met_today` = those minutes ≥ `daily_min` (the ring on /learn) |
| GET | `/courses/{lang}/phrase-of-the-day` | `{date, lang, phrase: KeyPhrase, lesson_id}`. See *Phrases from served content* below. `404 language_not_found`, `404 no_phrases` |
| GET | `/demo/item?lang=` | The landing page's playable sample: `{item:{id, revision, type:"choose_meaning", text, options, correct, explanation?, audio_url?, audio_source?, trust, origin, checked_by?}, lesson:{id, title, unit_title, lang, lang_name, est_minutes}}`. See *Demo item* below. `404 no_demo_item` |
| GET | `/units/{id}/guidebook` | `{unit:{id,lang,position,title,subtitle}, markdown, phrases:[{id,text,gloss_en,trust}]}`. No session needed. `markdown` is the unit's `guidebook_md` from content/ (the client renders a safe subset: `##`/`###` headings, paragraphs, `-` lists, `\|` tables, `**bold**`, `*italic*`; no HTML). `phrases` are the lexemes the unit's servable items practise, in course order, servable trust only (verified unless `SERVE_PENDING_CONTENT`). `404 unit_not_found`; `404 guidebook_not_found` when the unit has no guidebook (`has_guidebook` is false on the path) |
| GET | `/lessons/{id}` | `{lesson, items:[ItemDTO], lesson_session_id, resume?:{done_item_ids:[...]}}`. Verified items only (unless `SERVE_PENDING_CONTENT`). `lesson_session_id` is a signed token holding the server's start time for this run. No session needed; with one, an unfinished run resumes (see below) |
| POST | `/lessons/{id}/complete` | body `{duration_ms, lesson_session_id}` → `{xp, accuracy, duration_ms, new_words:[{lexeme:{id,text,gloss_en}, next_review_at}], streak}`. See below |

**Resume** (owner decision 2026-11-23). With a session, `GET /lessons/{id}` looks for the learner's unfinished run of the lesson: `lesson` attempts on it after their last completion of it and within the last 24 h. If there is one, `lesson_session_id` carries that run's first attempt time (so `/complete` counts the whole run, before and after the break) and `resume.done_item_ids` lists the servable items already finished in it, in the order first answered: accepted, or missed twice (the player re-queues a miss once). The player skips them and its progress bar starts at their count ("Picking up where you left off: 4 of 7 done."). `resume` is omitted when there's nothing to resume (no session, no attempts, or the lesson was completed since). Older unfinished runs are dropped, not resumed; there's no "start over" in the MVP.

**Phrases from served content** (design pass, owner 2026-11-23; `tamka.courses.phrases`). Everything here comes from servable items and their words only (verified, unless `SERVE_PENDING_CONTENT`), so no target-language text is made up.

- `KeyPhrase` = `{id (lexeme id), text, gloss_en, trust, audio_url, audio_source}` (`audio_*` are `null` without a clip).
- **Key phrase** (`lessons[].key_phrase`, `null` if none): the word of the lesson's first single-word item (its first target phrase), else the first word of its first item. /learn shows it under each node and in the "Start here" card for a brand-new learner (lesson 1's key phrase).
- **Word count** (`units[].word_count`): distinct words the unit's servable items practise.
- **Phrase of the day**: one of the language's taught words (sorted by id), picked by `sha256("phrase-of-the-day:{lang}:{date}")`: the same for everyone on a date, another the next day. `date` is the learner's local date (their time zone; guests have one since migration 0003), or UTC without a session. `lesson_id` is the first lesson that teaches it.
- **Clips.** A phrase's clip is its lexeme's own recording, else the clip of a servable item whose target text is exactly the phrase (NFC); native before synthetic, as everywhere. An item's *target text* is `prompt.text` (choose_meaning, speak_compare), the correct option (choose_target) or the first accepted answer (listen_type); match_pairs has none.

**Demo item** (design pass). `GET /demo/item` returns one servable choose_meaning item in a `core` or `beta` language (or `?lang=`): items with a clip first, then core before beta, then course order (unit, lesson and item position, then language code). Its options are shuffled as in a lesson, and it carries `correct` (the index *as shown*): the landing page grades it **in the browser only** and **logs nothing**. No session is created, nothing is posted to `/attempts` or anywhere else, and there are no analytics events (e2e: `e2e/design.spec.ts` asserts that no request to `/api/v1/attempts`, and no API write, leaves `/`). Like the offline key, this relaxes "no answers before the attempt" for this one public sample only; server-side grading (CLAUDE.md rule 8) is untouched because nothing is recorded. Without JavaScript the card shows the item and links to its lesson.

**Offline answer key** (M7-02). `GET /lessons/{id}?offline=1` adds `answer_key` to each item, so the player can grade provisionally without a network: `{correct}` for choose_* (the index of the correct option *as shown*, after the per-item shuffle), `{accepted, strict}` for listen_type, nothing for match_pairs (tiles already carry pair keys). The player asks for it only when it caches a lesson for offline use. This relaxes "no answers before the attempt" for that request alone. It doesn't weaken grading: every queued attempt goes to `POST /attempts` when the device is back online, and the server re-grades it and logs only its own verdict (CLAUDE.md rule 8). A learner who reads the key only fools themselves.

**Offline lessons** (M7-02, web client). No new endpoints; this is how the client uses the ones above.

1. *Caching.* A service worker (`apps/web/public/sw.js`, registered after `load` by an inline script in the root layout (`swBootScript` in `lib/offline/flags.ts`, so no route pays for it in bundled JS); production builds always, `next dev` only with `NEXT_PUBLIC_ENABLE_SW=1`) serves `/_next/static/*` cache-first, navigations to `/lesson/*` and `GET /api/v1/lessons/*` network-first with the cache as fallback, and audio cache-first keyed by origin + path *without* the query string (signed URLs change every load). Everything else, and every non-GET, passes through untouched. Caches are named `tamka-{static,pages,api,audio}-v1`; bumping the version in `sw.js` deletes the old ones on activate. Pages and API responses keep the 20 most recent, audio 200.
2. *Available offline.* When a lesson loads, the player (after first paint, when idle) fetches `GET /lessons/{id}?offline=1`, keeps the answer keys in a ref (never in React state or the UI), and posts `{type: "cache-lesson", page, api: {url, body}, assets, audio}` to the worker, which caches the lesson page, the scripts and styles the page loaded, that response and the item audio (best effort; cross-origin audio without CORS is cached as an opaque response), then replies. The player then marks `main[data-offline-ready]`. Review sessions aren't cached.
3. *Answering offline.* When `POST /attempts` fails with a network error (an HTTP 4xx/5xx is still shown as an error), the player grades the answer with the TypeScript port (`lib/grading`) against the cached key (`lib/offline/provisional.ts`; match_pairs uses the tiles' pair keys), shows the usual feedback plus "Saved offline. We'll check it when you're back online." inside the same `role="status"` sheet, and queues the **same body** it would have posted (`item_id, item_revision, answer, latency_ms, hints_used, client_ts, idempotency_key, context`) in IndexedDB (`lib/offline/queue.ts`). No verdict is queued or sent, and the provisional result promises no XP. Once anything of a run is queued, each later answer first tries to flush the queue and queues behind it if that fails, so the server sees answers in the order they were given. An item without a key (the key fetch never finished) falls back to the network error message.
4. *Finishing offline.* The completion (`lesson_id, duration_ms, lesson_session_id`) is queued after the attempts, and the player shows "Lesson finished" with "Your answers are saved on this device. We'll check them and update your progress when you're back online." and no numbers.
5. *Sync* (`lib/offline/sync.ts`). When /learn or a lesson opens (`components/OfflineSync.tsx`, the player), on every `online` event while one is open, and from the player as above, the queue is replayed in order, one flush at a time (Web Locks across tabs): each attempt to `POST /attempts` (the server re-grades it and logs only its own verdict, CLAUDE.md rule 8), then the completion to `POST /lessons/{id}/complete`. Accepted → removed. 4xx (except 408 and 429) → removed and logged once to the console. Network error, 408, 429 or 5xx → the flush stops and that entry and everything after it stay for the next try. A synced completion's server numbers are saved for the done page; the player says "You're back online. Your answers are checked and your progress is saved." with a "See your results" link. A rejected completion says "Your answers are saved, but we couldn't complete this lesson run. Play it again to finish it."
6. *The 24 h limit.* `lesson_session_id` is valid for 24 h. A completion that syncs later is rejected (`400 invalid_lesson_session`) and dropped; its attempts are still logged (the event log), but that run doesn't complete the lesson, earn XP or update cards; the learner plays the lesson again.
7. *Retries are safe.* Each attempt carries an `idempotency_key` (see Attempts), generated when the learner checks the answer and stored in the queued body. A response lost after the server stored an attempt (e.g. the connection drops mid-request) leaves the entry queued; the retry sends the same key and gets the logged verdict back instead of logging the answer twice.
8. *Signing out* clears the queue and the lesson caches on the device (shared devices; see docs/09 → On the device). Unsynced answers are sent first; if that fails, the learner is asked before they're discarded.
9. *Known limits.* A lesson reopened offline starts from the cached page's state, so items already answered since then are shown again (their repeat attempts are logged as extra attempts).

**Lesson complete** (session + CSRF). The browser clock plays no part: the run's window starts at the server time inside `lesson_session_id` (from `GET /lessons/{id}`, valid 24 h, bound to that lesson) minus 30 s of slack for API/DB clock skew, but never earlier than this learner's previous completion of the same lesson. `400 invalid_lesson_session` for a bad, expired or other-lesson token. The server summarises this learner's `lesson` attempts in that window:

- `xp` = 10 + 1 per accepted answer (correct or almost, including re-queued retries) + 5 if every item was right first time (M3-05);
- `accuracy` = share of items whose *first* attempt was accepted (0–1);
- **cards** (owner decision 2026-11-23): on the first completion of the run, every lexeme the run practised gets its FSRS card created or updated in one batch: one review at completion time, rated by the lexeme's *first* attempt in the run (M4-01 mapping: incorrect → Again, almost or hints → Hard, correct → Good, fast → Easy), with a `review_logs` row pointing at that attempt. A retried request doesn't review again. Nothing is written for a run that's never completed;
- `new_words` = lexemes first met in this run, in order of appearance; `next_review_at` is the stored card's due date (FSRS, desired retention 0.9);
- `streak` is `null` until M3-05.

A `lesson_completions` row is written once per run (a retried request returns the same numbers). `400 no_attempts` if there's nothing to summarise.

**ItemDTO**: `{id, revision, type, prompt, options?, pairs?: {left:[{id,text,key}], right:[{id,text,key}]}, audio_url?, audio_source?: "native"|"synthetic", audio_status: "not_needed"|"missing"|"ready", trust, lexemes:[{id}]}`.

**Grading trust rule (CLAUDE.md rule 8).** The server never trusts the client's verdict. The client may grade provisionally for instant/offline feedback; every attempt sends the raw answer (for match_pairs, the full ordered tap log), and the server re-grades it against its own answer and logs only its own verdict.

What that means per type in the MVP:

- `options` (choose_*) are shuffled with a permutation keyed by HMAC(secret, item id, revision): stable for a revision (cacheable offline), but the authored order isn't visible. `{choice}` is the index *as shown*. Graded on the server only.
- `listen_type`: the accepted answers are not sent. Graded on the server only.
- `match_pairs`: tiles have opaque ids, each side shuffled independently, and each tile carries an opaque pair `key` (equal on the two tiles of a pair) so the client can give per-tap feedback instantly. The client sends the full ordered tap log; the server re-grades it and counts wrong taps as hints.
- `lexemes` carries ids only, because a lexeme's text or gloss would reveal the answer (e.g. the gloss is the correct choose_meaning option). The attempt response returns the full lexemes.
- `audio_url` is a signed URL (1 h), native recordings first. When `audio_status` is `missing` (Nandi until recordings exist), the client shows "Audio coming soon" and skips listening items.

## Attempts (grading)

`POST /attempts`

```json
{ "item_id": "ki.u01.l01.i03", "item_revision": 1, "context": "lesson",
  "answer": { "choice": 1 } | { "text": "Wi mwega?" } | { "taps": [["a1","b3"], ["a1","b2"], ...] },
  "latency_ms": 2300, "hints_used": 0, "client_ts": "2026-11-22T11:02:00Z",
  "idempotency_key": "6f1c9a52-3d0e-4c4b-9a57-0b8f6c2e1d44" }
```

Requires a session (`401 auth_required`) and the CSRF header (`403 csrf_failed`). Every attempt is logged (append-only). `card_updates` lists the new FSRS due date for each lexeme the item practises, for `context: "review"` only: a card is created on a lexeme's first accepted review answer (wrong answers before that create none), and every review answer reviews it with the M4-01 rating and writes a `review_logs` row. For `context: "lesson"` it is always `[]`: lesson cards are written when the lesson is completed (see Lesson complete). Optional header `X-App-Version` is logged. The item must be servable (`404 item_not_found` otherwise). An older `item_revision` is graded against that revision's snapshot; an unknown one is `409 revision_conflict`. An answer shape that doesn't fit the item type is `400 invalid_answer`. `xp_delta` is 1 for correct or almost.

**Idempotency key** (owner decision 2026-11-23). `idempotency_key` is a UUID the client generates once per answer (the web client: `crypto.randomUUID()` when the learner checks an answer, kept if the same answer is checked again after an error; HTTPS and localhost only, so a dev server opened over plain HTTP sends none) and sends again, unchanged, on every retry of that answer (the offline queue stores it in the queued body). It is optional: without it every request is logged, as before.

- The first request with a key logs the attempt with the key (`attempts.idempotency_key`, unique per learner: one partial unique index per `user_id` / `guest_id`).
- A later request from the **same learner** with the same key, the same `item_id`, `item_revision`, `context` and `answer` is a replay: `200` with the logged attempt's response (its verdict, the feedback re-derived from its logged answer, its hint count, `xp_delta`; for `context: "review"`, `card_updates` for the cards that answer reviewed, with their due dates as stored now). Nothing is written: no second attempt, no second FSRS review, no extra XP (lesson XP is counted from the attempt log at completion). The replay is answered before the servable check, so it works even if the item has stopped being servable since. `latency_ms`, `hints_used` and `client_ts` aren't compared (they're the client's measurements).
- The same key with a different `item_id`, `item_revision`, `context` or `answer` is `409 idempotency_key_reused` (a client bug; nothing is logged). 409 rather than 422 because the body is valid on its own and conflicts only with what the server already holds, like `revision_conflict`. The offline queue drops it like any other 4xx.
- Keys are scoped to the learner: another learner's attempt with the same key is invisible (their request is logged as a new attempt). A guest's keyed attempts keep their keys when merged into a user, so a retry after signing in on the same device is still a replay.
- Two concurrent requests with one key: the unique index lets one insert; the other replays it.
- A key that isn't a UUID is `400 validation_error`.

Why a body field rather than an `Idempotency-Key` header: the key belongs to one answer, and the offline queue stores and replays the exact request body, so the key travels with it without a second storage field; it is in the pydantic schema and the OpenAPI document like every other field; and it needs no CORS header allow-listing.

→

```json
{ "verdict": "almost", "correct_answer": "Wĩ mwega?", "tip": "Mind the tilde: Wĩ mwega?",
  "hints_used": 0, "explanation": null, "lexemes": [{ "id": "ki.wi_mwega", "text": "Wĩ mwega?", "gloss_en": "Are you well? (everyday greeting)" }],
  "diff": [{ "pos": 1, "expected": "ĩ", "got": "i" }],
  "xp_delta": 1, "card_updates": [{ "lexeme_id": "ki.wi_mwega", "due": "2026-11-23T..." }] }
```

### Grading rules (`tamka.grading`)

1. `normalize(s)`:
   - Unicode NFC;
   - trim;
   - collapse internal whitespace to a single space;
   - casefold;
   - map typographic apostrophes (`’ ‘ ʼ` and backtick) to `'`;
   - remove the punctuation `?!.,;:¿¡"“”«»`;
   - keep apostrophes inside words (they're spelling in Kiswahili), but strip them at the start and end, where they act as quotation marks.
2. `fold(s)` = NFD, then strip combining marks (U+0300–U+036F), then NFC. This maps ĩ→i and ũ→u.
3. For each accepted answer `a`:
   - `normalize(answer) == normalize(a)` → **correct**;
   - otherwise, `fold(normalize(answer)) == fold(normalize(a))` → **almost** with the tip "Mind the tilde: {answer}" (or "Mind the accents: …" for other marks) and a `diff` of the differing characters, or **incorrect** if `strict_diacritics` (user setting or item flag);
   - otherwise, Damerau-Levenshtein distance ≤ 1 for answers ≥ 6 characters (a typo) → **almost**, with the tip "Check your spelling".
4. Otherwise **incorrect**.
5. `choose_*`: index compare. `match_pairs`: the server replays the tap log `{taps:[[leftId,rightId],...]}` (every tap in order, wrong ones included) against its own pairs: a tap pairing two tiles of the same pair matches them; any other tap (or one reusing an already-matched tile) is wrong and counts as a hint. All pairs matched → correct (Hard for FSRS if there were hints); otherwise incorrect. The server's `hints_used` replaces the client's and is returned in the response.
6. **Almost counts as accepted**: the item doesn't re-queue, but FSRS rates it Hard.

**TypeScript port (provisional only).** `apps/web/lib/grading` (`normalize`, `fold`, `damerauLevenshtein`, `gradeText`, `gradeChoice`, `gradeTaps`) implements the same rules with the same verdicts and tip strings, so the client can grade provisionally for instant or offline feedback. It is never authoritative: the client still sends the raw answer (for match_pairs the full tap log), and the server re-grades every attempt, including queued offline ones when they sync, and logs only its own verdict (CLAUDE.md rule 8). Strings are compared as code points, like Python. Known approximations, none of which affect Latin text with ĩ/ũ: `casefold()` is `toLowerCase()` (differs for ß, final sigma), and "combining" is the `\p{Mn}` class rather than a non-zero canonical combining class.

Both implementations run one shared table, `testdata/grading-cases.json` (see `docs/10-TESTING-QA.md` → Grading parity). The Python is the reference.

Table-driven tests live in `apps/api/tests/test_grading.py` and `apps/api/tests/test_grading_table.py`. They must include:

| answer | accepted | strict | verdict |
| --- | --- | --- | --- |
| `Wĩ mwega?` | `Wĩ mwega?` | no | correct |
| `wĩ mwega` | `Wĩ mwega?` | no | correct |
| `Wi mwega?` | `Wĩ mwega?` | no | almost |
| `Wi mwega?` | `Wĩ mwega?` | yes | incorrect |
| `Wĩ mwega?` (NFD input) | `Wĩ mwega?` | yes | correct |
| `Nĩ wega` | `Nĩ wega` | no | correct |
| `Habari yaako` | `Habari yako` | no | almost (typo) |
| `Asante` | `Habari yako` | no | incorrect |

## Reviews (FSRS)

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/reviews/summary?lang=` | Session. `{due_now, due_fading, due_learning, due_tomorrow, due_week, words:[{lexeme:{id,text,gloss_en}, retrievability, strength:"strong"\|"fading"\|"weak", state:"learning"\|"review"\|"relearning", due}]}`. `state` is the FSRS card state: `learning` = still in the short steps after a lesson (due minutes later, not forgetting), `review` = graduated, `relearning` = missed in a review and back in a short step. `due_fading` = due cards in `review` state (their recall dropped to the target), `due_learning` = due cards in `learning` or `relearning` state; `due_now = due_fading + due_learning`. `due_tomorrow` = due after now and by the end of tomorrow, `due_week` = by the end of the 7th day (learner's local days). Words weakest first |
| GET | `/reviews/session?lang=&mode=mixed\|listening` | Session. `{items:[ItemDTO], review_session_id}`: due cards in `lang`, lowest retrievability first, max 20, one item per lexeme (an item practising only that lexeme; choose_* and listen_type, rotating to the type seen least recently; listen_type only with audio). Answer with `POST /attempts` and `context: "review"` |
| POST | `/reviews/complete` | Session + CSRF. `{duration_ms, review_session_id}` → `{reviewed, accuracy, duration_ms, due_now}`. Records a review session once; its minutes count toward the streak. `400 invalid_review_session`, `400 no_attempts` |
| GET | `/lexemes/{id}/memory` | Session. `{lexeme, state, curve:[{t, r}] (25 points from the last review to past the due date), reviews:[{at, rating}], due, retrievability, target, forecast}` (the "why now" chart; `target` = desired retention, `state` as in the summary). `forecast` is `null` in `review` state; for `learning` / `relearning` cards it is `{interval_days, due, curve:[{t, r}]}`: what one Good answer now would earn (no fuzz), with the predicted curve from now to past that due date (25 points). `404 card_not_found` |

## Lexicon

`GET /lexicon?lang=&q=&verified=true&limit=50&cursor=` → `{items:[{id,lang,text,gloss_en,dialect,register,pos,trust,origin,checked_by,example,audio_url?,audio_source?,tags[]}], next_cursor, total, words_by_lang}`. `audio_url` is a signed URL (1 h) to the word's clip, native recordings first: its own recording, else a servable item's clip of exactly the same text (see *Phrases from served content*); `audio_source` lets the UI label synthetic voices. `example` (design pass) is `{item_id, lesson_id, text, gloss_en}` or `null`: one servable item whose target text uses the word in a longer phrase (the items that practise the word first, then any whose text contains it as a whole word, accents and case ignored; course order), with its English as the course states it.

`GET /lexicon/{id}?verified=true` (design pass: the word page) → `{word: <entry as above>, examples:[{item_id, lesson_id, text, gloss_en}] (up to 5, one per distinct text), lessons:[{id, title, unit_id, unit_title}] (lessons whose servable items practise it, in course order), report_item_id, memory}`. `report_item_id` is the item a "Report a problem" about this word attaches to (`POST /reports` takes an item): the first servable item practising only this word, else the first practising it, else `null`. `memory` is `{strength: strong|fading|weak, retrievability, state: learning|review|relearning, due}` from the learner's FSRS card for the word (guest or user), `null` without a session or a card. Same visibility as the list (verified only, unless `verified=false` with `SERVE_PENDING_CONTENT`); otherwise `404 lexeme_not_found`.

Search matches folded text (trigram) and English glosses.

- **Matching.** `q` is NFC-normalised and folded with `tamka.text.fold` (casefold, diacritics stripped, spaces collapsed), so `wega`, `WEGA`, `nĩ wega` and an NFD `nĩ` all match "Nĩ wega". It matches `lexemes.text_folded` or `lower(gloss_en)` as a substring (ILIKE, with `%`/`_` taken literally), or `text_folded` by pg_trgm similarity (catches small typos such as `asanti`).
- **Ordering.** With `q`: exact match on folded text or gloss first, then prefix matches, then the rest; within a tier by trigram similarity (descending), ties by `id`. Without `q`: by `lang`, `text`, `id`.
- **Trust.** `verified` defaults to `true` (only `trust=verified`). `verified=false` adds `pending_review` and `ai_generated` entries **only when `SERVE_PENDING_CONTENT=true`** (dev); with the flag off it is ignored and still returns verified only (CLAUDE.md rule 1). `rejected` entries are never returned.
- **Fields.** `tags` are derived from `dialect` and `register`, in that order, de-duplicated, with the defaults (`standard`, `neutral`) left out: they say nothing on a card (e.g. `["nandi"]`, often `[]`). The web card also drops a tag equal to the language name ("nandi" on a Nandi word) and shows `checked_by` inside the badge line ("Verified · 1 Nandi speaker"). `pos` (part of speech, or `null`) is its own field; the UI shows it on request, not as a tag. `checked_by`: see Trust loop → Checked by. `audio_url` is omitted when the word has no clip. `next_cursor` is `null` on the last page. `total` is the number of words matching `q`, `lang` and `verified` across all pages (the same on every page). `words_by_lang` maps every language code to its visible word count, ignoring `q` and `lang`; `0` means the language has no lexicon yet (the UI marks it "Soon").
- **Paging.** `limit` is 1–100 (default 50). `cursor` is opaque: without `q` it is a keyset on (`lang`, `text`, `id`), stable under inserts; with `q` it encodes an offset into the ranked list (MVP; results can shift if the lexicon changes between pages). Reuse a cursor only with the same query parameters.
- **Errors.** Unknown `lang` → 404 `language_not_found`. Malformed cursor → 400 `invalid_cursor`. Out-of-range `limit` → 400 `validation_error`.

## Trust loop

**Provenance (`origin`).** Lesson and review items, reviewer tasks (item and lexemes) and lexicon entries carry `origin: person | ai_assisted | ai_generated | unknown`, computed in one place (`tamka.trust.provenance`) from lexeme `sources` and the item's provenance: `person` when every lexeme was written by a person (`owner`, `contributor`); `ai_assisted` when any lexeme comes from the starter kit (`seed-kit`, drafted with AI assistance); `ai_generated` for generation-pipeline output (items whose `provenance.source` is `gen`, written by the M8-01 CLI; the reviewer task detail returns that `provenance` and its `checks`); the worst case wins. The UI words it together with `trust` (e.g. "Starter-kit draft, written with AI assistance. Not yet checked by a speaker."); only `person` content is called hand-written. The reviewer queue also returns per task `title` (target-language text), `title_lang` and `subtitle_en`, and `leads` (languages where you're a lead).

**Checked by (`checked_by`).** Lesson items (`GET /lessons/{id}`), lexicon entries, and the reviewer task detail (`item` and each of `lexemes`) carry `checked_by: {count, lang, lang_name} | null` (`tamka.trust.provenance.checked_by`). `count` is the number of distinct reviewers who signed the current revision (`reviewed_by`, tags such as `owner` or `user:<uuid>`); `lang`/`lang_name` are the content's language (e.g. `sw`, `Kiswahili`). It is set only for `trust=verified` content with at least one signature, otherwise `null` (lesson items omit the key). The UI shows "Checked by 2 reviewers · Kiswahili speaker". Counts only: reviewer names or ids are never returned (there is no opt-in to being named).

Roles (M5-02): every account is a learner; `reviewer` and `admin` are granted with the admin CLI (`uv run python -m tamka.admin grant <email> reviewer --lang ki --dialect standard`). Reviewer endpoints return `403 forbidden_role` for anyone else and `403 language_not_assigned` outside the reviewer's languages (admins see all). All mutating calls need the CSRF header.

| Method | Path | Role | Notes |
| --- | --- | --- | --- |
| POST | `/reports` | any learner | `{item_id, reason: wrong_word\|unnatural\|wrong_dialect\|spelling\|offensive\|audio\|other, details? (≤ 500)}` → `201 {report_id, task_id}`. Attaches to the item's open task, or opens a `learner_report` task; either way the task gets priority 10. Rate limit: 20 per learner per day (`429`). `404 item_not_found` for unknown or rejected items. `agreement_grammar` (reviewer-only) is a `400 validation_error` here |
| POST | `/reviewer-interest` | any learner | `{email, lang, note? (≤ 500), consent: true}` → `204`. Someone offers to review `lang` (the "Speak Gĩkũyũ? Help us build it" cards → `/reviewers/join?lang=ki`). Session + CSRF. Email lower-cased and NFC, note NFC and trimmed (empty → `null`). One row per email and language (sending again replaces the note). `400 consent_required` unless `consent` is true; `400 validation_error` for a malformed email or a long note; `404 language_not_found`; `429 rate_limited` after 5 per day per learner or IP. Personal data: docs/09 → Reviewer interest. Listed with `python -m tamka.admin interest`, no API to read it |
| GET | `/notifications` | any learner | `{notifications:[{id, item_id, reason, resolution: kept\|corrected\|removed, resolved_at, message}]}`: the learner's resolved reports not yet seen (M5-04 in-app note) |
| POST | `/notifications/seen` | any learner | `{ids:[report id]}` → `204` |
| GET | `/reviewer/queue?lang=&limit=&kind=` | reviewer | `{tasks:[{id, kind, item_id, lexeme_id, lang, priority, created_at, reports, preview, item_type, approvals, approvals_needed}], languages:{lang:[dialects]}}`. Open tasks in the reviewer's languages, priority desc then oldest first. Excludes tasks they've already decided (including skipped) and words they suggested. `kind=item` (lesson items: `new_content`, `learner_report`, `revision`) or `kind=lexeme` (words: `lexeme`, `new_lexeme`) narrows it. A word task has `lexeme_id`, `item_id: null`, `item_type: null`, `title` = the word, `subtitle_en` = its gloss |
| GET | `/reviewer/tasks/{id}` | reviewer | `{task, item (full, including answer) \| null, lexeme \| null, used_by, lexemes (with sources), provenance, checks, history:[{reviewer: you\|another reviewer, decision, dialect, reasons, item_revision, created_at}], reports, dialects, voice}`. Item tasks: `voice: {needs_audio, text, consent, recording, earlier_version}` for the recorder (M7-08, see *Voice* below): `text` is exactly what to read (the item's audio text: a listen_type's first accepted answer, else `prompt.text`; `null` if it needs no audio), `consent` whether you have a current voice consent, `recording` your own recording of the item (`{id, item_id, url, content_type, speaker, created_at, item_revision, stale}`) or `null`, and `earlier_version` (leads for the language only, else `[]`) other reviewers' recordings of the item made for an earlier revision, which a lead may confirm; word tasks have `voice: null`. Item tasks: `lexeme: null`, `used_by: []`. Word tasks: `item: null`, `lexeme: {id, lang, revision, text, gloss_en, gloss_sw, pos, dialect, register, notes, sources, origin, trust, checked_by, suggested}`, `used_by: [{id, type, preview, trust}]` (the lesson items that practise it), `lexemes: []`, `reports: []`, and `history` across the word's tasks (`item_revision` = the word's revision) |
| POST | `/reviewer/tasks/{id}/decision` | reviewer | `{decision: approve\|edit\|reject\|skip, dialect?, correction?, reasons[]}` → `{target: item\|lexeme, task_status, item_trust, item_revision, approvals, approvals_needed, new_task_id?}` (`item_trust`/`item_revision` describe the `target`). Item correction: `{prompt?, answer?, explanation?}`; word correction: `{text?, gloss_en?, pos?, dialect?, register?, notes?}` (NFC, trimmed; `pos` and `register` from the lexicon schema; a Nandi word keeps a dialect). `409 already_decided` (twice, or a resolved task); `400 invalid_correction`; `403 own_suggestion` on a word you suggested (unless you're a lead for its language); a reject needs ≥ 1 reason; the dialect must be one of the reviewer's for that language. `reasons`: `wrong_word`, `unnatural`, `wrong_dialect`, `spelling`, `offensive`, `audio`, and the **reviewer-only** `agreement_grammar` (M8-06: agreement or grammar within a sentence, which no automatic check judges; learners can't report it). Codes live in `tamka/trust/reasons.py` |
| POST | `/reviewer/lexemes` | reviewer | "Suggest a word" (M7-07). `{lang, text (≤ 80), gloss_en (≤ 200), pos?, dialect?, register: neutral\|informal\|vulgar = neutral, example? (≤ 200), notes? (≤ 500)}` → `201 {lexeme_id, task_id, trust: "pending_review"}`. Creates a `pending_review` lexeme with `sources: ["contributor"]`, `suggested_by` = you, id `{lang}.{slug}` (docs/04 → IDs; `_2`, `_3` on a collision), `notes` = your notes plus `Example: …`, and an open `new_lexeme` task. Everything is NFC-normalised and whitespace-collapsed. `dialect` defaults to `standard` (or your only dialect) and must be one of yours. `403 language_not_assigned` outside your languages; `404 language_not_found`; `400 validation_error`; `409 duplicate_lexeme` with `error.lexeme_id` when a non-rejected word in the language has the same text (NFC, ignoring case and spacing; diacritics count, so `Nĩ` ≠ `Ni`); `429 rate_limited` after 30 a day. Reviewers only: learners can't suggest words in the MVP (no moderation queue for open submissions yet; the `/lexicon/suggest` artboard is v2) |

**Tasks.** There's at most one open task per item, and per lexeme. The content loader opens a `new_content` (or `revision`) task for every pending item, and a `lexeme` task for every pending lexeme, and resolves it when JSON verifies (signed) or rejects the item or lexeme.

**Decision rules:**

- **approve:** when approvals for the item's current revision reach the required count (2, or 1 for owner-seeded content: every lexeme of the item lists `owner` among its sources) and there are no rejects, set `trust=verified` (`reviewed_by` = the approving reviewers) and resolve the task. **Lead reviewers:** a reviewer flagged as lead for the task's language (`reviewer_languages.is_lead`, granted with `tamka.admin grant … --lead`) counts as two approvals, so one lead can verify alone; a lead in another language counts as one. The two-approval rule itself is unchanged. **Drafts without back-translation** (`provenance.needs_lead: true`, today Nandi drafts from the generation CLI; owner 2026-11-23) also need one of the approvals to come from a lead for the language: two regular approvals leave the item `pending_review` until a lead approves. The reviewer card shows "Back-translation: unavailable for Nandi" and says a lead must approve.
- **edit:** create a new item revision with the correction (snapshotted in `item_revisions`), set `trust=pending_review` and open a new `revision` task. The editor's approval counts as one.
- **reject:** set `trust=rejected` (never served) and resolve the task.
- **skip:** no state change. The task stays open for others.
- Resolving a task resolves its reports (`kept` / `corrected` / `removed`), which shows the reporters an in-app note.
- Three or more open reports from **different learners** on a verified item set it to `pending_review` automatically (pulled from lessons). Counting distinct reporters stops one person from pulling an item alone.
- **Words (lexeme tasks, M7-07).** The same rules, per lexeme revision: two approvals verify a word (one when its `sources` include `owner`); a lead for the language counts as two; any reject sets `trust=rejected`; an edit creates a new lexeme revision (snapshotted in `lexeme_revisions`), sets it back to `pending_review` and opens a new `lexeme` task on which the editor's approval counts as one; skip changes nothing. `needs_lead` doesn't apply (it's a generated-item flag). A word suggested in the app is not decided by its suggester (`403 own_suggestion`, and it's left out of their queue), so another reviewer checks it (two others, or one lead). **Except a lead** (owner decision 2026-11-23): a lead reviewer for the word's language may decide their own suggestion (it stays in their queue), and their approval counts like any lead approval, so it verifies the word. `reviewed_by` gets `user:<id>` tags like items.
- **Words gate their items (rule 1, strictly).** An item is served (lessons, reviews, the course path, guidebook phrases, `POST /attempts`) only when its own trust *and* the trust of every lexeme it practises are servable (`verified`; plus `pending_review`/`ai_generated` with `SERVE_PENDING_CONTENT`). Rejecting or correcting a word takes its items out until the word is verified again; review cards of an unservable word drop out of `/reviews`. A corrected word doesn't change its items' text. **A corrected spelling re-sends its items for review** (owner decision 2026-11-23): when a word edit changes `text`, every *verified* item that uses the word (`item_lexemes`) goes back to `pending_review` with `reviewed_by` cleared, so a reviewer checks the item's text against the new spelling. Per item this is recorded with the usual task and decision rows, never a silent JSON edit: a `revoke` decision by the editor with the reason `word spelling changed: <old> → <new>` (shown in the item's history), on the item's open task if it had one the editor hadn't decided (that task is closed: its approvals were for the old spelling), otherwise on a `revision` task created already resolved; then one new open `revision` task with the same priority, which takes over the closed task's unresolved learner reports. So the item still has exactly one open task, nobody has decided it yet, and the editor may review the item too. Pending and rejected items are left as they are; a meaning-only correction (gloss, pos, dialect, register) changes no item. The export writes these items back as `pending_review` without a signature, and loading the exported JSON changes nothing.
- **Corrections and JSON.** After a reviewer edit the database is ahead of `content/`. The loader detects JSON that equals an *older* revision of the item and keeps the database version (reported as "export needed") instead of reverting the correction. `python -m tamka.content.export` writes reviewer corrections and trust back to JSON (docs/07 → Review workflow); loading the exported JSON is a no-op. The same holds for words: the loader keeps a corrected word when the JSON equals an older `lexeme_revisions` snapshot, and the export writes the corrected fields back and appends suggested words to `content/lexicon/<lang>.jsonl` (rejected suggestions stay in the database only).

### Voice (reviewer recordings, M7-08)

Reviewers can record an item's audio on the task card. Reviewers only (`403 forbidden_role` otherwise), session cookie, and the CSRF header on every change. What's stored and why: docs/09 → Voice recording (reviewers).

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/reviewer/voice-consent` | `{consent: {id, adult, training, open_dataset, credit, credit_name, dialect, age_range, consent_version, created_at} \| null, recordings}`: your current consent (the latest one not withdrawn) and how many recordings you have |
| POST | `/reviewer/voice-consent` | `{adult, training, open_dataset = false, credit = false, credit_name? (≤ 80), dialect? (≤ 40), age_range?: 18-24\|25-34\|35-44\|45-54\|55-64\|65+}` → `201` with the status above. `400 consent_required` unless `adult` (18 or over) and `training` (learners may hear it; training use) are both true; `400 validation_error` for `credit` without a name, a long field or an unknown age range. Text is NFC and whitespace-collapsed; `credit_name` is kept only with `credit`. Giving consent again adds a new row that becomes current (e.g. to change the optional choices); earlier recordings keep the consent they were made under. `consent_version` is the wording agreed to (`voice-v1`). Logged as `consent_given` |
| DELETE | `/reviewer/voice-consent` | Withdraw → `{deleted_recordings}`. Deletes every recording you made (objects and rows, each logged as `recording_deleted`), marks your consents withdrawn and clears the credit name (logged as `consent_withdrawn`). Idempotent. Uploads need a new consent afterwards |
| POST | `/reviewer/tasks/{id}/recording` | The **raw request body** is the recording (no multipart), `Content-Type: audio/webm`, `audio/ogg` or `audio/mp4` (codec parameters allowed), at most 512 KB (about 10 s is what the recorder sends) → `201 {id, item_id, url, content_type, speaker, created_at, item_revision, stale}`. The file is stored as recorded (no transcoding) at `audio/{lang}/{item_id}/native-{sha[:12]}.{webm\|ogg\|m4a}` and registered as a `native` audio asset of the task's item with `recorded_by` = you, `consent_id` = your current consent, `speaker` = your credit name if you chose credit, else `null`, and `item_revision` = the item's current revision (the clip is pinned to it). One recording per reviewer and item: recording again replaces (and deletes) your previous one; uploading the very same bytes again for a newer revision counts as a confirmation (below). Synthetic rows stay, so deleting the native clip falls back to TTS; learners get native audio first (`best_audio_by_item`). `items.audio_status` is refreshed. Errors: `403 consent_required` without a current consent; `400 audio_not_needed` for a word task or an item without audio; `415 unsupported_media_type`; `400 invalid_audio` when the bytes aren't the declared container (checked by magic bytes: EBML, `OggS`, `ftyp`) or empty; `413 recording_too_large`; `403 language_not_assigned`; `404 task_not_found`; `429 rate_limited` after 200 a day. Logged as `recording_uploaded` |
| POST | `/reviewer/recordings/{asset_id}/confirm` | Owner decision 2026-11-23: **a clip stays hidden after its item's text changes until it's re-confirmed.** A reviewer recording is pinned to the item revision it was recorded for; once the item has a newer revision (a reviewer correction, or a content change) the clip is `stale: true`: `best_audio_by_item` leaves it out, so learners and the reviewer card's `item.audio_url` get the synthetic clip if there is one, else no audio, and `audio_status` doesn't count it. The reviewer card shows it as "Recorded for an earlier version — confirm or re-record". Confirming re-pins it to the item's current revision → `200` with the recording (`stale: false`), refreshes `audio_status` and logs `recording_confirmed` (against the person who confirmed). Only the reviewer who recorded it or a lead for the item's language (`403 not_your_recording`; `403 language_not_assigned`); `404 recording_not_found` (unknown, or not a reviewer recording); `400 audio_not_needed` if the item no longer has audio. Already current: `200`, nothing changes or is logged. TTS clips aren't pinned (the TTS batch regenerates them), and the TTS batch ignores stale reviewer clips, so a stale item gets synthetic audio meanwhile |
| DELETE | `/reviewer/recordings/{asset_id}` | `204`. Deletes the object (unless another row uses the same key) and the row, refreshes `audio_status`, logs `recording_deleted`. Only the reviewer who recorded it, or an admin: `403 not_your_recording`; `404 recording_not_found` for an unknown id or audio that isn't a reviewer recording (TTS, the offline native uploader) |

## Evals (read-only, public)

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/evals/latest` | `{run:{id, created_at, git_sha, git_dirty, sets_manifest_sha} \| null, results:[...], routes:[...]}` |
| GET | `/evals/runs/{id}` | The full run: `run`, `config` (resolved systems, model revisions, prompt hashes, LLM cost), `hardware`, `timings_s`, `results`. 404 `run_not_found` |
| GET | `/quality` | What `/quality` shows: `{latest, headline_split, kpis, reviewers, auto_check_misses}` |

A result is `{system_id, lang_pair, split, set, task, metric, status, value, n, ci, ref_in_lexicon}`. `split` is `smoke | public-heldout | clean`. `status: "unsupported"` means the system can't translate the pair (NLLB has no Kalenjin): `value` and `ci` are `null`, never 0. `ref_in_lexicon` (lexicon-reading systems only) is the share of references the system could look up.

Routes (`model_routes`) are picked when a run is imported (`python -m tamka.evals.load ../../evals/results`): best chrF++ per target language and task, from `clean` results, else `public-heldout`. Never from `smoke`, never `dict-baseline`. Runs whose sets weren't frozen are refused, and a run id is imported once (immutable).

`kpis`: `verified_items`, `verified_languages`, `reported_share_30d` (verified items with a learner report in the last 30 days ÷ verified items), `reviewer_agreement_kappa` (`null` until it is measured) and `auto_check_reject_share` ("Caught by auto-checks"): of the bad generated drafts, the share the automatic checks rejected before review, i.e. caught ÷ (caught + missed), where caught = auto-rejected drafts that are bad (unless a lead labelled them good) and missed = drafts that passed every check but reviewers rejected or had to edit. It comes from the newest imported generation calibration report (docs/06 §4 → Calibration; `python -m tamka.evals.load ../../evals/results --calibration ../../ml/reports/generation-calibration.json`, stored in `generation_calibrations`, once per report id) and is `null` unless that report was measured on at least 50 reviewed drafts. `reviewers`: per language, the number of lead and regular reviewers (distinct people holding the reviewer role; counts only, no names) and `verified_items`, the language's verified lesson items (they sum to `kpis.verified_items`). `auto_check_misses` (M8-06, "What the auto-checks miss"): among generated drafts that passed every automatic check and were reviewed, `{report_id, reviewed, rejected, edited, rejected_without_reason, reasons: [{reason, drafts, share, reviewer_only}]}` (most frequent first; `share` = drafts ÷ `reviewed`; `reviewer_only` marks codes only reviewers can give, today `agreement_grammar`). From the same newest calibration report's `overall.reviewer_reasons`, behind the same bar: `null` unless that report was measured on at least 50 reviewed drafts, or when the report predates the breakdown.

## Rate limits and security

- Per-IP and per-session limits via middleware: auth 5/h, reports 20/day, attempts 600/h.
- All reviewer endpoints are audited in the `review_decisions` table; voice consent, uploads, confirmations and deletions in `voice_events` (M7-08).
- Audio URLs are signed for 1 h. No public bucket listing.
