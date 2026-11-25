# Model card: Whisper large-v3 (research checker)

| | |
| --- | --- |
| Model | [`openai/whisper-large-v3`](https://huggingface.co/openai/whisper-large-v3) @ `06f233fe06e710322aca913c1bc4249a0d71fce1` |
| Runs | Research only (`research/voices`), on a rented GPU ([ADR 0006](../adr/0006-own-voices-on-rented-gpu.md)) |
| Fine-tuned by Tamka | No |
| Licence | **Apache-2.0** (model card, checked 2026-11-23). Attribution: "Whisper large-v3 by OpenAI (Apache-2.0)" |
| Reaches learners | Never. Nothing in `research/` reaches the database, the bucket or a learner |

## What Tamka uses it for

Transcribing stock TTS clips of verified lesson text, so a **character error rate (CER)** can sort clips for a human to listen to first ([docs/12 → Step 4](../12-OWN-VOICES.md#step-4-the-gpu-run-2026-11-23)). Kiswahili clips are scored; Nandi transcripts are kept but **never scored** (it has no Kalenjin language; it was run with the Swahili token).

## Measured behaviour

On 23 Kiswahili clips from Sauti TTS, compared with the owner's listening verdicts ([ratings](../../research/voices/ratings/2026-11-24-owner.csv)):

- Of the 5 clips Whisper passed (CER ≤ 0.3), the owner approved **1**.
- One clip Whisper failed (CER 1.17: the voice said more than the word) was a "yes".

**CER is not a quality score.** A recogniser can tell that the right words are there; it can't tell whether they sound like a Kenyan speaker saying them. Tamka keeps CER for ordering a listening queue and never uses it to approve a clip.

## Known failure modes

- **Looping on audio that isn't 16 kHz** ("Kwa hivyo, kwa hivyo, …"), even on the TTS card's own samples. Fixed in our pipeline by resampling to 16 kHz first (`WhisperPipelineBackend`).
- **Weak on Gĩkũyũ and Kalenjin** out of the box; a Kalenjin recogniser (`Rekody/whisper-large-v3-turbo-kalenjin`, Microsoft Paza Whisper) needs its own licence check before use.

## Related

The second Kiswahili checker in the plan, `msingiai/sauti-asr`, is **blocked**: its card has no licence text ([docs/12](../12-OWN-VOICES.md#licences-step-1)).
