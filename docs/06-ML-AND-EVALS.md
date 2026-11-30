# 06 — ML, data and evaluation

## 1. What ML is in the MVP

| Component | MVP role | Where |
| --- | --- | --- |
| **Eval harness and leaderboard** | Measures candidate systems per language pair on frozen test sets; feeds `/quality` and the router | `ml/tamka_ml/evals` |
| **Word-knowledge probe** (P6) | Asks the model the meaning of each verified word and scores it against the gloss (no LLM judge); feeds `/quality` | `ml/tamka_ml/evals/probe.py` |
| **TTS batch** | MMS-TTS for Kiswahili and Gĩkũyũ. **Retired** (owner 2026-11-24): Kiswahili is native-only and MMS is non-commercial; its clips are stored `retired` and never served | `ml/tamka_ml/tts` |
| **Kakara drafts** (P2) | Draft synthetic clips (Kakara male voice) for verified Nandi words and items without native audio; never served until a Nandi reviewer approves each one | `ml/tamka_ml/tts/kakara.py` |
| **FSRS scheduler** | Review timing and memory strength | `apps/api/tamka/srs` |
| **Grading** | Rule-based, diacritic-aware (not ML; deterministic on purpose) | `apps/api/tamka/grading` |
| **Generation CLI** (MVP+, M8-01) | Grounded drafts with auto-checks, sent to review | `ml/tamka_ml/generate` |

## 2. Licence register (keep up to date; CLAUDE.md rule 6)

