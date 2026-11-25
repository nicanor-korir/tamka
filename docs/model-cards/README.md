# Model cards

**Nothing in Tamka is fine-tuned or trained by us yet.** These cards describe the models Tamka *uses* (or tested in research): what each one does here, how it behaved when we measured it on our own verified content, how it fails, its licence, and the gate that keeps its output away from learners until a native speaker has checked it.

The rule behind every gate ([CLAUDE.md](../../CLAUDE.md), rule 1; [ADR 0002](../adr/0002-no-runtime-llm-grounded-generation.md)): **no model runs in a learner's request**, and **no model output reaches a learner without native review**. Models run offline, in workflows with cost caps; what they make lands as `pending_review` content, eval results or research files.

| Model | Role in Tamka | Reaches learners? | Licence | Card |
| --- | --- | --- | --- | --- |
| Claude Haiku 5.5 (`claude-haiku-5-5`) and `LLM_MODEL` (Claude Opus 5.5 in the runs so far), Anthropic API | Candidate words, exercise drafts, the eval's LLM system, the word-knowledge probe | Only after native review (drafts and candidate words are `pending_review`) | Commercial API terms | [anthropic-claude.md](anthropic-claude.md) |
| `facebook/nllb-200-distilled-600M` | Eval baseline; back-translation check on generated drafts | Never (scores and checks only) | CC BY-NC 4.0, **non-commercial: to be replaced** | [nllb-200-distilled-600m.md](nllb-200-distilled-600m.md) |
| `KalenjinAI/kakara` (male voice) | Draft Nandi audio for verified words without a native recording | Only after a Nandi reviewer's "Sounds right", labelled "Synthetic voice"; native recordings always win | Apache-2.0 | [kakara.md](kakara.md) |
| `openai/whisper-large-v3` | Research only: transcribes stock TTS clips to sort them for listening | Never | Apache-2.0 | [whisper-large-v3.md](whisper-large-v3.md) |
| Own voices (Sauti TTS and a future Tamka voice) | Research: replacing the non-commercial voices | Never (nothing passed) | See card | [own-voices.md](own-voices.md) |

Retired: Meta's MMS-TTS (`facebook/mms-tts-swh`, `facebook/mms-tts-kik`, CC BY-NC 4.0) voiced the first synthetic Kiswahili clips; since 2026-11-24 Kiswahili is native-only and those clips are stored `retired` and never served ([docs/12](../12-OWN-VOICES.md#listening-results-owner-2026-11-24)).

Every model and dataset has a row in the [licence register](../06-ML-AND-EVALS.md#2-licence-register-keep-up-to-date-claudemd-rule-6) before it is downloaded or called. When Tamka publishes a fine-tune (the LoRA and voice plans in [docs/06 §6](../06-ML-AND-EVALS.md#6-roadmap-beyond-the-mvp-the-portfolio-showpieces) and [§8](../06-ML-AND-EVALS.md#8-nandi-training-plan)), its card goes here with data, licences, intended use, limits and an eval table on the clean sets.

Measured results referenced by the cards:

- Public held-out run [`2026-11-24T154352Z-3f3a452`](../../evals/results/2026-11-24T154352Z-3f3a452.md) (Kiswahili → Kalenjin, 200 lines).
- Word-knowledge probe [`probe-2026-11-24T1555Z-49e0e8`](../../evals/results/probe-2026-11-24T1555Z-49e0e8.md).
- Smoke run [`2026-11-23T043023Z-ebdceec`](../../evals/results/2026-11-23T043023Z-ebdceec.md) (a harness check, not a benchmark).
- Candidate-word runs in [`ml/generated/candidates/`](../../ml/generated/candidates), the first generator run in [`ml/generated/`](../../ml/generated).
- The owner's listening ratings, [`research/voices/ratings/2026-11-24-owner.csv`](../../research/voices/ratings/2026-11-24-owner.csv).
- Live: [tamka.nicanor.xyz/quality](https://tamka.nicanor.xyz/quality).
