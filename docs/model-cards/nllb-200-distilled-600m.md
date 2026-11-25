# Model card: NLLB-200 distilled 600M

| | |
| --- | --- |
| Model | [`facebook/nllb-200-distilled-600M`](https://huggingface.co/facebook/nllb-200-distilled-600M), HF revision `f8d333a098d19b4fd9a8b18f94170487ad3f821d` (pinned), beam 4, no sampling |
| Runs | In GitHub Actions on CPU (the Evals and Generate workflows); PyTorch has no macOS x86_64 wheels |
| Fine-tuned by Tamka | No (a LoRA fine-tune is a v2 plan, [docs/06 §6](../06-ML-AND-EVALS.md#6-roadmap-beyond-the-mvp-the-portfolio-showpieces)) |
| Licence | **CC BY-NC 4.0: non-commercial, to be replaced** ([licence register](../06-ML-AND-EVALS.md#2-licence-register-keep-up-to-date-claudemd-rule-6)). Tamka is commercial, so it stays out of anything learners see |
| Reaches learners | Never. It produces scores and a check, not content |

## What Tamka uses it for

1. **Eval baseline** `nllb-600m-zs` (zero-shot) in the eval harness, nightly and on pull requests that touch `ml/` or `evals/` (with a delta comment). [docs/06 §3](../06-ML-AND-EVALS.md#3-eval-harness-v1-m6).
2. **Back-translation check** in the generator: a Kiswahili draft is translated back to English and compared with the intended meaning (chrF++ threshold 45). A draft that fails is rejected with the tag `back_translation_low` and never reaches review. Nandi drafts can't be checked (below) and are marked "Back-translation: unavailable", which makes them need a lead reviewer.

## Measured behaviour

| Measurement | Result | Source |
| --- | --- | --- |
| Kiswahili → Kalenjin, 200-line public held-out set | **Not supported**: Kalenjin isn't an NLLB language. Shown as "Not supported", never scored 0 | [`2026-11-24T154352Z-3f3a452`](../../evals/results/2026-11-24T154352Z-3f3a452.md) |
| Smoke set, en → ki and en → sw (5 lines each) | chrF++ 41.3 (95% CI 23.6–83.0) and 39.4 (15.6–57.7). **A harness check, not a benchmark**: n = 5, intervals that wide say little | [`2026-11-23T043023Z-ebdceec`](../../evals/results/2026-11-23T043023Z-ebdceec.md) |
| First generator run (5 Kiswahili drafts) | 1 draft rejected by back-translation: NLLB read *vitunguu* (onions) as "garlic". The owner labelled it a **false rejection** | [`ml/generated/2026-11-23T1102Z-93dc69.jsonl`](../../ml/generated/2026-11-23T1102Z-93dc69.jsonl), [label](../../ml/generated/labels/2026-11-23-owner.jsonl) |

## Known failure modes

- **No Kalenjin or Nandi.** Any Nandi check or translation needs another system (the LLM, or a future fine-tune with a repurposed language tag).
- **Everyday-word confusions** in back-translation (onions → garlic), so the check can reject correct drafts. Rejections are tagged and counted, and false ones are labelled for the calibration report ([docs/06 → Calibration](../06-ML-AND-EVALS.md#calibration-mltamka_mlgeneratecalibratepy-owner-decision-2026-11-23)).
- Gĩkũyũ (`kik_Latn`) is covered by NLLB but has no verified content to check against since the trust audit.

## Replacement

Non-commercial, so it is on the "to be replaced" list with every place that uses it: [docs/12 → What still uses Meta's NC models](../12-OWN-VOICES.md#what-still-uses-metas-nc-models). It stays until a commercially licensed system beats it on the same sets.
