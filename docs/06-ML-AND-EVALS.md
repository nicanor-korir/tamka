# 06 — ML, data and evaluation

## 1. What ML is in the MVP

| Component | MVP role | Where |
| --- | --- | --- |
| **Eval harness and leaderboard** | Measures candidate systems per language pair on frozen test sets; feeds `/quality` and the router | `ml/tamka_ml/evals` |
| **TTS batch** | Pre-generates synthetic audio for Kiswahili and Gĩkũyũ items that have no native recording | `ml/tamka_ml/tts` |
| **FSRS scheduler** | Review timing and memory strength | `apps/api/tamka/srs` |
| **Grading** | Rule-based, diacritic-aware (not ML; deterministic on purpose) | `apps/api/tamka/grading` |
| **Generation CLI** (MVP+) | Grounded drafts with auto-checks, sent to review | `ml/tamka_ml/gen` |

## 2. Licence register (keep up to date; CLAUDE.md rule 6)

Several key models are **non-commercial (NC)**. That's fine for a portfolio or research project. Re-check before any commercial use.

| Asset | Use | Licence | Notes |
| --- | --- | --- | --- |
| `facebook/nllb-200-distilled-600M` | MT baseline; LoRA base | CC BY-NC 4.0 | Covers `swh_Latn`, `kik_Latn`. Kalenjin is **not** an NLLB language: fine-tune with a repurposed language tag and document it |
| `facebook/mms-tts-swh`, `facebook/mms-tts-kik` | Synthetic TTS | CC BY-NC 4.0 | VITS. Label the output "synthetic voice" in the UI |
| `facebook/mms-1b-all` | ASR baseline (v2) | CC BY-NC 4.0 | |
| `openai/whisper-*` | ASR baseline (v2) | MIT | Weak on Gĩkũyũ and Kalenjin out of the box |
| `lelapa/InkubaLM-0.4B` | Optional small-LM experiment | CC BY-NC 4.0 | Trained on 5 African languages, including Swahili; not Gĩkũyũ or Nandi |
| `intfloat/multilingual-e5-small` | Lexicon embeddings for RAG (M8) | MIT (verify on the model card) | |
| Anthropic API (model in `LLM_MODEL`) | Few-shot drafting and evaluation system | Commercial API terms | Never send learner PII |
| `google/WaxalNLP` (WAXAL) | ASR/TTS data (v2) | CC BY 4.0 | Includes Kikuyu and Swahili |
| AfriVoices-KE (2026; ~3,000 h; Dholuo, Kikuyu, Kalenjin, Maasai, Somali) | ASR data (v2) | **Check before use** | arXiv 2604.08448 |
| Kalenjin–Kiswahili parallel corpus (USIU-Africa; Zenodo 13355021; ~30k pairs) | MT training and eval | **Check the Zenodo record** | Also mirrored as `thinkKenya/kenyan-low-resource-language-data` |
| Owner- and reviewer-authored content | Lessons, clean test sets | Project licence (CC BY-SA 4.0 suggested) | Contributors agree to it on joining |
| `sacrebleu` | chrF++ | Apache 2.0 | |
| `fsrs` (py-fsrs) | Scheduler | MIT | |

## 3. Eval harness v1 (M6)

### Test sets

- Location: `evals/sets/{lang_pair}/{split}.jsonl`. The format is in `evals/README.md`.
- **Two kinds of set per pair:**
  - `public-heldout`: a held-out slice of a public parallel corpus. Easy to build, but **contamination risk**, because LLMs may have seen it.
  - `clean`: 100–300 sentences newly written or translated by our reviewers and never published before the run. This is the headline number.
- Freezing: `evals/sets/MANIFEST.sha256` is committed. The harness refuses to run if a file's hash doesn't match, unless you pass `--allow-unfrozen` for drafts.

### Systems (v1)

| system_id | Description |
| --- | --- |
| `dict-baseline` | Word-by-word lexicon lookup (a floor) |
| `nllb-600m-zs` | NLLB-200-distilled-600M zero-shot (sw, ki; not Kalenjin) |
| `llm-fewshot` | LLM with 5 fixed examples |
| `llm-fewshot-rag` | LLM with 5 retrieved examples plus the lexicon entries for the source words |
| `nllb-600m-lora-{pair}` (M8 / v2) | Our LoRA fine-tune |

### Metrics

