# 00 — The starter kit

Tamka began as a kit of specs, written before any code, for building the app with Claude Code. This page is the kit's original README (moved here from the repository root in M7-05, when the README was rewritten for the built product). The specs are still the source of truth: change a contract, change its doc.

## Start here

| If you are… | Read |
| --- | --- |
| Claude Code / an engineer setting up the repo | [`KICKOFF_PROMPT.md`](../KICKOFF_PROMPT.md), then [`CLAUDE.md`](../CLAUDE.md), then [`02-MVP-PLAN.md`](02-MVP-PLAN.md) |
| Deciding what the product does | [`01-PRD.md`](01-PRD.md) |
| Building the system | [`03-ARCHITECTURE.md`](03-ARCHITECTURE.md), [`04-DATA-MODEL.md`](04-DATA-MODEL.md), [`05-API.md`](05-API.md) |
| Working on models and data | [`06-ML-AND-EVALS.md`](06-ML-AND-EVALS.md), [`09-DATA-ETHICS-PRIVACY.md`](09-DATA-ETHICS-PRIVACY.md), [`12-OWN-VOICES.md`](12-OWN-VOICES.md), [`research/`](../research/README.md) |
| Writing course content | [`07-CONTENT-GUIDE.md`](07-CONTENT-GUIDE.md), [`content/`](../content) |
| Building UI | [`08-DESIGN-SYSTEM.md`](08-DESIGN-SYSTEM.md), [`design/`](../design/SCREENS.md) |
| Testing and shipping | [`10-TESTING-QA.md`](10-TESTING-QA.md), [`11-DEPLOYMENT.md`](11-DEPLOYMENT.md) |
| Looking for a decision | [`DECISIONS.md`](DECISIONS.md) |

## Kit contents

What the kit shipped with (the repository has grown since; the README's [repository layout](../README.md#repository-layout) is current):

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
docs/14-ML-PIPELINE-PLAN.md   Text and audio ML pipeline plan (Nandi first): research, costs, 6 weeks
docs/adr/                     Architecture decision records
db/schema.sql                 Reference Postgres schema (tested on Postgres 16 + pgvector)
docker-compose.yml            Local Postgres + pgvector and SeaweedFS (S3; ADR 0004)
content/                      Seed lessons and lexicons (sw, ki, nandi) plus JSON schemas (counts: docs/14 → Content)
evals/                        Eval set format, smoke fixtures, manifest
research/                     AI experiments that don't ship to learners (research/voices: stock TTS)
design/                       tokens.json, tamka.css (tokens + all tk-* components), SCREENS.md
scripts/validate_content.py   Content validator (schema, NFC, references); passes on the seeds
scripts/reference_grading.py  Reference grading rules with table tests; port into the API
```

The seed counts above are the kit's, not today's. Since the owner's trust audit (R-01, 2026-11-23) only content a native speaker of the language verified is `verified`; everything else went back to review.

## Design references (owner access)

The original design boards are private Claude artifacts of the owner's. Everything an engineer needs from them is copied into [`design/`](../design/SCREENS.md) and [`08-DESIGN-SYSTEM.md`](08-DESIGN-SYSTEM.md):

- Design system "Tamka": https://claude.ai/artifact/LeLHAgk3HreKNosegvsJ2J
- Screens (23 artboards): https://claude.ai/artifact/Tw3EXaankqEEGdT52T624J
- AI/ML plan board: https://claude.ai/artifact/HsXtEqrda6ANF96do5exRc
