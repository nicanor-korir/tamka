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
- Synthetic clips already in storage: `audio_assets.speaker = mms-tts-{swh,kik}@…`, `listen_status = retired` since migration `0016_p2_audio` (never served; the batch registers new ones as retired too).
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

## Step 4: the GPU run (2026-11-23)

Runbook: [research/voices/README.md](../research/voices/README.md#on-the-gpu-machine-step-4).
Runpod pod, RTX 4090 24 GB, driver 595.112.07 (CUDA 13.2), 60 GB disk; torch 2.13.0+cu130 saw
the GPU with bf16. About 56 minutes of pod time (≈ $0.85 at $0.89/h). The repo is private, so the
code and the verified content were copied over SSH instead of cloned. File hashes of every
downloaded model are now in `models.lock` (fetched 23:00 UTC; Sauti ASR not downloaded).

Outputs (git-ignored, in the owner's checkout): `research/voices/out/listen.html` (the main
page), `manifest.jsonl`, `asr.jsonl`, `clips/`; `out/single-shot/` keeps the first,
un-gated Kiswahili run with its own `listen.html`; `out/diag/` has the smoke test below; `*.log`.

**Clips:** 38 (Kiswahili 23 in Sauti's one voice, 145 s; Nandi 5 texts × Kakara's 3 voices = 15,
15 s), 2.7 minutes in all.

**Kiswahili (Whisper large-v3 CER per clip, 23 clips):**

| Run | Mean | Median | CER ≤ 0.1 | CER ≤ 0.3 |
| --- | --- | --- | --- | --- |
| Single shot (as the brief) | 74.1 | 6.58 | 1 | 1 |
| ASR-gated, up to 4 takes (the card's retry loop) | 9.47 | 3.50 | 3 | 5 |

CER above 1 means the clip says much more than the text: Sauti TTS **can't say a single word on its
own**, and is unreliable on two-word phrases. It says something, then keeps talking (up to 30 s), or produces a
near-silent clip; re-rolling rarely fixes a single word. The clips that pass are the phrases:
"Asante sana" 0.0, "Habari ya asubuhi" 0.0, "Unaitwa nani?" 0.08, "Jina langu ni …" 0.23,
"Bei gani?" 0.25. Every single word (numbers, "Karibu", "Ndiyo", "nyanya"…) fails.

The model itself works on sentences: a smoke test on three sentences from the card's own
benchmark file (`benchmark/benchmark_sentences.csv`, not our content, kept in `out/diag/`), two
seeds each, scored CER 0.027–0.167 (median about 0.06), in line with the card's single-shot
0.060. So the problem is input length (the card: training clips were 4–9 s sentences, "very
short … utterances may sound less natural"), not the setup. A voice reference, which the card
says steadies short outputs, is off by the owner's decision.

**Nandi (Kakara):** all 15 clips are 0.8–1.5 s, clean single words/phrases. Whisper's
transcripts (Swahili token, **not reliable - no Kalenjin recogniser yet**, never scored) are
close to the text: "Chamgei", "Sai sere", "Kongoi", "Kongoi mising", "Ya mune".

**Fixed during the run:** Whisper looped ("Kwa hivyo, kwa hivyo, …") on any audio that wasn't
16 kHz, even on the Sauti card's own samples, when the pipeline was handed the file's sample
rate. `WhisperPipelineBackend` now resamples to 16 kHz first; the card samples then transcribe
correctly. All CERs above are from the fixed checker. `synth_stock --asr-gate` adds the card's
retry loop (Kiswahili only; each attempt's CER is in the manifest).

## Listening results (owner, 2026-11-24)

The owner listened to all 38 stock clips with `out/listen.html` and marked each "sounds right: yes/no". The ratings are committed as data: [`research/voices/ratings/2026-11-24-owner.csv`](../research/voices/ratings/2026-11-24-owner.csv) (clip id, language, model, voice, the verified text, Whisper CER, yes/no; no notes, no personal data).

| Language | Model | Voice | Sounds right | Rate |
| --- | --- | --- | --- | --- |
| Kiswahili | Sauti TTS | default | 2 of 23 | 9% |
| Nandi | Kakara | **male** | **4 of 5** | 80% |
| Nandi | Kakara | blend | 3 of 5 | 60% |
| Nandi | Kakara | female | 1 of 5 | 20% |

- **Kiswahili, Sauti TTS: 2 of 23** ("Asante", "Asante sana"). Every other word and phrase was "no", including four of the five phrases Whisper scored CER ≤ 0.3.
- **Nandi, Kakara:** the male voice passed Chamgei, Iamunee?, Kongoi and Kongoi missing. **Saisere failed in all three voices**, so it needs a native recording whatever the voice.
- **Whisper CER is not a quality score.** Of the 5 Kiswahili clips Whisper passed (CER ≤ 0.3: "Asante sana" 0.0, "Habari ya asubuhi" 0.0, "Unaitwa nani?" 0.08, "Jina langu ni …" 0.23, "Bei gani?" 0.25), the owner approved **1** ("Asante sana"). And one clip Whisper failed ("Asante", CER 1.17: it said more than the word) was a "yes". A recogniser can say the right words were there; it can't say they sound like a Kenyan speaker saying them. The CER stays useful to sort clips for listening, never to approve one.

**Decisions (owner, 2026-11-24):**

1. **Kiswahili: native recordings only.** No synthetic Kiswahili in lessons. `tts.yml` is not wired to staging (dropped from P2). MMS-TTS stays in the code, marked "to be replaced", but its clips are stored `retired` and never served (it is also non-commercial). Kiswahili items without a native recording say "Audio coming soon" until a reviewer records them (the "Needs audio" queue).
2. **Nandi: Kakara's male voice for words and items with no native recording, reviewer-gated** (P2, `tamka_ml.tts.kakara`): Kakara makes a draft, a Nandi reviewer marks it "Sounds right" or "Doesn't sound right" in the desk before any learner hears it, and learners see "Synthetic voice". Native always wins. The pin (revision and every file's sha256) moved into `ml/tamka_ml/tts/kakara.lock.json`, tested against `models.lock`.
3. **Measurement: people, not CER.** Every listen check in the desk is stored (`audio_ratings`: verdict, optional note, language, voice, text). These are Tamka's audio quality numbers; P6 shows them on `/quality` (pass rate per language and voice, with n). Until then they are only stored and counted.

## What comes next

0. Done (owner, 2026-11-24, above): Kiswahili is native-only; Nandi uses reviewer-gated Kakara drafts (male voice). The Sauti options from Step 4 (carrier sentences, a consented reference voice, sentences only, a Kokoro-style Kiswahili fine-tune) are parked; any of them would need to pass a listening test, not a CER threshold.

1. Owner decisions (2026-11-23): DAC codec **approved**. Sauti ASR **stays blocked**: it is used
   only if it can be used now, and without a published licence it can't; the owner may talk to
   Msingi-AI about a licence later. Sauti TTS runs **without** dia-infer's default reference voice
   (a real person's recording with unpublished consent terms).
2. Done: Step 4 on the rented GPU; the owner listened and the ratings are committed (above).
3. ~~If Sauti TTS sounds right: plan its move into `ml/tamka_ml/tts`.~~ It didn't (2 of 23).
4. Nandi: a real Kalenjin recogniser to score Kakara (candidates, each needs a licence check and
   approval: `Rekody/whisper-large-v3-turbo-kalenjin`, Microsoft Paza Whisper); the Nandi listening
   set (docs/06 §8.2); then the Kakara fine-tune on consenting Nandi voices (§8.4).
5. Gĩkũyũ has no replacement candidate yet (MMS-TTS kik is NC; ki is `coming_soon`).
6. NLLB: replace the back-translation check and the eval baseline with a commercially licensed
   system (separate task).

## Recording studio

Added 2026-11-24 at the owner's request. The owner records their own voice, **Kiswahili first,
then Nandi**, on a USB microphone, as training data for a future fine-tuned Tamka voice. Runbook:
[research/voices/studio/README.md](../research/voices/studio/README.md).

- **Local only.** A standard-library server on `127.0.0.1` (`uv run python -m
  tamka_voices.studio` in `research/voices`) serves one page. The page records raw PCM
  (echo cancellation, noise suppression and auto gain off; AudioWorklet, with a ScriptProcessor
  fallback) and encodes 16-bit mono WAV at the device rate in the browser. The server keeps only
  16-bit PCM mono WAV, at most 30 s and 10 MB per take. Recordings go to the git-ignored
  `research/voices/studio/recordings/<speaker>/<lang>/` (`wav/`, LJSpeech-style `metadata.csv`,
  `takes.jsonl`). Nothing is uploaded, and the page's CSP blocks any outside request.
- **Script.** `scripts/<lang>/00-verified-lessons.tsv` is generated from verified, signed content
  only: 23 Kiswahili and 5 Nandi lines, with "Jina langu ni …" flagged as a placeholder. The owner
  adds `10-owner-*.tsv` files (`source` = `owner`, or `<content id>,<origin>`); tools write no
  Kenyan-language text. The owner's Nandi `10-owner-candidates.tsv` (2026-11-24) has 329 lines:
  274 words and 53 sentences from Hollis 1909 (docs/06 licence register) in their **1909
  spellings**, and 2 of the owner's own sentences. Recording them as written is fine for voice
  training; if the owner modernises a word's spelling in `/reviewer`, the studio line can be
  updated (same id) and re-recorded. Lines that
  match the Nandi clean eval set (`evals/sets/*kln-nandi*/clean*`, P6) are refused, so eval text
  never becomes training data.
- **Consent** follows the voice-donation rules in docs/09. Nothing is pre-ticked. Required: 18+,
  and consent to TTS training. Optional: the trained voice may be used in the product; the
  recordings may be shared (default no). It is saved with its date and the exact text in
  `recordings/<speaker>/consent.json`. Withdrawal is `--delete-speaker <name>`, which deletes the
  folder after the name is typed again.
- **Quality checks** on every take (clipping, level, leading and trailing silence, noise floor and
  SNR, duration against the text). They warn and never block. The same code runs in the browser
  and on the server, a test checks that they agree, and only the server's numbers are logged.
  `studio report` prints per-language totals (accepted lines and minutes, skips, sample rates, QC
  warnings).

**Training comes later, with a separate approval.** Not part of this task: no model download, no
GPU, no paid service. Before any fine-tune the owner decides:
1. the Kiswahili base model: **Kokoro-82M** (Apache-2.0, as Kakara did for Kalenjin) or
   **Kakara** itself (already Kalenjin-tuned, which may suit Nandi better than Kiswahili);
2. the GPU budget (a rented GPU as in ADR 0006);
3. whether `metadata.csv` needs number and abbreviation expansion (`normalized_text` is the NFC
   text for now; the rules need a native reviewer).

The owner's recordings also get a row in the docs/06 licence register before they're used in
training (CLAUDE.md rule 6).