- **chrF++** (sacrebleu, word order 2), the headline. It's character-based, so it's more robust than BLEU for agglutinative languages and diacritics.
- **Exact match** after `normalize()`, for short phrases.
- **Lexicon coverage**: the share of output tokens found in the verified lexicon. It's a hallucination proxy for generation.
- **95% CIs** by bootstrap resampling (1,000 samples). Report n.
- **Human adequacy (1–5)**: rated by two reviewers on a 50-item sample per system. Report inter-rater agreement (Cohen's κ). Starts with v1.1.

### Reproducibility

- `configs/eval.v1.yaml` pins systems, model revisions (HF commit SHAs), decoding params, seeds and prompt templates (stored as files and hashed).
- Each results JSON includes: git SHA, config, set manifest SHA, timings and hardware.
- Results are immutable. A new run gets a new id.

### Output (`evals/results/{run_id}.json`)

```json
{ "run_id": "2026-11-30T0200Z-ab12cd", "git_sha": "ab12cd…", "sets_manifest_sha": "…",
  "results": [
    { "system_id": "llm-fewshot-rag", "lang_pair": "en-ki", "split": "clean", "metric": "chrf++",
      "value": 0.0, "n": 150, "ci": [0.0, 0.0] } ] }
```

(The values above are placeholders. Never publish numbers that weren't produced by a run.)

## 4. Generation pipeline (MVP+, M8-01)

```
lesson spec (unit, target lexemes, exercise type, n)
   → retrieve: lexicon entries (exact + embedding kNN, verified only) + 5 parallel examples
   → draft:   router-chosen system (LLM-RAG or NLLB-LoRA), temperature 0.3, JSON output
   → checks:  (a) lexicon coverage = 1.0 for target-language tokens (unknown token → reject: "word not in lexicon")
              (b) back-translate to English with a different system; chrF++ vs intended meaning ≥ threshold
              (c) confidence: mean token log-prob (NLLB) or a self-rated score (LLM), thresholded
              (d) Unicode NFC + allowed characters per language
   → export:  items(trust=pending_review, provenance={system_id, model_rev, prompt_hash, retrieved_ids, scores, seed})
              + review_tasks(kind=new_content)
```

Rejections are kept, labelled with their reason, as negative examples for later preference tuning (DPO). The AfriLangTutor research found SFT followed by DPO beat either alone; that's the v2 plan.

## 5. TTS batch (M1-03)

- For each verified sw or ki item with no native audio: synthesise with MMS-TTS, resample to 24 kHz mono, encode Opus at 24 kbps, upload, and record `source='synthetic', speaker='mms-tts-{lang}@{rev}'`.
- Text preprocessing: NFC, numerals spelled out from the lexicon, punctuation kept for prosody.
- Nandi: MMS TTS coverage for Nandi or Kalenjin is not confirmed. Use native recordings only, and show "Audio coming soon" if missing.

## 6. Roadmap beyond the MVP (the portfolio showpieces)

| Version | Work | Evaluation |
| --- | --- | --- |
| v2 | **LoRA fine-tunes** of NLLB for en↔ki and sw↔kln (Nandi-tagged subset) | chrF++ on the `clean` sets vs zero-shot and LLM-RAG; model cards on HF |
| v2 | **ASR fine-tune** (MMS-1b-all adapters or Whisper) on WAXAL plus AfriVoices-KE. Research suggests ~50 h for usable Kikuyu WER | WER and CER per language on held-out speakers |
| v2 | **Pronunciation scoring**: CTC-based goodness of pronunciation per syllable on the fine-tuned ASR; abstain when confidence is low | Correlation with native raters (Pearson r) on 200 clips |
| v2 | **Talk with Tamka**: streaming ASR → LLM constrained by level and lexicon → TTS; corrections as tips | Lexicon-coverage rate; tip precision rated by reviewers; latency p95 |
| v2 | **Sheng living lexicon**: dated entries, community submissions, embedding-based novelty detection for new terms | Precision of "rising term" flags vs reviewer confirmation |
| v3 | **Learner model**: own recall predictor vs FSRS and HLR on `review_logs` | AUC and log-loss on held-out users and time splits |

## 7. Experiment hygiene

- Track runs with MLflow (local) or Weights & Biases (free tier). Choose one in M6 and record it in an ADR.
- Every model you publish gets a model card: data, licences, intended use, limits, eval table.
- No test-set data in training, ever. The manifest check also runs on training data paths.
