# Research status: own voices

"Own voices" is the plan to replace Meta's non-commercial voices (MMS-TTS) with commercially usable ones, measured on Tamka's verified content and by native listeners before anything reaches a learner. It lives in [`research/voices`](../../research/voices/README.md); the full write-up is [docs/12](../12-OWN-VOICES.md). **No model has been fine-tuned or trained yet**, and nothing from this research is served.

## Stock models tried (2026-11-23, one GPU run, ~56 minutes on an RTX 4090, ≈ $0.85)

| Model | Language | Licence | Owner's listening verdict | Outcome |
| --- | --- | --- | --- | --- |
| Sauti TTS ([`msingiai/dia`](https://huggingface.co/msingiai/dia), a Dia-1.6B fine-tune) | Kiswahili | CC BY 4.0 (base Apache-2.0) | **2 of 23** sound right | Not used. Kiswahili is native-only (owner, 2026-11-24) |
| Kakara ([`KalenjinAI/kakara`](https://huggingface.co/KalenjinAI/kakara)) | Nandi | Apache-2.0 | male 4 of 5, blend 3 of 5, female 1 of 5 | Male voice used for reviewer-gated drafts ([card](kakara.md)) |
| Whisper large-v3 | checker | Apache-2.0 | (not a voice) | CER sorts clips; never approves one ([card](whisper-large-v3.md)) |
| Sauti ASR (`msingiai/sauti-asr`) | checker | none published | (not downloaded) | **Blocked** until a licence exists |

Why Sauti TTS failed: it **can't say a single word on its own**. Single words either keep talking (up to 30 s) or come out near-silent; even ASR-gated retries (up to 4 takes) left every single word failing. It works on sentences (CER about 0.06 on its own benchmark sentences), but Tamka's early lessons are words and short phrases.

## What's next (owner decisions pending)

- **Recording studio** (built): the owner records their own Kiswahili and Nandi on a local-only page ([runbook](../../research/voices/studio/README.md)), with consent saved per speaker and quality checks per take. These recordings are training data for a future Tamka voice.
- **A fine-tune**, later and with a separate approval: base model Kokoro-82M (Apache-2.0) or Kakara itself, a GPU budget, and text normalisation rules from a native reviewer. Its card will go in this folder, with an eval table and listening results.
- **A licensed Kalenjin recogniser** to score Nandi clips automatically.

## Gating

Research outputs go to git-ignored `out/` folders and to the owner's ears, never to the database, the bucket or a learner. A winner moves into `ml/` as a normal task: licence row, tests, the reviewer listen check.
