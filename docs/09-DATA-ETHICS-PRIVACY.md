# 09 — Data ethics, privacy and community

Tamka works with languages that belong to communities, and it collects data from learners. Getting this right is part of the product and part of the portfolio story.

## Principles

1. **Communities first.** Native speakers review and own the quality of their language. They're credited by name if they opt in, and they can see how their work is used.
2. **Consent is explicit, specific and revocable.** One consent per purpose. Nothing is pre-ticked.
3. **Collect less.** The MVP stores no learner audio: Speak (M7-06) records only into the browser's memory. Analytics events carry no free text and no PII.
4. **Honesty about AI.** Synthetic audio and AI-drafted text are always labelled. Known limits are published on `/quality`.
5. **Licences are respected.** No dataset or model without a licence entry (`docs/06-ML-AND-EVALS.md` §2). Non-commercial assets stay out of commercial use.

## Legal context (not legal advice)

- **Kenya Data Protection Act, 2019:** applies to Kenyan users. Be lawful and transparent, limit data to its purpose, respect data-subject rights (access, correction, deletion), and register with the ODPC if Tamka becomes a business. Voice recordings can be personal data.
- **GDPR:** applies to users in the EU/EEA; the owner is based in Germany. The same principles apply. The lawful basis for learning data is contract or legitimate interest; for voice donation it's consent.
- Before public launch, add a privacy notice and terms page that a qualified person has reviewed.

## Data inventory (MVP)

