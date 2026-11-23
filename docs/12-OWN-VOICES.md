# 12 — Own voices

Tamka is commercial, and the voices and translator it uses today are Meta's **MMS-TTS** and
**NLLB**, both CC BY-NC 4.0 (non-commercial). "Own voices" replaces them with open,
commercially usable models, measured on our own verified content before anything reaches a
learner. This is research (`research/voices`, [research/README.md](../research/README.md)):
nothing here is served until a winner moves into `ml/` as a normal task.

## The plan

| Job | Model | Why |
| --- | --- | --- |
| Nandi speech | **Kakara** (`KalenjinAI/kakara`): Kokoro-82M fine-tuned on ~290 h of Kalenjin | The only open Kalenjin TTS with a commercial licence (Apache-2.0); runs on CPU |
| Kiswahili (and Sheng) speech | **Sauti TTS** (`msingiai/dia`): Dia-1.6B fine-tuned on ~126 h of Swahili | CC BY 4.0; handles Swahili–English code-switching, which is most of Sheng |
| The checker | **Whisper large-v3** (`openai/whisper-large-v3`) | Apache-2.0; transcribes each clip so a character error rate (CER) flags the clips worth listening to first |
| Second Kiswahili checker | **Sauti ASR** (`msingiai/sauti-asr`) | **Blocked**: no licence text (below) |

Steps: (1) check licences, (2) register them and credit the authors, (3) scripts and tests on the
Mac, (4) one run on a rented GPU to make stock audio for every verified word and sentence, then
the owner listens and notes. **No fine-tuning yet.** The Mac/GPU split is
[ADR 0006](adr/0006-own-voices-on-rented-gpu.md).

Sheng: Sauti TTS is the plan, but `content/` has no verified Sheng yet (`coming_soon`), so the
first run covers Kiswahili and Nandi only.

## What the first task did (2026-11-23, Steps 1–3)

### Licences (Step 1)

