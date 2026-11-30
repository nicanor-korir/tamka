# Decisions log

Every product and engineering decision for Tamka, newest first within each section. It's the one place to see **what was decided, by whom, and how to undo it**. The detailed notes stay next to each task in `docs/02-MVP-PLAN.md`.

- **Owner** = decided by the owner (quoted where possible).
- **Auto** = decided by the coordinator under the owner's blanket approval of 2026-11-24: *"I approve all changes to be done, continue with entire plans … auto approve to the best of this product roadmap, create a new file where i will see all decisions once done."* Each auto decision says why and how to reverse it.
- **Needs you** = things only the owner can do (server access, accounts, money, native-speaker judgement).

Standing rules that still hold: don't invent Kenyan-language content (new words stay `pending_review` until a native reviewer verifies them); every model goes in the licence register; no non-commercial licences; no secrets in git; LLM runs stay under their cost caps.

---

## Status at pause (2026-11-25)

Work stopped when the weekly usage limit was reached (resets 29 Nov). Main is green and deployed (staging runs `86ba2a8`).

**On main and live:** P1–P7 built, M8-02 Progress, M8-03 Settings + soft deletion + per-course goals, A-01 Admin console, S-01 security audit, M7-03 observability (self-hosted), M7-04 production prepared (not launched), M7-05 README/demo/model cards, R-09 own-voice pipeline, R-10 word review mode (`/reviewer/words`), 9 Kiswahili candidate batches (~260 words waiting for review).

**Finished on branches, not merged yet (resume the agent or merge after a green CI run):**
- `m8-05-sms` (phone + SMS sign-in, off by default): one e2e test fails with a strict-mode `getByRole('alert')` match (two alerts on /save). Fix the locator, re-run CI, then fast-forward main.
- `c-01-cleanup` (A3, A4, A6, A7, A8, A13, A14, /privacy and /terms, nightly-export check): built; its CI result was not checked before the stop. Merge `origin/main`, re-run CI, then merge.

**Still to do after those:** an accessibility sweep (automated parts; the screen-reader pass is yours, M7-01).

## Needs you