| Data | Purpose | Retention | Notes |
| --- | --- | --- | --- |
| Email | Sign-in, optional summaries | Until account deletion | Hashed tokens for magic links. Sent to **Resend** (email processor, owner decision 2026-11-22) only to deliver sign-in links; never logged by the API |
| Guest id | Progress without an account | 180 days of inactivity | Merged on sign-up |
| Attempts and review logs | Teaching, scheduling, evals | Account lifetime, then anonymised | No free text except typed answers to items. On account deletion they move to an anonymous tombstone (*User rights* below) |
| Settings (M8-03) | The learner's choices in /settings: strict tildes, translations, native recordings only, playback speed, main course, theme, reduce motion (and the informal-Sheng switch, stored while Sheng is paused) | Until account deletion (a guest's: with the guest) | `users.settings` / `guests.settings`, only what was changed. Not personal beyond the account they belong to. Theme and reduce motion are also kept on the device (`tamka-theme`, `tamka-motion` in localStorage) |
| Account deletions (M8-03) | Proof that a deletion happened, and re-applying it after a backup restore | Indefinite (audit) | `account_deletions`: a SHA-256 of the deleted account's id, how many recordings were deleted, when. No email, no id. The API log line `account deleted` carries the same hash (it survives a database restore) |
| Reports | Content quality | 2 years | Linked to the item; the reporter is shown to admins only |
| Reviewer interest (email, language, how well they speak it, optional dialect or area, "I can record audio", optional note) | Contacting a speaker who offered to review | Until a lead or the owner invites (and the invitation email goes out) or declines them; deleted sooner on request | See *Reviewer interest* below |
| Role audit log (`role_events`, P7) | Who invited, declined, granted or revoked a reviewer role, for which language, and when | Indefinite (audit, like review decisions) | Event, role, language, the person's user id (none for a declined applicant), who did it (user id; none for the CLI), whether an email went out, time. No email address. Append-only. Admins read it on `/admin/audit` (A-01), where the person's and the actor's email are looked up from their accounts at read time |
| Reviewer decisions | Content provenance | Indefinite (audit) | Name shown only with consent |
| Reviewer voice recordings (M7-08; words P2) | Native audio for lesson items and words; training Tamka's speech models | Until the reviewer deletes the recording or withdraws consent | See *Voice recording (reviewers)* below. Stored as Ogg Opus (transcoded on upload). Learner audio is still never stored |
| Listen checks (`audio_ratings`, P2) | Deciding whether a synthetic draft may be played to learners; measuring voice quality | Indefinite (audit, like review decisions) | Reviewer id, verdict, an optional note (≤ 280 characters, free text: don't write personal data in it), the clip, language, text and voice. Append-only. No audio |
| Voice consents and the voice audit log (M7-08) | Proof of consent; a record of uploads and deletions | Indefinite (audit); the credit name is cleared on withdrawal | `voice_consents`: the four choices, dialect and age range if given, the consent version, given/withdrawn times. `voice_events`: user id, event, asset and item (or word) id, time. No audio, no location |
| Product analytics (M7-03) | Measuring quality: lesson completion, answer accuracy per exercise, review sessions, reports per 100 lessons | 400 days (about 13 months), then purged (every deploy runs the purge) | `analytics_events`, pseudonymous: an actor key that changes every 30 days instead of any id; no email, account or guest id, IP address, user agent or free text. See *Product analytics* below |
| Caught errors (M7-03) | Finding and fixing bugs | 30 days (same purge); the API's JSON log lines live in Docker's rotated logs (5 × 10 MB per container) | `error_events`: the error's kind, a scrubbed message (no email, token, IP address, id, long number or query string), the route as a template (`/lesson/:id`), the release, the request id. Browser reports send only message, page path and release. See *Error tracking* below |
| Backups (staging, P1) | Recovering from mistakes and the loss of the server | Snapshots: 7 daily, 4 weekly, 6 monthly, so up to about 6 months; plain nightly dumps on the server: 7 days | A copy of everything above that lives in the database (emails, reviewer interest, attempts, consents…) plus every audio file, including reviewer recordings. See *Backups* below |
| Offline queue (on the device only, M7-02) | Answers given offline, until they reach the server | Until the next successful sync, or sign-out; an entry the server rejects is deleted | IndexedDB `tamka-offline` → `queue` in the learner's browser: each entry is the raw `POST /attempts` body (item id, revision, the answer as typed or tapped, latency, hints, client time, a random idempotency key) or a lesson completion (lesson id, duration, lesson_session_id). No verdict, no audio, no PII beyond what the attempt itself is. Anyone with access to the browser profile can read it until it syncs. Cleared on sign-out (see *On the device* below). |
| Cached lessons (on the device only, M7-02) | Opening and answering the current lesson offline | Until sign-out, the browser evicts them, a newer service worker version replaces them, or the 20 most recent lessons push them out | Cache Storage `tamka-*`: the lesson page, its scripts, the `?offline=1` lesson payload (with the answer key, see `docs/05-API.md` → Offline answer key) and the item audio. Cleared on sign-out (see *On the device* below). |
| Speak takes (in memory only, M7-06) | A learner compares their own voice with an item's clip | Until the learner records again, moves to the next item or leaves the page | Recorded in the browser (MediaRecorder, at most 10 s) and kept only as a Blob behind an object URL, revoked when it's replaced or the item changes. Never uploaded, never put in localStorage, IndexedDB or Cache Storage, never graded (no attempt). The microphone is released the moment recording stops. The panel says "Your recording stays on this device. Tamka never uploads or keeps it." An e2e test (`apps/web/e2e/speak.spec.ts`) fails if any request carries audio |
| Attempt idempotency key (owner decision 2026-11-23) | Logging an answer once when the device retries it | With the attempt | A random UUID per answer (`attempts.idempotency_key`), generated on the device. Carries no information about the learner or the device. |

## Product analytics (M7-03)

Tamka measures whether lessons work (do learners finish them, which exercises are too hard, how often content gets reported) with its own events, in its own database. No analytics service, no cookies of its own, no tracking script: the server records an event when it already handles the action (`tamka.analytics.events`; docs/05 → Observability).

- **Events:** `lesson_started` (the first answer of a lesson run reached the server), `answer_checked` (every answer the server graded), `lesson_completed`, `review_completed`, `report_sent`.
- **What an event holds:** the event name and time; the language, unit, lesson and item ids and the exercise type (content ids, not people); for an answer the verdict, whether it was accepted, lesson or review, and how long it took as a bucket (`0-2s` … `30s+`); for a lesson or review session its length as a bucket (`0-1m` … `20m+`) and the number of items; for a report the reason code only (never the details the learner typed); whether it came from a guest or an account, live or synced later from the offline queue (`web` / `offline_sync`), and the device class (`mobile` / `desktop`, worked out from the user agent, which is then dropped).
- **Pseudonymisation:** instead of an id, each event has an **actor key** = HMAC-SHA256 of the learner (guest or account id) with a server secret (`ANALYTICS_SECRET`, never in the database or in git) and the current 30-day window (`ANALYTICS_KEY_ROTATION_DAYS`). The same learner has the same key for at most 30 days (enough to count learners and follow a lesson from start to finish) and an unrelated one after. From the database alone the events can't be linked to an email or account; someone who also had the secret could only test known account ids against the current window. Changing the secret breaks the link at once.
- **Never collected:** email, name, account or guest id, IP address (the server doesn't store it; the access log never had it), user agent, page URLs with query strings, answers as typed, report details, audio.
- **Checked by the database:** the table only accepts id-shaped content ids and codes (an email or a sentence is refused), the five event names and the known buckets; it is append-only (a trigger) and only the retention purge can delete from it.
- **Retention:** 400 days (about 13 months, so a year can be compared with the last), then deleted by `python -m tamka.admin purge-analytics --older-than 400d`, which the deploy's release step runs on every deploy (docs/11 → Observability). Backups keep a copy for up to about 6 months longer (*Backups* above).
- **Lawful basis and opt-out:** the events are pseudonymous, carry no free text, and are needed to measure the quality of lessons (legitimate interest; an owner decision before public launch, see below). There is no opt-out switch yet: the settings model has none. `ANALYTICS_ENABLED=false` turns the events off for everyone. **Owner decision:** add an "Help improve Tamka (anonymous usage events)" toggle in /settings → Privacy and data, or keep them always on as necessary measurement.
- **Who sees it:** admins, on `/admin/usage`, as counts and rates only (never an actor key or a single learner's events).
- **Account deletion and Download my data:** the events hold no account id, so deleting an account (M8-03) leaves nothing that names it, and Download my data doesn't include them (Tamka would have to compute the learner's actor key to find them, which it doesn't do outside an event).

## Error tracking (M7-03)

- **No vendor:** errors stay on Tamka's server: the API's JSON log and the `error_events` table, shown to admins on `/admin/errors`. Connecting Sentry (free tier) or a self-hosted GlitchTip is an owner decision; that service would then be a processor (add it to the privacy notice) and get only the scrubbed report.
- **API errors:** an unhandled exception is logged with the request id, the route template and the traceback; every string in every log line is scrubbed first (emails, bearer tokens, `token=`/`password=` values, signed session tokens, IP addresses).
- **Browser errors:** the page reports an uncaught error, an unhandled promise rejection or a page that failed to render, with the message (at most 300 characters), the page's path without its query string and the app's release. Nothing else: no stack, no form input, no user data. At most 5 per page load. The server rate-limits them per IP address (in memory; the address is never stored), scrubs the message again and keeps it 30 days.

## On the device (shared devices, owner decision 2026-11-23)

Tamka keeps some data in the browser so lessons work offline. A signed-in learner can remove all of it with **Sign out** (the Account card on /learn, `components/SignOut.tsx` → `lib/offline/signout.ts`):

1. Answers still in the offline queue are sent first, with the learner's session, so they're saved to their account.
2. If some can't be sent (the server refuses or fails), an accessible confirm asks "Sign out and discard N unsynced answers?". "Stay signed in" (the default focus, also Escape) keeps them; "Sign out and discard" goes on.
3. The server signs the learner out (`POST /auth/logout` clears the httpOnly session cookie). Only then does the device delete: the offline queue (IndexedDB), every `tamka-*` Cache Storage cache (lesson pages, answer keys, audio, scripts) and the lesson results in sessionStorage, plus the "Can't listen now" skip in localStorage. Then the page reloads on the landing page.
4. If the server can't be reached, nothing is deleted and the learner stays signed in ("You're offline, so you're still signed in…"): only the server can clear the session cookie, so deleting the queue without signing out would lose answers for nothing. Signing out needs a connection.

Kept: the theme and motion choices (`tamka-theme`, `tamka-motion` in localStorage; device preferences, not learner data). **Delete account** in /settings (M8-03) clears the same device data as Sign out once the server has deleted the account. Guests have no sign-out (there is no account to leave; their progress lives only in the guest cookie). Clearing also means the next person on the device can't have the previous learner's queued answers sent under their own (or a new guest) session.

## Reviewer interest

People offer to review a language at `/reviewers/join` (the "Speak Gĩkũyũ? Help us build it" cards on the landing page and `/start`; owner decision 2026-11-23: Gĩkũyũ is coming soon until native reviewers have checked it), and since P7 from "Speak Kiswahili / Nandi / Sheng? Help review it" links on the landing page, /learn, word pages, /quality and the reviewer gate. Sheng is paused for learners but its sign-up is open. The form sends `POST /v1/reviewer-interest`.

- **What's stored** (`reviewer_interest`): the email (lower-cased, NFC), the language code, how well they speak it (`native` or `fluent`; "Still learning" is thanked in the form and nothing is sent), an optional dialect or area in their own words (up to 80 characters: the area for Nandi, the city or estate for Sheng), whether they can record audio, an optional note of up to 500 characters, `created_at`, and `contacted_at` if someone marked it with the CLI. Not stored: a name, a phone number, the learner or guest id, the IP address (used in memory for the rate limit only), or any other profile data. One row per email and language; sending the form again updates it. A hidden honeypot field catches bots: when it is filled, nothing is stored.
- **Why:** only to contact the person about reviewing that language. The form asks for explicit consent (an unticked checkbox, "Tamka may email me about reviewing <language>."), and the API refuses the form without it (`400 consent_required`). It is not a mailing list and isn't shared outside Tamka.
- **Emails** (Resend, the existing provider and processor; every send fails soft, so a provider error never loses a sign-up, an invitation or a decline):
  - to the applicant, once per new sign-up: "Thanks for offering to review <language>", with no links (so nothing to track);
  - to the addresses in `REVIEWER_SIGNUP_NOTIFY` (the owner, and leads the owner adds; empty = nobody): "New reviewer sign-up for <language>". The subject never has the applicant's email; the body has their details and email, and a link to `/reviewer/applications`;
  - on Invite: "You're invited to review <language> on Tamka", with a one-time sign-in link (72 hours) that opens the reviewer desk;
  - on Decline, if the lead leaves "Send them a polite email" ticked: "About reviewing <language> on Tamka", with no links.
- **Who sees it:** the owner (admin) sees sign-ups for every language with the whole email; a lead reviewer sees only the languages they lead, with the email masked (`wa•••@example.com`), plus the other fields. Nobody else. The same masking applies to the reviewer list and its agreement figure on that page.
- **Retention:** until a lead or the owner handles it on `/reviewer/applications`. **Invite** creates the account and grants the reviewer role, then emails the link; once the email has gone out the sign-up row is deleted (their account email is the record from then on). If the email fails, the row stays so the invitation can be sent again. **Decline** deletes the row (after the optional email). Anyone can ask for deletion at any time (`interest-delete`). What remains is a `role_events` row: invited or declined, language, role, who did it, when, and whether an email went out, with the new reviewer's user id for an invitation and no identifier at all for a decline. A sign-up nobody handles stays until someone does, or until the person asks.
- **Admin CLI** (still works; the page is the usual way): `uv run python -m tamka.admin interest [--lang ki]` lists sign-ups with their level, dialect and "can record"; `interest-contacted <id>` marks one contacted; `interest-delete <email>` deletes every row of that email.
- **Admin console** (A-01): `/admin` shows how many sign-ups wait per language (counts only) and links to `/reviewer/applications`; it never shows a sign-up's details itself.
- The API never logs the email, the dialect or the note (the access log has the path and status only; a failed email is logged without the address).

## Who sees what (A-01, admin console)

The owner runs Tamka from `/admin` (docs/11 → Admin console). Every `/v1/admin` route is admin-only and checked on the server; anyone else gets `403`, lead reviewers included.

| Who | Sees | Where |
| --- | --- | --- |
| **Admins** (the owner) | Whole email addresses of every account with a role, and of any account found by an email search; each person's roles, languages and dialects, join date and last review decision; the role audit log with the person's and the actor's email (looked up from `users` when the page is read: the log stores none); per reviewer and language their decision counts, approvals later rejected or corrected, and last activity; content and audio counts; what's deployed (version, git sha, migration, newest eval and probe run ids) | `/admin`, `/admin/people`, `/admin/audit`, `/admin/reviewers`, `/admin/audio`; and on `/reviewer/applications` every sign-up with the whole email (P7) |
| **Lead reviewers** | Sign-ups and reviewers of the languages they lead, with emails masked (`wa•••@example.com`) and the agreement figure | `/reviewer/applications` only. Not the admin console |
| **Reviewers** | Their own queue, tasks and recordings; other reviewers only as "another reviewer" in a task's history | `/reviewer` |
| **Learners and visitors** | Counts only (verified items and reviewers per language on `/quality`); never a reviewer's name or email unless the reviewer opted in to credit | Public pages |

- **Not shown anywhere in the console:** learner answers, attempts, reports' reporters, voice consents, audio itself, the review export's contents and backups (the server doesn't expose backups: the page links to docs/11 instead of guessing).
- **Usage and Errors (M7-03):** `/admin/usage` shows product analytics as counts and rates per day, language, lesson and exercise, plus API request numbers; never an actor key or one learner's events. `/admin/errors` shows scrubbed error messages grouped, with route templates and request ids (no email, IP address or learner).
- **Not logged:** the API's access log has the method, path, status and time, never the query string or a body, so an email typed into the search or the grant form is never logged. Changing roles writes `role_events` (no email address).
- **Belt and braces (S-01):** database errors never carry their statement's values (`hide_parameters`), and the JSON log formatter replaces anything shaped like an email address in a log line, its extra fields or a traceback with `[email]`, so an unexpected error (e.g. Postgres's `Key (email)=(…) already exists`) can't put an address in the logs. Client IPs are used in memory for rate limits only (sign-in links, new guest sessions, reports, reviewer sign-ups) and forgotten when their window passes; they are never stored or logged.
- **Granting by email** creates an account for an address that has none (as the CLI does). Nothing is emailed; the person signs in with that address at `/save`. To email someone a sign-in link, invite their sign-up on `/reviewer/applications`.
- **Rules that protect the owner:** an admin can't remove their own admin role, and Tamka never removes its last admin (console and CLI).

## Backups

- **What:** each night's restic snapshot holds a full database dump and a copy of the audio bucket (docs/11 → Backups and restore). So it holds personal data: emails, reviewer-interest notes, attempts, voice consents and reviewer recordings.
- **Protection:** encrypted on the server (restic, AES-256) before it is stored anywhere; the password lives in the server's `.env` and in the owner's password manager, never in git. Unencrypted copies stay on the server only, next to the live data: the plain nightly `pg_dump` files (7 days) and the working copy the snapshot is made from (`backups/restic-src`: the latest dump and a mirror of the bucket).
- **Retention:** snapshots are kept 7 daily, 4 weekly and 6 monthly. Data deleted in the app (a withdrawn voice consent, a reviewer-interest row, a deleted account) therefore stays in older snapshots for up to about 6 months, unreadable without the password, and then disappears with them. The delete dialog in /settings says so ("Encrypted backups keep a copy for up to 6 months"). Backups are not used for anything except restoring; nothing is trained or exported from them.
- **Right after a restore,** the owner re-applies every deletion made since the snapshot (docs/11 → B5), so a restore doesn't bring deleted data back into use.
- **Off-server:** once the owner picks a target (Cloudflare R2, Backblaze B2 or a Hetzner Storage Box), that provider stores the encrypted snapshots and becomes a processor; add it to the privacy notice then. It only ever sees ciphertext.
- **The review-decision export to git** (nightly, docs/11) carries no personal data: content fields only, reviewers as opaque `user:<uuid>` ids, and the merge refuses values that look like an email address.

## User rights (M8-03, live)

GDPR Art. 15 and 20 (access, portability) and Art. 17 (erasure), and the Kenya Data Protection Act's equivalents, work in the app from **Profile → Privacy and data** (`/settings`), without writing to the owner. A request that arrives by email is handled with the same code (`python -m tamka.admin delete-account <email>`).

- **Download my data** (`GET /v1/me/export`, docs/05 → Your data): one JSON file with everything Tamka holds about the learner: account and settings, courses, lesson and review sessions, every answer (attempt), FSRS cards with their review history, reports; for an account also roles and reviewer languages, review decisions, suggested words, voice consents and the voice log, recordings (with signed links valid for an hour), listen checks, role events about or by them (never the other person's id) and reviewer sign-ups under their email. Only their own rows. Guests can download theirs too. At most 5 an hour per learner.
- **Delete account** (`POST /v1/me/delete`; the learner types "delete" in a confirm dialog; docs/04 → Account deletion). At once, in one transaction:
  - **deleted:** the account and its email, settings, courses (enrolments), roles and reviewer languages, sign-in links, reviewer sign-ups under the email, the guest sessions merged into it, and every voice recording they made (files and rows; their voice consents are withdrawn, as "Withdraw voice consent" does). Every session of the account stops working, on every device;
  - **kept, anonymised:** attempts, cards and review logs, lesson and review sessions, reports, review decisions (approved review work stays, without a name), suggested words, and the voice, listen-check and role audit logs move to a **tombstone**: a new, anonymous account row with no email that can never sign in. One tombstone per deleted account, so aggregate evals and "checked by two reviewers" stay valid. The nightly export already shows reviewers only as opaque `user:<id>`; after a deletion it shows the tombstone's id. (Released dataset versions and git history keep what they already had; neither has an email.)
  - **recorded:** an `account_deletions` row and an `account deleted` log line with a SHA-256 of the old account id, no email.
  - The same email can sign up again later: a new, empty account.
  - The only admin account can't be deleted (A-01's rule, `409 last_admin`): make someone else an admin first. The roles an account held end with a `revoked` entry in the role audit log, about the tombstone.
  - **Backups** keep a copy until they rotate out (up to about 6 months, encrypted; *Backups* above). After a restore the owner re-applies deletions made since the snapshot (docs/11 → B5, `python -m tamka.admin reapply-deletion <hash>`).
- **Guests** can download their data; they have no account to delete. A guest is deleted after 180 days without use, and "Save progress" turns it into an account that can be deleted.
- **Correction:** settings in /settings; anything else by email to the owner for now.
- Implementation note: the append-only guards allow the move to a tombstone only inside the deletion transaction (`SET LOCAL tamka.erasing = 'on'`, and only to a row that is a tombstone); the guest merge has its own flag (`tamka.merging`). No privileged database role is needed.

## Voice recording (reviewers, M7-08, live)

Reviewers can record an item's audio from the task card in `/reviewer` (owner, 2026-11-23), and (P2) a word, from its task card or the "Needs audio" queue (`/reviewer/audio`). It follows the voice-donation design below, adapted for reviewers.

- **Consent first, once.** The first "Record" opens the consent dialog (artboard "Donate your voice"): an intro ("Lend your voice to <language>": what we keep, what for, your control; Continue / Not now), then two **required** boxes (18 or over; learners may hear the recordings and Tamka may use them to train its speech models) and two **optional** ones (an open dataset, CC BY 4.0, without a name; credit by name, with the name to credit). Nothing is pre-ticked, and "Agree and continue" stays disabled until both required boxes are ticked. Before agreeing the dialog says plainly: withdrawing deletes the recordings from Tamka and keeps them out of future training and dataset releases, but **dataset versions already released can't be recalled**. The API refuses consent without both required boxes (`400 consent_required`) and refuses uploads without a current consent (`403 consent_required`).
- **What's stored.** `voice_consents`: the four choices, the credit name (only with credit), the dialect and an age range (`18-24` … `65+`) if given, the consent version (`voice-v1`) and when it was given or withdrawn. Never a precise location, phone number or anything else about the person. The recording: since P2 the browser's file (WebM/Opus, Ogg/Opus or MP4/AAC; at most 512 KB, about 10 s) is transcoded on the server to Ogg Opus 24 kbps mono (metadata stripped; the original isn't kept) and stored in the private bucket, with an `audio_assets` row (`source = native`, `recorded_by`, `consent_id`, `speaker` = the credit name only if the reviewer chose credit, `item_revision` or `lexeme_revision` = the version it was recorded for). One recording per reviewer and item, and per reviewer and word. Recordings made before P2 are converted the same way by a one-off admin command.
- **Who hears it.** Learners hear a native recording instead of synthetic audio once one exists for a served item (verified items only, CLAUDE.md rule 1). A word's recording also plays for the lesson items that say exactly that word, and on the word page. Recordings are not reviewed by a second person before learners hear them (owner, 2026-11-23: not yet). A recording is a reading of one version of the item: when the item's text changes, learners stop hearing it until the reviewer who recorded it, or a lead for the language, confirms it still fits (owner decision 2026-11-23).
- **Control.** On the task card a reviewer can play and delete their recording; recording again replaces it. "Withdraw voice consent" (in the desk sidebar, "Your voice", and in /settings → Privacy and data since M8-03) asks once more, then deletes every recording they made (files and rows), marks the consent withdrawn and clears the credit name; it also excludes them from any future training run or dataset release, since nothing is left to include. Recording again needs a new consent.
- **Logs.** `voice_events` records `consent_given`, `consent_withdrawn`, `recording_uploaded`, `recording_confirmed` (a recording re-confirmed for a new version of its item or word, logged against the person who confirmed it) and `recording_deleted` with the user id, asset id, item or word id and time. It is append-only (a trigger), holds no audio and no other personal data. Consent rows are never deleted either.
- **Not yet built.** No training run or dataset export uses these recordings yet; the `open_dataset` choice is recorded for when one does (and its licence goes in docs/06 → Licence register first). Learners still can't record or donate (the `/donate` flow is v2).

## Synthetic voices (P2, owner 2026-11-24)

- **Kiswahili: native only.** No synthetic Kiswahili in lessons: Sauti TTS failed the owner's listening test and MMS-TTS is non-commercial (docs/12).
- **Nandi: Kakara drafts, reviewer-gated.** Kakara (Apache-2.0, docs/06 licence register) voices verified Nandi words and items that have no native recording, with its male voice. Its voices "are derived from real people who recorded speech for a public dataset" (the ANV Kalenjin data, CC BY 4.0) and its card asks that synthetic speech be labelled as synthetic: every Kakara clip is labelled "Synthetic voice" for learners, and the reviewer desk names the voice ("Kakara (KalenjinAI), synthetic"). A draft is never played to learners until a Nandi reviewer says it sounds right; native recordings always replace it.
- The listen checks are stored as ratings (see the inventory above). They are about the voice, not the reviewer: P6 publishes them only as counts per language and voice.

## Voice donation (v2), required design

- A separate flow (see the "Donate your voice" artboard).
- Required consents: age 18 or over, and use for training Tamka's speech models.
- Optional consents: inclusion in an open dataset (CC BY 4.0, no name); credit as a contributor.
- Per-recording playback and delete. Withdrawing deletes the files and excludes them from future training runs. Document that released dataset versions can't be recalled, and say so plainly before consent.
- Store dialect and age range only, never a precise location.

## Reviewer community

- Reviewers sign a short contributor agreement that covers the content licence (CC BY-SA 4.0 suggested), credit and conduct.
- Reviewers can disagree; disagreement is data. Track agreement (κ) and show it on `/quality`.
- If funding ever exists, pay reviewers. Until then, be explicit that it's volunteer work, and give visible credit.

- **Lead reviewers.** An admin can make a reviewer a *lead* for one language (`tamka.admin grant <email> reviewer --lang ki --lead`). One approval from a lead counts as two, so trusted native speakers can verify content alone; everyone else still needs a second reviewer. Leads are chosen for fluency in that language and dialect, not seniority, and the flag is per language (a Gĩkũyũ lead is an ordinary reviewer in Kiswahili). Being lead is recorded in the database and shown to the reviewer in the queue. The public model-quality page (`/quality`, M6) will show how many lead and regular reviewers each language has, so learners can see how much human checking stands behind it; names stay private unless a reviewer opts in to credit.
- **Honest provenance.** Content is labelled by where it came from as well as its review state: starter-kit text drafted with AI assistance says so ("Starter-kit draft, written with AI assistance"), and only text written by a person is called hand-written (owner review 2026-11-22).

## Content safety

- Sheng and informal registers are labelled. Vulgar terms never appear in lessons.
- The report categories include **Offensive**. Three or more reports pull the item automatically.
- Live AI chat (v2) needs: a lexicon-constrained prompt, an output filter, the AI badge, a report button, and no storage of audio.
