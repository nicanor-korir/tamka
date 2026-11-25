# Model card: {{run_name}} (own voice, {{lang}})

`tamka_voices.finetune` fills in this template on export (`out/finetune/<run>/export/MODEL_CARD.md`).
The owner completes the sections marked **TO FILL** after listening. Until every gate at the end
is ticked, this voice is research only: **it is never served to learners.**

## Summary

| | |
| --- | --- |
| Voice | {{run_name}}: speaker `{{speaker}}`, language `{{lang}}` |
| Status | Research (docs/12-OWN-VOICES.md → Own-voice pipeline). Not in the product |
| Base model | {{base_model}} @ `{{base_revision}}` |
| Base licence | {{base_licence}} |
| Method | {{method}} |
| Config | {{config}} |
| Exported checkpoint | {{exported_checkpoint}} (step {{best_step}} is the best validation loss, {{best_val}}) |
| Date | {{date}} |

## Licence and attribution

This voice is an adaptation of the base model. Its licence carries over: give the attribution
below wherever the voice or its audio is used, and say that it was changed (fine-tuned on one
speaker's recordings by Tamka).

- {{base_attribution}}
- {{codec_attribution}}
- Adapted by Tamka: fine-tuned on recordings of speaker `{{speaker}}`, who consented (below).

The base model's card asks: don't impersonate a real person without their explicit consent, and
don't make deceptive audio. Label the audio as synthetic wherever a listener could take it for a
person (Tamka: the "Synthetic voice" label, `AudioSourceLabel`).

## Data

| | |
| --- | --- |
| Recordings | The voice studio (`research/voices/studio`), git-ignored, never uploaded except the cleaned dataset to the rented GPU for this run |
| Consent | `{{consent_version}}` on {{consent_date}}: TTS training yes; voice in the product **{{consent_product_voice}}**; share the recordings {{consent_share}} |
| Amount | {{data_minutes}} min in {{data_lines}} lines |
| Splits | {{splits}} (by a seeded hash of the line id; test lines never trained on) |
| Dataset manifest | sha256 `{{manifest_sha256}}` |

Withdrawal: if the speaker withdraws (`studio --delete-speaker`), delete this voice and every copy
of its weights too. Retraining without their recordings is a new voice.

## Training

| | |
| --- | --- |
| Steps | {{steps}} (stopped by: {{stop_reason}}) |
| Hardware | {{gpu}}; {{hardware}} |
| GPU hours | {{gpu_hours}} training (estimated cost with overhead: ${{cost_estimate}}; the bill is in `research/voices/budget.json`) |

## Evaluation

Measured by people, not by ASR (docs/12 → Listening results): Whisper CER is a hint only.

- **Owner listening (TO FILL)**: `eval_voice --score listen-notes.csv --ab ab-notes.csv` →
  "sounds right" rate per system, with n, on the held-out lines and the course words.
- **Blind A/B (TO FILL)**: how often the owner could not tell the synthetic clip from their own
  recording (fooled rate, n).
- **Hints**: `listen/summary.json` (Whisper CER median for Kiswahili, duration ratio against the
  real takes). Speaker similarity: not measured (no approved speaker-embedding model).
- **Limitations (TO FILL)**: words or sounds it gets wrong, short words, questions, numbers.

## Files

| File | sha256 |
| --- | --- |
{{files}}

`model.pth` is the merged weights (bfloat16, the base model's keys; loads in dia-infer like the
base). For LoRA, `adapter.pt` alone plus the pinned base model rebuilds the same voice.

## Gates before any learner hears it

- [ ] The owner listened to the whole `listen.html` and the ratings are committed
      (`research/voices/ratings/<date>-owner.csv`).
- [ ] It passed the owner's listen check (the bar is the owner's call, recorded in docs/12).
- [ ] Consent allows a voice in the product (above: "voice in the product").
- [ ] A licence-register row in docs/06 for this voice (base model, attribution, data, consent).
- [ ] Registered like a model: pinned weights and hashes (a lock file like
      `ml/tamka_ml/tts/kakara.lock.json`), this card completed and committed.
- [ ] Moved into `ml/` as a normal task: every clip it makes goes through the reviewer listen check,
      learners see "Synthetic voice", native recordings always win.