Read from each Hugging Face model card and the Hub API on 2026-11-23. Full rows, attribution text
and links: [docs/06 → Licence register](06-ML-AND-EVALS.md#2-licence-register-keep-up-to-date-claudemd-rule-6).
Pinned revisions: [`research/voices/models.lock`](../research/voices/models.lock).

| Model | Revision | Licence on the card | Base model (licence) | Result |
| --- | --- | --- | --- | --- |
| `KalenjinAI/kakara` | `0d9262cc95ff79e3c97641b274863fccf64b12ca` | `apache-2.0` | `hexgrad/Kokoro-82M` (Apache-2.0); data ANV Kalenjin (CC BY 4.0) | OK |
| `msingiai/dia` | `c4b95b2417257cc2ac9bc6f956b96f01e390c2cc` | `cc-by-4.0` | `nari-labs/Dia-1.6B` (Apache-2.0) | OK; attribution required |
| `openai/whisper-large-v3` | `06f233fe06e710322aca913c1bc4249a0d71fce1` | `apache-2.0` | none | OK |
| `msingiai/sauti-asr` | `84af696e0f2f797cee942960a0cf3a6661276004` | `other`, **no licence text** | `microsoft/paza-whisper-large-v3-turbo` (MIT) | **Blocked, not downloaded** |

Why Sauti ASR is blocked: the card's licence is `other` with no terms anywhere (no LICENSE file;
the source repo `Msingi-AI/sauti-asr` isn't public), and the card says its training-data summary
"omits restricted internal sources". Commercial use can't be confirmed. It stays `blocked` in
`models.lock` until Msingi-AI publishes a licence and the owner approves.

Also needed, not in the original approval:
- **Descript Audio Codec 44 kHz weights** (MIT). Dia turns its audio tokens into sound with this
  codec; dia-infer downloads it when it loads. `pending_owner` in `models.lock`, so Sauti TTS
  can't run until the owner approves it.
- **`Msingi-AI/dia-infer`** (Apache-2.0, code, pinned commit `66c1493b`): the runtime the Sauti
  card documents. Installed by the `gpu` extra.

Notes for the owner:
- Dia-1.6B's card has a responsible-use disclaimer and calls the model "intended for research and
  educational use"; its licence is plain Apache-2.0 with no non-commercial clause. Sauti's card
  carries the same disclaimer (no impersonation, no deceptive audio).
- Kakara's voices "are derived from real people who recorded speech for a public dataset"; its
  card asks to label synthetic speech as synthetic. Tamka already does (`AudioSourceLabel`).
- Kakara was trained on Kalenjin as a whole (the ANV data is 43% Nandi, 57% Kipsigis, see the
  AfriVoices-KE row), so it may not sound Nandi. That is what the listening is for.
- Sauti ASR's base, Microsoft's Paza Whisper, is MIT and its card lists **Kalenjin and Kikuyu**
  support, but also says "released for research purposes" and doesn't recommend commercial use
  without further testing. It's a candidate Kalenjin recogniser (§ What comes next); not approved.

### PyTorch on the Mac

Doesn't install. The current torch (2.15.0) has wheels for Linux, Windows and macOS **arm64** only;
the last macOS x86_64 wheel is 2.2.2 (2024). `uv pip install --dry-run --python-platform
x86_64-apple-darwin "torch>=2.5"`: *"torch>=2.5.0 has no wheels with a matching platform tag
(e.g., `macosx_13_0_x86_64`) … Wheels are available for `torch` (v2.15.0) on the following
platforms: `manylinux_2_28_aarch64`, `manylinux_2_28_x86_64`, `macosx_14_0_arm64`, `win_amd64`"*.
Sauti TTS needs torch ≥ 2.5, so the Mac does repo work, scripts and tests only.

### Inference paths (what each card documents)

- **Kakara** (card → Use): `pip install onnxruntime numpy soundfile huggingface_hub`;
  `from kakara import Kakara; tts = Kakara(path); tts.save(text, "out.wav", voice="female")`;
  `audio = tts(text, voice="male")` → float32 at 24 kHz. Voices: female, male, blend. "Use
  speed=1.1–1.3 for short phrases; 1.0 suits longer sentences." No PyTorch, no GPU.
- **Sauti TTS** (card → Inference and usage): the `Msingi-AI/dia-infer` runtime;
  `DiaEngine.load("models/dia", compile=True)`, `engine.stream(text,
  generation_config=GenerationConfig(temperature=1.3, seed=37))` → float32 at 44.1 kHz. "Pass bare
  Swahili text." "An A10G is sufficient for realtime." Retry an empty take. We pass
  `reference_manifest=None`: the card says the model "needs no reference audio", and dia-infer's
  default reference is a recording of a real person whose consent terms aren't published.
- **Whisper large-v3** and **Sauti ASR** (cards → Usage): `AutoModelForSpeechSeq2Seq`,
  `AutoProcessor`, `pipeline("automatic-speech-recognition", …)`,
  `generate_kwargs={"language": "swahili"}` style. Whisper has no Kalenjin token; Nandi clips are
  decoded with the Swahili one (as the Kalenjin Whisper fine-tunes do, docs/06 §8.3), so their
  transcripts are recorded but never scored.

Every model has a documented inference path; nothing was guessed.

### Scripts and tests (Steps 2–3)

`research/voices` ([README](../research/voices/README.md)): `fetch_models`, `synth_stock`,
`check_asr`, `build_listen`, a `models.lock`, and 35 unit tests that mock every model call and run
on the Mac and in CI (job "Research"). The GPU packages are the `gpu` extra.

Rules the code enforces:
- Only `trust: verified` entries with a reviewer signature (`reviewed_by`) are voiced: lexeme
  text, plus each item's audio text (prompt, or first accepted answer for `listen_type`), deduped.
- A model is used only if `models.lock` says `approved`; `blocked` and `pending_owner` are refused
  with their reason. The download re-checks the card's licence tag and stops if it changed.
- Nandi never gets an error-rate number, in the data or on the listening page.

## What still uses Meta's NC models

"Non-commercial - to be replaced" (docs/06). Not removed yet: replacements must win first.

**MMS-TTS** (`facebook/mms-tts-swh`, `facebook/mms-tts-kik`):
- `ml/tamka_ml/tts/targets.py` (`LICENSED_TTS_MODELS`), `synth.py`, `batch.py`, `__init__.py`; the
  `tts` extra in `ml/pyproject.toml`.
- `content/languages.json` (`tts` for sw and ki) and its test copy
  `apps/api/tests/fixtures/content/languages.json`.
- `.github/workflows/tts.yml` (the batch); `ci.yml` (comment on the sw/ki audio stand-in).
- Synthetic clips already in staging storage: `audio_assets.speaker = mms-tts-{swh,kik}@…`.
- Tests: `ml/tests/test_tts_targets.py`, `ml/tests/test_tts_pipeline.py`,
  `apps/api/tests/test_voice.py`, `packages/ui/test/audio-source.test.tsx`; comment in
  `packages/ui/src/AudioSourceLabel.tsx`.
- Docs: docs/01 (Audio), docs/02 (M1-03), docs/03 (ml/), docs/06 (§2, §5), docs/07 (Audio).
- `facebook/mms-1b-all` is only planned (docs/06 §6, §8.3), not used in code.

**NLLB** (`facebook/nllb-200-distilled-600M`):
- Eval system `nllb-600m-zs`: `ml/tamka_ml/evals/systems/nllb.py`, `run.py`,
  `ml/configs/eval.v1.yaml`, `.github/workflows/evals.yml` (nightly and on PRs); its results in
  `evals/results/*` and on `/quality` (`apps/web/lib/quality/format.ts`).
- Generation back-translation check (b): `ml/tamka_ml/generate/backtranslate.py`, `checks.py`,
  `cli.py`, `ml/configs/generate.v1.yaml`, `generate.v2.yaml`, `.github/workflows/generate.yml`;
  provenance `"system": "nllb-600m-zs"` on four generated items in `content/sw/unit-02-market.json`
  and in `ml/generated/*.jsonl`.
- `content/languages.json` (`nllb` codes), the `nllb` extra in `ml/pyproject.toml`.
- Tests: `ml/tests/test_eval_nllb.py`, `test_eval_compare.py`; `apps/api/tests/test_evals.py`;
  `apps/web/test/quality.test.tsx`. Docs: docs/01, 02, 03, 05, 06.
- Planned: the NLLB LoRA fine-tunes (docs/06 §6, §8.5) and `Tonykip/chamgei-kal2sw-nllb600m`
  (inherits NC).

## Step 4: the GPU run (not done yet)

Runbook: [research/voices/README.md](../research/voices/README.md#on-the-gpu-machine-step-4).
In order: `nvidia-smi` and `df -h` (report the card, VRAM, CUDA version, free disk) → install uv,
clone → `uv sync --locked --extra gpu` → `fetch_models` → `synth_stock` → `check_asr` →
`build_listen` → copy `out/` and `models.lock` back → stop the pod.

Estimate: about 38 clips (23 Kiswahili texts in Sauti's one voice; 5 Nandi texts in Kakara's
three voices). ~10 GB of models plus ~7 GB of Python wheels (≥ 50 GB disk to be safe). Dia needs
about 10 GB of VRAM (Nari's README); Whisper large-v3 in fp16 about 4 GB, in a separate step. So
≥ 16 GB VRAM, bf16-capable (Ampere or newer), 24 GB preferred (A10/A5000/L4/RTX 4090).
About 45–60 minutes of pod time, most of it installing and downloading: well under a dollar
at typical rates, far below the $25 cap.

## What comes next

1. Owner decisions (2026-11-23): DAC codec **approved**. Sauti ASR **stays blocked**: it is used
   only if it can be used now, and without a published licence it can't; the owner may talk to
   Msingi-AI about a licence later. Sauti TTS runs **without** dia-infer's default reference voice
   (a real person's recording with unpublished consent terms).
2. Step 4 on the rented GPU; the owner listens with `listen.html` and saves the CSV.
3. If Sauti TTS sounds right: plan its move into `ml/tamka_ml/tts` behind the licence register,
   replacing MMS-TTS for Kiswahili (the 24 kHz WAV → Opus path already exists). Use the card's
   ASR-gated retries in production.
4. Nandi: a real Kalenjin recogniser to score Kakara (candidates, each needs a licence check and
   approval: `Rekody/whisper-large-v3-turbo-kalenjin`, Microsoft Paza Whisper); the Nandi listening
   set (docs/06 §8.2); then the Kakara fine-tune on consenting Nandi voices (§8.4).
5. Gĩkũyũ has no replacement candidate yet (MMS-TTS kik is NC; ki is `coming_soon`).
6. NLLB: replace the back-translation check and the eval baseline with a commercially licensed
   system (separate task).
