# 14 — ML pipeline plan: text and audio

Research and planning only (R-12, 2026-11-25). Nothing here was trained, downloaded, rented or
bought, and **this plan approves no new dataset, model or paid service**: each one it recommends
is marked *needs approval* and goes to the owner first (CLAUDE.md, "Ask before adding a paid
service, a new dataset or a new model"). Order of work: **Nandi first, then Kiswahili, then Sheng.**

Related: [06 ML and evals](06-ML-AND-EVALS.md) (licence register, eval harness, Nandi plan §8),
[12 Own voices](12-OWN-VOICES.md) (stock voices, studio, own-voice pipeline),
[ADR 0002](adr/0002-no-runtime-llm-grounded-generation.md) (grounded generation),
[ADR 0006](adr/0006-own-voices-on-rented-gpu.md) (rented GPU), [DECISIONS](DECISIONS.md).

Jump to: [What exists today](#phase-1-what-exists-today) ·
[Docs vs code](#docs-vs-code) · [Research](#phase-2-research) · [The plan](#phase-3-the-plan) ·
[Risks](#risks-and-unknowns) · [6 weeks](#six-week-sequence) ·
[Owner decisions](#owner-decisions) · [Summary](#one-page-summary)

---

## Phase 1: what exists today

Read on 2026-11-25 from `main` at `0d62d50`, plus a read-only count of the owner's git-ignored
recordings (durations and formats only; nothing copied).

### Docs and decisions

| Source | What it says |
| --- | --- |
| [docs/06](06-ML-AND-EVALS.md) | The ML in the product: eval harness and `/quality`, word-knowledge probe, generation CLI (grounded drafts + auto-checks → native review), candidate-word queue, unit builder, Kakara drafts for Nandi. §2 is the **licence register**. §8 is a Nandi training plan (dialect separation, clean test sets, ASR/TTS/MT LoRA fine-tunes) that is **not scheduled** |
| [docs/12](12-OWN-VOICES.md) | Replacing Meta's non-commercial MMS-TTS/NLLB. Stock run (Step 4, $0.85): Sauti TTS passed **2 of 23** Kiswahili clips in the owner's listening test, Kakara male **4 of 5** Nandi. Decisions: Kiswahili native-only; Nandi Kakara-male drafts, reviewer-gated; "people, not CER". Studio (R-09) and own-voice fine-tune pipeline on Sauti TTS + LoRA, gated six ways before learners hear it |
| [ADR 0002](adr/0002-no-runtime-llm-grounded-generation.md) | No runtime LLM for learners; offline grounded generation with provenance; native review verifies |
| [ADR 0006](adr/0006-own-voices-on-rented-gpu.md) | Research in `research/`, never served; Mac = code/tests, all model work on one rented GPU; $25 cap |
| Licence register ([docs/06 §2](06-ML-AND-EVALS.md#2-licence-register-keep-up-to-date-claudemd-rule-6)) | Approved and commercial: Kakara (Apache-2.0), Sauti TTS `msingiai/dia` (CC BY 4.0), Whisper large-v3 (Apache-2.0), DAC codec (MIT), Claude via the API, Hollis 1909 (public domain), the USIU Kalenjin–Kiswahili corpus (CC BY 4.0, eval only). **Non-commercial, still in use:** NLLB-200-distilled-600M (CC BY-NC 4.0: eval baseline and the generator's back-translation check), MMS-TTS (retired clips). **Blocked:** Sauti ASR (no licence text). Unresolved rows: `Rekody/whisper-large-v3-turbo-kalenjin`, `Tonykip/chamgei-kal2sw-nllb600m`, `intfloat/multilingual-e5-small` ("check the card") |

### Code

| Path | What it does | State |
| --- | --- | --- |
| `ml/tamka_ml/evals/` (`run.py`, `metrics.py`, `systems/`, `probe.py`, `probe_score.py`, `clean_set.py`, `build_public_heldout.py`) | Frozen-set eval harness (chrF++, exact match, bootstrap CIs), systems `dict-baseline`, `nllb-600m-zs`, `llm-fewshot-rag`; word-knowledge probe; owner clean-set validator/builder/publisher | **Works** (CI, Measure workflow) |
| `ml/tamka_ml/generate/` | Grounded drafting (Claude via API, cost-capped, cached) with checks: lexicon coverage, NLLB back-translation, confidence, charset, grounding, novelty; tagged rejections; calibration report | **Works**; calibration not measured yet (0 reviewed drafts) |
| `ml/tamka_ml/candidates/` | Candidate words from Claude Haiku → `pending_review` | **Works** (sw 260 proposed; Nandi: the model proposes 0) |
| `ml/tamka_ml/units/` | Template lessons from verified words; owner verification file → `20-verify-words.tsv` | **Works** |
| `ml/tamka_ml/tts/` (`kakara.py`, `kakara.lock.json`, `batch.py`, `synth.py`) | Kakara male drafts for Nandi (reviewer-gated); MMS batch (retired) | Kakara path **works**, no draft rated yet |
| `research/voices/tamka_voices/` (`fetch_models`, `synth_stock`, `check_asr`, `build_listen`, `cer.py`, `lock.py`, `budget.py`) | Stock-voice run, Whisper CER checker (resamples to 16 kHz), listening page, licence/pin guard, budget ledger | **Works** (ran once on a 4090) |
| `research/voices/tamka_voices/studio/` (`server.py`, `qc.py`, `wavcheck.py`, `report.py`, `export_clips.py`, `build_script.py`) | Local recording studio with per-take QC (clipping, level, SNR, lead-in/tail, pace), consent record, `report`, `export-clips` (R-11: word takes → app native clips) | **Works**, in use |
| `research/voices/tamka_voices/dataset.py` | Studio takes → TTS dataset: 16-bit mono ≥ 44.1 kHz, no clipping, SNR ≥ 20 dB, trim to 0.2 s, speech RMS → −20 dBFS, peak ≤ −1 dBFS, 0.4–17 s, seeded train/val/test split, data card with lexicon/letter coverage; refuses below 20 min | **Built, tested; never run on a full dataset** (not enough audio) |
| `research/voices/tamka_voices/{finetune,dia_train,ftconfig,pipeline,eval_voice}.py`, `configs/finetune.{sw,kln-nandi}.yaml`, `RUNPOD.md` | LoRA fine-tune of Sauti TTS with budget guard, checkpoints, export; blind A/B listening page | **Half-built**: code and CPU tests only; **never trained**; the Nandi config is refused until the owner sets `new_language_ok` |
| `research/voices/models.lock`, `budget.json` | Pins + file hashes for 4 models, DAC, dia-infer; $25 cap, **$24.15 left** | Current |
| `research/voices/ratings/2026-11-24-owner.csv` | The owner's 38 listening verdicts | Data |

Note: the brief's `ml/voices/` does not exist; voice work is `research/voices/` (package
`tamka_voices`), by design (ADR 0006).

### Content

| Path | Count (2026-11-25) |
| --- | --- |
| `content/lexicon/kln-nandi.jsonl` | 282 lexemes: **33 verified**, 249 pending (276 cite `hollis1909`, 6 `owner`) |
| `content/lexicon/sw.jsonl` | 283: 23 verified (seed kit), 260 pending AI candidates |
| `content/lexicon/ki.jsonl` | 11, all pending (Gĩkũyũ `coming_soon`) |
| Units | Nandi 1 unit (12 verified items); Kiswahili 2 units (26 verified, 11 pending); Gĩkũyũ 1 (18 pending); **no Sheng content** (`coming_soon`) |
| `research/voices/studio/scripts/kln-nandi/` | `00-verified-lessons.tsv` (5 lines), `10-owner-candidates.tsv` (55 lines: owner sentences), `20-verify-words.tsv` (generated; the Hollis words), `10-owner-template.tsv` |
| `research/voices/studio/scripts/sw/` | `00-verified-lessons.tsv` (23 lines), `10-owner-template.tsv` |
| `content/verify/kln-nandi-words.yaml` | The owner's verification file for the Hollis words |

### Audio recorded so far

Measured read-only with Python's `wave` module over
`research/voices/studio/recordings/shoman_001/<lang>/wav/` (git-ignored, owner's Mac only) and the
QC numbers in `takes.jsonl`:

| Speaker | Language | Accepted takes | Audio | Speech (VAD) | Format | Take length min / median / max | Median SNR | Accepted takes with SNR < 20 dB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `shoman_001` (owner, male) | Nandi | 107 (148 takes, 110 WAVs) | **3.3 min** | 2.2 min | WAV, 16-bit PCM, mono, 48 kHz | 0.8 / 1.8 / 3.8 s | 29 dB | 8 |
| `shoman_001` | Kiswahili | 22 (28 takes) | **0.7 min** | 0.6 min | same | 1.0 / 1.7 / 3.7 s | 23 dB | 0 |

- **Total: about 4 minutes, one speaker, almost all single words or two-word phrases.** The own-voice
  minimum is 20 minutes per language, the aim 60. The second voice (the owner's wife) has not
  recorded yet; she needs her own `consent.json`.
- Consent (`consent.json`, `studio-consent-v1`): adult, TTS training, voice in the product and
  sharing all answered yes by `shoman_001`.
- QC warnings on accepted Nandi takes: `no_tail` 70, `noisy` 33, `no_lead_in` 25, `too_slow` 25,
  `too_quiet` 11. Takes are clipped tight at the end: room for a trailing-silence fix in the studio.
- Stored only on the owner's Mac (no backup is documented); the R-11 export zip of word clips is in
  the same folder. Other audio: Step 4 stock clips (38, 2.7 min, `research/voices/out/`, git-ignored).

### Eval results already published

From `evals/results/` and `GET https://tamka.nicanor.xyz/api/v1/quality` (read 2026-11-25):

| Run | What | Result |
| --- | --- | --- |
| `2026-11-24T154352Z-3f3a452` (Measure) | sw→kln **public** held-out, 200 lines (contamination risk; Kalenjin, not Nandi) | chrF++ `llm-fewshot-rag` (Haiku 5.5) **13.6** (12.9–14.3), `dict-baseline` 11.3 (10.7–12.0), NLLB unsupported; exact match 0 |
| `probe-2026-11-24T1555Z-49e0e8` | Word-knowledge probe, Claude Haiku 5.5 | Kiswahili 22/23 correct; **Nandi 0/5** (4 "I don't know", 1 wrong) |
| Candidate runs | Haiku 5.5 proposes words | Kiswahili 27 proposed; **Nandi 0** |
| `2026-11-23T…` runs | smoke sets | Harness checks only (lookups), not scores |
| `/quality` KPIs | | 38 verified items; `headline_split` is still `public-heldout` (**no clean set has run**); reviewer κ and auto-check share "not measured" |

### What works, what is half-built, what is only planned

- **Works today:** grounded generation with checks and native review; the eval harness and probe
  on `/quality`; Kakara-male Nandi drafts behind a reviewer listen check; the recording studio with
  QC and consent; R-11 import of studio word takes as native clips; the stock-voice research run.
- **Half-built:** the own-voice fine-tune (code and CPU tests, no data, no run); the dataset builder
  (never run on 20+ minutes); the generator's calibration (no reviewed drafts); `audio_ratings`
  stored but not on `/quality`; the clean Nandi eval set (template and validator exist, the set is
  not written).
- **Only planned:** a Kalenjin recogniser (docs/06 §8.3); the Nandi speech eval set and TTS rating
  set (§8.2); the Nandi spelling normaliser `ml/tamka_ml/text/kln_normalize.py` and dialect
  classifier (§8.1); any MT fine-tune (§8.5); replacing NLLB in the back-translation check; Sheng
  anything.

### Docs vs code

Re-checked against `main` on 2026-11-25 (owner asked for the list to be fixed). Each item says
what the doc says, what the repository has, and what fixes it. The first version of this list had
three items that weren't disagreements (the brief's `ml/voices/` path, ADR 0006's history and
the Nandi "never scored" rule, which the code does enforce); they were removed.

1. **`10-owner-candidates.tsv` size.** docs/12 → Recording studio says the file has 329 lines
   (274 Hollis words, 53 sentences, 2 owner sentences). Since `59221a5` the Hollis words live in
   the generated `20-verify-words.tsv` (same ids), and `10-owner-candidates.tsv` has 55 lines.
   *Fixed here:* the docs/12 sentence now says 55 lines.
2. **"Usable now" minutes.** docs/12 → "How much to record" gives a snapshot from 2026-11-24
   (Nandi 2.3 min / 99 lines, Kiswahili 0.6 min / 21 lines). The studio now holds 107 accepted Nandi
   takes (3.3 min of audio) and 22 Kiswahili takes. The snapshot is dated, so it isn't wrong, but
   it is no longer current. *Fixed here:* docs/12 now says it is a snapshot and points to `studio report`.
3. **Fine-tuning Kakara.** docs/06 §8.4 says to "continue training" Kakara. docs/12 and
   `research/voices/configs/finetune.kln-nandi.yaml` say Kakara can't be fine-tuned with approved
   parts (StyleTTS2's helper models), and send the Nandi fine-tune to Sauti TTS. *Fix:* owner
   decision 1 (2026-11-25): Kakara speaker adaptation first, Sauti second, once the helper weights
   are licence-checked (T1).
4. **Non-commercial plans.** docs/06 §6, §8.3 and §8.5 still plan NLLB LoRA fine-tunes and an
   MMS-1b-all comparison, both CC BY-NC 4.0. NLLB-600M is still used by the generator's
   back-translation check (b) and as the eval system `nllb-600m-zs`. *Fix:* owner decision 3:
   MADLAD-400-3B-MT replaces NLLB in the check only if it wins on the clean Nandi set.
5. **Experiment tracking.** docs/06 §7 said "choose MLflow or W&B in M6 and record it in an ADR",
   and no ADR existed. *Fixed here:* [ADR 0008](adr/0008-experiment-tracking.md), with §7 pointing
   to it.
6. **Planned files that don't exist:** `ml/tamka_ml/text/kln_normalize.py` (docs/06 §8.1),
   `evals/speech/kln-nandi/clean/` and `evals/sets/kln-nandi/tts-rating.jsonl` (§8.2). These are
   plans, not errors. *Fix:* tasks T6, T7 and T9 below.
7. **docs/00-KIT content count.** It says `content/` holds "37 lexemes, 58 items". The lexicons
   now hold 576 lexemes (282 Nandi, 283 Kiswahili, 11 Gĩkũyũ). *Fixed here:* the kit points to
   the Content table above instead of a fixed number.
8. **WAXAL licence.** The docs/06 register row says CC BY 4.0. The dataset card says CC BY-SA 4.0
   for most providers and CC BY 4.0 for the University of Ghana
   (https://huggingface.co/datasets/google/WaxalNLP). It isn't used yet. *Fixed here:* the row
   now says so.
9. **The Kalenjin ASR rows.** docs/06 had `Rekody/whisper-large-v3-turbo-kalenjin` as "check the
   model card", and docs/12 → What comes next lists it as needing a licence check. Its card says MIT.
   *Fixed here:* the register rows (owner decision 2).

---

## Phase 2: research

Web research on 2026-11-25. Every claim has a source; "not verified" means we could not confirm it
from a primary source. Model and dataset numbers are **self-reported by their authors** unless
stated. Nothing below is approved: each new item is *needs approval* (see
[Owner decisions](#owner-decisions)).

**Excluded as non-commercial** (CC BY-NC, CPML or similar), found during this research: Meta NLLB-200
and MMS (incl. MMS-TTS and the MMS forced-alignment weights behind `torchaudio.pipelines.MMS_FA` and
`ctc-forced-aligner`), `facebookresearch/denoiser`, NISQA weights, TorchAudio SQUIM *Subjective*
weights, XTTS-v2, F5-TTS weights, Llasa, SeamlessM4T, Aya, InkubaLM. Sources are in the tables.

### A. Audio preparation

Our takes are single-speaker, 48 kHz 16-bit mono, 1–4 s, from a USB microphone in a home room.
`dataset.py` already does signal checks (clipping, SNR, level), trimming and RMS levelling with the
standard library. The question is what to add.

**A1. Noise and reverb removal**

| Tool | Licence (code / weights) | URL | Fit for Nandi | Verdict |
| --- | --- | --- | --- | --- |
| DeepFilterNet | MIT or Apache-2.0: "all code and model weights … dual-licensed" | https://github.com/Rikorose/DeepFilterNet | Language-independent mask-based enhancer | **Chosen, only for clips that fail the gate**; the raw take is kept |
| noisereduce (spectral gating) | MIT; no weights | https://github.com/timsainb/noisereduce | Language-independent | Runner-up for steady room hum, mild settings |
| Resemble Enhance | MIT / MIT (HF tag) | https://github.com/resemble-ai/resemble-enhance | Language-independent | `--denoise_only` at most; the full enhancer regenerates audio (timbre risk) |
| VoiceFixer | MIT / weights not verified | https://github.com/haoheliu/voicefixer | Re-synthesises through a neural vocoder | Avoid for TTS data |
| facebookresearch/denoiser | CC BY-NC 4.0 | https://github.com/facebookresearch/denoiser | — | **Excluded (NC)** |

Why "as little as possible": enhancement can remove speaker information that a TTS model then fails
to learn (https://arxiv.org/pdf/2005.12531); generative enhancers can lower speaker similarity
(https://arxiv.org/html/2505.19476v2); a 2025 study of TTS data pipelines reports the same trade-off
(https://arxiv.org/abs/2510.03111). The better fix is upstream: a soft-furnished room and a close
microphone, which the studio QC already nudges toward.

**A2. Loudness normalisation**

| Tool | Licence | URL | Fit | Verdict |
| --- | --- | --- | --- | --- |
| Our RMS rule (`dataset.py`: speech RMS −20 dBFS, peak ≤ −1 dBFS) | ours | `research/voices/tamka_voices/dataset.py` | Any language | **Keep** as the applied rule |
| pyloudnorm (ITU-R BS.1770-4) | MIT | https://github.com/csteinmetz1/pyloudnorm | Any language | **Chosen to measure and log** LUFS per clip |
| ffmpeg `loudnorm` (EBU R128) | LGPL-2.1+ (GPL if GPL parts are enabled) | https://ffmpeg.org/legal.html | Any language; upsamples to 192 kHz in dynamic mode | Runner-up; two-pass `linear=true` only |

No primary source sets a standard loudness for TTS datasets; pipelines use, for example, −23 LUFS
(https://arxiv.org/pdf/2510.19414) or RMS −20 dBFS (https://arxiv.org/pdf/2603.18090). BS.1770 gates
over 400 ms blocks, and how stable it is on 1-second words is not verified, so RMS on detected speech
stays the rule.

**A3. Silence trimming and voice activity detection**

| Tool | Licence (code / weights) | URL | Fit for Nandi | Verdict |
| --- | --- | --- | --- | --- |
| Silero VAD | MIT / MIT (the LICENSE file; one stale README badge says NC) | https://github.com/snakers4/silero-vad | Trained on corpora covering "over 6000 languages"; 8/16 kHz, so detect on a resampled copy and cut the 48 kHz original | **Chosen** |
| py-webrtcvad | MIT (+ BSD WebRTC) / no weights | https://github.com/wiseman/py-webrtcvad | Language-independent, cruder | Runner-up |
| Our energy VAD (`studio/qc.py`) | ours | `research/voices/tamka_voices/studio/qc.py` | Works today | Keep as the fallback and for the browser |
| pyannote segmentation-3.0 | MIT, **gated** (share HF details, possible marketing email) | https://huggingface.co/pyannote/segmentation-3.0 | Built for diarisation | Not needed for one speaker |

**A4. Segmentation and forced alignment** (a language with no acoustic model)

| Tool | Licence (code / weights) | URL | Fit for Nandi | Verdict |
| --- | --- | --- | --- | --- |
| Montreal Forced Aligner, trained on our own clips with a **grapheme dictionary** (word → its letters and digraphs) | MIT / the trained model is ours | https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner, https://montreal-forced-aligner.readthedocs.io/en/latest/user_guide/workflows/train_acoustic_model.html | Docs: dictionaries "can also be generated from the orthographies of the words themselves… for languages with transparent orthographies". Exact flags not verified | **Chosen**, for sentence takes and free speech |
| Kakara's `kln_g2p.py` as the dictionary source | Apache-2.0 | https://huggingface.co/KalenjinAI/kakara | Phones instead of letters; rules "pending native-speaker review" | Runner-up |
| torchaudio `MMS_FA`, `ctc-forced-aligner` (default weights) | BSD code / **CC BY-NC 4.0 weights** | https://docs.pytorch.org/audio/stable/generated/torchaudio.pipelines.MMS_FA.html, https://huggingface.co/MahmoudAshraf/mms-300m-1130-forced-aligner | Would work via romanisation | **Excluded (NC)** |
| aeneas | AGPL-3.0 | https://github.com/readbeyond/aeneas | Needs an eSpeak voice; none for Nandi | Avoid |

For 1–4 s single-word takes, VAD trimming *is* the segmentation. Alignment matters for sentences and
for the long free-speech recordings of the Nandi speech eval set (docs/06 §8.2).

**A5. Automatic rejection of bad clips**

| Tool | Licence (code / weights) | URL | Fit | Verdict |
| --- | --- | --- | --- | --- |
| Signal checks already built (clipping, SNR, level, lead-in/tail, duration vs letters) | ours | `studio/qc.py`, `dataset.py` | Any language | **Keep as the first gate** |
| Brouhaha (VAD + SNR + **C50 reverberation**) | MIT repo / HF `pyannote/brouhaha` "openrail", gated | https://github.com/marianne-m/brouhaha-vad, https://huggingface.co/pyannote/brouhaha | Language-independent; C50 measures the room | **Chosen** second gate (the owner reads the OpenRAIL use restrictions first) |
| TorchAudio SQUIM Objective (STOI/PESQ/SI-SDR estimates) | BSD / **CC BY 4.0** | https://docs.pytorch.org/audio/stable/generated/torchaudio.pipelines.SQUIM_OBJECTIVE.html | Language-independent | Runner-up |
| DNSMOS | MIT code / ONNX weights licence **not verified** | https://github.com/microsoft/DNS-Challenge | Language-independent | Only after its weights licence is confirmed |
| UTMOSv2 | MIT / MIT | https://huggingface.co/sarulab-speech/UTMOSv2 | Scores synthetic speech; language bias not verified | To rank TTS output, never to approve it |
| NISQA, SQUIM Subjective | weights CC BY-NC(-SA) | https://github.com/gabrielmittag/NISQA | — | **Excluded (NC)** |

Automatic scores **flag** clips for a human listen; they never delete a take (the studio already
warns and never blocks, docs/12).

**Kiswahili and Sheng:** every tool above is language-independent, so the same chain applies; MFA
would use a Kiswahili grapheme dictionary (or Epitran `swa-Latn`, B3). Sheng needs nothing
language-specific until there is verified Sheng content.

### B. Voice (TTS): our two voices saying any word

**B1. Starting points**

- **Kakara** (approved): Kokoro-82M fine-tuned on the ANV Kalenjin data, "~290 h from 552
  speakers", in two stages (all speakers, then 5 selected voices); ONNX for CPU, voices as `.npy`
  style vectors, a rule-based `kln_g2p.py` and English-loanword handling
  (https://huggingface.co/KalenjinAI/kakara). Its male voice passed 4 of 5 Nandi words in the owner's
  test (docs/12).
- **Its recipe**, `semidark/kikiri-tts` (Apache-2.0): data prep → Stage 1 `train_first.py` →
  Stage 2 `train_second.py` (adversarial joint training) → voicepack extraction; 24 kHz mono clips
  of 2–30 s; a CUDA GPU with ≥ 10 GB (batch 4 fits in 12 GB)
  (https://github.com/semidark/kikiri-tts/blob/main/docs/TRAINING_GUIDE.md). It "still needs"
  StyleTTS2's helper models: the JDC pitch extractor, the ASR aligner and PL-BERT.
- **Helper-model licences:** StyleTTS2 code MIT; its pre-trained models carry one condition, to
  tell listeners speech is synthetic "unless you have permission to use the voice" (our voices are
  consented, and Tamka labels synthetic audio anyway). The ASR aligner was trained on English,
  Japanese and Chinese and "works for most other languages"; JDC pitch is language-independent;
  **PL-BERT is English-only and "probably works poorly" for other languages**
  (https://github.com/yl4579/StyleTTS2). PL-BERT repo: MIT (https://github.com/yl4579/PL-BERT); a
  multilingual PL-BERT exists, MIT, 14 languages
  (https://huggingface.co/papercup-ai/multilingual-pl-bert; Swahili included: not verified).
  Licences on the checkpoint files themselves: not verified.
- **Kokoro-82M** (Apache-2.0) has **no official training code**: the repo is "an inference
  library" and its author points to StyleTTS2 (https://github.com/hexgrad/kokoro,
  https://huggingface.co/hexgrad/Kokoro-82M/discussions/7).
- **Sauti TTS** (approved) is Kiswahili-trained and **cannot say single words** (2 of 23 in the
  owner's test, docs/12); its training clips were 4–9 s sentences (https://huggingface.co/msingiai/dia).
  Tamka's Nandi lessons are mostly single words.

**B2. Text normalisation**

- Nandi: the studio and the dataset already refuse digits (numbers are written as words) and enforce
  NFC. What remains is mechanical: apostrophes (`ng'` stays one unit; `kln_g2p` matches digraphs
  longest-first: `ng'`→ŋ, `ny`→ɲ, `ch`→ʧ, `sh`→ʃ;
  https://huggingface.co/KalenjinAI/kakara/blob/main/kln_g2p.py), casing, and punctuation kept for
  prosody. Any rule that changes a Nandi word is a **native-speaker decision** (CLAUDE.md).
- Kiswahili: no open, commercial Swahili normaliser was found; NVIDIA NeMo text processing
  (Apache-2.0) has no Swahili
  (https://github.com/NVIDIA/NeMo-text-processing/tree/main/nemo_text_processing/text_normalization);
  others not verified. Keep refusing digits; any expansion rules are written with a Kiswahili reviewer.

**B3. Grapheme-to-phoneme without a phonemiser**

| Option | Licence | URL | Fit for Nandi | Verdict |
| --- | --- | --- | --- | --- |
| Kakara's `kln_g2p.py` (rules: doubled vowel → long vowel, digraphs, loanwords read as English; **tone and ATR not modelled**; "rules pending native-speaker review") | Apache-2.0 | https://huggingface.co/KalenjinAI/kakara/blob/main/kln_g2p.py | Kakara was trained with it, so a speaker adaptation must keep it | **Chosen**; the Nandi lead reviews the rule table (no Nandi text is written by a tool) |
| Plain character input (VITS-style) | MIT (VITS repo, not re-verified) | https://github.com/jaywalnut310/vits | Works only for a from-scratch model, which throws away Kakara's 290 h | Runner-up only if we train from scratch |
| Epitran | MIT | https://github.com/dmort27/epitran | Has `swa-Latn`; **no Kalenjin/Nandi** | Kiswahili only |
| espeak-ng / phonemizer | **GPL-3.0** | https://github.com/espeak-ng/espeak-ng/blob/master/docs/languages.md, https://github.com/bootphon/phonemizer | Swahili yes, Nandi no | Avoid (copyleft; no Nandi) |

**Tone and vowel length.** Nandi has lexical and grammatical tone (tonal case marking) and a ±ATR
contrast on all five vowels (Creider & Creider, *A Grammar of Nandi*, 1989, as summarised at
https://pressbooks.openedmb.ca/wordandsentencestructures/chapter/sample-language-profile/ and
https://web-archive.southampton.ac.uk/cogprints.org/2174/5/wll2.pdf; the grammar itself was not
read). The practical orthography marks **length** (doubled vowels) but **not tone or ATR**
(https://blogs.ed.ac.uk/nilotic/wp-content/uploads/sites/3585/2021/05/Jerono.pdf; secondary, not
verified against a primary source). So:
1. Length is in the text and in `kln_g2p`; a model can learn it.
2. Tone and ATR are not in the text; the model guesses them from context and from what it heard.
   Words said in isolation are where it fails (as "Saisere" did in all three Kakara voices).
3. Mitigations that invent nothing: (a) the owner and his wife record **every taught word** as a
   native clip (native always wins, already the rule; R-11 imports them); (b) a "tone check"
   listening list of word pairs the Nandi lead chooses; (c) optionally a reviewer-only pronunciation
   note per lexeme (owner decision 9). No tool generates tone marks.

**B4. How much audio**

- Same-language speaker adaptation needs little: StyleTTS2's fine-tuning recipe adapts a
  multi-speaker model to a new voice with "about 1 h" (~1k LJSpeech clips), slightly worse than a
  24 h model (https://github.com/yl4579/StyleTTS2); AdaSpeech adapts with ~20 sentences
  (https://arxiv.org/abs/2103.00993); Lux & Vu report "30 minutes" for an unseen language with
  articulatory input (https://arxiv.org/abs/2203.03191). Kikiri-tts's German reference voices used
  627 and 455 clips per speaker (minutes not stated; about 0.5–1.5 h, not verified).
- Kakara already knows Kalenjin, so ours is **same-language speaker adaptation**: **≥ 20 min per
  speaker to try, 60 min to ship**, matching the existing dataset gate. Today: ~2 min of speech, one
  speaker.
- The mix matters as much as the minutes: sentences of 6–15 words carry prosody; single words give
  citation forms. Sentences are written by the Nandi lead or taken from verified content, never
  generated.

**B5. Adapt Kakara, adapt Sauti, or train the Kokoro recipe ourselves**

| Option | Licences | Fit for Nandi with ~1 h each from 2 speakers | Verdict |
| --- | --- | --- | --- |
| **Kakara speaker adaptation** via kikiri-tts Stage 2, starting from `kakara.pth`, adding 1–2 voices | Apache-2.0 (model, recipe); helper weights MIT / StyleTTS2 terms (to confirm); ANV data CC BY 4.0 | Best: Kalenjin learned from 290 h; 82M parameters, CPU inference, the same runtime the product already uses (`tamka_ml.tts.kakara`) | **Chosen** (needs approval of the helper weights and a `kakara.pth` pin) |
| Sauti TTS + LoRA (built: `configs/finetune.kln-nandi.yaml`) | CC BY 4.0 + Apache-2.0 + DAC MIT (all approved) | A Kiswahili base learning a new language from 1 h; known single-word failure; 1.6B, needs a GPU to serve | Runner-up; cheap to try because it is built |
| Train the Kokoro/StyleTTS2 recipe from scratch on our ~2 h | as above | Far too little data for a new language; throws away the 290 h | No |
| Matcha-TTS / VITS from scratch | MIT | Same data problem | No |
| Piper (now GPL-3.0), XTTS-v2 (CPML, NC), F5-TTS (NC weights), Parler-TTS (English-only base) | https://github.com/OHF-Voice/piper1-gpl, https://huggingface.co/coqui/XTTS-v2/blob/main/LICENSE.txt, https://huggingface.co/SWivid/F5-TTS, https://github.com/huggingface/parler-tts | — | No |

Kiswahili lessons are native-only (owner, 2026-11-24), so an own Kiswahili voice is lower priority.
If wanted, the cheapest test is the built Sauti LoRA on **sentences only** (its weakness is single
words). Sheng: nothing until verified Sheng content exists.

### C. Speech recognition

**Models that already exist** (all trained on the gated AfriVoices-KE Kalenjin data):

| Model | Licence (card) | URL | Reported (by the authors) | Commercially usable? |
| --- | --- | --- | --- | --- |
| `Tonykip/whisper-kalenjin-v3-turbo` (LoRA r16 merged, 2 epochs, 1× A100-40GB) | MIT | https://huggingface.co/Tonykip/whisper-kalenjin-v3-turbo | Unscripted dev-test n=198: WER 65.6%, CER 21.1%; **Nandi n=42: WER 66.1%, CER 20.2%** (Kipsigis about the same) | Licence yes; data terms to confirm |
| `Rekody/whisper-large-v3-turbo-kalenjin` | MIT; data "separately licensed (CC-BY-4.0)" | https://huggingface.co/Rekody/whisper-large-v3-turbo-kalenjin | CER 0.196 (0.163 normalised) on 198 scripted clips, "pending native-speaker validation" | Same |
| `Sunbird/asr-whisper-51-african-languages` | Apache-2.0, gated | https://huggingface.co/Sunbird/asr-whisper-51-african-languages | Kalenjin 145.7 h of training data; WER 0.495 / CER 0.109 in-domain | Licence yes; dataset terms apply |
| `RareElf/kalenjin-asr` (XLS-R-300m CTC) | Apache-2.0 | https://huggingface.co/RareElf/kalenjin-asr | WER 61.8%, CER 20.1% with KenLM | Yes |
| `microsoft/paza-whisper-large-v3-turbo` | MIT, but "We do not recommend using this model in commercial or real-world applications without further testing" | https://huggingface.co/microsoft/paza-whisper-large-v3-turbo | Numbers only in figures | Not for product use |
| `msingiai/sauti-asr` | "other", no text | — | — | **Blocked** (docs/06) |

**Data.** AfriVoices-KE Kalenjin: 521 h (122 scripted, 399 unscripted), 730 speakers, dialect labels
Kipsigis 56.7% / Nandi 43.3%, CC BY 4.0 per the paper, gated on Hugging Face with a request form
and an ethics disclaimer; the gate text, and whether it restricts commercial use, were not visible
to us (https://arxiv.org/html/2604.08448, https://huggingface.co/datasets/Anv-ke/Kalenjin). Common
Voice Kalenjin: 42 h validated, 41 speakers; CC0 likely, current Mozilla Data Collective terms not
verified (https://datacollective.mozillafoundation.org/datasets/cmj8u3pbg00dlnxxbrtgsa4gs). FLEURS
has no Kalenjin (https://huggingface.co/datasets/google/fleurs/blob/main/README.md). WAXAL has no
Kalenjin and is CC BY-SA 4.0 for most providers (https://huggingface.co/datasets/google/WaxalNLP);
docs/06 lists it as CC BY 4.0, to correct before it is used.

**Continued pre-training vs direct Whisper fine-tuning**

| | Continued self-supervised pre-training, then CTC fine-tune | Direct Whisper (LoRA/DoRA) fine-tune |
| --- | --- | --- |
| Base (licence) | `facebook/w2v-bert-2.0` (MIT, https://huggingface.co/facebook/w2v-bert-2.0) or XLS-R 300m (Apache-2.0, https://huggingface.co/facebook/wav2vec2-xls-r-300m) | `openai/whisper-large-v3-turbo` (MIT, https://huggingface.co/openai/whisper-large-v3-turbo), or warm-start from the MIT Kalenjin fine-tunes above |
| Data | Unlabelled in-language audio (hundreds of hours: AfriVoices' 399 h unscripted) plus some labelled hours | Labelled audio with transcripts (AfriVoices 122 h scripted, plus unscripted) |
| Evidence | +1 to +8 WER points with 1,000 h unlabelled and 36–150 h labelled (https://arxiv.org/abs/2207.00659); Ainu with 234 h unlabelled: WER 37.3 → 29.8 at 9.7 h labelled, on 4 GPUs for 5 weeks (https://arxiv.org/abs/2301.07295) | On AfriVoices Kalenjin, Whisper-large-v3 WER 112 → 82 → 66 → **56.7** at 0 / 1 / 10 / 70 labelled hours, ahead of XLS-R (63.9) at 70 h (https://arxiv.org/html/2607.04814v2); LoRA ≈ full fine-tuning at 10 h on Hausa/Yoruba/Igbo (https://aclanthology.org/2026.africanlp-main.19) |
| Cost | Weeks of GPU time: far beyond $24 | Hours on one GPU per run (the Tonykip run's time is not stated) |
| Verdict | Not now: it pays off when labelled data is under ~10 h, and labelled Kalenjin exists | **Chosen**: first *evaluate* the existing MIT models on our speakers; fine-tune only if they fail |

What ASR is for in Tamka, in order: (1) an intelligibility **hint** for synthetic Nandi clips, to sort
them for listening, never to approve them (docs/12 showed CER is not quality); (2) later, learner
speaking practice (docs/06 §6). Kiswahili: Whisper large-v3 is approved and works on sentences
(docs/12); Common Voice Swahili and FLEURS `sw_ke` can serve as eval data. Sheng: no recogniser
until there is verified Sheng content and test audio.

### D. Text

**D1. Building a clean Nandi corpus**

| Source | Licence | URL | Nandi relevance | Verdict |
| --- | --- | --- | --- | --- |
| USIU-Africa / Lacuna Kalenjin–Kiswahili corpus (Zenodo 13355021) | CC BY 4.0 | https://zenodo.org/records/13355021, https://arxiv.org/html/2501.11003v1 | ~30k pairs of made-up or public-domain sentences checked by leads; **no dialect labels** | Use (registered, eval only today); training use is owner decision 5 |
| `thinkKenya/kenyan-low-resource-language-data` | CC BY 4.0, gated | https://huggingface.co/datasets/thinkKenya/kenyan-low-resource-language-data | `kln_swa` 28,101 + 7,026 pairs; very likely the same corpus | Not a second source; dedup against Zenodo |
| MADLAD-400 `niq` | Card says CC BY 4.0, metadata ODC-BY (they conflict) | https://huggingface.co/datasets/allenai/MADLAD-400 | 226 clean documents, ~4.2k sentences labelled **Nandi** | Small web text; needs LID and native spot checks |
| Wikimedia Incubator `Wp/niq` | CC BY-SA 4.0 | https://incubator.wikimedia.org/wiki/Wp/niq | Test wiki (there is no live Kalenjin Wikipedia) | Optional; ShareAlike |
| GlotCC-V1 | CC0 | https://huggingface.co/datasets/cis-lmu/GlotCC-V1 | Only a tiny Kipsigis (`sgc`) file | Low value |
| Kalenjin Bible editions | Bible Society of Kenya © | https://www.bible.com/versions/1586 | Mixed dialects | **Excluded** without written permission |
| Hollis 1909 (in `content/`) | Public domain (docs/06) | — | Nandi, 1909 spellings | In use, review-gated |
| Owner- and reviewer-written | Project licence | — | Nandi by definition | The gold standard |

**D2. Spelling normalisation to our own standard.** Planned in docs/06 §8.1 (`kln_normalize.py`).
The rules come from the Nandi lead, not from a tool: for example Hollis's 1909 spellings against
modern ones (docs/06 keeps them as written until the lead modernises them). The code only applies a
reviewed rule table, reports every change, and evals are scored raw and normalised.

**D3. Dialect filtering (Nandi vs Kipsigis).** ISO 639-3: Kalenjin macrolanguage `kln`; Nandi `niq`;
Kipsigis `sgc` (https://iso639-3.sil.org/code/kln).

| Tool | Licence | URL | Coverage | Verdict |
| --- | --- | --- | --- | --- |
| GlotLID v4 | Apache-2.0 (+ notices) | https://github.com/cisnlp/GlotLID, https://raw.githubusercontent.com/cisnlp/GlotLID/main/languages-v4.md | Separate `niq_Latn` (29,919 training sentences) and `sgc_Latn` (7,584) labels, ~0.99 in-domain | **Chosen** first pass; validated on our own labelled lines |
| Character n-gram logistic regression (scikit-learn) | BSD-3 | https://scikit-learn.org | Trained on reviewer-labelled lines (docs/06 §8.1: 500 pairs) | **Chosen** second pass; its accuracy is reported |
| OpenLID | GPL-3.0; no `kln`/`niq`/`sgc` | https://github.com/laurieburchell/open-lid-dataset | — | No |
| fastText lid.176 | CC BY-SA 3.0; no Kalenjin | https://fasttext.cc/docs/en/language-identification.html | — | No |

No primary list of Nandi–Kipsigis spelling or vocabulary differences was found online (not verified);
the primary sources are Toweett 1979, Creider & Creider 1989 and van Otterloo 1979 (SIL), none read.
The reviewer-labelled sample is the ground truth.

**D4. Deduplication and cleaning:** exact dedup after NFC + casefold + punctuation stripping (the eval
harness's tokenizer); near-duplicates with MinHash (datasketch, MIT,
https://raw.githubusercontent.com/ekzhu/datasketch/master/LICENSE, or text-dedup, Apache-2.0,
https://github.com/ChenghaoMou/text-dedup); mojibake repair with ftfy (Apache-2.0,
https://raw.githubusercontent.com/rspeer/python-ftfy/main/LICENSE.txt); and **dedup against every
eval set** (the dataset builder already refuses eval lines for audio; the same rule applies to text).

**D5. Fine-tune a translation or language model, or keep grounded generation?**

- Evidence: on MTOB (Kalamang from one book), most of the gain comes from the book's **parallel
  sentences**, and fine-tuning NLLB on them came within 0.2 chrF++ of Gemini with the whole book in
  context (https://arxiv.org/abs/2409.19151; MTOB: https://arxiv.org/abs/2309.16575). Dictionary
  hints in prompts help (https://arxiv.org/abs/2302.07856, https://aclanthology.org/2024.emnlp-main.55/),
  but retrieval-augmented prompting fell from BLEU 21.2 in-domain to 4.4 on a native-speaker test set
  for Mambai (https://arxiv.org/abs/2404.04809). Our numbers agree: Haiku with retrieval scores chrF++
  13.6 on the public Kalenjin set and knows 0 of 5 Nandi words.
- Commercial candidates: **`google/madlad400-3b-mt`, Apache-2.0, lists `niq` (Nandi)**, but its
  pre-training saw only ~4k clean Nandi sentences (https://huggingface.co/google/madlad400-3b-mt and
  the dataset card above), so zero-shot quality is probably poor (not verified). ByT5 (Apache-2.0,
  https://huggingface.co/google/byt5-small) is a fine-tuning base. Gemma 4 is Apache-2.0
  (https://opensource.googleblog.com/2026/03/gemma-4-expanding-the-gemmaverse-with-apache-20.html);
  Qwen3 is Apache-2.0 (https://huggingface.co/Qwen/Qwen3-8B); Llama has naming and attribution
  obligations (https://huggingface.co/meta-llama/Llama-3.1-8B/blob/main/LICENSE). Excluded (NC):
  NLLB, SeamlessM4T (https://huggingface.co/facebook/seamless-m4t-v2-large), Aya
  (https://huggingface.co/CohereLabs/aya-expanse-8b), InkubaLM (https://huggingface.co/lelapa/InkubaLM-0.4B).
- **Decision: keep grounded generation with native review for anything learners see** (ADR 0002).
  A small fine-tuned MT model is used only where a *second system* is needed: the back-translation
  check and the eval baseline, replacing NLLB. An LLM fine-tune waits for ≥ 2,000 reviewed Nandi
  drafts (docs/06 §8.6).

### E. After training: evaluation, regression, versioning, approval

- **Held-out sets.** Text: the owner-written Nandi clean set (150–300 lines; template and validator
  exist; docs/06 §8.2). Speech: per speaker, the dataset's seeded test split (by line id; a line never
  moves), plus a fixed **TTS rating set** of 50 sentences and every verified course word. Nothing in
  an eval set is trained on (the builder enforces it).
- **Metrics.** CER/WER with jiwer (Apache-2.0, https://raw.githubusercontent.com/jitsi/jiwer/master/LICENSE)
  and chrF++ with sacrebleu (Apache-2.0), with bootstrap 95% CIs (the harness already does this), raw
  and normalised. For TTS, ASR CER is a **hint only** (docs/12).
- **Blind listening tests with native speakers.** Standards: ITU-T P.800 ACR/MOS
  (https://www.itu.int/rec/T-REC-P.800-199608-I) and ITU-R BS.1534 MUSHRA
  (https://www.itu.int/rec/R-REC-BS.1534); for TTS only "MUSHRA-like", and report the listener count,
  samples per system, ratings per sample, scale labels and instructions
  (https://arxiv.org/abs/2503.03250, https://www.isca-archive.org/ssw_2023/kirkland23_ssw.html). MOS
  needs **more than 30 listeners** for a stable significance level
  (https://www.isca-archive.org/interspeech_2015/wester15c_interspeech.html). Tamka's practical
  version: (1) the speaker's own A/B page, "which one is your real recording?" (built,
  `eval_voice.py`); (2) "sounds right?" from every Nandi reviewer (the desk already stores
  `audio_ratings`), reported with n and a Wilson interval; (3) a published MOS only once ≥ 30 native
  listeners take part.
- **Speaker similarity** (optional, eval only, needs approval): SpeechBrain ECAPA (Apache-2.0,
  https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb; VoxCeleb data terms unclear) or WavLM-SV
  (CC BY-SA 3.0, https://huggingface.co/microsoft/wavlm-base-plus-sv).
- **Regression checks.** Every new voice version renders the same fixed set; it ships only if its
  "sounds right" rate on the same clips is not lower than the current version's, and no word that was
  approved before regresses without a reviewer hearing it.
- **Versioning.** Keep the repo's pattern: a lock file with revision and sha256 of every file
  (`models.lock`, `kakara.lock.json`), a data card with every clip's sha256 (`dataset.py`), a model
  card (`research/voices/model-card-template.md`), the run's config and metrics. DVC (Apache-2.0,
  https://github.com/iterative/dvc) and MLflow (Apache-2.0, https://github.com/mlflow/mlflow) are
  options; local files are enough at this scale (owner decision 13). **Voice weights are never pushed
  to Hugging Face or anywhere public, private repos included.**
- **Approval before learners hear it.** The six gates in
  [docs/12 → Gates](12-OWN-VOICES.md#gates-a-trained-voice-is-research-until-all-of-these-hold); then,
  per clip, a reviewer's "Sounds right", the "Synthetic voice" label, and native recordings always win.

---

## Phase 3: the plan

### The pipeline

```mermaid
flowchart LR
  subgraph RAW["Raw data"]
    S["Studio takes: owner + wife<br/>48 kHz WAV, consent.json"]
    C["Verified content + owner sentences<br/>content/, studio scripts"]
    P["Public corpora<br/>USIU kln-sw (CC BY 4.0), AfriVoices-KE (gated)"]
  end
  subgraph CLEAN["Cleaning"]
    A1["Audio: signal QC, Silero VAD trim,<br/>RMS level + LUFS log, Brouhaha SNR/C50 flag,<br/>DeepFilterNet only on flagged clips"]
    T1["Text: NFC, lead's spelling rules,<br/>GlotLID niq/sgc + n-gram classifier,<br/>dedup incl. against eval sets"]
  end
  subgraph PRE["Pre-training (reused, not ours)"]
    B1["Kakara: 290 h Kalenjin"]
    B2["Whisper turbo Kalenjin fine-tunes (MIT)"]
    B3["MADLAD-400-3B-MT (has niq)"]
  end
  subgraph FT["Training / fine-tuning"]
    F1["Kakara speaker adaptation<br/>2 voices, kikiri-tts stage 2"]
    F2["Whisper LoRA, only if baselines fail"]
    F3["MADLAD LoRA sw-niq<br/>2nd system for checks + evals"]
  end
  subgraph EVAL["Evaluation"]
    E1["Held-out lines per speaker, clean Nandi set,<br/>ASR CER as a hint, chrF++ with CIs"]
    E2["Blind A/B + native 'sounds right?'<br/>regression set vs current version"]
  end
  subgraph REL["Release"]
    R1["docs/12 gates 1-6, lock file + model card,<br/>per-clip reviewer check, 'Synthetic voice' label,<br/>weights private, native always wins"]
  end
  S --> A1
  C --> T1
  P --> T1
  P --> B2
  A1 --> F1
  B1 --> F1
  B2 --> F2
  T1 --> F3
  B3 --> F3
  F1 --> E1
  F2 --> E1
  F3 --> E1
  E1 --> E2
  E2 --> R1
```

"Pre-training" here means **reusing** models that others pre-trained under commercial licences. We
do no pre-training of our own: continued pre-training costs weeks of GPU (C above), and the budget
is $24.15.

### Stage by stage

GPU prices: the RTX 4090 at **$0.89/h** is from our own Runpod bill (docs/12 → Step 4). Hours are
**estimates, not verified**, until a run measures them; every run goes through the existing budget
guard (`research/voices/budget.json`), which refuses anything over what is left.

| Stage | Chosen approach | Runner-up | Why | Data needed | GPU hours and cost (estimate) | How we know it worked |
| --- | --- | --- | --- | --- | --- | --- |
| 1. Recording | Owner + wife record Nandi in the studio: every taught word, plus sentences the Nandi lead writes (6–15 words) | Words only | Sentences carry prosody; words give citation forms; both voices widen the product | ≥ 20 min each to try, 60 min to ship (today ~2 min of speech) | $0 | `dataset build` passes its 20-min gate; data card coverage of course letters and words |
| 2. Audio cleaning | Keep `dataset.py` rules; add Silero VAD trimming and pyloudnorm LUFS logging; Brouhaha SNR/C50 flags; DeepFilterNet only on flagged clips, raw kept | noisereduce; our energy VAD | Least processing that removes silence and level differences without touching timbre (A1) | The takes | $0 on the Mac (Silero/pyloudnorm on CPU; Intel-Mac wheels not verified); Brouhaha on the next pod, ~0.1 h ≈ $0.10 | Rejected-take list explains every exclusion; the owner agrees with a 20-clip spot check of flags |
| 3. Text cleaning | NFC; the lead's spelling rule table (`kln_normalize`); GlotLID `niq`/`sgc` + a char n-gram classifier trained on 500 reviewer-labelled lines; exact + MinHash dedup; dedup against eval sets | GlotLID alone | Corpora have no dialect labels (D1); docs/06 §8.1 already planned it | USIU corpus; 500 labelled lines (a reviewer, ~2 h) | $0 (CPU) | Classifier accuracy on a held-out labelled slice, reported; zero overlap with eval sets |
| 4. Pre-trained bases | Kakara (TTS), the MIT Kalenjin Whisper fine-tunes (ASR), MADLAD-400-3B-MT (MT) | Sauti TTS; Sunbird ASR; ByT5 | Best commercial starting points for Nandi (B, C, D5) | none | Baseline pod: ~1.5 h ≈ **$1.35** (Whisper CER on the 107 owner takes and Kakara drafts; MADLAD zero-shot on the 200-line public set; Brouhaha) | Numbers on record before any fine-tune |
| 5a. TTS fine-tune | Kakara speaker adaptation (kikiri-tts Stage 2) per voice; `kln_g2p` unchanged; 24 kHz | Sauti TTS LoRA (built) | Same-language adaptation from 290 h beats a new language from 1 h (B5) | 20 min (smoke), 60 min (release) per voice | Smoke on 20 min: ~2 h ≈ $1.80; two full voices: ~3–5 h each ≈ $2.70–4.50 each | A/B: the speaker can't reliably tell synth from real; "sounds right" rate at least the stock Kakara male's on the same words, n reported |
| 5b. ASR | Evaluate the MIT Kalenjin models; LoRA on AfriVoices **only if** CER on our speakers is far worse than their reported ~20% | w2v-BERT 2.0 CTC; continued pre-training (not now) | Labelled Kalenjin exists; continued pre-training costs weeks (C) | AfriVoices access (decision 4) | Baseline included in stage 4; a fine-tune is ~6–12 A100-hours (not verified), **outside the current budget** | CER on the Nandi speech set with CI; better than the baseline by more than the CI (docs/06 §8.3 rule) |
| 5c. MT (second system) | LoRA on MADLAD-400-3B-MT, sw↔niq, on the dialect-tagged USIU pairs | ByT5 fine-tune; keep NLLB (NC: no) | Replaces NC NLLB in the back-translation check and the eval baseline; fine-tuned small MT ≈ long-context LLM (D5) | ~30k pairs (decision 5), Nandi-weighted | ~2–4 h ≈ $1.80–3.60 | chrF++ on the owner's clean Nandi set beats `llm-fewshot-rag` and zero-shot MADLAD by more than the CI; back-translation calibration improves |
| 5d. Generation | **No fine-tune.** Grounded drafting with Claude + verified lexicon + native review stays | SFT+DPO after ≥ 2,000 reviewed drafts | ADR 0002; the probe shows LLMs don't know Nandi | Reviewed drafts | $0 GPU (API costs as today, capped) | Calibration report becomes "measured" (≥ 50 reviewed drafts) |
| 6. Evaluation | Held-out lines, clean set, fixed TTS rating set; blind A/B; reviewer "sounds right"; regression vs current version | MOS with ≥ 30 listeners (later) | E above | Clean set (150 lines by the lead); 50-sentence rating set | Rendering on the training pod, included above | Every release has an eval record with n and CIs |
| 7. Release | docs/12 gates 1–6; lock file with hashes; model card; weights private; moved into `ml/` as a normal task; per-clip reviewer check | — | Native review is the gate | — | $0 | Gates ticked in the PR; `/quality` shows the voice's rating with n |

**Budget:** baselines ~$1.35 + TTS smoke ~$1.80 + two voices ~$5.40–9 + MT ~$1.80–3.60 ≈ **$10–16 of
the $24.15 left**, leaving a reserve for re-runs. An ASR fine-tune needs a separate budget decision.
Kiswahili and Sheng add nothing in these six weeks (native-only Kiswahili; no Sheng content).

### Risks and unknowns

| # | Risk or unknown | Cheapest experiment that settles it | Cost |
| --- | --- | --- | --- |
| 1 | StyleTTS2 helper weights (ASR aligner, JDC, PL-BERT) or `kakara.pth` carry a licence we can't accept | Read each LICENSE / checkpoint statement and the kikiri-tts config; register rows `pending_owner` | $0, 1 h |
| 2 | PL-BERT is English-only, so Stage 2 may need it swapped or frozen | Read kikiri-tts's config for how Kakara handled PL-BERT; the 20-min smoke run shows it | $0 / within the smoke run |
| 3 | Speaker adaptation on 20–60 min doesn't sound like the speaker, or sounds Kipsigis | 20-min smoke run on the owner's voice, then the A/B page | ~$1.80 |
| 4 | Tone and ATR errors on isolated words (orthography doesn't mark them) | The lead picks 20 word pairs; compare stock Kakara and the adapted voice in a listening test | $0 (rendering on the smoke pod) |
| 5 | AfriVoices' gate terms restrict commercial use, which may also taint the MIT Kalenjin models trained on it (and Kakara, trained on ANV data) | Submit the access request and read the terms; ask KalenjinAI and the ANV team in writing | $0 |
| 6 | Kalenjin Whisper CER on our two speakers is much worse than the reported ~20% | Run Tonykip/Rekody on the 107 owner takes (known text) | ≤ $0.50 (baseline pod) |
| 7 | MADLAD's Nandi is too weak (~4k pre-training sentences) to be a useful second system | Zero-shot on the 200-line public set, compared with `llm-fewshot-rag` 13.6 chrF++ | ≤ $0.50 (baseline pod) |
| 8 | GlotLID `niq` vs `sgc` fails out of its religious-text domain | Run it on 200 reviewer-labelled lines | $0, CPU |
| 9 | The home room's reverb leaks into the voice | Brouhaha C50 on existing takes; record 2 min in two room positions and compare | ≤ $0.10 |
| 10 | Not enough recording time (2 × 60 min of clean speech is ~4–6 h of sessions each) | Track minutes per week in `studio report`; ship words first, sentences after | $0 |
| 11 | Voice weights leak (a pod volume, a backup, a public repo) | Weights only in git-ignored folders; pod deleted after copy-back (RUNPOD.md step 8); no HF upload | $0 |
| 12 | Eval contamination (eval lines in training) | Already refused by `dataset.py`; add the same check to text training data | $0 |
| 13 | Intel Mac can't run some CPU tools (old torch, wheels) | Dry-install each in a throwaway venv (`uv pip install --dry-run`) | $0 |
| 14 | A consent change (either speaker withdraws) | `studio --delete-speaker` already deletes recordings and trained voices; keep it in the runbook | $0 |

### Six-week sequence

From Monday 2026-11-30. Each task is small, has a cost cap, and ends with something to look at.

| Week | Task | Cost cap | Done when |
| --- | --- | --- | --- |
| 1 | **T1. Licence pack + plumbing ($0, Mac).** Read and record licences for the StyleTTS2 helper weights, `kakara.pth`, the MIT Kalenjin Whisper models, MADLAD-3B-MT, Silero VAD, pyloudnorm, DeepFilterNet, Brouhaha, GlotLID; add `pending_owner` rows to `models.lock` and docs/06. Request AfriVoices access to read its terms. Fix the "Docs vs code" list above | **$0** | Owner approves or rejects each row (decisions 1–7) |
| 1 | T2. Studio: a trailing-silence nudge (70 of 107 Nandi takes have `no_tail`); the wife's speaker id and consent; the lead's first 100 sentences in `10-owner-*.tsv` | $0 | Both speakers recording |
| 2 | T3. Audio prep v2 in `dataset.py`: Silero VAD trim, LUFS logging, flags for denoising; tests on synthetic audio | $0 | CI "Research" green; data card shows the new fields |
| 2 | T4. Baseline pod: Kalenjin Whisper CER on the 107 owner takes and the Kakara drafts; MADLAD zero-shot sw→niq on the public set; Brouhaha on all takes | $2 | Results committed (`evals/results/`, research notes) |
| 3 | T5. Kakara speaker-adaptation smoke on 20 min of the owner's Nandi; A/B page; tone-pair list | $3 | The owner has listened; ratings committed |
| 3 | T6. The lead writes the 150-line clean Nandi set (template exists) | $0 | `clean_set check` passes; first run |
| 4 | T7. Text cleaning: `kln_normalize` from the lead's rule table; GlotLID + n-gram classifier on the USIU corpus; 500 labelled lines; dedup | $0 | Accuracy report; cleaned corpus card |
| 4–5 | T8. Recording continues to 60 min per speaker | $0 | `dataset build` ≥ 60 min each |
| 5 | T9. Two full Kakara voice adaptations; listening test with Nandi reviewers; regression set | $10 | Gates 1–2 met or a written "not yet" |
| 6 | T10. MADLAD LoRA sw↔niq (if decision 5); eval on the clean set vs `llm-fewshot-rag` | $4 | A results file; replace NLLB in the back-translation check only if it wins |
| 6 | T11. If T9 passed: the voice moves into `ml/` behind reviewer gating (gates 3–6) as a normal task | $0 | PR with the lock file and model card |

### Owner decisions

1. **Nandi voice base:** approve the Kakara speaker-adaptation path (StyleTTS2 helper weights and a
   `kakara.pth` pin, after T1's licence read), or keep Sauti TTS for Nandi (set
   `new_language_ok: true`), or both as an A/B.
2. **ASR checkers for evaluation:** approve `Tonykip/whisper-kalenjin-v3-turbo` and
   `Rekody/whisper-large-v3-turbo-kalenjin` (both MIT) for research evaluation only.
3. **NLLB replacement candidate:** approve `google/madlad400-3b-mt` (Apache-2.0, lists Nandi `niq`)
   for evaluation, and, if it wins, for the generator's back-translation check.
4. **AfriVoices-KE:** request access and read its terms (new dataset; also decides how far we can
   rely on models trained on it, Kakara included).
5. **USIU corpus for training:** today it is eval-only; allow fine-tuning on it (CC BY 4.0, with
   attribution), deduplicated against the public held-out set.
6. **Audio tools:** approve Silero VAD (MIT), pyloudnorm (MIT), DeepFilterNet (MIT/Apache-2.0); and
   decide on Brouhaha (OpenRAIL, gated) and SQUIM Objective (CC BY 4.0).
7. **Dialect tagging:** approve GlotLID (Apache-2.0).
8. **Recording plan:** 60 minutes each from you and your wife in Nandi; you write the sentences; she
   gives her own studio consent (including "voice in the product").
9. **Tone:** whether reviewers may add an optional pronunciation note per word (written by a native
   speaker, never generated), and which 20 word pairs form the tone check.
10. **Budget split** of the $24.15: about $2 baselines, $3 smoke, $10 two voices, $4 MT, the rest
    reserve. An ASR fine-tune needs a separate budget (estimate ~6–12 A100-hours, not verified).
11. **Kiswahili:** stays native-only (current rule), and the Sauti LoRA experiment is parked, or run
    once on sentences only after 20 minutes are recorded.
12. **Where trained voice weights live:** your Mac plus an encrypted backup; never Hugging Face,
    private or public.
13. **Tracking:** stay with local files and lock files (as now), or adopt MLflow (Apache-2.0); either
    way an ADR closes docs/06 §7.
14. **Listening panel:** who the Nandi listeners are and how many (≥ 5 reviewers for release
    decisions; ≥ 30 before any published MOS).

### Owner decisions, 2026-11-25

The owner answered all 14 the same day. The answers are quoted, followed by what each changes.
Where the plan above differs, **these answers win**. Also logged in
[DECISIONS → 2026-11-25](DECISIONS.md#2026-11-25).

| # | Owner's answer (verbatim) | What it changes |
| --- | --- | --- |
| 1 | "Both, in order: Kakara speaker adaptation first. Sauti LoRA for Nandi second, on the same 20-minute dataset, only after the Kakara smoke run is rated. Set new_language_ok: true for that one run. Combined smoke cap $5." | T5 is the Kakara smoke run. A new T5b, the Sauti LoRA Nandi smoke run on the same dataset, starts only after the Kakara run's ratings are committed, and is the only run with `new_language_ok: true` (set in that run's config and reverted after). Both smoke runs share **$5**. Before any training: decision 9 (the owner reviews the `kln_g2p` rules) and T1's licence check of the StyleTTS2 helper weights and `kakara.pth` |
| 2 | "Approved for research evaluation only: Tonykip/whisper-kalenjin-v3-turbo and Rekody/whisper-large-v3-turbo-kalenjin." | Register rows added (docs/06). They are hints only, never approval or product. Pinned in `models.lock` at their first download (T4) |
| 3 | "Approved: google/madlad400-3b-mt for evaluation; it replaces NLLB in the back-translation check only if it wins on the clean Nandi set." | Register row added. The swap waits for the clean Nandi set (T6) and a run on it (T10) |
| 4 | "AfriVoices-KE: not used and nothing waits on it. Draft the access request and a short email to KalenjinAI asking about the terms of Kakara's training data, for me to send. Record the open question in the licence register." | Stage 5b loses its AfriVoices fine-tune: ASR is evaluation-only with the two approved models. Drafts: [outreach/afrivoices-access-request.md](outreach/afrivoices-access-request.md), [outreach/kalenjinai-kakara-data-terms.md](outreach/kalenjinai-kakara-data-terms.md). The open question is in the AfriVoices-KE register row |
| 5 | "Approved: training on the USIU Kalenjin-Kiswahili corpus (CC BY 4.0, with attribution), deduplicated against every eval set. If it cannot be downloaded within a few minutes, stop and tell me." | Register row updated. The download belongs to T7 (not this docs task): if it takes more than a few minutes, the task stops and reports |
| 6 | "Approved: Silero VAD, pyloudnorm, DeepFilterNet. Brouhaha and SQUIM Objective: show me their use restrictions first." | Three register rows added. Restrictions for the other two: [licences/brouhaha-squim.md](licences/brouhaha-squim.md) (Brouhaha's GitHub copy is MIT, its Hugging Face copy is a gated "openrail" with no text; SQUIM Objective is CC BY 4.0) |
| 7 | "Approved: GlotLID." | Register row added (Apache-2.0 plus notices; no use restriction) |
| 8 | "Recording: 60 min each from me and my wife, 20 first; a corpus recording flow (another agent builds it)." | Recording target is fixed. The corpus recording flow is a separate task, not in this plan. **Built (R-13, docs/02):** `30-corpus-candidates.tsv` (3,000 GlotLID-ranked USIU lines), Record / Edit / Skip-with-label in the studio, `studio report` against 20 and 60, `studio add-speaker` for the wife's own consent |
| 9 | "Agreed: optional reviewer-written pronunciation notes; I will choose the 20 tone pairs. I also review the kln_g2p rule table before any training." | New gate before T5: the owner reviews `kln_g2p.py`'s rule table (a read-only listing of its rules for him to mark). The pronunciation-note field is a later task, written by reviewers, never generated |
| 10 | "Budget: $2 baselines, $5 smoke runs, $10 two voices, $4 MT, rest reserve." | Caps: T4 $2, T5 + T5b $5 together, T9 $10, T10 $4. Reserve about $3.15 of the $24.15 |
| 11 | "Kiswahili stays native-only. Sauti on Kiswahili sentences is parked." | No Kiswahili TTS work in these six weeks |
| 12 | "Weights and recordings stay local, never on Hugging Face. Add a documented backup step: one encrypted copy to an external drive, and tell me the exact command." | Backup step: [research/voices/README → Encrypted backup](../research/voices/README.md#encrypted-backup-of-recordings-and-voice-weights) (an `hdiutil` AES-256 sparse bundle plus `rsync -a --delete`) |
| 13 | "Both: lock files stay the source of truth; add MLflow locally for run comparison. Close docs/06 section 7 with an ADR." | [ADR 0008](adr/0008-experiment-tracking.md). docs/06 §7 now points to it. MLflow's register row added. The import task comes in week 3 |
| 14 | "I have Nandi listeners. Add a way to invite 5 reviewers to the blind listening page and report results with the number of listeners." | **Built (R-13):** `/admin/listening` on staging (bundle upload, invite links, results with n and a Wilson CI). Originally planned as T12: the blind listening page (`eval_voice.py`) gets per-listener invites for 5 Nandi reviewers. Answers are kept per listener, and `--score` reports each system's result with the number of listeners (n) and the number of ratings |

**Updated sequence**, replacing the cost caps and order above where they differ:

| Week | Task | Cap |
| --- | --- | --- |
| 1 | T1 licence pack (**done in docs, 2026-11-25**: register rows, Brouhaha/SQUIM page, outreach drafts). Left for T1: read the StyleTTS2 helper-weight and `kakara.pth` licences before T5 | $0 |
| 1 | T2 studio: trailing-silence nudge; the wife's speaker id and consent. The corpus recording flow is another agent's task | $0 |
| 2 | T3 audio prep v2 (Silero VAD, pyloudnorm, DeepFilterNet on flagged clips); T4 baseline pod (the two Kalenjin Whisper models on the owner's takes, MADLAD zero-shot) | $2 |
| 2 | **Owner:** review the `kln_g2p` rule table and choose the 20 tone pairs | $0 |
| 3 | T5 Kakara smoke run (20 min); owner rates it; then T5b Sauti LoRA Nandi smoke run on the same dataset; T13 MLflow local import | $5 for both |
| 3 | T6 clean Nandi set (owner); T12 listening invites for 5 reviewers | $0 |
| 4 | T7 text cleaning (USIU download with the few-minutes rule, GlotLID, labelled sample, dedup against every eval set) | $0 |
| 5 | T9 two full Kakara voices, rated by the 5 invited reviewers (n reported) | $10 |
| 6 | T10 MADLAD LoRA; swap NLLB in the check only if it wins on the clean set; T11 move a passing voice into `ml/` | $4 |

---

## One-page summary

**What we found.**
- Tamka's text AI works and is safe by design: grounded drafts, automatic checks and native review.
  It also shows why: Claude Haiku knows **0 of 5** verified Nandi words and scores chrF++ **13.6** on
  public Kalenjin text.
- Voice: Kakara's male voice passed **4 of 5** Nandi words; Sauti TTS passed **2 of 23** Kiswahili
  clips (it can't say single words). Kiswahili is native-only.
- The own-voice pipeline (dataset, LoRA trainer, blind listening test, budget guard) is built but has
  never run: there are about **4 minutes** of recordings, one speaker (3.3 min Nandi, 0.7 min
  Kiswahili, 48 kHz mono WAV), against a 20-minute minimum.
- No clean Nandi eval set has run yet, so `/quality` still headlines a public set.
- NLLB, still used in the generator's back-translation check and evals, is **non-commercial**.
- Research: commercially licensed Kalenjin speech models now exist (MIT Whisper fine-tunes reporting
  ~20% CER on Nandi); MADLAD-400 (Apache-2.0) includes Nandi; GlotLID (Apache-2.0) separates Nandi
  from Kipsigis.
- Orthography marks vowel length but not tone, which is where synthetic voices will slip.

**What we recommend.**
- Voice: adapt **Kakara** (already trained on 290 h of Kalenjin) to the two voices with its own
  Apache-2.0 recipe, keep its rule-based G2P, and record 20–60 min each, words plus lead-written
  sentences. Sauti TTS stays the runner-up.
- Audio: clean minimally (VAD trim, level, flag reverb and noise; denoise only flagged clips).
- ASR: evaluate the existing MIT Kalenjin models before training anything; skip continued
  pre-training.
- Text: replace NLLB with a MADLAD-400 LoRA as the second system, and keep grounded generation with
  native review for everything learners see.
- Release: every voice passes the docs/12 gates, a per-clip reviewer check and the "Synthetic voice"
  label. Weights stay private.

**The three things to do first.**
1. **T1, $0:** read and register the licences (helper weights, `kakara.pth`, Kalenjin Whisper,
   MADLAD, audio tools, GlotLID; AfriVoices terms), then take the owner decisions below.
2. **Record:** both voices in Nandi, every taught word plus the lead's sentences, toward 20 minutes
   each (the wife's consent first); and write the 150-line clean Nandi set.
3. **T4, ≤ $2:** one baseline pod: Kalenjin Whisper CER on the owner's takes, MADLAD zero-shot on the
   public set, and reverb/noise flags. Then the $3 Kakara adaptation smoke run.
