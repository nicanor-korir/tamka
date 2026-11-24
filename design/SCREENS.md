# Screen inventory

These are the artboards on the "Tamka — Website & App Screens" canvas (owner link in the README). Build each screen to match. The **MVP** column says when it's needed.

## Marketing and onboarding

| Artboard | Route | MVP | Contents and states |
| --- | --- | --- | --- |
| **Landing page** (`Main`) | `/` | M3 | Header (logo, nav, Log in, Get started) · hero with headline, sub (the available languages and those "on the way", from `GET /v1/languages`), CTAs and language chips in two rows ("Learn now"; "On the way", dashed and muted) · a **playable** lesson card (design pass 2026-11-23): a verified choose_meaning item from `GET /v1/demo/item`, speaker button (waveform while it plays, "No audio yet" without a clip), options, Check, feedback sheet ("Correct!" / "Not quite", Try again), badge and "Try the whole lesson · N min"; graded in the browser, nothing saved or posted · How it works (Listen, Say it with a Cham·gei syllable meter, Keep it) · 5 language cards (Nandi "Chamgei! Iamunee?") · "AI you can check" (3 badges and a 4-step pipeline: Draft → Auto-check → Native review → Your lesson) · reviewer CTA · dark CTA band "Start with 'Chamgei'" · footer "Saisere! See you tomorrow." |
| **Onboarding** | `/start` | M3 | 3 steps with a progress bar and Back: (1) language cards: sw and ki core, Nandi beta; (2) goal (Family & heritage, Travel, Work, Music & culture) plus a daily minutes pill (5/10/15/20); (3) level (I'm new / I know some), a verified note, "Start first lesson". Continue is disabled until a choice is made |

## Learning

| Artboard | Route | MVP | Contents and states |
| --- | --- | --- | --- |
| **Learn — home & path** | `/learn` | M3 | Sidebar (Learn, Review·18, Speak, Talk·New, Lexicon, Progress, Profile) · unit banner in the language's fill colour (a deeper tint with light text in dark mode) with a Guidebook link and progress ("0 of 2 lessons · 11 words", with a bar) · zig-zag nodes joined by a line, each with its key phrase under the title (done / current with a "Lesson 3 · 6 min" bubble / locked); the next unit shows locked, with its lessons · right rail: language switcher, streak and XP; a **brand-new learner** sees one "Start here" card (lesson 1's first phrase, its meaning, play, "Start lesson · 3 min") instead of the streak, goal and review cards, which appear after the first lesson · "Phrase of the day" (a verified phrase per local date, audio, gloss, word page link) · "18 words are fading" card, Memory strength bars, Talk card (v2) |
| **Mobile home** | `/learn` (< 768 px) | M3 | Language chip, streak and XP · offline banner · compact unit banner · nodes · reviews card · tab bar (Learn, Review·count, raised Talk, Lexicon, Profile) |
| **Review hub** | `/review` | M4 | Amber hero "18 words are fading" (only review-state cards; when only learning-state words are due: jacaranda hero "Still learning: practise again"), mode segmented control (Mixed / Listening / Speaking), Start review · "Why now?" forgetting-curve chart (retrievability vs time, 90% target line, past reviews, due today) · due list in two groups, Fading and Still learning, with strength bars · for learning cards the chart shows the predicted curve dashed and the next interval · Tomorrow and This week tiles |
| **Unit guidebook** | `/learn/unit/[id]/guide` | M3 | Back link · title, sub, verified badge · special vowels ĩ/ũ cards with audio · phrases table with audio · culture tip and tone tip · Start lesson, Report a problem |
| **Lesson — choose meaning** | `/lesson/[id]` | M2 | Header (quit X, progress, streak) · kicker "Language · topic" with a Verified badge · prompt · audio button and target text · 2–4 options with `kbd` hints · Check (disabled until selected) and "Can't listen now" · correct or incorrect feedback sheet with Continue or Got it · end state "Wega mũno!" |
| **Lesson — type what you hear** | `/lesson/[id]` | M2 | Big voice button plus a 0.7× button · labelled input · ĩ ũ Ĩ Ũ key row and "or hold i/u" · **almost** sheet (amber): "Almost — mind the tilde", with the wrong letter underlined |
| **Lesson — match pairs** | `/lesson/[id]` | M2 | Two columns of tiles (target / English) · selected = jacaranda · a correct pair goes leaf and fades · a wrong pair shakes and resets · Continue is enabled when everything is matched |
| **Lesson — say it** | `/lesson/[id]` | M7-06 self-compare; meter v2 | Reference card with a native-speaker credit · live waveform · record button · per-word meter (Clear / Close) and tip · privacy line. **M7-06 build:** a "Speak" button on choose_meaning and listening items with a clip opens "Say it yourself" inside the item (no separate item type yet): the orb as Record/Stop (equaliser while recording, 10 s max), "Play your take" next to "Play the native clip", status line, "Microphone is blocked" box, privacy line "Your recording stays on this device. Tamka never uploads or keeps it." No meter, no score |
| **Lesson complete** | `/lesson/[id]/done` | M2 | Waveform logo, "Wega mũno!", XP / Accuracy / Time tiles · new words with their next review · streak card · Continue, Review my mistakes |
| **Talk with Tamka** | `/talk` | v2 | Pick (language with Gĩkũyũ/Nandi "coming soon", topic chips) → talk (bubbles, EN toggle, hints, voice orb states, end) → recap (turns, tips, XP, To practise) |
| **State — mic permission & errors** | component | v2 (M8) | Pre-permission explainer, blocked steps, "couldn't hear" banner |
| **State — report a problem** | sheet | M5 | Dimmed lesson · bottom sheet: item and badge, reasons (radio), details, Send report |

