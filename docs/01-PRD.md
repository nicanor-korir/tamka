# 01 — Product requirements (PRD)

**Product:** Tamka · **Owner:** Nicanor Korir · **Status:** MVP definition v1 · **Updated:** 2026-11-22

## 1. Problem

Kenyans and the diaspora who want to learn or reconnect with Kenyan languages have few good options:

- **Duolingo's Swahili** is thin: no Stories, and it stops around CEFR A2.
- **Gĩkũyũ and Kalenjin/Nandi** are served by small apps with no visible quality control.
- **Sheng** has no structured course at all.

General-purpose AI makes up words in these languages, so "AI tutor" apps can teach things that are wrong.

## 2. Vision and positioning

Tamka teaches Kenya's languages through short, voice-first lessons. Its difference is **verifiable quality**:

- Every sentence is native-reviewed, and its provenance is visible.
- Model quality is published per language.
- Behind the scenes, ML is measured and grounded rather than trusted blindly.

As a portfolio project, Tamka should convince an ML hiring manager in five minutes. They should find:

- an evaluation harness and leaderboard;
- a grounded generation pipeline;
- an FSRS memory model;
- speech components;
- clean product engineering around all of it.

## 3. Users

| Persona | Need | MVP? |
| --- | --- | --- |
| **Heritage learner** (Kenyan in Nairobi or abroad, 20–40), learning Gĩkũyũ or Nandi to talk with family | Short daily practice, real pronunciation, family words | Yes, primary |
| **Visitor or newcomer** learning Kiswahili for travel or work | Survival phrases, numbers, the market | Yes |
| **Native-speaker reviewer** | Quick queue to approve or correct items in their dialect, with credit | Yes (basic) |
| **Recruiter or hiring manager** | See the ML rigour quickly | Yes (model-quality page) |
| **Content author** | Generate grounded drafts and route them to review | Partly (CLI in MVP; UI later) |
| **Sheng learner** | Current street slang, dated | No (v2) |

## 4. MVP scope

### In the MVP (must ship)

1. **Landing page** with Nandi greetings in the hero lesson card (Chamgei, Iamunee, Saisere), language cards and the "AI you can check" section.
2. **Onboarding:** pick a language, then a goal and daily minutes, then a level, then start the first lesson. Guest mode: no account needed.
3. **Learn home:** unit banner, a lesson path (done / current / locked), reviews due, streak and XP.
4. **Lesson player** with four exercise types, plus a feedback sheet, progress bar and lesson-complete screen:
   - `choose_meaning`: target language → pick the English meaning;
   - `choose_target`: English → pick the target-language phrase;
   - `listen_type`: hear audio → type it, with an on-screen ĩ/ũ helper and diacritic-tolerant grading;
   - `match_pairs`: four pairs.
5. **Spaced repetition (FSRS):**
   - every lexeme a learner meets gets a card;
   - a review session uses the same player;
   - a review hub shows due and fading words.
6. **Event log:** every attempt is stored immutably, as training and evaluation data for later.
7. **Audio:** every item has audio. Native recordings are preferred; otherwise a pre-generated MMS-TTS voice labelled "synthetic". Playback at 1.0× and 0.7×.
8. **Content:**
   - Kiswahili units 1–2 and Gĩkũyũ units 1–2 (core);
   - Nandi unit 1 (beta).
   - Only `verified` items are served in production.
9. **Accounts:**
   - guest progress kept on the device and server-side under a guest id;
   - "Save your progress" via email magic link, which merges the guest progress.
10. **Lexicon page:** read-only, with search and a language filter, word cards with audio and trust badges.
11. **Reviewer queue (basic):** role-gated. Approve, correct or reject items with a reason and dialect tag. An approval flips `trust_status` to verified.
12. **Report a problem** on any item, which creates a review task.
13. **Eval harness v1:** frozen test sets, chrF++ via sacrebleu, results JSON. A **public model-quality page** renders the latest run.
14. **Quality bar:**
    - responsive from 360 px to 1440 px;
    - dark mode;
    - WCAG 2.1 AA;
    - Lighthouse ≥ 90 for performance and accessibility on the landing and lesson pages;
    - works on a mid-range Android phone on 3G (a lesson's content and audio are under 1.5 MB).

### Should ship if time allows (MVP+)

- **Generation CLI** (`ml/`): RAG over the lexicon, then an LLM or NLLB draft, then auto-checks (lexicon coverage, back-translation chrF++, confidence). Passing drafts go to the review queue as `pending_review`.
- **Progress page:** streak calendar, words, memory strength.
- **Settings:** daily goal, strict tildes, playback speed, theme, reduce motion, data export and delete.
- **Speak exercise** without scoring: record → play back next to the native audio for self-comparison. The audio stays in the browser.

### Not in the MVP (designed, later versions)

| Feature | Target |
| --- | --- |
| Talk with Tamka voice chat (speech recognition → LLM → speech) | v2 |
| Pronunciation scoring per syllable (CTC goodness of pronunciation) | v2 |
| Fine-tuned speech recognition on WAXAL / AfriVoices-KE | v2 |
| Sheng course and living lexicon with drift detection | v2 |
| Phone number + SMS code sign-in | v2 |
| Voice donation consent flow | v2 |
| Content studio UI | v2 |
| Own learner model vs FSRS / half-life regression | v3 |
| Kenyan English course | v2 |
| Native mobile apps | Later (the PWA comes first) |

## 5. Key journeys (MVP)

1. **First lesson in under 60 seconds:** land → Start learning → Nandi → Family & heritage → 10 min → I'm new → lesson 1 → complete → "Save your progress" (skippable).
2. **Daily return:** home → current node → lesson → complete → "18 words are fading" → review → done.
3. **Reviewer:** reviewer signs in → queue (filtered to their language and dialect) → approve, edit or reject → next. Their decisions show up on the item's trust badge.
4. **Recruiter:** landing → "See how the AI is checked" → model-quality page (leaderboard, methodology, known limits) → GitHub.

## 6. Success metrics

| Metric | MVP target |
| --- | --- |
| Time from landing to first answer | p50 < 60 s |
| Lesson completion rate (started → finished) | ≥ 70% |
| Day-1 return (guest or account) | Tracked; no target yet |
| Reported-problem rate on verified items | < 2% of items reported in 30 days |
| Eval harness | Runs in CI on every model change; leaderboard is public |
| Accessibility | 0 critical axe violations on key pages |

## 7. Constraints and risks

- **Content correctness:** Gĩkũyũ and Nandi need native reviewers. MVP content is small on purpose (about 30–60 items per language), and pending items are never served.
- **Nandi and Kalenjin data** is often labelled "Kalenjin" without a dialect. Tag dialect on every item. Nandi audio may need native recordings, because TTS coverage is uncertain.
- **Tone** isn't written in Gĩkũyũ or Nandi spelling, so teach it by ear and don't score it in the MVP.
- **Cost:** no runtime LLM calls in learner flows in the MVP. All AI use is offline (generation and evals), so serving is cheap and safe.

## 8. Open questions (owner to answer)

1. Which reviewers are available per language? Names and dialects, for seeding reviewer accounts.
2. Preferred hosting budget. The default plan in `docs/11-DEPLOYMENT.md` is free or low-tier.
3. Can the Nandi phrases the owner supplied (Chamgei, Iamunee, Saisere) be marked `verified` with the owner as reviewer? Proposed: yes.
4. Public GitHub repo from day one? Recommended for the portfolio.
