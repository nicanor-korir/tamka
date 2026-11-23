# Tamka

**Speak Kenya's languages, checked by the people who speak them.**

Tamka (Swahili: *to pronounce*) is a voice-first language-learning web app for Kiswahili, Gĩkũyũ, Nandi (Kalenjin), Sheng and Kenyan English. It's built to show production-grade ML engineering for low-resource languages: grounded generation, evaluation harnesses, spaced repetition and speech, with native-speaker review in the loop.

## Start here

| If you are… | Read |
| --- | --- |
| Claude Code / an engineer setting up the repo | `KICKOFF_PROMPT.md`, then `CLAUDE.md`, then `docs/02-MVP-PLAN.md` |
| Deciding what the product does | `docs/01-PRD.md` |
| Building the system | `docs/03-ARCHITECTURE.md`, `docs/04-DATA-MODEL.md`, `docs/05-API.md` |
| Working on models and data | `docs/06-ML-AND-EVALS.md`, `docs/09-DATA-ETHICS-PRIVACY.md`, `docs/12-OWN-VOICES.md`, `research/` |
| Writing course content | `docs/07-CONTENT-GUIDE.md`, `content/` |
| Building UI | `docs/08-DESIGN-SYSTEM.md`, `design/` |
| Testing and shipping | `docs/10-TESTING-QA.md`, `docs/11-DEPLOYMENT.md` |

## Kit contents

```
CLAUDE.md                     Rules and conventions for Claude Code
KICKOFF_PROMPT.md             Paste this into Claude Code to start
.env.example                  Every environment variable
docs/01-PRD.md                Product requirements (MVP scope, personas, journeys)
docs/02-MVP-PLAN.md           Milestones, tasks, acceptance criteria, Definition of Done
docs/03-ARCHITECTURE.md       System design, services, request flows
docs/04-DATA-MODEL.md         Entities and relationships (see db/schema.sql)
docs/05-API.md                REST endpoints, grading rules, error format
docs/06-ML-AND-EVALS.md       Models, datasets, licence register, eval harness, router
docs/07-CONTENT-GUIDE.md      How to write, review and load lessons
docs/08-DESIGN-SYSTEM.md      Tokens, components, screen inventory, motion
docs/09-DATA-ETHICS-PRIVACY.md Consent, privacy, community review, licences
docs/10-TESTING-QA.md         Test strategy and quality gates
docs/11-DEPLOYMENT.md         Environments, hosting, CI/CD
docs/12-OWN-VOICES.md         Replacing Meta's non-commercial voices: plan, licences, GPU run
docs/adr/                     Architecture decision records
db/schema.sql                 Reference Postgres schema (tested on Postgres 16 + pgvector)
docker-compose.yml            Local Postgres + pgvector and SeaweedFS (S3; ADR 0004)
content/                      Seed lessons and lexicons (sw, ki, nandi) plus JSON schemas: 37 lexemes, 58 items
evals/                        Eval set format, smoke fixtures, manifest
research/                     AI experiments that don't ship to learners (research/voices: stock TTS)
design/                       tokens.json, tamka.css (tokens + all tk-* components), SCREENS.md
scripts/validate_content.py   Content validator (schema, NFC, references); passes on the seeds
scripts/reference_grading.py  Reference grading rules with table tests; port into the API
```

## Design references (owner access)

- Design system "Tamka": https://claude.ai/artifact/LeLHAgk3HreKNosegvsJ2J
- Screens (23 artboards): https://claude.ai/artifact/Tw3EXaankqEEGdT52T624J
- AI/ML plan board: https://claude.ai/artifact/HsXtEqrda6ANF96do5exRc

These links are private to the owner. Everything an engineer needs is copied into `design/` and `docs/08-DESIGN-SYSTEM.md`.

## Status

MVP in progress. See `docs/02-MVP-PLAN.md` for the live checklist.
