# 10 — Testing and quality gates

## Test pyramid

| Layer | Tool | What | Where |
| --- | --- | --- | --- |
| Unit (API) | pytest | Grading table, FSRS rating mapping, streak and timezone, merge logic, content loader, decision rules | `apps/api/tests` |
| Contract | pytest + schemathesis (optional) | Every endpoint against `docs/05-API.md` shapes | `apps/api/tests/contract` |
| Unit (web) | Vitest + Testing Library | Player reducer, components (badges, options, feedback), formatting | `apps/web/**/*.test.tsx` |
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
5. Bundle budget: lesson route first-load JS ≤ 150 KB gzipped. `apps/web/scripts/route-js-budget.mjs` (`pnpm --filter web budget`) starts the production build, sums every script the page loads (gzip level 9) and fails over budget; `/` and `/learn` are reported for comparison. It runs in the Web job after Lighthouse.
6. Migrations upgrade and downgrade on a fresh DB.
7. Lighthouse (median of 3, mobile, production build): accessibility ≥ 0.9 fails the job; performance ≥ 0.9 is a warning until it is stable (owner, 2026-11-23), then it becomes an error. The median scores are in the job summary, and the HTML/JSON reports are uploaded as the `lighthouse-reports` artifact.

## Must-have test cases

- **Grading:** the full table in `docs/05-API.md`, plus NFD input, a mixed-case ĩ, and smart quotes.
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

## Accessibility audit log

| Date | Page | Tool / AT | Issues | Fixed in |
| --- | --- | --- | --- | --- |
| | | | | |
