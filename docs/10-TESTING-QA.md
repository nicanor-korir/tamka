# 10 — Testing and quality gates

## Test pyramid

| Layer | Tool | What | Where |
| --- | --- | --- | --- |
| Unit (API) | pytest | Grading table, FSRS rating mapping, streak and timezone, merge logic, content loader, decision rules | `apps/api/tests` |
| Contract | pytest + schemathesis (optional) | Every endpoint against `docs/05-API.md` shapes | `apps/api/tests/contract` |
| Unit (web) | Vitest + Testing Library | Player reducer, components (badges, options, feedback), formatting, the shared grading table | `apps/web/test/**/*.test.{ts,tsx}` |
| E2E | Playwright | PRD journeys 1–4, keyboard-only lesson, offline cached lesson, auth merge | `apps/web/e2e` |
| Accessibility | @axe-core/playwright | Every route, light and dark | in e2e |
| Lighthouse | @lhci/cli | `/` and `/lesson/sw.u01.l01` on the production build, mobile (Lighthouse's default), 3 runs, median | `apps/web/lighthouserc.json`, Web job |
| Content | `pnpm content:validate` | Schema, NFC, ids, references, distractor sanity | CI |
| ML | pytest + small fixtures | Metric correctness (chrF++ vs a sacrebleu reference value), manifest check, determinism with a seed | `ml/tests` |

## Quality gates (CI must pass)

1. Lint, typecheck and unit tests pass (web, api, ml).
2. Content validation passes.
3. E2E smoke on PRs (journey 1 plus a keyboard-only lesson); the full suite runs nightly.
4. Axe: 0 critical or serious violations.
5. Bundle budget: lesson route first-load JS ≤ 150 KB gzipped. `apps/web/scripts/route-js-budget.mjs` (`pnpm --filter web budget`) starts the production build, sums every script the page loads (gzip level 9) and fails over budget; `/` and `/learn` are reported for comparison. It runs in the Web job after Lighthouse. Parts of the lesson route that appear only after a tap or at the end (quit dialog, review done, trust and report sheets, the Speak recorder) load on demand: `lazyComponent` in `apps/web/lib/lazy.tsx` (React.lazy in its own Suspense boundary) rather than `next/dynamic`, whose loader machinery alone cost about 2.5 KB gzipped of this route (M7-06), or an `import()` on the tap itself (Speak).
6. Migrations upgrade and downgrade on a fresh DB.
7. Lighthouse (median of 3, mobile, production build): accessibility ≥ 0.9 fails the job; performance ≥ 0.9 is a warning until it is stable (owner, 2026-11-23), then it becomes an error. The median scores are in the job summary, and the HTML/JSON reports are uploaded as the `lighthouse-reports` artifact.
8. Doc links (M7-05): every relative link and image in the README and the docs (README.md, CLAUDE.md, KICKOFF_PROMPT.md, docs/, research/, evals/README.md) points at a file that exists, and every `#anchor` at a heading there (GitHub's slugs). `python3 scripts/check_links.py` in the Content job; tests in `scripts/tests/test_check_links.py`. External links are checked weekly and on demand by the **Links** workflow (`.github/workflows/links.yml`), as warnings only: they never fail a build.

## Must-have test cases

- **Grading:** the full table in `docs/05-API.md`, plus NFD input, a mixed-case ĩ, and smart quotes.
- **Grading parity (M7-02):** one shared table, `testdata/grading-cases.json`, is run by both suites: pytest (`apps/api/tests/test_grading_table.py`, against `tamka.grading`, the reference) and Vitest (`apps/web/test/grading/table.test.ts`, against the TypeScript port in `apps/web/lib/grading`). It covers `normalize`, `fold`, Damerau-Levenshtein, `grade_text` (verdict, `correct_answer`, tip and `diff`), `grade_choice` and `grade_taps`. Expected values are written by hand, never generated; NFD inputs are spelled with `\u0303` escapes. To change grading: change the Python, add the case to the table, then make the TypeScript agree.
- **Offline lesson (M7-02):** `apps/web/e2e/offline.spec.ts`. A guest opens `sw.u01.l01` online and waits for `main[data-offline-ready]` (the service worker has cached the page, its scripts and the `?offline=1` answer key; the test checks Cache Storage too). Then `context.setOffline(true)`, and the whole lesson is finished: every answer shows the provisional feedback with "Saved offline. We'll check it when you're back online.", and the end shows the pending state with no numbers. Back online (`setOffline(false)` plus an `online` event), the queue syncs: all 9 `POST /attempts` carry the raw answer only (no verdict) and come back with the server's verdict, `/complete` returns the server's numbers (+24 XP, 100%), `GET /courses/sw/path` shows the lesson done, and "See your results" shows them. Every attempt carries its own `idempotency_key`; posting all 9 again (a second sync) returns the same verdicts and logs nothing (the lesson has no run to resume afterwards), and the same key with another answer is `409 idempotency_key_reused`. A sign-out test signs in, queues one answer offline, makes `POST /attempts` fail with 503, and checks the confirm ("Sign out and discard 1 unsynced answer?", focus on "Stay signed in", axe, Escape returns focus to Sign out), then discards and signs out: `/me` is 401, the IndexedDB queue is empty and the lesson page and answer key are gone from Cache Storage. A second test reloads the cached lesson offline and answers an item. The service worker registers under `next dev` only with `NEXT_PUBLIC_ENABLE_SW=1`, which `playwright.config.ts` sets on the web server it starts (so every spec runs with the worker installed); against a reused local server started without it the offline spec skips, in CI it never does. Unit side: `apps/web/test/offline/` (queue and sync with the in-memory store, the same idempotency key on every retry, provisional grading, the player with a failing `fetch`, and the sign-out clearing) and `apps/web/test/signout.test.tsx` (the Sign out flow and its confirm dialog). API side: `apps/api/tests/test_attempt_idempotency.py` (replay, timing fields ignored, 409 on a reused key, keys scoped per learner, review answers reviewed once, no extra XP, the concurrent-insert race) and a merge test in `test_auth.py`.
- **Reviewer recording (M7-08):** `apps/web/e2e/voice.spec.ts` against the real API, database and object storage (CI starts SeaweedFS with `docker compose up -d --wait storage` and `storage-init`), recording from Chromium's fake microphone (`--use-fake-device-for-media-stream`, `--use-fake-ui-for-media-stream` in `playwright.config.ts`). A Gĩkũyũ reviewer opens a `ki.u01.l02` item with audio: Record opens the consent dialog (axe on both steps; Agree stays disabled until both required boxes are ticked), then record → stop → upload (201) → the task detail has the recording and `audio_source: native` → play → reload → delete; then record again and "Withdraw voice consent" deletes it. API: `apps/api/tests/test_voice.py` (consent validation, no upload without consent, magic bytes/size/type, re-record replaces, owner/admin delete, withdrawal deletes and logs, append-only triggers, learners hear native then synthetic after a delete). Unit: `apps/web/test/reviewer/voice.test.tsx` with a fake MediaRecorder and getUserMedia (consent gate, record → replay → upload → delete, 10 s auto-stop, microphone blocked / missing / unsupported, keys in the dialog never decide the task, withdraw). Screenshots of the recorder and both consent steps: `screenshots.spec.ts` (`reviewer-*.png`).
- **Speak (M7-06):** `apps/web/e2e/speak.spec.ts`. A Kiswahili reviewer first records `sw.u01.l02.i01` through the item recording API (CI has no other learner-facing clips), then a guest, keyboard only, opens Speak on that item, records from the fake microphone, stops, plays the take and the native clip; axe on the panel; every request the context makes is checked: nothing to a recording path, no audio content type, no body starting with WebM/Ogg/MP4 bytes, no attempt from Speak. A context whose `getUserMedia` rejects with `NotAllowedError` shows "Microphone is blocked" and the item can still be answered; a context without `MediaRecorder` has no Speak button. Unit tests: `test/voice/recorder.test.ts` (the shared recorder's state machine) and `test/lesson/speak.test.tsx` (mic released on Stop, 10 s auto-stop, take revoked on the next item).
- **Profile and settings (M8-03):** `apps/web/e2e/settings.spec.ts`. A guest answers a Gĩkũyũ listening item without its tilde (almost), turns on Strict tildes in `/settings` ("Strict tildes on. Saved."), and the server now grades the same answer incorrect (CLAUDE.md rules 4 and 8). Two signed-in learners each finish a lesson; one downloads their data and the file holds their email, answers and cards and nothing of the other's. A signed-in reviewer's page and the delete dialog pass axe in light and dark (screenshots `settings-user-desktop-*`, `settings-delete-desktop-*`); Escape keeps the account; typing "delete" deletes it, `/api/v1/me` is `401`, and the same email signs up to a new, empty account. Theme Dark and Reduce motion survive a reload and are on `<html>` when parsing ends (no flash), and are stored on the learner. Test mic hears the fake microphone and makes no non-GET request. `a11y.spec.ts` covers `/settings` as a guest and as a visitor. API: `apps/api/tests/test_account.py`. Unit: `test/settings.test.tsx`, `test/lesson/player.test.tsx` (playback speed, hint behind "Show the meaning").
- **Admin console (A-01):** `apps/web/e2e/admin.spec.ts`. An admin (who also reviews Kiswahili) opens `/admin` from the reviewer desk's Admin button, grants a Nandi lead by email on `/admin/people` ("Tamka created an account"), finds them by email search, then filters the audit log to Nandi grants and sees the row by this admin; axe light and dark on the overview, people, audit, reviewer quality and audio pages with the e2e database's real data. A Kiswahili lead sees no Admin button, gets the gate on `/admin/people` and `403` from every `/api/v1/admin` route (grant too); a visitor without a session is redirected to `/save`. `e2e/a11y.spec.ts` runs the M7-01 checks (axe, keyboard focus, touch targets, reduced motion) on the five admin pages as an admin. API: `apps/api/tests/test_admin_console.py`. Unit: `test/admin.test.tsx`. Screenshots: `admin-overview-*`, `admin-people-*`, `admin-audit-*`, `admin-reviewers-*`, `admin-audio-*`.
- **Reviewer sign-up (P7):** `apps/web/e2e/reviewer-signup.spec.ts`. An applicant offers to review Sheng on `/reviewers/join` (level, area, "I can record audio", consent); the outbox (`EMAIL_OUTBOX_DIR`) has the thank-you email (no link) and the owner notice for `REVIEWER_SIGNUP_NOTIFY` (playwright.config.ts) with a link to `/reviewer/applications`; a Sheng lead opens the page from the reviewer desk's Applications button, sees the masked email, axe light and dark, invites; the invitation's link signs the applicant in on `/reviewer?welcome=1` (welcome, axe, Got it moves focus to the queue). A Nandi lead declines a second sign-up with the polite email. API: `apps/api/tests/test_reviewer_interest.py` (fields, honeypot, per-email limit, emails once per new sign-up, fail soft), `test_reviewer_applications.py` (who sees what, masking, invite grants and emails a 72 h link, lead only by admins, a failed email keeps the sign-up, decline, append-only `role_events` without email, the agreement figure), `test_reviewer_emails.py`. Unit: `test/reviewers.test.tsx`, `test/reviewer/applications.test.tsx`, `test/auth.test.tsx` (`next` after sign-in). Screenshots: `reviewers-join-*`, `reviewer-applications-*`, `reviewer-welcome-*`.
- **Progress (M8-02):** `apps/web/e2e/progress.spec.ts`. A guest plays `sw.u01.l01` by keyboard in the player, then opens /progress from the sidebar: the streak tile says 1 day, "Answers right" counts every answer, today's calendar cell is practised, unit 1 shows 1 lesson done, the words table lists the lesson's words weakest first with links to their word pages (axe on that page; sorting by Word is a link). At phone width there's no Progress tab and the streak on /learn leads to /progress (brand-new: "Start lesson" → lesson 1); no session → /start. `a11y.spec.ts` audits `/progress` brand-new and after two lessons with wrong answers (desktop light and dark, phone). API: `apps/api/tests/test_progress_summary.py` (calendar months and local days, goal minutes, week XP, longest streak, the skill mapping, weakest skill, units), `test_progress_api.py` (contract, after a lesson, the enrolment's daily goal, all-language activity vs per-language words, local date in the learner's zone, unservable words drop out, a constant number of SQL statements as history grows). Unit: `test/progress.test.tsx`. Screenshots: `progress-*`, `progress-returning-*`.
- **Lesson:** a wrong item re-queues once. Quitting mid-lesson keeps the attempts but doesn't complete the lesson.
- **FSRS:** Again/Hard/Good/Easy update `due` monotonically as expected. Card state round-trips through JSON.
- **Streak:** a lesson at 23:50 Nairobi time and another at 00:10 counts as two days. DST in Berlin doesn't break it.
- **Trust:** a pending item is never served when the flag is off (a property test over random content). Two approvals give verified. An edit gives a new revision plus pending. Three reports give pending.
- **Merge:** guest cards merged into a user with overlapping lexemes keep the later `last_review`.
- **Security:** reviewer endpoints return 403 for learners. CSRF is required on POST. Rate limits return 429.

## Manual QA before release

- [ ] Real phone (Android mid-range, Chrome) on throttled 3G: landing → lesson → complete.
- [ ] VoiceOver (iOS Safari) and TalkBack: a full lesson.
- [ ] Dark mode on every page.
- [ ] Nandi item with missing audio shows "Audio coming soon", and `listen_type` items are skipped.
- [ ] `/quality` numbers match the latest results JSON.
- [ ] Shared device (owner decision 2026-11-23): signed in, open a lesson, go offline in devtools, answer one item, come back online with `/api/v1/attempts` blocked (devtools → Network request blocking), press Sign out on /learn: the confirm names 1 unsynced answer, Escape keeps it, "Sign out and discard" signs out; in devtools → Application, IndexedDB `tamka-offline` → `queue` is empty and Cache Storage has no `tamka-pages`/`tamka-api`/`tamka-audio` entries. With the network off, Sign out says you're offline and deletes nothing.

## Accessibility audit (M7-01)

### Automated, every CI run (`apps/web/e2e/a11y.spec.ts`)

16 pages and states: landing, onboarding, /learn, a unit guidebook, a lesson (an item, and with the feedback sheet), lesson complete, the review hub, a review session, /lexicon, /quality, /save, /reviewers/join, the reviewer gate, the sign-in callback error, and 404. For each one:

- **axe** with the WCAG 2.0/2.1/2.2 A and AA rule sets plus best practice, at desktop in light and dark and at phone width (390 px) in light. **Critical and serious findings fail CI.** Moderate and minor findings go to the `a11y-report` artifact and are triaged below.
- **Keyboard:** the first Tab lands on "Skip to main content". Every Tab stop (up to 40) shows a visible focus indicator: a 3 px `--focus` outline, either from the component or from the global `:where(...)` fallback in `globals.css`.
- **Touch targets** of at least 44 × 44 px at 390 px for buttons, inputs and button-like links (links in running text are exempt).
- **Reduced motion:** with `prefers-reduced-motion: reduce`, nothing animates for longer than 50 ms. A global rule in `globals.css` enforces it.

The reviewer desk with a task open, the report sheet and the badge explainer are checked by axe in `trust.spec.ts`; the styleguide in `styleguide.spec.ts`.

### Manual screen-reader pass (owner; can't be automated)

Do it on a production build. VoiceOver: macOS Safari, then iOS Safari. TalkBack: Android Chrome.

1. **Landing → onboarding:** each language card reads its name and status ("Coming soon" for Gĩkũyũ, Sheng and Kenyan English); the Gĩkũyũ "Help us build it" link says where it goes.
2. **Lesson, one item of each type:** the prompt is read first; options read as buttons with their number; Gĩkũyũ and Nandi text is read with the right language (`lang` attributes); after Check, the feedback is announced without moving focus away from the sheet.
3. **Listening item:** the play button, "0.7× speed" and the special-letter keys (ĩ, ũ) are named; typing works with the screen reader's input mode.
4. **Match pairs:** a selected tile is announced as selected, and pairing is announced.
5. **Lesson complete → /learn:** the streak and daily-goal ring are read as text ("6 of 10 minutes today"); locked lessons say why they're locked.
6. **Review hub:** the headline number matches the nav badge; the "Why now?" chart has a text alternative and a data table.
7. **Trust:** the badge opens its explainer as a dialog; Escape closes it and focus returns to the badge; "Report a problem" sends and announces the result.
8. **Reviewer desk:** the queue, the task card and the A, E, R and S shortcuts are reachable and announced.

Record each pass in the log below (date, device and AT, what failed).

### Audit log

| Date | Page | Tool / AT | Issues | Fixed in |
| --- | --- | --- | --- | --- |
| 2026-11-23 | all pages | code review before writing the audit | no skip link; focus rings only on design-system classes; reduced motion handled only for the voice orb; no styled 404 | M7-01 (skip link, `:where()` focus fallback, global reduced motion, `not-found.tsx`) |
| 2026-11-23 | 16 pages × 3 themes/sizes | axe (CI run 45129418120) | **0 critical or serious.** Moderate and minor findings are in the run's `a11y-report` artifact | — |
| 2026-11-23 | 16 pages | reduced-motion check | none animating | — |
| 2026-11-23 | 16 pages | keyboard and touch-target checks | failed on test logic only: Next.js dev tools (`nextjs-portal`, dev builds only) had no ring; pages that focus a control on load moved the Tab start; the trust badge's 44 px `::after` hit area and decorative `<span>` chips were measured as targets. No real issue found | check logic fixed in M7-01 |
| 2026-11-23 | /learn (phone) | touch-target check (CI run 45131233449) | the language switcher's links (`a.tk-lang`) were 40 px tall | `.tk-lang` `min-height` 40 → 44 px in `design/tamka.css` and `packages/ui/tamka.css` |

### Offline (M7-02) coverage

`apps/web/e2e/offline.spec.ts` finishes a cached lesson with the network off, reconnects, and checks that the server re-graded every queued attempt, completed the lesson and that the done page shows the server's numbers. **Not covered by e2e:** reloading a cached lesson while offline. Under `next dev` (which e2e uses) the reloaded page can't boot its dev chunks from the cache; check it by hand on a production build (`pnpm --filter web build && pnpm --filter web start`, open a lesson, go offline in devtools, reload).