| What | Why only you | How |
| --- | --- | --- |
| Make your account an admin on staging (once) | Needs server access | `cd /opt/tamka && sudo -u deploy docker compose exec api python -m tamka.admin grant <your-email> admin` |
| Turn on sign-up notification emails | Needs server access | Add `REVIEWER_SIGNUP_NOTIFY=<your-email>` to `/opt/tamka/.env`, then `sudo -u deploy docker compose up -d --force-recreate api`. (Since C-01 each language's lead reviewers are emailed automatically; this line is for you) |
| Optional: set the contact on /privacy and /terms (C-01) | Needs server access | Staging's `.env` predates C-01, so the pages show the `EMAIL_FROM` address (a no-reply). To show yours: `cd /opt/tamka && echo 'CONTACT_EMAIL=<your-email>' \| sudo -u deploy tee -a .env >/dev/null && sudo -u deploy docker compose up -d --force-recreate api` |
| Read the /privacy and /terms drafts (C-01) | Your call (and, before a public launch, a qualified person's) | Open `https://tamka.nicanor.xyz/privacy` and `/terms`; tell us what to change. They describe only what the app does today (docs/09 → Privacy notice and terms) |
| Initialise off-server backups (P1) | Needs server access and you must keep the restic password | `cd /opt/tamka && sudo -u deploy sh backup.sh init` |
| Verify the 275 Hollis Nandi words | Native-speaker judgement | Edit `content/verify/kln-nandi-words.yaml` (`verified: yes` / `reject`), then run Actions → Units (`kln-nandi`, `1-16`) |
| Review the AI-proposed Kiswahili words and the template exercises | Native-speaker judgement | `/reviewer` on staging |
| Publish your Nandi word takes in the app (R-11) | Your recordings and your Mac | 1. On your Mac: `cd research/voices && uv run python -m tamka_voices.studio export-clips --speaker shoman_001 --lang kln-nandi` (writes a zip into your recordings folder and prints it: 105 word clips today). 2. Open `https://tamka.nicanor.xyz/admin/audio` → **Import studio recordings** → choose that zip → **Import** (the first time it asks for your voice consent: tick "Credit me by name"). Learners hear a clip once its word is verified |
| Record native audio | Your voice | Studio: `cd research/voices && uv run python -m tamka_voices.studio` |
| Write the 150-line clean Nandi eval set | Native-speaker judgement | Template `evals/templates/kln-nandi-clean.tsv` (steps inside) |
| Screen-reader pass (M7-01) | Manual check with VoiceOver / TalkBack | Lesson flow, settings, reviewer desk |
| Nothing to restart after this deploy (edge Caddy) | — | S-01 and M7-03 changed the staging Caddyfiles. Deploy staging now recreates `tamka-edge` by itself whenever a Caddyfile changed (A45), so there is no manual step. Check once after it: `curl -sI https://mediatamka.nicanor.xyz/` → `403`, `curl -s -o /dev/null -w '%{http_code}\n' https://tamka.nicanor.xyz/api/metrics` → `404`, and a lesson still plays audio. Only if that check fails: `cd /opt/tamka && sudo -u deploy docker compose up -d --no-deps --force-recreate tamka-edge` |
| Set a monthly spend limit for the Anthropic API key | Needs the console account | console.anthropic.com → Billing → Limits (the workflows have per-run caps; this caps the month) |
| Optional: give staging its own `ANALYTICS_SECRET` | Needs server access | Staging's `.env` predates M7-03, so the analytics key is derived from `SESSION_SECRET` (works). For a separate key: `cd /opt/tamka && printf 'ANALYTICS_SECRET=%s\n' "$(head -c 96 /dev/urandom \| base64 \| tr -dc A-Za-z0-9 \| head -c 64)" \| sudo -u deploy tee -a .env >/dev/null && sudo -u deploy docker compose up -d --force-recreate api` (actor keys change once; no data is lost) |
| Choose a code licence (M7-05) | Your call as the author | Default if you do nothing: **all rights reserved** (there is no `LICENSE` file, which means exactly that; the README says the code has no licence yet). Data and model licences are separate (docs/06 → Licence register) |
| D1: audio in production (M7-04) | Your call | Production starts without audio. Default as built: **option A**: reviewers stay on staging, and you record production's audio in production's `/reviewer/audio` (Needs audio); a copy-from-staging job can come later. Option B is in [docs/13 → D1](13-PRODUCTION-LAUNCH.md#d1-before-launch-where-reviewers-and-recordings-live) |
| Launch production (M7-04) | A server, a domain, Resend, an off-server backup target, the GitHub environment | [docs/13 → Your launch checklist](13-PRODUCTION-LAUNCH.md#your-launch-checklist-short); decide D1 (above) first |
| Record more of your own voice (R-09) | Your voice | About 20 more minutes of Kiswahili, then about 18 of Nandi (minimum 20 minutes each; 60 is the aim), in the studio (`cd research/voices && uv run python -m tamka_voices.studio`). Then follow `research/voices/RUNPOD.md` (docs/12) |
| Choose the Nandi base model (R-09) | Your call | **Sauti TTS** (ready now) or **Kakara** (needs the StyleTTS2 helper models approved first). The Nandi fine-tune config is refused until you choose |
| Fix `content/lexicon/kln-nandi.jsonl` in your local checkout | Only your checkout has it | Line 3 spans several lines; content tools need one JSON object per line. Join it into one line before committing (`pnpm content:validate` checks it) |
| A70: ML pipeline plan, what's left for you (R-12) | Your call, your email, your drive | The 14 decisions are answered ([docs/14 → Owner decisions, 2026-11-25](14-ML-PIPELINE-PLAN.md#owner-decisions-2026-11-25)). Still yours: (1) send [the AfriVoices request](outreach/afrivoices-access-request.md) and [the KalenjinAI email](outreach/kalenjinai-kakara-data-terms.md) and paste the answers into docs/06; (2) Brouhaha (GitHub MIT copy, Hugging Face copy or none) and SQUIM Objective (yes or no): [licences/brouhaha-squim.md](licences/brouhaha-squim.md); (3) review the `kln_g2p` rule table and choose the 20 tone pairs before the first training run; (4) your wife's studio consent; (5) create the encrypted backup once ([research/voices/README → Encrypted backup](../research/voices/README.md#encrypted-backup-of-recordings-and-voice-weights)) |
| Paid providers (Sentry, SMS) | Accounts and money | See "Waiting on accounts" below |

---

## 2026-11-25

### ML pipeline plan (R-12), owner
Answers to the 14 questions in [docs/14](14-ML-PIPELINE-PLAN.md#owner-decisions-2026-11-25), quoted there in full.
- **Owner:** Nandi voice: Kakara speaker adaptation first; Sauti TTS LoRA for Nandi second, on the same 20-minute dataset, only after the Kakara smoke run is rated, with `new_language_ok: true` for that one run. Combined smoke cap **$5**.
- **Owner:** `Tonykip/whisper-kalenjin-v3-turbo` and `Rekody/whisper-large-v3-turbo-kalenjin` (MIT) approved for **research evaluation only**.
- **Owner:** `google/madlad400-3b-mt` (Apache-2.0) approved for evaluation. It replaces NLLB in the back-translation check **only if it wins on the clean Nandi set**.
- **Owner:** AfriVoices-KE is **not used**, and nothing waits on it. Drafts of an access request and a KalenjinAI email about Kakara's training-data terms are ready for the owner to send. The open question is in the licence register.
- **Owner:** training on the USIU Kalenjin–Kiswahili corpus is approved (CC BY 4.0, attribution), deduplicated against every eval set. If the download takes more than a few minutes, stop and report.
- **Owner:** Silero VAD, pyloudnorm and DeepFilterNet are approved. Brouhaha and SQUIM Objective wait for the owner to read their restrictions ([docs/licences/brouhaha-squim.md](licences/brouhaha-squim.md)).
- **Owner:** GlotLID is approved.
- **Owner:** recording target: 60 minutes each from the owner and his wife in Nandi, 20 first. A corpus recording flow is built by another task.
- **Owner:** optional reviewer-written pronunciation notes. The owner chooses the 20 tone pairs and reviews the `kln_g2p` rule table before any training.
- **Owner:** budget: $2 baselines, $5 smoke runs, $10 two voices, $4 MT; the rest (about $3.15) is reserve.
- **Owner:** Kiswahili stays native-only. Sauti on Kiswahili sentences is parked.
- **Owner:** weights and recordings stay local, never on Hugging Face, with one encrypted copy on an external drive ([research/voices/README → Encrypted backup](../research/voices/README.md#encrypted-backup-of-recordings-and-voice-weights)).
- **Owner:** lock files stay the source of truth, and MLflow runs locally for comparison only ([ADR 0008](adr/0008-experiment-tracking.md); closes docs/06 §7).
- **Owner:** five Nandi reviewers get invites to the blind listening page, and results are reported with the number of listeners (task T12).

---

## 2026-11-24

### Account, settings and progress
- **Owner:** guest settings are saved on the server ("saved in server").
- **Owner:** account deletion has a **30-day grace period**, soft deletion only; **no user is ever permanently deleted**. After 30 days the default final action is `retain`: the account stays deactivated and everything is kept. Setting `ACCOUNT_DELETION_FINAL_ACTION=anonymise` removes the email and other direct identifiers (and deletes the voice recordings) instead. Built on branch `m8-03-followups` (docs/02 → M8-03).
- **Owner:** "this won't be launched in germany, so don't worry about GDPR". Launch market is Kenya. Note in docs/09: Kenya's Data Protection Act 2019 (s. 40) has a right to erasure; `anonymise` is the switch if needed.
- **Owner:** reports a deleted learner filed are kept ("used in the system").
- **Owner:** goals are personal: each course has its own daily goal plus a learning reason (new scope, **M8-03b Personal goals**).
- **Owner:** "native recordings only" applies everywhere audio plays, per user.
- **Owner:** Progress and Profile are built (they were paused on 2026-11-23; the owner's screenshot of the "Soon" links un-paused them).

### Reviewer sign-up (P7) and admin console (A-01)
_Owner answers pending at the time of the blanket approval; resolved as **Auto** below._

### Measurement (P6), owner
- No Opus run of the public held-out eval (Haiku results stand).
- The clean Nandi set stays private until its first run, then is committed and published; later rounds need a fresh set.
- The word-knowledge bar is 20 words for now, 100 later.
- Audio ratings wait until reviewers have done listen checks.

### Content and audio, owner
- Template exercises built from verified words still need review ("everything still needs to be verified").
- Every word gets a topic from its English gloss; six new topics (body, animals, nature, home, describing, actions) are units 11–16.
- The Hollis 1909 Nandi words are verified by the owner through `content/verify/kln-nandi-words.yaml`.
- Corrected words stay pending on a freshly loaded database until approved in `/reviewer` (accepted).
- Speak works on native clips first and on approved synthetic clips, labelled ("to scale we shall have to use something other than just recorded once").
- Sentence drafts are built a few units at a time, $0.50 cap per run; the Kiswahili unit order stays as built.
- Bot commits (Candidates, Units, Measure, Export) deploy staging automatically after green CI.

---

## Auto decisions (blanket approval, 2026-11-24)

| # | Area | Decision | Why | To reverse |
| --- | --- | --- | --- | --- |
| A1 | P7 | Leads see applicants' emails masked; admins see them in full | Leads only need to invite, not to contact | `apps/api/tamka/trust/applications.py` |
| A2 | P7 | Invitation links last 72 hours | People don't open invites within 15 minutes | Setting in `auth/magic.py` |
| A3 | P7 | New sign-ups also notify that language's leads automatically, in addition to `REVIEWER_SIGNUP_NOTIFY` | Leads recruit their own reviewers | **Done (C-01).** Once per address, never the applicant; leads who aren't admins see the applicant's email masked (as A1). To reverse: `REVIEWER_SIGNUP_NOTIFY_LEADS=false` in `.env` |
| A4 | P7 | The dialect/area an applicant gave is stored on their reviewer grant | Dialect-aware review later | **Done (C-01).** `reviewer_languages.area` (free text, not the review key `dialect`), shown on `/admin/people` and the reviewer's desk header. To reverse: stop passing `area=` in `trust/applications.py` → `invite` |
| A5 | P7 | "Overturned" share shows from 10 approvals | Smaller samples mislead | Constant in the applications code |
| A6 | A-01 | Granting a role from `/admin` emails the person a sign-in link | Saves a step; invites already do this | **Done (C-01).** The invitation's 72-hour link with "You can now review X" ("You're now an admin" for admins); "Email them a sign-in link" in the grant form, default on, also used by a row's Make lead / Make admin. To reverse: untick it, or default `send_email` to false in `admin/schemas.py` → `GrantIn` |
| A7 | A-01 | Removing a reviewer's last language also removes the reviewer role | No empty queues | **Done (C-01).** Console and CLI; two `revoked` events (the language, then the role). To reverse: `tamka.auth.grants.revoke_language` |
| A8 | A-01 | Backup and review-export jobs report their last run to the API; `/admin` shows it | The owner sees ops health without SSH | **Done (C-01).** `ops_heartbeats` (migration 0023) via `python -m tamka.admin heartbeat`; `backup.sh nightly` and the Export reviews workflow (`export-reviews.sh heartbeat`) report; `/admin` → Operations, red ("Overdue") after 36 h without a good run. To reverse: drop the `heartbeat` calls (the table is harmless) |
| A9 | A-01 | The CLI keeps logging every command; the console logs only real changes | Both are useful; no change | — |
| A10 | M8-02 | Activity (streak, calendar, minutes, XP) counts all languages; words, skills and units per language | Matches /learn | — |
| A11 | M8-02 | Skills use all answers (no 30-day window) | Few answers per learner so far; revisit at scale | `progress/summary.py` |
| A12 | M8-02 | No fifth phone tab; the streak on /learn links to /progress | Matches the mobile design | `lib/learn/nav.ts` |
| A13 | M8-02 | Add indexes on attempts, lesson completions and review tables | Those reads scan whole tables | **Done (C-01).** Migration 0023: partial per-learner indexes on `attempts`, `lesson_completions`, `review_sessions`; `review_logs` by card and by attempt; an EXPLAIN test. To reverse: drop them in a migration |
| A14 | M8-02 | Store daily-goal history so past days are judged against the goal of that day | Goals are now per course and editable | **Done (C-01).** `enrolment_goals` (migration 0023, backfilled from each enrolment's current goal); today always uses the current goal. To reverse: `tamka.progress.goal.daily_goals` returning no history |
| A15 | Content | Run Kiswahili candidate batches for the remaining topics (Haiku, $0.50 cap each, a fraction of a cent in practice) | Owner target 300 verified Kiswahili words; owner order "Kiswahili batches first"; every word lands as `pending_review` | Reject in `/reviewer` |
| A16 | Content | No more Nandi candidate batches | The model abstains on Nandi (0 proposed); Nandi grows from Hollis + native speakers | — |
| A17 | Observability | Self-hosted analytics, metrics and error log now; a vendor (Sentry/GlitchTip) can be plugged in later by env var | A vendor needs an account only the owner can open | Set `ERROR_TRACKING_DSN` later |
| A18 | M7-04 production | Production = the staging recipe on its own server (second Hetzner VM, own Caddy), not Vercel/Fly/Neon (ADR 0007) | Staging's recipe is proven; one bill; data on the owner's servers | ADR 0007; env changes only, except the web image |
| A19 | M7-04 production | Deploy production is manual only, approved in the GitHub environment `production`, and promotes the exact images staging runs (the sha must have passed CI on main and be what staging runs) | Nothing reaches learners untested or unapproved | `deploy-production.yml` → the check job |
| A20 | M7-04 production | Production loads verified items only and opens no review tasks; reviewers keep working on staging (docs/13 → D1, option A) | Rule 1 by construction; keeps the automatic review loop on staging | docs/13 → D1 option B |
| A21 | M7-04 production | Backups off-server only, a backup before every deploy (once the cron exists), a monthly restore drill; no plain dumps on the production disk | The backups must survive the server; personal data stays encrypted | `BACKUP_OFFSITE_ONLY` in `.env` |
| A22 | M7-04 production | A rollback swaps images only (no migrations, no content load), to a sha in `releases.log` | Alembic can't run an older head; migrations stay backwards-compatible | `deploy-production.yml` → Pull, release, restart |
| A23 | M7-04 production | With `--only-verified`, an item production serves that the JSON rejects stops being served; an unsigned edit keeps the last verified text until it is signed | A rejection must reach learners; an edit in review shouldn't blank a lesson | `tamka/content/load.py` → `_load_item` |
| A24 | S-01 security | A magic link signs in **only the browser that opens it**. The guest that asked for the link still has its progress merged into the account, but its own cookie stops working (`401`; that browser starts a fresh guest and signs in with its own link) | Before, anyone could ask for a link to someone else's address and be signed in as them once the owner clicked it (account takeover) | Not advised; `tamka/auth/session.py` → `resolve_learner` |
| A25 | S-01 security | Rate limits: 120 new guest sessions an hour per IP, 600 answers an hour per learner, 60 reports a day per IP (on top of 20 per learner) | Each guest is a database row, and free guests would multiply every per-learner limit; real learners stay far below these | `GUEST_SESSIONS_PER_HOUR`, `ATTEMPTS_PER_HOUR`, `REPORTS_PER_DAY_PER_IP` in `.env` |
| A26 | S-01 security | Request bodies are capped at 64 KB, 1 MB for raw recording uploads (which keep their own 512 KB check) | FastAPI reads a JSON body whole before validating it; one large POST could exhaust the API's memory | `tamka/core/bodylimit.py` |
| A27 | S-01 security | The enforced CSP is minimal (no framing, no plugins, no `<base>` hijacking, forms post to this site only); the full policy is sent **report-only** | A strict script policy needs nonces wired into Next; report-only shows what it would block without breaking pages | `apps/web/next.config.ts` → `securityHeaders` |
| A28 | S-01 security | The Security CI job (gitleaks over the whole history, pip-audit, `pnpm audit`, `caddy validate` of the staging and production Caddyfiles) is **blocking**: CI's Deploy staging hop needs it; every GitHub Action is pinned to a commit SHA | Everything was clean on 2026-11-24, so it could block from day one | `ci.yml` → `security` and the hop's `needs` |
| A29 | S-01 security | Two pnpm advisories are ignored: GHSA-x6wp-rfwh-hcx7 and GHSA-5854-jvxx-2cg9 name the npm package `content`, which here is our workspace folder, not a dependency | False positives (docs/security/2026-11-24-audit.md, I-1) | `package.json` → `pnpm.auditConfig.ignoreGhsas` |
| A30 | S-01 security | Timeouts: database connect 5 s and pool wait 10 s (pool 5 + 10 overflow per process); object storage connect 3 s and read 10 s, and storage down answers `503 storage_unavailable`; Resend connect 5 s | Requests and `/health/ready` fail fast instead of hanging | `core/db.py`, `storage/s3.py`, `auth/email.py` |
| A31 | Reviewer desk (main fix) | The reviewer queue lists lesson items before words (after priority, before age) | ~230 AI candidate words had buried the few lesson items and a correction's second-approval task | `tamka/trust` queue order (docs/05) |
| A32 | Content (main fix) | The Candidates workflow covers all 16 topics with English prompt hints, writes each new word's line in `content/topics/<lang>.yaml` itself, and runs the topic test before committing | A batch without topic lines had turned main red | `.github/workflows/candidates.yml`, `ml/configs/candidates.v1.yaml` |
| A33 | Content | 9 Kiswahili candidate batches ran (introductions, numbers, food, family, directions, time, work, feelings, market): about 233 words, plus 27 greetings, all `pending_review`; Haiku, a few cents in total | A15; every word waits for a native reviewer | Reject in `/reviewer` |
| A34 | M7-03 observability | No analytics opt-out toggle yet | The events are pseudonymous measurement of lessons (rotating actor key; no id, email, IP, user agent or free text; docs/09) | Add a setting and skip `emit` for learners who opt out |
| A35 | M7-03 observability | Retention: analytics events 400 days, caught errors 30 days; the purge runs in every deploy's release step (staging and production) | About 13 months allows year-on-year comparison; errors matter only while being fixed | `purge-analytics --older-than` in the release command |
| A36 | M7-03 observability | The analytics actor key rotates every 30 days | Limits how long one learner's events can be linked together | `ANALYTICS_KEY_ROTATION_DAYS` (0 = never) |
| A37 | M7-03 observability | Vendor error tracking stays off until an account exists (A17); errors stay in the JSON log and `/admin/errors` | Only the owner can open the account | Set `ERROR_TRACKING_DSN` |
| A38 | M7-05 portfolio | The demo assets are committed in git (`docs/assets`: GIF 7.2 MB, MP4 3.4 MB, WebP stills) | The README shows them with no external host; refreshed by hand from the Demo workflow | `docs/assets/README.md` |
| A39 | M7-04 D1 | Production starts **without audio**; option A is the default as built: reviewers stay on staging, production's audio is recorded in production's Needs-audio queue, and a copy-from-staging job comes later | Nothing to build before launch; audio isn't in git | docs/13 → D1 option B |
| A40 | M8-03 | Deletion's final action defaults to `retain` (owner, Kenya launch); `anonymise` is built and available | Owner: "no user is ever permanently deleted" | `ACCOUNT_DELETION_FINAL_ACTION=anonymise` |
| A41 | M8-03 | Finalising deletions runs first thing in the nightly backup cron (`backup.sh nightly` → `finalise-deletions`), on staging and production | The server's one cron; the snapshot then has the result; no new server step | `deploy/staging/backup.sh` |
| A42 | M8-03b | Per-course daily goals and a learning reason (owner scope); "native recordings only" applies everywhere audio plays (`tamka/voice/clips.py`) | Owner decisions of 2026-11-24 | `PATCH /v1/enrolments/{lang}`; the voice setting |
| A43 | R-09 own voices | LoRA rank 16 on the decoder by default (fits a 24 GB card); a `ref-prompt` baseline (stock Sauti prompted with your own consented lines) stays on; the Nandi fine-tune config is refused until you pick a base model | Cheapest run that fits the card; the baseline shows whether fine-tuning helps at all | `research/voices/configs/finetune.*.yaml` |
| A44 | R-09 own voices | No GPU rented yet. The research budget ledger shows $24.15 of $25 left; the plan is about $5 for both voices | Recording comes first (Needs you) | `research/voices/budget.json` |
| A45 | Integration | Deploy staging recreates the edge proxy (`tamka-edge`, or `caddy` in own-proxy mode) when a Caddyfile changed | Caddy reads its file only at start; no manual restart after a Caddyfile change | `deploy-staging.yml` → Copy the stack files |
| A46 | Integration | Migrations: `0021_soft_deletion` (M8-03), then `0022_observability` (M7-03), one head | Both branches had made a 0021 | — |
| A47 | Integration | Production's Caddyfile carries S-01's media-host rule (only `GET`/`HEAD` of `/<bucket>/audio/*`; writes 405, the rest 403) besides its headers and the `/metrics` block; production's `init-env.sh` writes and checks the new settings (S-01 limits, M7-03 analytics, M8-03 final action) | Production must be at least as strict as staging | `deploy/production/` |
| A48 | Integration | The root error boundary (`app/error.tsx`) is plain markup: no `next/link`, no imports beyond React | It ships with every route; `next/link` there put the lesson route over its 150 KB budget | `apps/web/app/error.tsx` |
| A49 | R-10 word review | Word review is its own page, `/reviewer/words`, one word at a time with the list beside it, linked from the desk as "Review words (N)"; the desk keeps its one-task card for everything else | Hundreds of words need a flow tuned for speed; the desk's full card (history, used-by, recorder) stays one click away | `apps/web/app/reviewer/words/` |
| A50 | R-10 word review | No batch endpoint: each word is one `POST /reviewer/tasks/{id}/decision`; key repeat is ignored and there's no "approve all" | Same rules, audit and idempotency as today, nothing new to secure; the brief asks for one keypress per word | — |
| A51 | R-10 word review | Topics and a source's `form_short` / `variants` are read by the API from the deployed `content/` (`CONTENT_DIR`, default the repo's, `/srv/content` in the image), cached per file; no migration | They live in content/ by design (owner-editable topics; content-only source forms), and a migration would have collided with the parallel integration | Cleanup wave: columns on `lexemes`, filled by the loader |
| A52 | R-10 word review | A word's source is one value, the first that applies: AI candidate, Hollis 1909, suggested in the app, owner, starter kit, other | One filter, no overlapping counts | `tamka/trust/words.py` → `word_source` |
| A53 | R-10 word review | "Topic, then A to Z" orders topics by unit order (greetings first) and words accent-insensitively; it's the default on the page | Matches how the units are built; "oldest first" is the other option | `lib/trust/words.ts`, `tamka/trust/words.py` |
| A54 | R-10 word review | The reject picker has the brief's four reasons on keys 1 to 4 (not a real word = `made_up_word`, wrong meaning, wrong spelling = `spelling`, other); `other` becomes a reviewer reason code (it was learners' only) | The /quality breakdown keeps its codes; "other" is counted as itself | `tamka/trust/reasons.py` |
| A55 | R-10 word review | The inline correction edits word, meaning and part of speech only; Enter saves, Escape cancels; dialect, politeness and notes are corrected on the desk's word card | Fast path for the common fixes; the rest stays where it was | `WordReview.tsx` |
| A56 | R-10 precedence | The owner verification file never overturns a decision made in `/reviewer`: `units verify` skips it, and the content load keeps the database's decision (`kept_in_app`) for a line carrying the file's stamp. The file may still change its own decisions | Two places to decide one word must not undo each other; first decision wins, and an app decision is changed in the app | `ml/tamka_ml/units/verify.py`, `tamka/content/load.py` → `_decided_in_app_over_file` |
| A57 | R-10 desk | A long token on a card (a sha256, a long batch id) is cut with an ellipsis, its full value in `title`, with a 44 px Copy button | The demo's "Prompt template sha256" ran past the card | `app/reviewer/LongValue.tsx` |
| A58 | R-10 desk | "N tasks left" on the desk counts every task (the API's `total`), not just the page | It said "50+" | `ReviewerDesk.tsx` |

| A59 | C-01 | Heartbeats: a job is **Overdue** (red) with no successful run in 36 hours or never; a failed run after a good one is **Failed** (amber) until then; summaries are the job's own words, scrubbed and cut to 200 characters; 90 days kept | Two missed nights with slack for GitHub's late schedules; nothing personal in ops data | `tamka/admin/ops.py` (`STALE_AFTER`, `KEEP`) |
| A60 | C-01 | Only export runs that could commit report a heartbeat (the schedule, or by hand on main without dry run); a failure to report never fails a job | A dry run isn't the nightly export; the missing report is itself the alarm | `.github/workflows/export-reviews.yml` → Report the run |
| A61 | C-01 | Goal history is per learner-local day (a second change the same day replaces the first); today uses the current goal; a day before the first stored change uses that change; backfill = each enrolment's current goal from its `created_at` (UTC) date | Matches /learn's ring for today; the past before 0023 is unknown, so it keeps today's behaviour | `tamka/progress/goal.py` |
| A62 | C-01 | The applicant's area is a separate free-text column (`reviewer_languages.area`), not the `dialect` review key; a later sign-up's area replaces it, one without keeps it | Free text must never decide what someone may review | `tamka/auth/grants.py` → `grant_reviewer` |
| A63 | C-01 | A console grant to an account scheduled for deletion sends no email; the CLI still sends none | A closed account shouldn't be invited back by a side door; the CLI is the quiet fallback (A9) | `tamka/admin/people.py` → `_grant_email` |
| A64 | C-01 | `/privacy` and `/terms` are drafts written only from docs/09 and the built behaviour, with "Draft: last updated <date>"; the contact comes from the API (`GET /v1/legal`, public: `CONTACT_EMAIL`, else the `EMAIL_FROM` address); `init-env.sh` writes `CONTACT_EMAIL` = your email on new servers | One source for settings (the API already has `EMAIL_FROM`); production's web container has no `.env` | `apps/web/app/privacy`, `apps/web/app/terms`, `tamka/account/legal.py` |
| A65 | C-01 (P1) | The nightly export needs no deploy key or token: it pushes with the job's `GITHUB_TOKEN`, and `main` has no protection or rulesets (checked 2026-11-25); the one scheduled run so far had no decisions to commit | Verified with the GitHub API; Candidates pushes the same way | docs/11 → Nightly export (what to do if main is ever protected) |
| A66 | M8-05 phone sign-in | Built **off** (`SMS_PROVIDER` empty) with Africa's Talking, Twilio and a console provider behind one interface. A code is 6 digits, HMAC-stored, 10 minutes, single use, **bound to the browser that asked** (so only that browser is signed in, S-01), 5 tries; per number 1 a minute, 5 an hour, 10 a day and 10 wrong tries a day; codes go to **Kenyan numbers only** (`PHONE_COUNTRIES=254`). /save leads with "Continue with phone number" and keeps the email form under it (no Google button: not built); an account can add a number from /settings and remove it unless it's the only way in | No provider account yet; binding the code to its session needs no extra merge rule; the country list stops SMS pumping (paid texts to premium numbers abroad); keeping the email form inline keeps email sign-in one step | `SMS_PROVIDER` + keys (docs/13 → Phone sign-in); `PHONE_COUNTRIES`; the limits in `tamka/auth/phone.py` |
| A67 | R-11 studio clips in the app | The owner's studio takes of **words** are published as native word clips: exported on the Mac (`export-clips`; accepted take, else the newest; mapped to one lexeme by the script's reference or exact text; sentences and ambiguous lines skipped), uploaded on `/admin/audio`, stored **as the uploading admin's word recordings under their own voice consent with credit** (so withdrawal and deletion work as for any recording), idempotent by WAV sha256; reviewers' clips are kept unless "Replace existing native clips" is ticked; a newer take replaces the admin's earlier import (deleted, logged). Takes not exported stay local (training only) | Reuses the reviewer-recording rules and gates rather than a new kind of clip; the admin's consent is the in-app record of the publication, and the zip carries the studio consent; skipping by default protects other reviewers' work | `tamka/admin/studio.py`, `tamka_voices/studio/export_clips.py`; migration `0025_studio_clips` |
| A68 | Owner's direct Nandi verifications (2026-11-25) | The owner's 28 Nandi words verified by editing the lexicon stand (the lead's decision). Their review trail is **backfilled**, not rewritten: `python -m tamka.admin backfill-content-approvals` makes the owner the Nandi lead and adds one `approve` decision per owner-signed verified word without an approval, dated to the content commit and marked in `correction` (`note`, `content_commit`); no word changes. The release step runs it when `OWNER_EMAIL` is set (staging: from the repository variable). Bulk verification next time goes through `/reviewer/words` or the verify file + Units, which keep the trail. The Hollis invariant test is now "never verified without a signature" | Keeps one record of who verified what without a migration (the note rides in the decision's JSONB, which approvals don't otherwise use); idempotent and append-only, so safe on every deploy | docs/07 → Verifying words in bulk; `tamka/trust/backfill.py`; set `OWNER_EMAIL` |
| A71 | L-02 brand, link previews and SEO | The existing waveform mark (`components/Logo.tsx`) is the brand mark; static copies in `design/brand/`. Favicons, apple icon, manifest icons and 1200×630 social cards are **drawn in code** with `next/og` (default font, colours mirrored from the light tokens and tested against `design/tokens.json`); only `favicon.ico` is a committed binary, made by `scripts/make-favicon.mjs`. Root metadata: `metadataBase` from `SITE_URL` (else `WEB_BASE_URL`, else the staging origin), title template, OG/Twitter defaults; public pages get a canonical link, every other page `noindex` (a test walks every page). Indexing stays **off on staging** (Caddy's `X-Robots-Tag`, kept, plus `SITE_INDEXING=off` for new staging servers) and **on in production**; robots.txt never blocks public pages or images, so link previews work either way. Landing JSON-LD: Organization, WebSite, one Course per available language | Shared links showed broken images; drawing images in code needs no design tool or binary pipeline and stays on-brand when tokens change; runtime env lets one image serve staging and production | `docs/brand.md`; delete the `app/*-image.tsx`, `icon*`, `manifest.ts`, `robots.ts`, `sitemap.ts` files; set `SITE_INDEXING` |
| A72 | L-01 landing try-it slider | The hero card is a slider with one slide per live language in `DEMO_LANGS` (`apps/web/lib/landing/demo.ts`: Kiswahili, Nandi), each that language's `GET /v1/demo/item?lang=` sample, so its text and options are a verified item from content/ (Nandi today: `kln-nandi.u01.l01.i01` "Chamgei", lexeme `kln-nandi.chamgei`, with that item's own options Hello / How are you doing? / Bye bye). A language the API doesn't list as core/beta, or without a sample, gets no slide. It auto-advances every 5 s (wrapping) until any hover, focus, tap or key in the card, which stops it for good; Pause/Play restarts it. After Check it moves on after 2.5 s to the next unfinished language and stays on the last; a tap during the beat (Try again) cancels. Under reduced motion (OS or /settings) nothing moves by itself, the swap is instant and Pause/Play is hidden | The owner's brief; reusing the demo endpoint keeps the "no invented text" rule without new API; stopping on any interaction never pulls the card from someone using it; ending on the last slide leaves "Try the whole lesson" in front of them | Remove a code from `DEMO_LANGS`; timings in `apps/web/lib/landing/slider.ts` |

_More rows are added as each piece of work lands._

---

## Waiting on accounts (built where possible, switched off)

- **Error-tracking vendor** (Sentry free tier or self-hosted GlitchTip): interface ready; needs an account and a DSN.
- **SMS sign-in** (M8-05, Africa's Talking or Twilio): **built and switched off** (2026-11-25, A66). Needs a paid account and its keys, ideally a registered sender ID ("TAMKA"), then four lines of `.env` and an api restart: [docs/13 → Phone sign-in](13-PRODUCTION-LAUNCH.md#phone-sign-in-m8-05-optional) (Africa's Talking recommended for Kenya: price and local routes). Name the provider in the privacy notice first (docs/09 → Phone numbers).
- **Production hosting** (M7-04 production): prepared and rehearsed in CI (docs/13, ADR 0007); needs a server, a domain, a Resend domain and an off-server backup target.
- **A GPU for the own-voice fine-tunes** (R-09): not rented yet; about $5 of the $25 research budget once the recordings are in (`research/voices/RUNPOD.md`).

## Still paused by the owner
- Sheng and Kenyan English courses (Sheng reviewers can sign up).
