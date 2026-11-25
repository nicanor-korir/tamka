# Decisions log

Every product and engineering decision for Tamka, newest first within each section. It's the one place to see **what was decided, by whom, and how to undo it**. The detailed notes stay next to each task in `docs/02-MVP-PLAN.md`.

- **Owner** = decided by the owner (quoted where possible).
- **Auto** = decided by the coordinator under the owner's blanket approval of 2026-11-24: *"I approve all changes to be done, continue with entire plans … auto approve to the best of this product roadmap, create a new file where i will see all decisions once done."* Each auto decision says why and how to reverse it.
- **Needs you** = things only the owner can do (server access, accounts, money, native-speaker judgement).

Standing rules that still hold: don't invent Kenyan-language content (new words stay `pending_review` until a native reviewer verifies them); every model goes in the licence register; no non-commercial licences; no secrets in git; LLM runs stay under their cost caps.

---

## Needs you

| What | Why only you | How |
| --- | --- | --- |
| Make your account an admin on staging (once) | Needs server access | `cd /opt/tamka && sudo -u deploy docker compose exec api python -m tamka.admin grant <your-email> admin` |
| Turn on sign-up notification emails | Needs server access | Add `REVIEWER_SIGNUP_NOTIFY=<your-email>` to `/opt/tamka/.env`, then `sudo -u deploy docker compose up -d --force-recreate api` |
| Initialise off-server backups (P1) | Needs server access and you must keep the restic password | `cd /opt/tamka && sudo -u deploy sh backup.sh init` |
| Verify the 275 Hollis Nandi words | Native-speaker judgement | Edit `content/verify/kln-nandi-words.yaml` (`verified: yes` / `reject`), then run Actions → Units (`kln-nandi`, `1-16`) |
| Review the AI-proposed Kiswahili words and the template exercises | Native-speaker judgement | `/reviewer` on staging |
| Record native audio | Your voice | Studio: `cd research/voices && uv run python -m tamka_voices.studio` |
| Write the 150-line clean Nandi eval set | Native-speaker judgement | Template `evals/templates/kln-nandi-clean.tsv` (steps inside) |
| Screen-reader pass (M7-01) | Manual check with VoiceOver / TalkBack | Lesson flow, settings, reviewer desk |
| Launch production (M7-04) | A server, a domain, Resend, an off-server backup target, the GitHub environment | [docs/13 → Your launch checklist](13-PRODUCTION-LAUNCH.md#your-launch-checklist-short); decide D1 (reviewers and audio) first |
| Paid providers (Sentry, SMS) | Accounts and money | See "Waiting on accounts" below |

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
| A3 | P7 | New sign-ups also notify that language's leads automatically, in addition to `REVIEWER_SIGNUP_NOTIFY` | Leads recruit their own reviewers | Cleanup wave; one flag |
| A4 | P7 | The dialect/area an applicant gave is stored on their reviewer grant | Dialect-aware review later | Cleanup wave |
| A5 | P7 | "Overturned" share shows from 10 approvals | Smaller samples mislead | Constant in the applications code |
| A6 | A-01 | Granting a role from `/admin` emails the person a sign-in link | Saves a step; invites already do this | Cleanup wave; one flag |
| A7 | A-01 | Removing a reviewer's last language also removes the reviewer role | No empty queues | Cleanup wave |
| A8 | A-01 | Backup and review-export jobs report their last run to the API; `/admin` shows it | The owner sees ops health without SSH | Cleanup wave (small migration) |
| A9 | A-01 | The CLI keeps logging every command; the console logs only real changes | Both are useful; no change | — |
| A10 | M8-02 | Activity (streak, calendar, minutes, XP) counts all languages; words, skills and units per language | Matches /learn | — |
| A11 | M8-02 | Skills use all answers (no 30-day window) | Few answers per learner so far; revisit at scale | `progress/summary.py` |
| A12 | M8-02 | No fifth phone tab; the streak on /learn links to /progress | Matches the mobile design | `lib/learn/nav.ts` |
| A13 | M8-02 | Add indexes on attempts, lesson completions and review tables | Those reads scan whole tables | Cleanup wave migration |
| A14 | M8-02 | Store daily-goal history so past days are judged against the goal of that day | Goals are now per course and editable | Cleanup wave |
| A15 | Content | Run Kiswahili candidate batches for the remaining topics (Haiku, $0.50 cap each, a fraction of a cent in practice) | Owner target 300 verified Kiswahili words; owner order "Kiswahili batches first"; every word lands as `pending_review` | Reject in `/reviewer` |
| A16 | Content | No more Nandi candidate batches | The model abstains on Nandi (0 proposed); Nandi grows from Hollis + native speakers | — |
| A17 | Observability | Self-hosted analytics, metrics and error log now; a vendor (Sentry/GlitchTip) can be plugged in later by env var | A vendor needs an account only the owner can open | Set `ERROR_TRACKING_DSN` later |
| A18 | M7-04 production | Production = the staging recipe on its own server (second Hetzner VM, own Caddy), not Vercel/Fly/Neon (ADR 0007) | Staging's recipe is proven; one bill; data on the owner's servers | ADR 0007; env changes only, except the web image |
| A19 | M7-04 production | Deploy production is manual only, approved in the GitHub environment `production`, and promotes the exact images staging runs (the sha must have passed CI on main and be what staging runs) | Nothing reaches learners untested or unapproved | `deploy-production.yml` → the check job |
| A20 | M7-04 production | Production loads verified items only and opens no review tasks; reviewers keep working on staging (docs/13 → D1, option A) | Rule 1 by construction; keeps the automatic review loop on staging | docs/13 → D1 option B |
| A21 | M7-04 production | Backups off-server only, a backup before every deploy (once the cron exists), a monthly restore drill; no plain dumps on the production disk | The backups must survive the server; personal data stays encrypted | `BACKUP_OFFSITE_ONLY` in `.env` |
| A22 | M7-04 production | A rollback swaps images only (no migrations, no content load), to a sha in `releases.log` | Alembic can't run an older head; migrations stay backwards-compatible | `deploy-production.yml` → Pull, release, restart |
| A23 | M7-04 production | With `--only-verified`, an item production serves that the JSON rejects stops being served; an unsigned edit keeps the last verified text until it is signed | A rejection must reach learners; an edit in review shouldn't blank a lesson | `tamka/content/load.py` → `_load_item` |

_More rows are added as each piece of work lands._

---

## Waiting on accounts (built where possible, switched off)

- **Error-tracking vendor** (Sentry free tier or self-hosted GlitchTip): interface ready; needs an account and a DSN.
- **SMS sign-in** (M8-05, Africa's Talking or Twilio): needs a paid account and keys.
- **Production hosting** (M7-04 production): prepared and rehearsed in CI (docs/13, ADR 0007); needs a server, a domain, a Resend domain and an off-server backup target.

## Still paused by the owner
- Sheng and Kenyan English courses (Sheng reviewers can sign up).
