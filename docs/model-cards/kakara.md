# Model card: Kakara (Nandi draft voice)

| | |
| --- | --- |
| Model | [`KalenjinAI/kakara`](https://huggingface.co/KalenjinAI/kakara) @ `0d9262cc95ff79e3c97641b274863fccf64b12ca`: Kokoro-82M fine-tuned by KalenjinAI on ~290 h of Kalenjin (the ANV Kalenjin data). **Male voice only** in Tamka |
| Pin | Revision and every file's SHA-256 in [`ml/tamka_ml/tts/kakara.lock.json`](../../ml/tamka_ml/tts/kakara.lock.json) (tested against [`research/voices/models.lock`](../../research/voices/models.lock)) |
| Runs | ONNX on CPU (onnxruntime, no PyTorch), on the staging server, from the `TTS Kakara` workflow ([docs/11](../11-DEPLOYMENT.md#kakara-drafts-on-staging-p2)) |
| Fine-tuned by Tamka | No |
| Licence | **Apache-2.0**; base Kokoro-82M Apache-2.0; training data ANV Kalenjin CC BY 4.0. Attribution: "Kakara by KalenjinAI (Apache-2.0), a fine-tune of Kokoro-82M by hexgrad (Apache-2.0), trained on the ANV Kalenjin dataset (CC BY 4.0)" |
| Reaches learners | Only after a Nandi reviewer marks the clip "Sounds right", labelled "Synthetic voice". A native recording always wins |

## What Tamka uses it for

Draft audio for **verified Nandi words and items that have no native recording yet** (`python -m tamka_ml.tts.kakara`). Each draft is stored as `source='synthetic'`, `listen_status='pending'`, speaker "Kakara (KalenjinAI), synthetic", pinned to the word's or item's revision. Kiswahili gets no synthetic voice at all (native-only, owner decision 2026-11-24).

## Measured behaviour

The owner (a Nandi speaker) listened to all three of Kakara's voices on the 5 verified Nandi texts ([ratings](../../research/voices/ratings/2026-11-24-owner.csv), [docs/12 → Listening results](../12-OWN-VOICES.md#listening-results-owner-2026-11-24)):

| Voice | Sounds right |
| --- | --- |
| **male** | **4 of 5** |
| blend | 3 of 5 |
| female | 1 of 5 |

The male voice passed *Chamgei*, *Iamunee?*, *Kongoi* and the longer thank-you phrase. *Saisere* (goodbye) failed in all three voices, so it needs a native recording. n = 5 texts: enough to choose a voice, not to estimate a pass rate.

Today every verified Nandi word already has a native recording, so no Kakara draft has been needed or served yet.

## Known failure modes

- **Some words just sound wrong** (*Saisere* in every voice). That's why every clip gets a human listen check, not an automatic score.
- **Kalenjin, not Nandi.** The training data is about 43% Nandi and 57% Kipsigis ([AfriVoices-KE row](../06-ML-AND-EVALS.md#2-licence-register-keep-up-to-date-claudemd-rule-6)), so pronunciation can lean Kipsigis.
- **No automatic checker.** There is no licensed Kalenjin speech recogniser yet; Whisper's transcripts of these clips use the Swahili token and are never scored.
- Its pronunciation comes from rule-based G2P (per its card); it hasn't been listened to on the 1909 Hollis spellings yet.

## Gating

- A draft is never served until a Nandi reviewer approves it in the reviewer desk ("Sounds right" / "Doesn't sound right"); both verdicts are stored as human audio ratings (`audio_ratings`, append-only).
- Clip priority everywhere: native recording > approved synthetic > none.
- Its card asks that synthetic speech be labelled: learners see "Synthetic voice" beside the play button.