Tamka is commercial, so a **non-commercial (NC)** licence is a blocker for anything learners see. Meta's NLLB and MMS models below are NC and marked **"non-commercial - to be replaced"**; they stay in place until their replacements win (owner, 2026-11-23; every place that still uses them is listed in [docs/12 → What still uses Meta's NC models](12-OWN-VOICES.md#what-still-uses-metas-nc-models)). The own-voices models (rows marked *own voices*) were checked on 2026-11-23 against their Hugging Face cards at the pinned revision in `research/voices/models.lock`, which is the machine-readable register for that research.

| Asset | Use | Licence | Notes |
| --- | --- | --- | --- |
| `facebook/nllb-200-distilled-600M` | MT baseline; LoRA base; back-translation check in the generation CLI (M8-01, non-commercial) | CC BY-NC 4.0. **Non-commercial - to be replaced** | Covers `swh_Latn`, `kik_Latn`. Kalenjin is **not** an NLLB language: fine-tune with a repurposed language tag and document it |
| `facebook/mms-tts-swh`, `facebook/mms-tts-kik` | Synthetic TTS (M1-03 batch) | CC BY-NC 4.0. **Non-commercial - to be replaced.** Not served since P2 (owner 2026-11-24): Kiswahili is native-only (Sauti TTS failed the listening test, docs/12), and the batch's clips are stored `retired` | VITS. Code kept until a replacement wins |
| `facebook/mms-1b-all` | ASR baseline (v2), planned only, not used in code | CC BY-NC 4.0. **Non-commercial - to be replaced** (don't adopt) | |
| `openai/whisper-*` | ASR baseline (v2) | MIT (code); large-v3 card: Apache-2.0 | Weak on Gĩkũyũ and Kalenjin out of the box |
| *Own voices:* `openai/whisper-large-v3` @ `06f233fe06e710322aca913c1bc4249a0d71fce1` | ASR checker for stock TTS (research/voices): CER on Kiswahili clips; Nandi transcripts only, never scored | **Apache-2.0** (card, checked 2026-11-23). No base model | Attribution: "Whisper large-v3 by OpenAI (Apache-2.0)". Owner-approved 2026-11-23. https://huggingface.co/openai/whisper-large-v3 |
| *Own voices:* `msingiai/dia` (Sauti TTS) @ `c4b95b2417257cc2ac9bc6f956b96f01e390c2cc` | Stock Kiswahili (and later Sheng) TTS (research/voices); the base of the own-voice fine-tune (R-09: the card allows commercial modification with attribution, re-checked 2026-11-24) | **CC-BY-4.0** (card and LICENSING.md, checked 2026-11-23). Base `nari-labs/Dia-1.6B`: Apache-2.0 (its card adds a responsible-use disclaimer and says "research and educational use"; no NC clause) | Attribution required (CC BY): "Sauti TTS (msingiai/dia) by Msingi-AI, CC BY 4.0, a fine-tune of Dia-1.6B by Nari Labs (Apache-2.0)" plus the dataset credits in its LICENSING.md (WAXAL, FLEURS, AfriVoice Swahili, Swahili Speech 400h, YodaLingua, Bateesa, jacksonwambali, CDLI: CC BY 4.0; STEM Swahili, OpenSLR-25: MIT; Common Voice 17: CC0 at build, the authors flag current Mozilla terms as an open item). Runtime: `Msingi-AI/dia-infer` @ `66c1493ba03d2226fd9e3ba43e6900cd7fcdb057` (Apache-2.0). Owner-approved 2026-11-23. https://huggingface.co/msingiai/dia |
| *Own voices:* Descript Audio Codec 44 kHz weights (`descriptinc/descript-audio-codec` release 0.0.1, `weights.pth`) | Dia's audio decoder; dia-infer downloads it on load | MIT (repo licence; README: "Weights are released as part of this repo under MIT license") | Approved by the owner 2026-11-23 (research/voices only; nothing reaches learners) |
| *Own voices:* `msingiai/sauti-asr` @ `84af696e0f2f797cee942960a0cf3a6661276004` | Swahili ASR checker (research/voices) | **`license: other`, no licence text anywhere** (card, no LICENSE file; source repo `Msingi-AI/sauti-asr` not public). Base `microsoft/paza-whisper-large-v3-turbo`: MIT (its card: "released for research purposes", not recommended for commercial use without further testing) | **BLOCKED (2026-11-23): do not download.** The card also says its data summary "omits restricted internal sources". Needs a published licence from Msingi-AI and the owner's OK. https://huggingface.co/msingiai/sauti-asr |
| `lelapa/InkubaLM-0.4B` | Optional small-LM experiment | CC BY-NC 4.0 | Trained on 5 African languages, including Swahili; not Gĩkũyũ or Nandi |
| `intfloat/multilingual-e5-small` | Lexicon embeddings for RAG (M8) | MIT (verify on the model card) | |
| Anthropic API (model in `LLM_MODEL`; candidate words: `CANDIDATES_MODEL`, default Claude Haiku 5.5 `claude-haiku-5-5`) | Few-shot drafting and evaluation system; the candidate-word queue (P3); the word-knowledge probe (P6, `PROBE_MODEL`, in the workflow = `CANDIDATES_MODEL`, default the same Haiku 5.5) | Commercial API terms | Never send learner PII. The candidate prompt carries only course words (the language's lexicon texts and glosses); the probe prompt only one verified word and its language name |
| `google/WaxalNLP` (WAXAL) | ASR/TTS data (v2), not used yet | **CC BY-SA 4.0** for most providers, CC BY 4.0 for the University of Ghana's data (dataset card, re-checked 2026-11-25; earlier listed here as CC BY 4.0) | Includes Kikuyu and Swahili (TTS subsets only); no Kalenjin. ShareAlike applies to anything derived from the BY-SA parts. https://huggingface.co/datasets/google/WaxalNLP |
| AfriVoices-KE (2026; ~3,000 h; Dholuo, Kikuyu, Kalenjin, Maasai, Somali) | **Not used** (owner, 2026-11-25: nothing waits on it). Was: ASR and TTS data (Nandi plan, §8) | CC BY 4.0 (paper §7); the Hugging Face gate's own terms were not visible without access | arXiv 2604.08448. HF org `Anv-ke`, access by request form. Kalenjin: 521 h (122 scripted, 399 unscripted); Nandi 43.3%, Kipsigis 56.7%. **Open question (R-12, 2026-11-25):** do the access and consent terms of the ANV / AfriVoices-KE data allow commercial use of models trained on it? It matters for Kakara (trained on the ANV Kalenjin data, in product use since P2) and for the two Kalenjin Whisper checkers above. Drafts for the owner to send: [`docs/outreach/afrivoices-access-request.md`](outreach/afrivoices-access-request.md), [`docs/outreach/kalenjinai-kakara-data-terms.md`](outreach/kalenjinai-kakara-data-terms.md). Record the answers here |
| *Own voices:* the owner's own voice recordings (voice studio, `research/voices/studio/recordings/<speaker>/`, git-ignored) | Training data for an own-voice TTS fine-tune, Kiswahili then Nandi (R-09, docs/12 → Own-voice pipeline); only the cleaned dataset (`tamka_voices.dataset`) goes to the rented GPU, and nothing is published | The speaker's own recordings, used under the studio consent record (`consent.json`, `studio-consent-v1`): TTS training required; "voice in the product" and "share the recordings" are separate answers, copied into every data card and model card | A voice trained on them is an adaptation of its base model and carries the base's licence and attribution (Sauti TTS: CC BY 4.0). It is research only until the gates in docs/12 hold, and gets its own row here then. Withdrawal deletes the recordings and any trained voice |
| `pyyaml` | Reads `research/voices/configs/finetune.<lang>.yaml` | MIT | Pure Python; already a dependency of huggingface-hub and transformers |
| `KalenjinAI/kakara` @ `0d9262cc95ff79e3c97641b274863fccf64b12ca` (Kokoro-82M fine-tuned on ~290 h of Kalenjin) | **Product pipeline since P2 (owner 2026-11-24):** draft Nandi clips, male voice only, reviewer-gated (`tamka_ml.tts.kakara`; pin and file hashes in `ml/tamka_ml/tts/kakara.lock.json` = `research/voices/models.lock`). Also the stock Nandi TTS in research/voices | **Apache-2.0** (card, checked 2026-11-23). Base `hexgrad/Kokoro-82M`: Apache-2.0. Training data ANV Kalenjin (`Anv-ke/Kalenjin`, gated): CC BY 4.0 as stated on the card (the AfriVoices-KE row) | Attribution: "Kakara by KalenjinAI (Apache-2.0), a fine-tune of Kokoro-82M by hexgrad (Apache-2.0), trained on the ANV Kalenjin dataset (CC BY 4.0)". CPU-friendly ONNX (onnxruntime, no PyTorch); rule-based G2P. Dialect mix of the data is Kalenjin, not Nandi-only. Recipe: `semidark/kikiri-tts` (GitHub, Apache-2.0). Owner-approved 2026-11-23; approved for drafts reaching learners after a Nandi reviewer's listen check 2026-11-24. Its card asks that synthetic speech be labelled: learners see "Synthetic voice" (`AudioSourceLabel`); `audio_assets.speaker` = "Kakara (KalenjinAI), synthetic". Runtime deps (ml/Dockerfile.kakara, hash-pinned): `onnxruntime` 1.31.1 (MIT), `numpy` (BSD-3-Clause), `protobuf` (BSD-3-Clause), `flatbuffers` (Apache-2.0), `packaging` (Apache-2.0/BSD). https://huggingface.co/KalenjinAI/kakara |
| *R-12:* `Rekody/whisper-large-v3-turbo-kalenjin` (rev `416cfee4a7dcbe004b1b9be43a7b428e5e357a76` read 2026-11-25; pin at first download in `research/voices/models.lock`) | **Research evaluation only** (owner, 2026-11-25): Kalenjin ASR checker for synthetic and recorded Nandi clips (CER as a hint, never an approval). Not training, not product | **MIT** (card: "MIT, matching the base model"). Base `openai/whisper-large-v3-turbo`: MIT. Trained on AfriVoices-KE Kalenjin scripted (`Anv-ke/Kalenjin`; card: "separately licensed (CC-BY-4.0) under its own access and consent terms") | Attribution: "whisper-large-v3-turbo-kalenjin by Rekody (MIT), a fine-tune of Whisper large-v3-turbo by OpenAI (MIT), trained on AfriVoices-KE Kalenjin (Wanzare et al., 2026, CC BY 4.0)". Self-reported CER 0.196 (0.163 normalised) on 198 held-out clips, "pending native-speaker validation". Uses the `sw` language token. Open question on its training data: see the AfriVoices-KE row. https://huggingface.co/Rekody/whisper-large-v3-turbo-kalenjin |
| *R-12:* `Tonykip/whisper-kalenjin-v3-turbo` (rev `fdf51f7334c75bee5cd706c6a45e05dc22075a90` read 2026-11-25; pin at first download) | **Research evaluation only** (owner, 2026-11-25), as the row above | **MIT** (card: "MIT — matches the base model. Training data licensing is governed by the `Anv-ke/Kalenjin` terms (CC BY 4.0 with gated access)"). Base `openai/whisper-large-v3-turbo`: MIT | Attribution: "whisper-kalenjin-v3-turbo by Tonykip (MIT), a fine-tune of Whisper large-v3-turbo by OpenAI (MIT), trained on AfriVoices-KE Kalenjin (CC BY 4.0)". Self-reported on the unscripted dev-test: WER 65.6%, CER 21.1%; Nandi (n=42) CER 20.2%. Open question on its training data: see the AfriVoices-KE row. https://huggingface.co/Tonykip/whisper-kalenjin-v3-turbo |
| *R-12:* `google/madlad400-3b-mt` (rev `fa184c675da0b5c9e1c8694fccd4e12e2d422094` read 2026-11-25; pin at first download) | **Evaluation** (owner, 2026-11-25): a second MT system for sw↔Nandi (`niq`); **replaces NLLB in the generator's back-translation check only if it wins on the clean Nandi set**. A LoRA fine-tune on the USIU corpus is planned (docs/14, T10) | **Apache-2.0** (card). Pre-training data MADLAD-400 (card text CC BY 4.0, metadata ODC-BY) | Attribution: "MADLAD-400 3B MT by Google (Apache-2.0); Kudugunta et al., 2023, MADLAD-400". Lists `niq` (Nandi); its pre-training saw only ~4k clean Nandi sentences, so zero-shot quality is unknown. https://huggingface.co/google/madlad400-3b-mt |
| *R-12:* Silero VAD (`snakers4/silero-vad`) | **Research and training-data preparation**: trimming silence in studio takes (`research/voices` dataset build); no learner-facing use | **MIT** (repository LICENSE; the model ships in the repo under it) | Attribution: "Silero VAD by Silero Team (MIT)". 8/16 kHz input: detect on a resampled copy, cut the original. https://github.com/snakers4/silero-vad |
| *R-12:* `pyloudnorm` | **Research and training-data preparation**: measuring loudness (ITU-R BS.1770-4) per clip | **MIT** | No weights. https://github.com/csteinmetz1/pyloudnorm |
| *R-12:* DeepFilterNet (`Rikorose/DeepFilterNet`) | **Training-data preparation only**, on clips the quality gate flags; the raw take is always kept | **MIT or Apache-2.0**, at the user's choice; README: "All code and model weights in this repository are dual-licensed" | Attribution: "DeepFilterNet by Hendrik Schröter et al. (MIT / Apache-2.0)". https://github.com/Rikorose/DeepFilterNet |
| *R-12:* GlotLID (`cis-lmu/glotlid`, `cisnlp/GlotLID`) | **Training-data preparation**: tagging corpus lines as Nandi (`niq_Latn`), Kipsigis (`sgc_Latn`) or other, before a reviewer-trained second classifier; never shown to learners | **Apache-2.0 plus notices** (HF card `license: other`, `license_name: apache-2.0-plus-notices`). The notices add no use restriction: they say the training data "may include materials subject to copyright", that no training data is distributed, and that users are "solely responsible" for lawful use | Attribution: "GlotLID by Kargaran et al., CIS LMU (Apache-2.0 plus notices)". https://huggingface.co/cis-lmu/glotlid, https://github.com/cisnlp/GlotLID. **Approved** (owner decision 7, 2026-11-25). **In use (R-13):** `model_v4.ftz` (quantised v4, 101 MB) pinned in `research/voices/models.lock` → `text_tools` (rev `e9592e0a9bc3b6f2a946de94faaa188d1dd6f522`, sha256 `42039e8e…ae52eab3`), run on the Mac by `studio build-corpus-script` to rank corpus lines by P(`niq_Latn`); loaded with `fasttext-wheel` 0.9.2 (MIT; the `corpus` extra) |
| *R-12:* MLflow | **Experiment comparison only**, local file store on the owner's Mac; never a remote server ([ADR 0008](adr/0008-experiment-tracking.md)) | **Apache-2.0** | Lock files stay the source of truth. https://github.com/mlflow/mlflow |
| `Tonykip/chamgei-kal2sw-nllb600m` (LoRA) | MT baseline (Nandi plan) | Inherits NLLB's CC BY-NC 4.0; **check the card** | ~28k kln–sw pairs; the card notes stylistic drift in ~30% of outputs |
| Kalenjin–Kiswahili parallel corpus (USIU-Africa; Zenodo 13355021; ~30k pairs) | MT training and eval | **Check the Zenodo record** | Also mirrored as `thinkKenya/kenyan-low-resource-language-data` |
| USIU-Africa et al., Kalenjin–Kiswahili Parallel Corpus v1.0.0 (Lacuna Fund; doi:10.5281/zenodo.13355021) | Eval: `evals/sets/sw-kln/public-heldout.jsonl` (200 lines, contamination risk; dialect not recorded, so `kln`, not Nandi). Run on demand by the Measure workflow (P6). **Training approved (owner, 2026-11-25; R-12):** the rest of the corpus may train the MT second system (docs/14, T10), deduplicated against **every** eval set (the 200 held-out lines included) and dialect-tagged first; the held-out lines are never trained on. **Studio recording script (R-13, owner decision 8):** `research/voices/studio/scripts/kln-nandi/30-corpus-candidates.tsv`, 3,000 Kalenjin sentences (4-15 words) as published, GlotLID-ranked, none in any eval set, content/ or another script, with `NOTICE-USIU-corpus.md` (attribution and changes); recorded lines become `pending_review` phrases with source `usiu-kalenjin-kiswahili-v1.0.0` (credited on the word page) | Zenodo record: CC BY 4.0; repository LICENSE: Apache-2.0 (copy + NOTICE of changes next to the set) | Built by `tamka_ml.evals.build_public_heldout` from the pinned zip |
| A. C. Hollis, *The Nandi: Their Language and Folk-lore*, Oxford: Clarendon Press, 1909 (source id `hollis1909`) | 275 Nandi words in `content/lexicon/kln-nandi.jsonl` (`sources: ["hollis1909"]`; all verified by the Nandi lead by 2026-11-29, 58 of them with a corrected spelling or meaning), and 274 of those words plus 53 sentences in the studio script `research/voices/studio/scripts/kln-nandi/10-owner-candidates.tsv` | Public domain in the US (published before 1930) and Kenya; UK status to confirm before a UK launch (author's death year to confirm — believed 1961, which would mean UK protection until end of 2031) | Added by the owner (Nandi lead) 2026-11-24, typed in by hand from the book. Credit: "Source: A. C. Hollis, The Nandi (1909)", shown on the word page of every word whose `sources` include `hollis1909` (`tamka.trust.provenance.PUBLISHED_SOURCES`). 1909 spellings (e.g. *pek*, *cheko*) are kept as written; the lead may modernise them in review |
| Owner- and reviewer-authored content | Lessons, clean test sets (each published in `evals/sets/` after its first run, owner 2026-11-24; lines carry `CC-BY-SA-4.0`) | Project licence (CC BY-SA 4.0 suggested) | Contributors agree to it on joining |
| `sacrebleu` | chrF++ | Apache 2.0 | |
| `fsrs` (py-fsrs) | Scheduler | MIT | |

## 3. Eval harness v1 (M6)

### Test sets

- Location: `evals/sets/{lang_pair}/{split}.jsonl`. The format is in `evals/README.md`.
- **Two kinds of set per pair:**
  - `public-heldout`: a held-out slice of a public parallel corpus. Easy to build, but **contamination risk**, because LLMs may have seen it.
  - `clean`: 100–300 sentences newly written or translated by our reviewers and never published before the run. This is the headline number. Lifecycle (owner decision 2026-11-24): **private → first run → published → seen data**: the set stays out of git until its first run, is then committed and published, and from then on is contaminated for future runs, so every later measurement round needs a fresh set. The Nandi clean set's format, validator, privacy and publishing rules are in §8.2 → Clean set format (P6).
- Freezing: `evals/sets/MANIFEST.sha256` is committed. The harness refuses to run if a file's hash doesn't match, unless you pass `--allow-unfrozen` for drafts.

### Systems (v1)

| system_id | Description |
| --- | --- |
| `dict-baseline` | Word-by-word lexicon lookup (a floor). For `kln` (the public-heldout target) it reads the verified Nandi lexicon (`lang_fallbacks: {kln: kln-nandi}`, P6), so on sw→kln it is mostly a copy of the Kiswahili source: a floor, not skill |
| `nllb-600m-zs` | NLLB-200-distilled-600M zero-shot (sw, ki; not Kalenjin), HF revision `f8d333a098d19b4fd9a8b18f94170487ad3f821d`, beam 4, no sampling. Runs in the `Evals` workflow (`uv sync --extra nllb`) |
| `llm-fewshot` | LLM with 5 fixed examples |
| `llm-fewshot-rag` | LLM (`LLM_MODEL`, Anthropic API) with 5 retrieved verified lexicon examples plus the lexicon entries for the source words; prompt `ml/configs/prompts/llm-fewshot-rag.v1.txt`; per-run cost cap ($2 default), responses cached on disk; schedule and workflow_dispatch only, never pull_request. Since P6 it runs on **smoke only by default** (`splits: [smoke]` in its config), so the nightly schedule never pays for the 200 public-heldout lines; `--splits public-heldout` (the Measure workflow) runs it there. For `kln` it is prompted with the target named "Kalenjin" and verified **Nandi** examples (`lang_fallbacks`), the closest verified Kalenjin data we have |
| `nllb-600m-lora-{pair}` (M8 / v2) | Our LoRA fine-tune |

### Metrics

- **chrF++** (sacrebleu `CHRF(word_order=2)`, 0 to 100; a line with several references scores against its best one), the headline. It's character-based, so it's more robust than BLEU for agglutinative languages and diacritics.
- **Exact match** after `normalize()` (NFC, casefold, punctuation dropped; diacritics kept, so "Ni wega" ≠ "Nĩ wega"), for short phrases.
- **Unsupported**: a system that can't translate a pair (NLLB has no Kalenjin) gets `status: "unsupported"` and no value. It is never scored 0.
- **Lookup check**: `dict-baseline` rows carry `ref_in_lexicon`, the share of references that are themselves lexicon entries. At 50% or more the summary says the score is a lookup, not skill.
- **Lexicon coverage**: the share of output tokens found in the verified lexicon. It's a hallucination proxy for generation.
- **95% CIs** by bootstrap resampling (1,000 samples). Report n.
- **Human adequacy (1–5)**: rated by two reviewers on a 50-item sample per system. Report inter-rater agreement (Cohen's κ). Starts with v1.1.

### Reproducibility

- LLM outputs: current Claude models take no `temperature`, so a re-run with the same model, template and inputs is served from the response cache (`ml/.cache/llm`, cached in CI); the run records cache hits, API calls, tokens and dollars spent.

- `configs/eval.v1.yaml` pins systems, model revisions (HF commit SHAs), decoding params, seeds and prompt templates (stored as files and hashed).
- Each results JSON includes: git SHA, config, set manifest SHA, timings and hardware.
- Results are immutable. A new run gets a new id.

### CI (`.github/workflows/evals.yml`)

- Nightly on main and on demand: dict-baseline + NLLB, plus the LLM on the schedule when its secret and model variable exist. Results are an artifact; to publish a run, download it into `evals/results/` and commit it (`gh run download <id> -n eval-results -D evals/results`). CI imports that directory, and so does every deploy.
- Pull requests that touch `ml/` or `evals/`: dict-baseline + NLLB on the PR and on its base, and one comment with the deltas. Never the LLM.
- **Measure** (`.github/workflows/measure.yml`, P6, manual only, dry run by default): the public held-out run and the word-knowledge probe (below), committed to `evals/results/` on main, then CI and Deploy staging (docs/11 → Measure).

Harness flags (P6): `--splits a,b` runs every chosen system on exactly those splits (a system's own `splits` in the config otherwise narrows the config's); `--sets DIR` reads another sets directory (the private Nandi clean set, §8.2); `--dry-run` makes no API call and writes nothing: it prints each system's line count and, for LLM systems, the estimated cost from the real prompts (expected: ~4 characters per input token and 150 output tokens per line; worst case: the cost cap's own check).

### Public held-out run (P6)

```sh
cd ml && uv run python -m tamka_ml.evals.run --config configs/eval.v1.yaml \
  --systems dict-baseline,nllb-600m-zs,llm-fewshot-rag --splits public-heldout [--dry-run]
```

On `evals/sets/sw-kln/public-heldout.jsonl` (200 lines, Kiswahili → Kalenjin): `dict-baseline` is the floor (its output is mostly the copied Kiswahili, since only a handful of Nandi words are verified), `nllb-600m-zs` is "unsupported" (no Kalenjin in NLLB), and `llm-fewshot-rag` runs with `LLM_MODEL`. Estimated LLM cost from the dry run: about **$0.77** on Claude Opus 5.5 (worst case $8.56, so the $2 cap stops it first) or about **$0.02** on Haiku 5.5. The run is written to `evals/results/<run_id>.json` like any other and imported by `tamka.evals.load`; `/quality` shows its rows under "Public held-out set (contamination risk)" with the caveat "Public data: models may have seen it" (docs/05 → `public_heldout`). It is a **Kalenjin** score (dialect not recorded), not a Nandi one. Routes may be picked from it (clean beats it once a clean set runs). **First results** (run `2026-11-24T154352Z-3f3a452`, Measure workflow run 45428742278, `llm-fewshot-rag` on Claude Haiku 5.5, $0.05): chrF++ `llm-fewshot-rag` 13.6 (95% CI 12.9–14.3), `dict-baseline` 11.3 (10.7–12.0), NLLB unsupported; exact match 0 for both. The owner decided **not** to repeat it on Opus 5.5: the Haiku results stay (2026-11-24).

### Word-knowledge probe (P6; `ml/tamka_ml/evals/probe.py`)

Does the model know the words Tamka teaches? A direct, cheap measure of the "AI is unreliable in low-resource languages" premise.

```sh
cd ml && uv run python -m tamka_ml.evals.probe [--lang sw,kln-nandi] [--dry-run] [--max-cost 0.50] \
  [--labels DIR] [--run-id probe-…] [--out ../evals/results]
```

- **What is asked.** For each **verified** lexeme of each language in `configs/probe.v1.yaml` (`sw`, `kln-nandi`; Gĩkũyũ has none since the trust audit), one request: "What does this {language} word or phrase mean in English? … If you do not know this word, reply with exactly: I don't know" (`configs/prompts/probe.v1.txt`). Only the language name and the word: **the gloss is never shown**. Words verified through the owner verification file count once the Units workflow has applied it to `content/lexicon`.
- **Never in a drafting run.** Its own module, run id (`probe-<UTC time>-<6 hex>`; anything else is refused), config, prompt and record. The generator and the candidate queue never read probe results.
- **Model and cost.** `PROBE_MODEL`, default `claude-haiku-5-5` (the candidate queue's model, so the two findings are about the same model; the Measure workflow passes `CANDIDATES_MODEL`). Through `CachedLlm`: the per-run **cost cap $0.50** (owner, 2026-11-24; `--max-cost` or `PROBE_MAX_COST_USD`; the worst case of each next call is checked first, and at the cap the run stops and writes nothing), the shared disk cache (a re-run, e.g. to apply labels, is free), never on pull_request, a model without a price row is refused. `effort: low`, `max_tokens` 1024. Today (23 sw + 5 Nandi verified words): about **$0.003**, worst case $0.015. `--dry-run` makes no call: it lists the words and the estimate.
- **Scoring** (`probe_score.py`, version `probe-score.v1`, deterministic, no LLM judge). The answer is the reply's first non-empty line. Both the answer and the verified gloss are NFC-normalised, casefolded, curly apostrophes straightened, parenthesised notes dropped ("hello (greeting)" → "hello"), and split into **senses** on `;` `,` `/` and "or". A sense's words: punctuation dropped (the eval tokenizer), a light plural rule (a final "s" dropped from words of 4+ letters not ending in "ss"), and the stop words *a, an, the, to* removed (a sense of stop words only keeps them). Every gloss sense G is compared with every answer sense A as word sets: recall = |G ∩ A| ÷ |G|, extra = words of A not in G; two senses spelled the same without spaces ("good bye" / "goodbye") are equal.

| Verdict | Rule |
| --- | --- |
| `abstained` | The answer is empty or says it doesn't know ("I don't know", "unknown", "not sure", "no idea", "N/A", …), or the model refused (`refusal`) or ran out of tokens before answering (`truncated`) |
| `correct` | Some pair has recall ≥ 0.75 and at most 2 extra words, and the answer lists at most 3 senses |
| `partial` | Some pair has recall ≥ 0.5, or a correct match inside an answer of more than 3 senses (`hedged`) |
| `wrong` | Otherwise |

  Every word's record keeps the raw reply (cut at 500 characters), the answer, the verdict, the rule (`match`, `hedged`, `overlap`, `no_match`, `abstained`, `refusal`, `truncated`), the matched gloss and answer senses, recall and extra words, and a one-line explanation, so anyone can re-check a verdict by hand. Known limits: no synonyms ("thanks" for "thank you" is partial), and "news" and "new" share a stem.
- **Owner labels** (optional). `ml/generated/labels/probe/*.jsonl`, one line per label: `{"lexeme_id", "answer", "verdict"}` plus optional `source`, `date`, `note`. A label overrules the automatic verdict for that exact answer (whitespace-insensitive) in the next run, which is free from the cache; the record keeps both (`verdict_source: "label"`, `auto`). Two different labels for one answer are an error.
- **Record** `evals/results/probe-<run_id>.json` (+ `.md`): `kind: "word-probe"`, `version: 1`, run id, time, git sha, config and prompt SHA-256, model and response models, request settings, cost, the scorer settings, `summary` per language (`n`, `correct`, `partial`, `wrong`, `abstained`, `refusals`, `truncated`, `labelled`), `words` (above) and `candidate_runs`: the `run` line of every P3 candidate record in `ml/generated/candidates/` (language, topic, model, proposed, accepted), so /quality can show where the model declines to propose words at all. Immutable; imported by `tamka.evals.load` into `word_probe_runs`.
- **/quality** (docs/05 → `word_probe`, `candidate_runs`): per language, the newest run that probed it; n and each verdict's count always, its share with a **95% Wilson interval only from n ≥ 20** (below that an interval is wider than ±0.2; the counts are exact and still shown). Abstentions are counted on their own, never as wrong.
- **The 20-word bar is provisional** (owner decision 2026-11-24: "20 words is minimal, we will need like 100 as we continue. 20 is okay for now only"). It is one constant, `MIN_PROBED` in `apps/api/tamka/evals/probe.py`, sent to the page as `min_n`; the target, `TARGET_PROBED` = 100, is sent as `target_n`, and /quality says "for now: we will raise this to 100 as more words are verified" while the two differ. Raising the bar is that one line (the API test fixtures with 25 words then need more words). At 100, a language shows shares only once 100 of its verified words are probed.
- **First finding (P3, already measured).** The candidate queue's first runs with Claude Haiku 5.5: Kiswahili greetings, 27 words proposed (run `2026-11-24T1314Z-614ff1`); **Nandi greetings, 0 proposed** (run `2026-11-24T1316Z-e338e1`): the model declines to propose Nandi words. The probe measures the same thing word by word.
- **First probe** (run `probe-2026-11-24T1555Z-49e0e8`, Measure workflow run 45428742278, Claude Haiku 5.5, $0.0005): Kiswahili, 23 verified words: 22 correct, 1 partial; Nandi, 5 verified words: 1 wrong ("Chamgei", hello, answered "thank you"), 4 "I don't know". Nandi is below the 20-word bar, so /quality shows its counts only.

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

### What M8-01 implements (`ml/tamka_ml/generate`)

```sh
cd ml && uv sync --extra llm --extra nllb
uv run python -m tamka_ml.generate --config configs/generate.v1.yaml --lang sw --lesson sw.u02.l01 \
  --type choose_meaning --lexemes sw.nataka,sw.nyanya --n 5 [--dry-run] [--content ../content]
```

Real runs need `ANTHROPIC_API_KEY` and `LLM_MODEL`, so they run in the **Generate** workflow (`.github/workflows/generate.yml`, workflow_dispatch only, never pull_request). It uploads the changed unit file, a `generate.patch` and the run record as an artifact; the lead reviews and commits them. `--dry-run` prints every draft with its checks and writes nothing (no content, no run record; the LLM response cache still fills). Other flags: `--records DIR`, `--run-id ID`, `--cache-dir DIR`.

| Step | Spec | Implemented |
| --- | --- | --- |
| Spec | unit, lexemes, type, n | `--lang --lesson --type --lexemes --n` (n ≤ `max_n`, 20). Refused with a message: `ki` (config `refuse`: no verified Gĩkũyũ since the owner's trust audit), a language with no verified entries, target lexemes that are unknown, of another language or not `verified`, a lesson of another language, and types other than `choose_meaning` / `choose_target` (`listen_type`, `match_pairs`: "not supported yet") |
| Retrieve | exact + embedding kNN, verified only; 5 examples | **Lexical only**: the target lexemes, then every verified entry of the language (up to `max_glossary`, 200), plus up to 5 **verified items of the same type** as examples (same lesson first, then ones sharing a target lexeme). Pending and rejected lexemes or items are never retrieved. **Embeddings: no for now** (owner 2026-11-23). Revisit at ≥ 500 verified lexemes; licence-check `intfloat/multilingual-e5-small` (a candidate in the register) then |
| Draft | router-chosen system, temperature 0.3, JSON | `llm-rag-gen`: the model in `LLM_MODEL` through the eval harness's wrapper (`CachedLlm`: per-run cost cap, $1 default, `GEN_MAX_COST_USD` overrides; responses cached in `ml/.cache/llm` keyed by (model, prompt template SHA-256, request); refuses on pull_request). One request asks for `n` drafts as JSON: target text, English meaning, lexeme ids used, 3 distractor lexeme ids, self-rated confidence. Prompts: `ml/configs/prompts/generate-<type>.v1.txt` (hashed). Current models take no `temperature`, so the cache is what makes a run repeatable. Not yet: the router (`model_routes`) and NLLB drafting |
| (a) coverage | = 1.0 | Share of target-text tokens (NFC, casefolded, punctuation dropped, as in the eval harness) found in the **verified** lexicon of the language; `coverage_min` 1.0. Unknown token → "word not in lexicon: …" |
| (b) back-translation | different system, chrF++ ≥ threshold | NLLB-200-distilled-600M (pinned revision, as in the evals) back to English; sentence chrF++ (lowercased) vs the intended English ≥ `backtranslation_chrf_min`, **45**. **Nandi** (owner 2026-11-23): NLLB has no Kalenjin and there is no second system, so the check is recorded as `{"passed": null, "status": "unavailable"}`: not passed, not a rejection reason. Languages listed in `backtranslation.unavailable_needs_lead` (today `kln-nandi`) go to review with `provenance.needs_lead: true`, and only a lead reviewer's approval can verify them (docs/05 → Trust loop). Any other language without a second system is still rejected |
| (c) confidence | log-prob or self-rated | The LLM's self-rated score (0 to 1) ≥ `confidence_min`, **0.7** |
| (d) characters | NFC + allowed characters | Model output is NFC-normalised first (CLAUDE.md rule 3), then every character of the target text must be in the language's set (`checks.CHARSETS`): sw = ASCII Latin letters; ki = sw + ĩ ũ (and capitals); kln-nandi = ASCII Latin letters; all add space, `. , ? ! - …` and both apostrophes. No digits (numbers are words). The English must be printable |
| (e) grounding | (added) | The item's lexemes are verified entries that occur in the target text, at least one is a target lexeme, and the distractors are verified lexemes of the language (not the item's own). Options are the answer plus the distractors' **verified glosses** (`choose_meaning`) or **verified texts** (`choose_target`), shuffled with the seed, and must be distinct. Distractors are never generated words (docs/07 → Writing rules 4) |
| (f) novelty | (added) | No repeat of an existing item of the same type (same tested target-language text, any trust) or of an earlier draft in the run |
| Export | pending_review + provenance + review task | Drafts that pass every check are appended to the lesson (after its existing items, which are never changed) in `content/<lang>/unit-*.json` with id `<lesson>.g<run-short>.NN`, `trust: pending_review`, a reviewer TODO in `notes`, and `provenance` (below). The loader stores it in `items.provenance` and opens a `new_content` review task; the item's origin is `ai_generated`, and reviewers see the checks under "Automatic checks". Learners never see it until verified (CLAUDE.md rule 1) |
| Rejections | kept for DPO | `ml/generated/<run_id>.jsonl`: a `run` line (git SHA, config SHA-256, spec, model, prompt hash, cost, back-translation system, thresholds, seed, retrieved ids), then one `draft` line per draft, accepted or rejected, with the raw draft, built item, checks, scores and reasons; since M8-06 also `rejections` (`[{tag, message}]`) and `reason_tags` (below). Committed with the content by the lead (the location is an owner decision) |

Item provenance (schema: `content/schema/course.schema.json` → `$defs.provenance`; not part of the content hash, so editing it never resets trust):

```json
{ "source": "gen", "system_id": "llm-rag-gen", "model": "<LLM_MODEL>", "model_revision": "<response model, if different>",
  "prompt_template_sha256": "…", "retrieved_ids": ["sw.nataka", "…", "sw.u02.l01.i02"], "seed": 13,
  "run_id": "2026-11-23T1200Z-ab12cd",
  "scores": { "coverage": 1.0, "backtranslation_chrf": 0.0, "confidence": 0.0 },
  "checks": { "lexicon_coverage": {"passed": true, "value": 1.0}, "back_translation": {"passed": true, "chrf": 0.0, "text": "…", "system": "nllb-600m-zs"},
              "confidence": {"passed": true, "value": 0.0}, "characters": {"passed": true}, "grounding": {"passed": true}, "novelty": {"passed": true} } }
```

(Numbers above are placeholders.) Thresholds are starting values, not calibrated: tune them per language on reviewer decisions once enough drafts are reviewed (Calibration, below). Config: `ml/configs/generate.v1.yaml` (M8-01 runs) and `ml/configs/generate.v2.yaml` (M8-06, below; the Generate workflow uses v2).

### Generator v2 (M8-06): sentence mode and rejection tags

```sh
uv run python -m tamka_ml.generate --config configs/generate.v2.yaml --mode sentence --lang sw \
  --lesson sw.u02.l02 --type choose_target --lexemes sw.nataka,sw.nyanya --n 5 [--dry-run]
```

**Sentence mode** (`--mode sentence`; the default `--mode phrase` is M8-01 unchanged, item for item). `choose_meaning` and `choose_target` items whose target-language text is a short sentence. Everything above still applies, with these differences:

- **Config.** `generate.v2.yaml` (version 2) is v1 plus prompts per mode (`drafter.prompts.<mode>.<type>`) and `sentence: {min_words: 2, max_words: 5}`. A version 1 config refuses `--mode sentence`. The run record's `spec` has `mode`, and the `run` line has `sentence` (the bounds; `null` in phrase mode).
- **Retrieval.** Unchanged: verified lexemes and verified items only. Examples with two or more words are shown first.
- **Prompt** (`prompts/generate-<type>.sentence.v2.txt`). The glossary of verified entries is the only vocabulary: build each sentence by putting whole entries next to each other, each exactly as listed, with no added, dropped or changed prefix, suffix or ending; write fewer drafts rather than guess. `lexemes` lists every entry used, in order; confidence covers grammar and agreement.
- **(a) coverage, stricter.** The sentence's tokens (NFC, casefolded, punctuation dropped, the same tokenizer as everywhere) must split, left to right, into **whole verified entries** (`checks.segment`, fewest pieces; the split is recorded as `lexicon_coverage.split`). A multi-word entry counts only as its full token sequence, so a token that only occurs inside a longer verified phrase is an unverified token. **How tokens are matched, honestly:** verbatim. There is no stemming, affix stripping, noun-class or verb morphology for Kiswahili, Gĩkũyũ or Nandi. An inflected form (another subject prefix, tense marker or noun-class agreement) that isn't itself a verified entry is rejected as `coverage_unverified_token`. That rejects many grammatical sentences, which is the safe direction; widening it needs verified word forms in the lexicon (reviewers can suggest them), not rules we'd invent. A draft whose tokens are each inside some entry but which has no left-to-right split is rejected with the same tag ("no split into whole verified entries").
- **(g) length** (new). The sentence has `min_words`..`max_words` words (2 to 5 by default; same tokens as coverage). Recorded as `checks.length = {passed, words, min, max}`; outside the bounds → `length`. Phrase-mode drafts have no `length` check.
- **(e) grounding.** The split's entries are the item's `lexemes` too (every word of the sentence is linked, so the item is served only when all of them are verified), plus any the model listed that are verified and occur in the text. Distractors are still verified lexemes (texts for `choose_target`, glosses for `choose_meaning`), never generated sentences, and never one of the sentence's own entries. So a sentence's options can be shorter than the answer; using verified sentence items as distractors is an open decision for the owner.
- **Export.** As in phrase mode; the item's provenance adds `mode: "sentence"` (in the content schema; absent means phrase) and its `checks` include `length`.

**Rejection tags.** Every automatic rejection has a stable machine tag next to its message (`checks.RejectionTag`), in the run record (`rejections: [{tag, message}]`, `reason_tags`: the distinct tags in order) and in the CLI output (`- [tag] message`). Tags are never renamed; a new one is added instead.

| Tag | Check | When |
| --- | --- | --- |
| `malformed_draft` | parse | The model's JSON row lacks the target, the English, a list of lexeme or distractor ids, or a numeric confidence |
| `coverage_unverified_token` | (a) | A token isn't in the verified lexicon (phrase mode), or isn't covered by a whole verified entry / has no split (sentence mode) |
| `coverage_below_threshold` | (a) | No unknown token, but coverage is below `coverage_min` (e.g. a target with no words at all) |
| `length` | (g) | Sentence mode: fewer than `min_words` or more than `max_words` words |
| `back_translation_low` | (b) | chrF++ of the back-translation below `backtranslation_chrf_min` |
| `back_translation_unavailable` | (b) | No second system for the language and it isn't in `unavailable_needs_lead` |
| `back_translation_missing` | (b) | Nothing to back-translate (no target text or no English meaning) |
| `low_confidence` | (c) | Self-rated confidence below `confidence_min` |
| `bad_characters` | (d) | A character outside the language's set, or non-printable English |
| `ungrounded` | (e) | A listed lexeme isn't a verified entry of the language or doesn't occur in the text, or no target lexeme is used |
| `bad_distractors` | (e) | A distractor isn't a verified entry, is one of the item's own lexemes, or none is usable |
| `options_not_distinct` | (e) | Two options are the same (casefolded) |
| `duplicate` | (f) | Repeats an existing item of the type or an earlier draft of the run |

Run-level failures (a refusal, a truncated reply, a reply that isn't JSON, the cost cap) are not draft rejections: the CLI exits 2 and writes nothing. M8-01 run records have messages only; the calibration report infers their tags from the (then fixed) wording (`checks.legacy_tag`), or counts them as `untagged`.

**Reviewer-only reasons.** Some problems no automatic check can see: in a sentence, whether the words agree (noun class, subject and object markers) and whether the grammar holds. Reviewers can reject with `agreement_grammar` ("Agreement / grammar"; docs/05 → Trust loop), on item tasks; learners can't report it, and the word card doesn't offer it. Calibration counts reviewer reasons on drafts that passed every check, and `/quality` shows them as "What the auto-checks miss" (below).

### Calibration (`ml/tamka_ml/generate/calibrate.py`; owner decision 2026-11-23)

Do the checks keep bad drafts away from reviewers without throwing good ones away? The calibration report answers that from reviewer decisions, once there are enough of them.

```sh
# 1. reviewer outcomes of generated items, from the database the reviewers use (no identities)
cd apps/api && uv run python -m tamka.trust.export_outcomes > ../../ml/generated/outcomes.jsonl
# 2. the report: ml/reports/generation-calibration.json, plus a table on stdout
cd ml && uv run python -m tamka_ml.generate.calibrate --outcomes generated/outcomes.jsonl \
  [--records generated] [--labels generated/labels] [--min-reviewed 50] [--target-approval 0.9] [--out …]
# 3. commit the report; CI (and any environment) imports it with the eval runs
cd apps/api && uv run python -m tamka.evals.load ../../evals/results --calibration ../../ml/reports/generation-calibration.json
```

**Inputs.**
- Run records, `ml/generated/*.jsonl` (every draft, accepted or rejected, with its checks and scores).
- Reviewer outcomes, from `tamka.trust.export_outcomes`: one line per generated item (`provenance.source = "gen"`): `item_id`, `lang`, `run_id`, final `trust`, `revision`, `needs_lead`, and its `decisions` in order (`decision`, reject reason codes, `by_lead`, `task_kind`, `item_revision`). No reviewer ids, emails, dialects, corrections, timestamps or free text.
- Optional lead labels for auto-rejected drafts, `ml/generated/labels/*.jsonl`: `{"run_id", "index", "good": bool}` plus optional `label` (`false_rejection` for `good: true`, `true_rejection` for `good: false`; a mismatch is an error), `source` (who labelled it, e.g. `owner`), `date` and `note` (docs/07 → Review workflow, step 6). `good: true` means usable as drafted; a draft that would need an edit is labelled `good: false`, like an edited reviewed draft. They are the only way to know that a check rejected a good draft. First label (owner, 2026-11-23): run `2026-11-23T1102Z-93dc69` draft 1 ("Nataka vitunguu", rejected because NLLB back-translated *vitunguu* as "garlic", chrF++ 35.48) is a **false rejection** (`ml/generated/labels/2026-11-23-owner.jsonl`); the draft stays out of content. Labels on accepted drafts and on unknown drafts are ignored with a warning; two different labels for one draft are an error.

**Definitions.**
- A draft's reviewer verdict: **rejected**; **edited** (a reviewer edited it, whatever the corrected revision's trust is now); **approved** (item verified with no edit decision); or **pending** (still in review, or revoked back to review). Approved is the only good verdict. **Edited drafts count as bad** (owner decision 2026-11-23): an edited draft needed a fix the checks didn't see, so it is not approved in the approval rate and the threshold sweeps, and it is a miss in "Caught by auto-checks". It counts from the moment of the edit (before 2026-11-23 an edit only counted once the corrected revision was verified; an edited draft still in review was left out as pending).
- **Reviewed draft**: an accepted draft whose item is approved, edited or rejected, or a rejected draft with a label (good = the label).
- **Approval rate of passers** (`approval_rate_passed`): approved ÷ reviewed, among drafts that passed every check.
- **Caught by auto-checks** (`caught_by_auto_checks`): caught ÷ (caught + missed). Caught = auto-rejected drafts that are bad; an unlabelled rejection counts as bad. Missed = drafts that passed every check that reviewers rejected or edited. This is `/quality`'s "Caught by auto-checks" (docs/05 → Evals).
- **Per check** (`lexicon_coverage`, `length`, `back_translation`, `confidence`, `characters`, `grounding`, `novelty`): passed / failed / unavailable / not run counts (Nandi's back-translation is unavailable; `length` is not run on phrase drafts), the approval rate of reviewed drafts that passed it, and `wrongly_rejected`, the labelled-good drafts that failed it (`null` when no labelled draft failed it: not measured).
- **Threshold suggestions** (per language, `backtranslation_chrf_min` and `confidence_min`): over reviewed drafts that passed every *other* check, the lowest observed score whose drafts at or above it keep reviewer approval ≥ the target (0.9). Also reported: the approval at the current threshold and how many drafts the suggestion keeps. Statuses: `ok`, `target_not_reached`, `no_scores` (Nandi chrF), `insufficient_data`. Drafts below the current threshold were rejected, so only labels can show that a lower threshold is safe. Suggestions are advice; changing `generate.v2.yaml` (the config the Generate workflow uses) stays a decision with the owner.
- **Auto-rejections by tag** (`auto_rejections`, M8-06): auto-rejected drafts per rejection tag, most frequent first (a draft with two tags counts under both). Counts, always reported.
- **Reviewer reasons** (`reviewer_reasons`, M8-06): among reviewed drafts that passed every check, `reviewed`, `rejected`, `edited`, `rejected_without_reason` and `reasons` (reject reason code → drafts, a draft counted once per code, from the reject decisions in the outcomes). Counts, always reported in the report; the API shows them on `/quality` ("What the auto-checks miss", reviewer-only codes tagged) only when the report is measured on ≥ 50 reviewed drafts, like the KPI.
- **Measured.** A section (overall, or one language) is `measured: false` below `--min-reviewed` (50) reviewed drafts; then every rate, `caught`/`missed`, `wrongly_rejected` and suggestion is `null` ("insufficient data"). Counts of drafts and decisions are always reported. Nothing is estimated.

**Report.** `report_id` (`calib-` + 12 hex of the content, so the same inputs give the same id), `created_at`, `min_reviewed`, `target_approval`, `inputs` (run ids, outcome items, labels), `overall` and `languages.<lang>`, each with `n_drafts`, `n_accepted`, `n_rejected`, `n_reviewed`, `reviewed` (approved / edited / rejected / labelled good / labelled bad), `awaiting_review`, `unlabelled_rejections`, the rates above, `checks`, `auto_rejections` and `reviewer_reasons`; languages also have `thresholds`. The API imports a report once per id into `generation_calibrations` and serves the newest report's `caught_by_auto_checks` as `kpis.auto_check_reject_share` only when that report is measured on ≥ 50 reviewed drafts (whatever `--min-reviewed` it was run with); otherwise `null` ("Not measured yet"). The committed report today has no outcomes (no generated draft is reviewed yet) and one label (the owner's false rejection above), so it is not measured.

### Candidate words (P3; `ml/tamka_ml/candidates`)

Owner direction 2026-11-23 (P3): Kiswahili needs 300 verified words across 10 units and Nandi 100. The candidate-word queue proposes words for reviewers to check; it never writes a word learners see.

```sh
cd ml && uv run python -m tamka_ml.candidates --lang sw --topic greetings --max 30 [--dry-run] \
  [--max-cost 0.50] [--run-id ID] [--content DIR] [--records DIR] [--cache-dir DIR]
```

Real runs go through the **Candidates** workflow (`.github/workflows/candidates.yml`, workflow_dispatch only; docs/11 → Candidate words).

- **Scope.** `--lang sw` or `kln-nandi`. `sheng` and `en-KE` are refused (paused, owner 2026-11-23), `ki` too (no verified Gĩkũyũ lexicon since the trust audit). `--topic` is one of the unit outline's 16 topics (`configs/units.v1.yaml`, named by `units_config`): greetings, introductions, numbers, market, food, family, directions, time, work, feelings and, since 2026-11-24, body, animals, nature, home, describing, actions (each with a short English hint in the config; a test keeps the config, the outline and the workflow's topic choices equal). `--max` is 1 to 30 (`max_per_batch`: at most 30 per batch per language). A language with no verified word is refused (nothing to ground in).
- **Model.** A cheap model, as the owner asked: `CANDIDATES_MODEL` (repository variable in the workflow), default **Claude Haiku 5.5** (`claude-haiku-5-5`), through the eval harness's `CachedLlm` like the generator: Anthropic SDK, a per-run **cost cap** (`max_cost_usd` **$0.50**; `--max-cost` or `CANDIDATES_MAX_COST_USD` override; the worst case of the next call is checked before it is made), the shared **disk cache** keyed by (model, prompt template SHA-256, request), **never on pull_request**, and a model without a row in `prices_per_mtok` is refused. Price row (Anthropic pricing page, https://platform.claude.com/docs/en/about-claude/pricing, checked 2026-11-24): **$0.10 input / $0.50 output per million tokens** for prompts up to 100,000 tokens (above that Haiku 5.5 costs $0.50 / $2.50, so the CLI refuses a prompt estimated over `max_prompt_tokens`, 90,000). One request per batch: `effort: low`, `max_tokens` 8000 (30 words are about 2k tokens of JSON; the rest is room for thinking). A 30-word batch is roughly 1-5k input tokens (the prompt grows with the lexicon) and 2-5k output tokens: **about $0.002-0.003**, at most ~$0.004 (8000 output tokens), well under the cap.
- **Prompt** (`configs/prompts/candidates.v1.txt`, English instructions; its SHA-256 is in every candidate's provenance and the run record). Up to `n` common everyday words or short phrases (at most 4 words) for the topic, each with an English gloss, part of speech, register and the model's confidence (0-1). Grounding: the language's **verified** words with their glosses as style examples (`grounding.max_examples`, 200), and an **exclusion list** of every existing word of the language in any trust state, rejected ones included (`max_excluded`, 3000), so it proposes new words and doesn't bring back rejected ones. It is told not to invent words, not to give words from another language, to leave out anything it is unsure of, and to write numbers as words; for Nandi, the Nandi dialect (not Kipsigis or another Kalenjin dialect, not Kiswahili).
- **Parsing, strictly.** The reply must be one JSON object `{"candidates": [...]}` (a code fence around it is tolerated); otherwise, or on a refusal or a truncated reply, the run fails (exit 2) and writes nothing (the response stays in the cache). Each row must have exactly `text`, `gloss_en`, `pos` (the lexicon schema's values), `register` (`neutral | informal | vulgar`) and `confidence` (a number 0-1); anything else makes that row `malformed_draft`.
- **Filters** (every one runs, so a dropped candidate carries all its reasons; text and gloss are NFC-normalised and whitespace-collapsed first, CLAUDE.md rule 3). Tags are stable, in the M8-06 style (`CandidateTag`; values shared with `RejectionTag` are spelled the same):

| Tag | When |
| --- | --- |
| `malformed_draft` | A row lacks a field, has a wrong type or value, or has an extra key |
| `empty` | No text (no word left after clean-up) |
| `too_long` | More than `max_words` (4) words or `max_text_chars` (80, the API's word limit) characters, or a gloss over 200 characters |
| `bad_characters` | A character outside the language's set (`checks.CHARSETS`, the generator's check (d): no digits, no ĩ/ũ in sw or Nandi), or a non-printable gloss |
| `same_as_gloss` | The "word" is its own English gloss (an English leak) |
| `duplicate` | Same word as an existing lexeme of the language in any trust state, or as an earlier candidate of the batch. Same word = NFC, casefolded, punctuation dropped (`tokens()`); diacritics count |
| `over_limit` | Beyond `--max` (the model proposed more than asked) |

  The model's confidence is recorded on every candidate but not filtered on (owner decision 2026-11-24): it stays unfiltered for now, and a threshold is added later, once the confidence is calibrated against reviewer outcomes (rejected or corrected vs accepted as proposed).
- **Output.** Accepted candidates are appended to `content/lexicon/<lang>.jsonl` (existing lines keep their bytes) as `trust: pending_review` lexemes: id `<lang>.<slug>` (the reviewer desk's slug rule; `_2`, `_3` on a clash), `dialect` from the config (`standard` / `nandi`), `sources: ["ai-candidate"]`, a `notes` TODO for the native reviewer, and a `provenance` object: `{source: "ai-candidate", system_id: "llm-candidates", model, model_revision?, prompt_template_sha256, topic, run_id, confidence, created, needs_lead?}`. **Nandi candidates carry `needs_lead: true`** (owner, P3): only a lead reviewer's approval can verify them (docs/05 → Words). The loader stores `provenance` in `lexemes.provenance` outside the content hash, opens a `lexeme` review task per candidate, and `origin` is `ai_generated` (badge "Drafted by AI"). `scripts/validate_content.py` checks that `ai-candidate` in `sources` and `provenance.source` go together, that there is a `run_id`, and that a Nandi candidate has `needs_lead: true`. The export round-trip keeps `provenance`. Each accepted word also gets a line in the topic file `content/topics/<lang>.yaml` with the batch topic (`<id>: <topic>  # "<gloss>" · pending_review · topic of the candidate batch`; docs/07 → Topics), so the file keeps a line for every word (the ML test `test_every_real_word_has_a_topic_of_the_outline` checks it) and the owner can move a word to another unit there. A dry run writes neither file.
- **Run record** `ml/generated/candidates/<run_id>.jsonl`: a `run` line (run id, time, git sha, config and its SHA-256, lang, topic, max, the proposer: model, response model, prompt template path and SHA-256, effort, max_tokens, stop reason, **usage** (tokens) and **cost**; what the prompt showed, the filters, `needs_lead`, proposed / accepted / rejected counts), then one `candidate` line per candidate, accepted or dropped: the raw row, the cleaned fields, `lexeme_id`, `rejections: [{tag, message}]` and `reason_tags`.
- **Reviewer reasons for words** (docs/05 → Trust loop; docs/07 → Judging AI candidate words): `made_up_word`, `wrong_meaning`, `wrong_dialect`, `other_language_leak`, `spelling` (plus `unnatural`, `offensive`). Reviewer-only: learners can't report with the word codes.
- **/quality** shows, per language, the **candidate rejection rate** ("Rejected or corrected") = (rejected + corrected) ÷ decided among `ai-candidate` words: decided = verified + rejected, and a word a reviewer had to correct before verifying it (revision > 1) **counts as bad**, like an edited generated draft (owner decision 2026-11-24); only a word verified as proposed counts as good. With n and a **95% Wilson score interval**, and the breakdown by reject reason, only once **n ≥ 50** decided words in that language; before that "Not measured yet" and how many are decided (docs/05 → Evals → `candidate_rejection`). Computed from the live tables at request time (`tamka.evals.candidates`).

### Unit builder (P4; `ml/tamka_ml/units`)

Owner direction 2026-11-23 (P4): "generator v2 fills the 10-unit outline from verified words; add listen_type items wherever audio exists." The builder turns verified words into lessons in two layers: **template items** (no AI text, free) and **sentence drafts** (the M8-06 generator, paid and capped).

```sh
cd ml
uv run python -m tamka_ml.units plan   --lang sw [--units 1-10] [--audio-from https://<staging host>/api]
uv run python -m tamka_ml.units topics --lang sw          # pre-fill content/topics/sw.yaml
uv run python -m tamka_ml.units verify --lang kln-nandi [--dry-run]   # owner verification file
uv run python -m tamka_ml.units build  --lang sw [--units 1-10] [--sentences] [--dry-run] \
  [--max-cost 0.50] [--audio-from URL | --audio-ids FILE] [--run-id ID]
```

Real runs go through the **Units** workflow (`.github/workflows/units.yml`, workflow_dispatch only; docs/11 → Units).

- **Outline** (`configs/units.v1.yaml`): the 16 topics in order (greetings, introductions, numbers, market, food, family, directions, time, work, feelings, and since 2026-11-24 body, animals, nature, home, describing, actions as units 11–16) with English titles and subtitles, and per language the unit number of each topic. Existing unit files keep their ids: Kiswahili unit 1 is greetings and unit 2 market, so numbers is unit 3 (unit 2's guidebook promises number agreement "in Unit 3"), then introductions, food, family, directions, time, work, feelings; Nandi unit 1 is greetings and the rest follow the outline. Files are `content/<lang>/unit-NN-<topic>.json`. Sheng, Kenyan English and Gĩkũyũ aren't in the config (refused).
- **Topics.** A word's topic comes from `content/topics/<lang>.yaml` (owner-editable; docs/07 → Topics), else from a P3 candidate's `provenance.topic`; otherwise the word is unassigned and `plan` lists it. `topics` adds every word missing from the file (any trust except rejected, so pending words are pre-assigned before they're verified) with a **suggestion**: part of speech first (`number` → numbers), then the topic whose English keywords (`topic_keywords` in the config) cover the most gloss words, ties to the earlier topic, then `pos_fallback` (adjective → describing, verb → actions); no match → `null`. A comment on each line says why. It never changes an existing entry. No LLM is involved.
- **Owner verification file** (`verify.py`; docs/07 → Owner verification file): `verify` applies `content/verify/<lang>-words.yaml` to the lexicon (`yes` → verified, signed `["owner"]` with a `verification` record; `reject` → rejected; `fix_text` / `fix_gloss` first) and writes `research/voices/studio/scripts/<lang>/20-verify-words.tsv`. The Units workflow runs it before `topics` and `build`, so newly verified words get lessons in the same run.
- **What's taught.** A word is taught once a non-generated choose_meaning, choose_target or listen_type item (any trust) lists it; it stays in the unit that teaches it first. Only **verified** words that nothing teaches yet get new lessons, so a re-run adds nothing, and newly verified words add new lessons (idempotent). A word that is only a match_pairs pair or a distractor isn't taught yet.
- **Template items** (`templates.py`, version `units-template.v1`): per topic, new words are split into lessons of 2 to 3 words (a lone word waits for the next verified word of its topic), clashing words in different lessons where possible. Each lesson: `choose_meaning` for each word (prompt = the word, options = glosses), then `choose_target` (prompt = the gloss, options = words), then `listen_type` for each word **with a servable clip** (accepted = the word), then one `match_pairs` of the lesson's words plus words taught before it (3–5 pairs). Every string is a verified lexeme's `text` or `gloss_en`. **Distractors** are other verified words: same lesson, then same unit, then same part of speech, then any (seeded per item id), and no two options **clash**: same spelling (homographs, Nandi `ui` "hard" / `ui` "go"), same gloss, or a shared gloss sense ("baby" / "baby", "evening" / "afternoon, evening"; `gloss_variants`). Words the unit teaches already that have a clip but no listen_type item get a **"Listening practice"** lesson (listen_type for each + match_pairs) once 3 of them wait. A `choose_meaning` prompt has `audio: true` only when the word has a clip (the item then plays the word's clip, `tamka.voice.clips` fan-out). Items are `pending_review` with a reviewer TODO in `notes` and `provenance: {source: "template", template, lexeme_ids, distractor_ids?, run_id}` (schema `$defs.provenance`; the validator checks `lexeme_ids` = `lexemes`). Their origin comes from their words, as for any authored item (owner words "Hand-written", seed-kit words "Starter-kit draft", AI candidates "Drafted by AI"). `--auto-verify-templates` writes them `verified` instead (`reviewed_by: ["auto:units-template.v1"]`): **off; an owner decision** (docs/07 → Template items).
- **Audio.** `--audio-from <API base>` reads the public `GET /v1/lexicon?lang=…` (verified words; an entry with `audio_url` has a servable clip: native, or synthetic a reviewer approved), `--audio-ids FILE` takes a list of word ids. Without either, no listen_type item and no `audio` flag is made. The lexicon's clip can also be an item's clip that says exactly the word; a new item doesn't inherit that one (it plays the word's own clip only), so such a listen_type item would wait for a word recording ("Needs audio"). Today every Kiswahili and Nandi verified word has its own native recording.
- **Writing.** New unit files are written with 2-space JSON; an existing file only gets lessons appended to its `lessons` array, every byte before them unchanged (the hand-formatted Nandi unit stays as it is). Ids `<unit>.lNN.iKK` continue the file's numbering. The content still passes `scripts/validate_content.py`.
- **Sentence drafts** (`--sentences`): for each unit with at least `min_unit_words` (6) verified words, one generator call per lesson that teaches verified words and has no sentence drafts yet (any trust): `--mode sentence`, `configs/generate.v2.yaml`, `per_lesson` (3) drafts, choose_meaning and choose_target alternating by lesson, targets = the lesson's words then the rest of the unit's words (so retrieval stays on the unit; the glossary is still every verified entry). Everything else is the generator's: checks, tagged rejections, provenance, `<lesson>.g<run>.NN` ids, Nandi drafts with `needs_lead`, one run record per call in `ml/generated/`. **One cost cap for the whole build** (a shared ledger): `max_cost_usd` $0.50, `--max-cost` or `UNITS_MAX_COST_USD`; the worst case of each next call is checked first, and at the cap the build stops cleanly (what's done stays, the record says where it stopped). A lesson whose reply is unusable (refusal, truncation, not JSON) is recorded with its error and skipped; the build goes on. Never on pull_request (refused before anything is written). A template-only build makes no LLM call.
- **Cost.** `plan` estimates the sentence calls from the prompt length (characters ÷ 2, as the cap does) and `est_output_tokens` (1,500) at the price of `LLM_MODEL` (else `estimate_model`), and the worst case at `max_tokens`. For today's Kiswahili (4 lessons in units 1–2) with Claude Opus 5.5: about $0.16, worst case $0.37. A full 10-unit Kiswahili build at ~300 words is about 35–40 lessons and a longer glossary: roughly $1.50–2 on Opus 5.5, so raise the cap deliberately or run a few units at a time. **Decided (owner, 2026-11-24): a few units at a time, $0.50 cap per run**; the Kiswahili unit order stays as built.
- **Run record** `ml/generated/units/<run_id>.json`: run id, time, git sha, config and its SHA-256, lang, units, audio source, auto-verify flag, template version, per unit the taught / new / waiting / skipped words and the lessons and items made, the unassigned words, and the sentence runs (generator run ids, accepted / rejected, cost) with the total cost and where the cap stopped it.

## 5. TTS batch (M1-03)

- For each verified sw or ki item with no native audio: synthesise with MMS-TTS, resample to 24 kHz mono, encode Opus at 24 kbps, upload, and record `source='synthetic', speaker='mms-tts-{lang}@{rev}'`.
- Text preprocessing: NFC, numerals spelled out from the lexicon, punctuation kept for prosody.
- Nandi: MMS TTS coverage for Nandi or Kalenjin is not confirmed. Use native recordings only, and show "Audio coming soon" if missing.
- MMS-TTS is CC BY-NC 4.0: **non-commercial - to be replaced**. Since P2 (owner 2026-11-24) the batch registers its clips as `retired` (never served): **Kiswahili is native-only**. Sauti TTS, the commercial candidate, failed the owner's listening test (2 of 23; [docs/12](12-OWN-VOICES.md) → Listening results).
- **Nandi: Kakara drafts (P2).** `python -m tamka_ml.tts.kakara` voices the Nandi entries of the reviewer desk's "Needs audio" queue that have no synthetic clip yet, with Kakara's male voice (it passed 4 of 5 texts; female 1, blend 3) at the card's speed rule (1.2 for ≤ 3 words), and registers each as `source='synthetic'`, `listen_status='pending'`, `speaker='Kakara (KalenjinAI), synthetic'`, pinned to the word's or item's revision. A draft reaches learners only after a Nandi reviewer says "Sounds right" (docs/07 → Listen check); native recordings always win. Run on staging by the `TTS Kakara` workflow (docs/11).
- **Human audio ratings.** Whisper CER is not a quality score: the owner approved 1 of the 5 Kiswahili clips Whisper passed (docs/12). What counts is people: every listen check is an `audio_ratings` row (verdict, note, language, voice, text). They are to be shown on `/quality` (pass rate per language and voice with n); not built in P6 (2026-11-24: no Kakara draft has been needed or rated yet), so it waits for the first ratings (owner decision, docs/02 → P6).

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

- **Decided** ([ADR 0008](adr/0008-experiment-tracking.md), owner 2026-11-25): lock files, data cards and run files stay the source of truth; MLflow with a local file store is used only to compare runs, never a remote tracking server. No Weights & Biases.
- Brouhaha and SQUIM Objective (audio quality gates) wait on the owner's reading of their terms: [docs/licences/brouhaha-squim.md](licences/brouhaha-squim.md).
- Every model you publish gets a model card: data, licences, intended use, limits, eval table.
- No test-set data in training, ever. The manifest check also runs on training data paths.

## 8. Nandi training plan

The current text-and-audio pipeline plan (research, licences, costs, a 6-week sequence and the owner's decisions) is [docs/14 → ML pipeline plan](14-ML-PIPELINE-PLAN.md); where it and this section differ, docs/14 is newer (R-12, 2026-11-25).

Nandi is the hardest of the core languages: little data, mixed-dialect labels and no support in the big multilingual models. The approach is the same for every model: **start from the best open Kalenjin baseline, fine-tune on Nandi-weighted data, and keep it only if it beats the baseline on our own Nandi test set.** There are no separate Nandi tasks in `docs/02-MVP-PLAN.md`. The Nandi work scheduled now is in its "Make the product real" steps: 100 verified words with native audio (P2, P3) and the owner-written clean set (P6). The fine-tuning steps in §8.3–8.5 are not scheduled yet.

### 8.1 Separate Nandi from "Kalenjin" (data curation)

- Most Kalenjin data mixes dialects. In AfriVoices-KE Kalenjin, Nandi is 43.3% of 521 h, so about 225 h. Kipsigis makes up the rest.
- Keep the dialect label on every row (`dialect: nandi | kipsigis | unknown`).
- **Train on all Kalenjin, weighted toward Nandi.** Start with a 2:1 Nandi:Kipsigis sampling ratio and tune it on the dev set.
- **Evaluate on Nandi only.**
- For text corpora with no dialect labels (e.g. the USIU Kalenjin–Kiswahili pairs): have reviewers label a 500-pair sample, then train a small dialect classifier (character n-gram logistic regression is enough) to label the rest. Report the classifier's accuracy.
- Spelling normalisation: write `ml/tamka_ml/text/kln_normalize.py`, documenting each rule (apostrophes, doubled vowels, casing), so references and outputs are compared fairly. Report scores both raw and normalised.

### 8.2 Nandi test sets (do this first; needs the owner + 2 Nandi speakers)

| Set | Size | How |
| --- | --- | --- |
| `evals/sets/sw-kln-nandi/clean.jsonl` and `en-kln-nandi/clean.jsonl` | 150–300 sentences each | Written fresh by Nandi speakers across greetings, family, market, directions, everyday talk. Never published before its first run; published after it (then seen data: the next round writes `clean.v2`) |
| `evals/speech/kln-nandi/clean/` | 200 clips, ≥ 10 speakers, 50/50 gender split where possible | Speakers read the clean sentences **plus** 1–2 min of free speech each. Transcribed and double-checked |
| `evals/sets/kln-nandi/tts-rating.jsonl` | 50 sentences | For listening tests (MOS 1–5 plus "sounds Nandi?" yes/no) |

These sets are frozen in the manifest and never used for training. Speaker consent follows `docs/09-DATA-ETHICS-PRIVACY.md` (voice-donation rules).

#### Clean set format (P6; `ml/tamka_ml/evals/clean_set.py`)

The owner writes the 150-line Nandi clean set by hand. **One file gives both text sets**: each row is a Nandi sentence with its Kiswahili and English meaning, so `build` writes `sw-kln-nandi/clean.jsonl` (Kiswahili → Nandi) and `en-kln-nandi/clean.jsonl` (English → Nandi).

1. **Template.** Copy `evals/templates/kln-nandi-clean.tsv` to `evals/private/kln-nandi-clean.tsv` and fill it in a spreadsheet (save as TSV, UTF-8) or a text editor. Tab-separated, the header kept exactly as it is; lines starting with `#` are comments.

| Column | | Rule |
| --- | --- | --- |
| `id` | optional | your own short id (up to 32 lowercase letters, digits, dashes); blank = the row number |
| `topic` | required | `greetings`, `family`, `market`, `directions` or `everyday` (the topics above) |
| `kln_nandi` | required | the Nandi sentence, 2 to 25 words, written fresh |
| `sw`, `en` | at least one | its Kiswahili and English meaning (both is best: each makes a line of its own set) |
| `alt_kln_nandi` | optional | other correct Nandi renderings, separated by `\|` (extra references for chrF++) |
| `notes` | optional | for readers only; never sent to a model |

2. **Check** while writing (`--draft` skips the size rule), then **build** when done (`--set-version N` for a later round's fresh set):

   ```sh
   cd ml
   uv run python -m tamka_ml.evals.clean_set check ../evals/private/kln-nandi-clean.tsv --draft
   uv run python -m tamka_ml.evals.clean_set build ../evals/private/kln-nandi-clean.tsv  # → ../evals/private/sets
   uv run python -m tamka_ml.evals.clean_set normalize ../evals/private/kln-nandi-clean.tsv  # only if check says "not NFC"
   ```

   The validator lists **every** problem with its line and column and rejects the file for: a header that isn't the template's; a missing topic or Nandi sentence, or neither Kiswahili nor English; any cell that isn't NFC (CLAUDE.md rule 3; `normalize` rewrites the file as NFC); characters outside the language's set (`checks.CHARSETS`: Nandi and Kiswahili are Latin letters, space, `. , ? ! - …` and apostrophes; no digits, write numbers as words); a topic outside the five; a Nandi sentence under 2 or over 25 words, or any text over 200 characters; a bad or duplicate id; a duplicate Nandi sentence, Kiswahili or English source (NFC, casefolded, punctuation dropped; a second way to say the same thing goes in `alt_kln_nandi`); **a Nandi sentence or alternative that is already public**: any Nandi text in `content/` (lexicon and unit files, any trust), the voice-studio scripts (`research/voices/studio/scripts/kln-nandi/*.tsv`) or another eval set's references (a published sentence is not clean); and, unless `--draft`, a set outside 150 to 300 lines.
3. **Lines** follow `evals/schema/clean-line.schema.json` (the general format in `evals/README.md`): `{"id": "sw-kln-nandi.clean.<id>", "src_lang": "sw"|"en", "tgt_lang": "kln-nandi", "src", "refs": [Nandi, …alternatives], "domain": <topic>, "dialect": "nandi", "source": "owner", "license": "CC-BY-SA-4.0", "notes"}`. `build` also writes a `MANIFEST.sha256` for the two files, so the harness loads them frozen, and refuses to overwrite an existing set (a frozen set is never edited; a later round's set is built with `--set-version 2`, which writes `clean.v2.jsonl`).
4. **Private until its first run.** `evals/private/` is git-ignored (`.gitignore`), `build` refuses to write into the public `evals/sets/`, and `check`/`build` warn when the input file is somewhere git would track. Run it locally with `--sets`; the results JSON carries each set's SHA-256 and the model outputs, never the references (but `dict-baseline`'s outputs echo the source words it can't translate, so committed results reveal much of the Kiswahili and English sources, never the Nandi), so it can be committed and shown on `/quality` (split `clean`, the headline):

   ```sh
   uv run python -m tamka_ml.evals.run --config configs/eval.v1.yaml --sets ../evals/private/sets --splits clean
   ```

   Commit the run's `evals/results/<run_id>.json` (+ `.md`). Running it in GitHub Actions instead would need the file there unpublished (e.g. a base64 repository secret decoded in the job); that path is not built: the owner runs the first run locally.
5. **Published after its first run** (owner decision 2026-11-24: "yes to all, should be on git and published"; the repository is public):

   ```sh
   uv run python -m tamka_ml.evals.clean_set publish ../evals/private/sets
   ```

   `publish` refuses (and writes nothing) unless a **frozen** eval run in `evals/results/*.json` lists the set under `sets` with the same name (`sw-kln-nandi/clean`) and SHA-256: the run happened on exactly these bytes (an `--allow-unfrozen` draft run doesn't count). It also refuses a file that isn't NFC (CLAUDE.md rule 3; the set's `src` and `refs` are checked by the harness loader, the whole file by `publish`) and a different file already at the public path. It then copies each clean set **byte for byte** to `evals/sets/{pair}/clean.jsonl`, so the public set has the path, name and SHA-256 the run recorded; adds it to `evals/sets/MANIFEST.sha256` (sorted by path, the existing lines unchanged); and writes `evals/sets/{pair}/clean.published.json` (`set`, `file`, `sha256`, `lines`, `source`, `license`, **`published_after_run`**: the first frozen run that scored it, `runs`, `published_at`, `notice`) and a generated `evals/sets/{pair}/NOTICE.md`. Running it again changes nothing. Commit `evals/sets/` with the run's results; the private copy can then be deleted (the public one is identical).
6. **Then it is seen data.** Once public, models and anyone building a training corpus can read the set, so a later score on it is not a clean measurement. The harness refuses to score a published set as `clean` again (matched by SHA-256 against every `*.published.json` record, so a private copy is refused too); its Nandi sentences count as already public for the next owner file (the validator reads the public eval sets); and **each later measurement round needs a fresh owner-written set**: a new TSV, built with `--set-version 2` (then 3, …) into a fresh directory, run, and published the same way. The published set's first-run results stay valid: they were measured before it was public.

### 8.3 Speech recognition

- **Baseline:** `Rekody/whisper-large-v3-turbo-kalenjin` (reported CER 0.196 on Kalenjin). Also compare `facebook/mms-1b-all` with an adapter (non-commercial licence).
- **Fine-tune:** Whisper large-v3-turbo with LoRA (rank 16–32), using the **unscripted** AfriVoices hours as well as the scripted ones (closer to learner speech). Use Nandi-weighted sampling, speed, noise and gain augmentation, and SpecAugment. Whisper has no Kalenjin token: use `sw` as the stand-in, as the baseline did, and document it.
- **Metrics:** WER and CER on the Nandi clean speech set (raw and normalised), reported separately for scripted and free speech, with 95% bootstrap CIs.
- **Keep it if:** CER beats the baseline on the Nandi set by more than the CI width.

### 8.4 Text-to-speech

- **Baseline:** `KalenjinAI/kakara` (Kokoro-82M, ~290 h Kalenjin, CPU-friendly).
- **Fine-tune:** continue training on Nandi-only clean, single-speaker clips (studio-quality subset, or new recordings from one consenting Nandi voice).
- **Metrics:** MOS from at least 5 Nandi listeners on the 50-sentence rating set, a "sounds Nandi?" rate, and intelligibility (run our ASR on the TTS output; CER vs the input text).
- Until it scores MOS ≥ 3.5 and beats the baseline, lessons use native recordings only.

### 8.5 Translation (for generation and auto-checks)

- **Data:** Kalenjin–Kiswahili parallel corpus (~30k pairs), dialect-labelled per §8.1. Add reviewer-approved pairs from the review queue as they accumulate.
- **Baseline:** `Tonykip/chamgei-kal2sw-nllb600m`, plus `llm-fewshot-rag` from the eval harness.
- **Fine-tune:** LoRA on NLLB-200-distilled-600M, sw→kln and kln→sw, with Nandi-weighted sampling and a repurposed language tag (document which). Use English↔Nandi by pivoting through Kiswahili; there's too little direct en–kln data.
- **Metrics:** chrF++ on the Nandi clean sets, plus lexicon coverage and a reviewer adequacy sample (50 items, 2 raters, κ).

### 8.6 LLM layer (Talk with Tamka, exercise drafting)

- **Ground it, don't fine-tune it** at first: inject retrieved verified Nandi lexicon entries and example pairs, and block output tokens that aren't in the lexicon (lexicon-coverage check).
- Once there are ≥ 2,000 reviewed Nandi drafts (approved plus rejected with reasons), try **SFT, then DPO** on a small open model and compare with grounded prompting on the same eval.

### 8.7 Order, hardware and outputs

| # | Task | Hardware | Output |
| --- | --- | --- | --- |
| 1 | Test sets and lexicon (§8.2) | None | Frozen sets, manifest |
| 2 | Run all baselines | Free Colab/Kaggle GPU | Eval run on `/quality` |
| 3 | Dialect classifier and normalisation (§8.1) | CPU | Labelled corpora, accuracy report |
| 4 | ASR LoRA (§8.3) | One 24 GB GPU, a few hours per run | HF model + model card |
| 5 | MT LoRA (§8.5) | Same | HF model + model card |
| 6 | TTS fine-tune (§8.4) | Same | HF model + listening-test report |
| 7 | Plug the winners into the router and the speaking exercise | — | Updated `model_routes` |

Every published model card lists its data sources and licences, dialect mix, training config, and baseline-vs-ours scores on the Nandi sets, plus known limits (e.g. weaker on Kipsigis, tone not modelled).