## Lexicon, quality and review

| Artboard | Route | MVP | Contents and states |
| --- | --- | --- | --- |
| **Lexicon** | `/lexicon` | M5 | Title, Suggest a word · search · language chips and a Verified-only toggle · word card grid (term linking to the word page, play button or a muted "No audio yet", gloss, tags without a dialect that repeats the language, one badge line "Verified · 1 Nandi speaker", one example from a verified item) · with "All languages", grouped by language under a header with its count · Sheng drift panel (v2) |
| **Word page** (design pass) | `/lexicon/[id]` | M7 | Back to Lexicon · the word (`lang`), play / "No audio yet", gloss, tags, badge line with its explainer · In use (verified examples) · Taught in (lesson links) · Your memory (the learner's FSRS strength, or "not practised yet") · Report a problem (attaches to the first item that practises the word) |
| **Model quality (public)** | `/quality` | M6 | Hero, run tag, layout-preview banner (remove once real) · 4 KPI tiles · translation leaderboard (language, direction, model, chrF++, adequacy, router pick) · speech WER bars (v2) · memory model table (v3) · known limits · how we measure |
| **Native reviewer queue** | `/reviewer` | M5 | Header (Reviewer, language, left today, XP) · queue list · task card: source, proposed text with audio, auto-checks, back-translation, dialect select, correction input, reject reasons, Approve (A) / Save correction (E) / Reject (R) / Skip (S) · quick guide · impact |
| **Suggest a word** | `/reviewer/suggest` (reviewers, M7-07); `/lexicon/suggest` for learners is v2 | M7 | Form: language, word, meaning, example, where and when heard, politeness, optional recording · live preview card · what happens next. M7-07 build: reviewers only, "where" = the reviewer's dialect, part of speech optional; "when first heard" (Sheng dates) and the recording (needs the M7-08 consent) are left out |
| **Content studio** | `/studio` (admin) | v2 (CLI in M8) | Batch settings (language, unit, type, count, grounding sources, model or router, thresholds) · batch summary (passed / rejected, Send to review) · drafts table with checks · "Why this draft?" retrieved context and run log |
| **Donate your voice** | `/donate` | v2 | Intro → consent (2 required checkboxes block Continue, 2 optional) → recording (sentence, progress, stop, skip, next) → thanks |
| **Reviewer recorder** (M7-08) | `/reviewer` task card | M7 | Item cards that need audio get "Record it in your voice": the exact text to read (`lang` set) · Record → Stop (10 s max, a pulsing dot that stays still under reduced motion) → Play your take · Upload → Your recording (date, credit) · Play · Delete. The first Record opens the **Donate your voice** intro and consent step as a bottom sheet ("Lend your voice to <language>"; 2 required + 2 optional unticked boxes, name to credit, dialect, age range, the can't-recall note; Agree disabled until both required boxes are ticked). Desk sidebar: "Your voice" (consent date, recordings) · Withdraw voice consent → confirm. Microphone blocked or no MediaRecorder: a plain message (`role=alert`) |

## Account

| Artboard | Route | MVP | Contents and states |
| --- | --- | --- | --- |
| **Save progress (auth)** | `/save` | M3 (email) / v2 (phone) | Streak flame "Keep your streak going" · phone (v2) / Google / email · Maybe later · OTP (v2) · welcome with a reminder time |
| **Progress** | `/progress` | M8 | Highlight tiles · month calendar (none / practised / goal met / today) · skills bars and a weakest-skill tip · XP week bars · units · words table with strength and next review |
| **Profile & settings** | `/settings` | M8 | Account · languages · learning (daily goal, strict tildes, translations, informal Sheng) · audio and voice (speed, native only, test mic) · privacy and data (donate, transcripts, download, delete) · notifications · appearance (theme, reduce motion) |
