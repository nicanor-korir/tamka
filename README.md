# Tamka

**Speak Kenya's languages, checked by the people who speak them.**

[![CI](https://github.com/nicanor-korir/tamka/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/nicanor-korir/tamka/actions/workflows/ci.yml)
&nbsp;**[Try it: tamka.nicanor.xyz](https://tamka.nicanor.xyz)** · **[Model quality: /quality](https://tamka.nicanor.xyz/quality)** · [Model cards](docs/model-cards/README.md) · [Docs](#docs)

Tamka (Swahili: *to pronounce*) is a voice-first, Duolingo-style web app for learning Kenyan languages: **Kiswahili** now, **Nandi** (Kalenjin) in beta, with Gĩkũyũ, Sheng and Kenyan English on the way. It is also a portfolio project in low-resource language AI, built around one idea:

> General-purpose AI is unreliable in low-resource languages. So Tamka **measures** that unreliability, **grounds** every AI output in verified data, and **routes** everything through native-speaker review before a learner sees it.

<p align="center">
  <img src="docs/assets/demo.gif" width="800" alt="Demo, 78 seconds: the landing page; onboarding into Kiswahili; lesson 1 with a listening item where the learner records themselves with Speak and a one-letter typo is graded Almost; the lesson-complete summary; the review hub a month later with its forgetting curve; the lexicon and a word's Native-verified badge; the /quality page with the eval and probe numbers; and a Kiswahili reviewer approving an AI-drafted item in the reviewer desk.">
</p>
<p align="center"><sub>78 seconds, recorded by Playwright against the CI stack (<a href="#the-demo-recording">how</a>) · <a href="docs/assets/demo.mp4">MP4 version</a> · the clips it "plays" are a test tone, and the video has no sound.</sub></p>

## Contents

- [Measure, ground, route](#measure-ground-route)
- [Try it](#try-it)
- [Screenshots](#screenshots)
- [Architecture](#architecture)
- [Engineering highlights](#engineering-highlights)
- [Models and model cards](#models-and-model-cards)
- [Repository layout](#repository-layout)
- [Run it locally](#run-it-locally)
- [Project status](#project-status)
- [Licences and credits](#licences-and-credits)
- [Docs](#docs)

## Measure, ground, route

### 1. Measure

Tamka asks the models about its own verified content and publishes the answers, with n and intervals, on **[/quality](https://tamka.nicanor.xyz/quality)**:

| What we measured (2026-11-24) | Kiswahili | Nandi / Kalenjin |
| --- | --- | --- |
| **Word-knowledge probe**: "What does this word mean in English?" for every verified word, gloss hidden, "I don't know" allowed, scored by fixed rules (Claude Haiku 5.5) | 23 words: **22 correct**, 1 partly right | 5 words: **0 correct**; 4 "I don't know" and **1 confident wrong answer**: *Chamgei* (hello) → "Thank you" |
| **Candidate words**: "propose everyday greeting words" (Claude Haiku 5.5) | 27 proposed | **0 proposed** |
| **Translation**, Kiswahili → Kalenjin, 200-line public held-out set, chrF++ with 95% bootstrap CI | n/a | LLM + lexicon RAG **13.6** (12.9–14.3) vs dictionary lookup **11.3** (10.7–12.0); NLLB-200: not supported |

Read with care: Nandi's n is tiny (5 verified words, so /quality shows counts, not shares), and the public set may be contaminated and doesn't record dialect, so it is a Kalenjin score, not a Nandi one. The headline will be an owner-written Nandi clean set; its format, validator and "private until its first run, then published" rules are built ([docs/06 §8.2](docs/06-ML-AND-EVALS.md#82-nandi-test-sets-do-this-first-needs-the-owner--2-nandi-speakers)). Raw results: [eval run](evals/results/2026-11-24T154352Z-3f3a452.md), [probe](evals/results/probe-2026-11-24T1555Z-49e0e8.md).

### 2. Ground

- **Learners never trigger a model** ([ADR 0002](docs/adr/0002-no-runtime-llm-grounded-generation.md)). AI runs offline in GitHub Actions, behind per-run cost caps, and its output lands as `pending_review` content with full provenance (model, prompt SHA-256, retrieved entries, check results).
- **Drafts are built from verified words only.** The generator retrieves verified lexicon entries and items, and sentence drafts must split into whole verified words. Automatic checks (lexicon coverage, back-translation, characters, length, grounding, novelty, self-rated confidence) reject drafts with stable reason tags before a reviewer ever sees them.
- **Template items carry no AI text at all**: the unit builder makes exercises from verified words and glosses, with distractors that never clash.

### 3. Route through native review

- Learners only see `verified` content: two reviewer approvals, or one lead reviewer's. Nandi AI text needs a lead. A correction makes a new revision that needs approving again.
- Every item and word shows its provenance with a trust badge (**Native-verified**, **Pending review**, **AI-generated**) and "Checked by N reviewers · *language* speaker" (counts, never names).
- Synthetic Nandi audio (Kakara) is a draft until a Nandi reviewer says it sounds right; native recordings always win. Kiswahili is native-only.
- The owner's trust audit (2026-11-23) sent everything not verified by a native speaker of that language back to review. That is why Gĩkũyũ has no verified words today.

## Try it

Staging: **https://tamka.nicanor.xyz** (no account needed).

1. **Start learning, it's free** → Kiswahili → a goal → **Start first lesson**.
2. On a listening item, press **Speak**: record yourself and play your take next to the native clip. Your recording never leaves the device.
3. On a typing item, get one letter wrong in a longer phrase: it's "Almost", accepted with a tip.
4. Open **Lexicon**, pick a word, and tap its badge: who checked it and where it came from.
5. Open **[/quality](https://tamka.nicanor.xyz/quality)**: the leaderboard, the probe, reviewer counts per language, known limits and how we measure.
6. Speak Kiswahili, Nandi or Sheng? **[Help review it](https://tamka.nicanor.xyz/reviewers/join)**.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/assets/screens/lesson-speak.webp" alt="A Kiswahili listening item: a play button, the Native speaker label, and the Say it yourself panel with Record again, Play your take and Play the native clip, above the line: Your recording stays on this device. Tamka never uploads or keeps it."><br><sub><b>Speak.</b> Record, then compare with the native clip; nothing is uploaded.</sub></td>
    <td width="50%"><img src="docs/assets/screens/lesson-almost.webp" alt="The learner typed Habari yaku? and the feedback sheet says Almost: check your spelling, with the correct answer Habari yako? and the Native-verified badge."><br><sub><b>Server-side grading.</b> A one-letter typo is "Almost": accepted, with a tip.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/assets/screens/review-hub.webp" alt="The review hub: 6 words are fading, a Why now? chart of the predicted chance of recalling Asante over time against a 90% target, and the due words weakest first."><br><sub><b>FSRS.</b> "Why now?" shows each word's forgetting curve.</sub></td>
    <td><img src="docs/assets/screens/word-badge.webp" alt="The word page for Asante with its trust explainer open: Native-verified, Checked by 1 reviewer, Kiswahili speaker, and where it came from."><br><sub><b>Provenance.</b> Every badge explains who checked it and where it came from.</sub></td>
  </tr>
  <tr>
    <td>
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screens/quality-dark.webp">
        <img src="docs/assets/screens/quality-light.webp" alt="The Model quality page: native-verified item count, reviewer agreement and auto-check tiles (not measured yet), and the translation leaderboard for Kiswahili to Kalenjin with chrF++ and 95% intervals.">
      </picture><br><sub><b>/quality.</b> Numbers from frozen sets, with intervals and caveats.</sub>
    </td>
    <td><img src="docs/assets/screens/quality-probe.webp" alt="Does the AI know the words? Kiswahili: 23 words, 22 correct, 1 partly right. Nandi: 5 words, 1 wrong, 4 I don't know. Below: words the AI proposed per topic, 27 for Kiswahili greetings and 0 for Nandi greetings."><br><sub><b>The probe.</b> Measured, not assumed: the model doesn't know Nandi.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/assets/screens/reviewer-desk.webp" alt="The reviewer desk: Is this natural Kiswahili? An AI-drafted choose-the-meaning item, pending review, with its English options, a recorder to voice it, and a quick guide with the keys A, E, R and S."><br><sub><b>Reviewer desk.</b> Approve, correct or reject AI drafts; record audio.</sub></td>
    <td>
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screens/landing-dark.webp">
        <img src="docs/assets/screens/landing-light.webp" alt="The landing page: Speak Kenya's languages the way people really talk, with Kiswahili and Nandi (beta) to learn now and Gĩkũyũ, Sheng and Kenyan English on the way.">
      </picture><br><sub><b>Landing</b> (follows your light or dark setting).</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/assets/screens/lesson-phone-light.webp" width="240" alt="A Kiswahili lesson on a phone, light theme: What does this mean? Habari yako? with four answers.">
  &nbsp;
  <img src="docs/assets/screens/lesson-phone-dark.webp" width="240" alt="The same lesson on a phone in the dark theme.">
  &nbsp;
  <img src="docs/assets/screens/word-phone-dark.webp" width="240" alt="The word page for Asante on a phone in the dark theme, with its Verified badge.">
</p>

## Architecture

**Runtime.** No model runs in a learner's request: the web app and the API serve reviewed content, grade answers and schedule reviews.

```mermaid
flowchart LR
  L(["Learner<br/>browser"]) --> WEB
  R(["Native reviewer"]) --> WEB
  subgraph WEB["apps/web · Next.js App Router"]
    direction TB
    P["Server-rendered pages<br/>learn · review · lexicon · /quality"]
    LP["Lesson player<br/>provisional grading · Speak"]
    SW["Service worker<br/>offline lesson · attempt queue"]
    RD["Reviewer desk · /admin"]
  end
  subgraph API["apps/api · FastAPI"]
    direction TB
    G["Grading<br/>NFC · diacritic-tolerant · tap-log replay"]
    F["FSRS scheduler"]
    T["Trust gate · review queue<br/>append-only audit"]
    Q["Evals · router (read)"]
  end
  WEB -- "REST /api/v1 · cookie session + CSRF" --> API
  API --> DB[("Postgres 16<br/>+ pgvector")]
  API --> S3[("SeaweedFS · S3 API<br/>Opus audio")]
  S3 -. "signed URLs" .-> WEB
```

**Content, ML and delivery.** Git is the source of truth for content; every AI path ends in the review queue; measurements end on /quality.

```mermaid
flowchart TB
  subgraph ML["ml/ · offline jobs in GitHub Actions · cost caps · disk cache"]
    direction LR
    C["Candidate words<br/>Claude Haiku 5.5"]
    GEN["Generator<br/>retrieve → draft → auto-checks"]
    U["Unit builder<br/>template items, no AI text"]
    EV["Eval harness<br/>frozen sets · chrF++ · 95% CI"]
    PR["Word-knowledge probe"]
  end
  C & GEN & U -->|"pending_review + provenance"| CJ["content/ JSON in git"]
  CJ --> LD["Loader<br/>NFC · idempotent"] --> RQ["Review queue<br/>/reviewer"]
  RQ -->|"2 approvals or 1 lead"| V["verified"] --> LRN(["Learners"])
  RQ -->|"correct: new revision"| RQ
  K["Kakara drafts<br/>Nandi audio"] --> LC["Listen check<br/>Nandi reviewer"] -->|"Sounds right"| LRN
  EV & PR --> RES["evals/results/*.json"] --> QP["/quality · router"]
  STG[("Staging database")] -->|"nightly export bot commits decisions"| CJ
  CI["CI · lint · types · unit · e2e + axe · Lighthouse · JS budget"] -->|"green on main"| DEP["Deploy staging<br/>GHCR images → one server"]
  DEP --> STG
```

More: [docs/03 Architecture](docs/03-ARCHITECTURE.md), [docs/04 Data model](docs/04-DATA-MODEL.md), [docs/05 API](docs/05-API.md), [ADRs](docs/adr).

## Engineering highlights

- **The server's verdict is the only verdict.** The client grades provisionally for instant and offline feedback with a TypeScript port ([`apps/web/lib/grading`](apps/web/lib/grading)) of the Python reference ([`apps/api/tamka/grading.py`](apps/api/tamka/grading.py)); both run one shared case table ([`testdata/grading-cases.json`](testdata/grading-cases.json)). Every attempt sends the raw answer, for match-pairs the full ordered tap log, which the server replays against its own pairs; only the server's verdict is logged.
- **Unicode done properly.** NFC on input, before storage and before comparison; ĩ and ũ are never stripped from stored data. A diacritic-only difference is "Almost: mind the tilde" (Strict tildes in Settings makes it wrong), and a one-letter typo in a longer answer is "Almost: check your spelling".
- **FSRS spaced repetition** ([`apps/api/tamka/srs`](apps/api/tamka/srs), py-fsrs). Cards are written when a lesson completes; each word is rated by its first answer in the run (wrong → Again, almost or a hint → Hard, right → Good, right and fast → Easy); the review hub separates still-learning cards from fading ones and plots retrievability.
- **Offline lessons that can't double-count.** A service worker caches the current lesson and its audio; offline answers are graded provisionally and queued in IndexedDB with an idempotency key; on reconnect the server re-grades each one, and a retried key replays the logged result instead of writing a second attempt.
- **A trust gate in the API, not just the UI.** Only verified items whose words are all verified are served (`SERVE_PENDING_CONTENT` exists for development only); a word's spelling correction sends its items back to review; reviewer clips are pinned to a revision and hidden when the text changes.
- **Append-only where it matters, enforced by Postgres.** Triggers refuse `UPDATE`, `DELETE` and `TRUNCATE` on attempts, role events, voice consents and events, audio ratings and account deletions.
- **LLM calls with budgets.** Each run has a cost cap checked against the worst case before every call, a disk cache keyed by model, prompt-template SHA-256 and request, a required price row per model, and code plus workflow guards that keep paid calls off pull requests.
- **Speak with no upload.** Recording happens in memory in the browser; an e2e test watches every request and fails on anything that carries audio.
- **Privacy by default.** No learner audio is stored; reviewer recordings need an explicit, logged consent (18+, training use) and can be deleted; prompts carry course words only; learners can export their data and delete their account ([docs/09](docs/09-DATA-ETHICS-PRIVACY.md)).
- **Reproducible evals.** Frozen sets with a committed SHA-256 manifest the harness refuses to break; every run records the code SHA, config and prompt hashes, model revisions and hardware; a system that can't translate a pair is "not supported", never 0; dictionary scores that are just lookups are flagged; pull requests touching `ml/` get a comment with the deltas.
- **Quality gates in CI.** Lint, types and unit tests for web, API, ML and research; end-to-end tests against the real API, Postgres and S3 with axe in light and dark; Lighthouse (accessibility ≥ 0.9 blocks); a 150 KB gzipped JS budget for the lesson route (148.8 KB); image builds; the staging backup and restore scripts run end to end.
- **Ops on one small server.** Staging runs behind an existing Caddy on a shared VM ([ADR 0005](docs/adr/0005-staging-on-one-server.md)) and deploys only after CI is green on main; a nightly bot exports reviewers' decisions from staging back into `content/` in git, so the repository stays the source of truth.

## Models and model cards

Nothing is fine-tuned by Tamka yet; the cards describe the models it **uses**, what we measured, how they fail and how their output is gated. Every model and dataset is in the [licence register](docs/06-ML-AND-EVALS.md#2-licence-register-keep-up-to-date-claudemd-rule-6) before use.

| Model | Used for | Reaches learners | Card |
| --- | --- | --- | --- |
| Claude Haiku 5.5 / `LLM_MODEL` (Anthropic API) | Candidate words, exercise drafts, an eval system, the probe | Only after native review | [card](docs/model-cards/anthropic-claude.md) |
| NLLB-200 distilled 600M | Eval baseline, back-translation check | Never (CC BY-NC: to be replaced) | [card](docs/model-cards/nllb-200-distilled-600m.md) |
| Kakara (KalenjinAI), male voice | Draft Nandi audio | After a Nandi reviewer's listen check, labelled synthetic | [card](docs/model-cards/kakara.md) |
| Whisper large-v3 | Research: sorting TTS clips for listening | Never | [card](docs/model-cards/whisper-large-v3.md) |
| Own voices (Sauti TTS, a future Tamka voice) | Research: replacing non-commercial voices | Never (Sauti TTS: 2 of 23 clips passed) | [card](docs/model-cards/own-voices.md) |

## Repository layout

```
apps/web        Next.js (App Router, TypeScript strict): learner app, landing, /quality, reviewer desk, /admin
apps/api        FastAPI (Python 3.12, uv, SQLAlchemy 2, Alembic): lessons, attempts, grading, FSRS, reviews, auth
packages/ui     Design tokens and tk-* components (tamka.css) shared by the web app
content/        Course content as JSON and JSONL (the source of truth), with schemas, topics and verify files
ml/             Eval harness, word-knowledge probe, generator, candidate words, unit builder, TTS (Kakara)
evals/          Frozen eval sets (SHA-256 manifest), committed results, the clean-set template
research/       Experiments that never reach learners (own voices, recording studio)
deploy/         Staging stack: Compose, Caddy, release, backup, restore and export scripts
infra/          Postgres init (extensions)
db/             schema.sql (reference; real migrations are in apps/api/alembic)
scripts/        Content validator, review-export merge, link check, demo encoder
testdata/       Grading cases shared by the Python and TypeScript graders
design/         Tokens, tamka.css, the screen inventory (SCREENS.md)
docs/           Specs, ADRs, decisions log, model cards
```

## Run it locally

You need Node ≥ 20.9 with pnpm 10, Python 3.12 with [uv](https://docs.astral.sh/uv/), Docker, and ffmpeg (audio transcoding). Copy `.env.example` to `.env` first; every variable is listed there.

| Task | Command |
| --- | --- |
| Install everything | `pnpm install && (cd apps/api && uv sync) && (cd ml && uv sync)` |
| Run web + api + db | `docker compose up -d db && pnpm dev` (web on :3000, api on :8000) |
| Migrate DB | `cd apps/api && uv run alembic upgrade head` |
| Load content | `cd apps/api && uv run python -m tamka.content.load ../../content` |
| Validate content | `pnpm content:validate` |
| Web tests | `pnpm --filter web test` and `pnpm --filter web e2e` |
| API tests | `cd apps/api && uv run pytest` |
| Lint / types | `pnpm lint && pnpm typecheck && (cd apps/api && uv run ruff check . && uv run mypy .)` |
| Run evals | `cd ml && uv run python -m tamka_ml.evals.run --config configs/eval.v1.yaml` |
| Check doc links | `python3 scripts/check_links.py` (add `--external` to fetch web links too) |

`docker compose up -d` also starts SeaweedFS (S3) for audio. Paid model calls need `ANTHROPIC_API_KEY` and are capped per run; nothing in the app needs them.

### The demo recording

The GIF above is [`apps/web/e2e/demo.spec.ts`](apps/web/e2e/demo.spec.ts), a Playwright walkthrough that only runs when asked. In GitHub: **Actions → Demo → Run workflow** ([`demo.yml`](.github/workflows/demo.yml)) sets up the CI stack, records it, and uploads `demo-video` (MP4, GIF, raw WebM) and `demo-stills` (the screenshots on this page). Locally, with the stack running and content loaded:

```sh
pnpm --filter web build
DEMO=1 pnpm --filter web exec playwright test --project=demo
sh scripts/demo_encode.sh apps/web/demo apps/web/demo/out
```

## Project status

MVP in progress; the live checklist is [docs/02](docs/02-MVP-PLAN.md) and every decision is in the [decisions log](docs/DECISIONS.md).

- **Live on staging:** Kiswahili (core) and Nandi (beta): guest onboarding, lessons with four exercise types, Speak, reviews, the lexicon, /quality, the reviewer desk (items, words, audio recording, listen checks), reviewer sign-up and the admin console. Verified in `content/` today: 23 Kiswahili words and 26 items, 5 Nandi words and 12 items.
- **Waiting for native speakers:** 275 Nandi words typed in from Hollis (1909) for the Nandi lead to verify, AI-proposed Kiswahili words in the review queue, and the owner-written Nandi clean eval set.
- **Built, waiting for the owner's check:** Progress, Settings (with data export and account deletion), the admin console, candidate words, the unit builder, reviewer sign-up.
- **Open:** a screen-reader pass of the lesson flow, observability, production hosting, and off-server backups.
- **Paused** (owner, 2026-11-23): the Sheng and Kenyan English courses and phone sign-in. **v2:** fine-tunes (LoRA MT, ASR, a Tamka voice), pronunciation scoring, conversation practice.

## Licences and credits

- **Models and datasets:** the [licence register](docs/06-ML-AND-EVALS.md#2-licence-register-keep-up-to-date-claudemd-rule-6) has every one, with attribution text. Non-commercial assets (Meta's NLLB and MMS) are marked "to be replaced" and stay out of anything learners see.
- **A. C. Hollis, *The Nandi: Their Language and Folk-lore*** (Oxford: Clarendon Press, 1909): source of 275 pending Nandi words. Public domain in the US and Kenya (UK status to confirm before a UK launch); credited on each word's page.
- **Kalenjin–Kiswahili Parallel Corpus v1.0.0** (USIU-Africa et al., Lacuna Fund; [doi:10.5281/zenodo.13355021](https://doi.org/10.5281/zenodo.13355021)), **CC BY 4.0**: the 200-line public held-out eval set, used for evaluation only, never for training ([notice](evals/sets/sw-kln/NOTICE.md)).
- **Kakara** by KalenjinAI (Apache-2.0), a fine-tune of Kokoro-82M by hexgrad (Apache-2.0), trained on the ANV Kalenjin dataset (CC BY 4.0).
- **Course content** is written and verified by the owner and native reviewers.
- The repository has no licence file for the code yet.

## Docs

| | |
| --- | --- |
| [CLAUDE.md](CLAUDE.md) | Working agreement: product rules, commands, conventions |
| [Decisions log](docs/DECISIONS.md) | Every product and engineering decision, and what's waiting on the owner |
| [01 PRD](docs/01-PRD.md) · [02 MVP plan](docs/02-MVP-PLAN.md) | What Tamka is for; milestones, tasks and acceptance criteria |
| [03 Architecture](docs/03-ARCHITECTURE.md) · [04 Data model](docs/04-DATA-MODEL.md) · [05 API](docs/05-API.md) | System design, schema, endpoints and grading rules |
| [06 ML and evals](docs/06-ML-AND-EVALS.md) · [12 Own voices](docs/12-OWN-VOICES.md) · [Model cards](docs/model-cards/README.md) | Licence register, eval harness, probe, generation; voice research |
| [07 Content guide](docs/07-CONTENT-GUIDE.md) · [08 Design system](docs/08-DESIGN-SYSTEM.md) | Writing and reviewing lessons; tokens and components |
| [09 Ethics and privacy](docs/09-DATA-ETHICS-PRIVACY.md) · [10 Testing](docs/10-TESTING-QA.md) · [11 Deployment](docs/11-DEPLOYMENT.md) | Consent and data; test strategy and gates; staging, backups, workflows |
| [ADRs](docs/adr) · [00 The starter kit](docs/00-KIT.md) | Architecture decisions; the spec kit Tamka started from |
