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

Next steps for text and audio, Nandi first (Kakara speaker adaptation for the owner's and his
wife's voices, audio clean-up, Kalenjin ASR, replacing NLLB): [docs/14 → ML pipeline
plan](14-ML-PIPELINE-PLAN.md) (R-12, 2026-11-25).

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
4. Nandi: a real Kalenjin recogniser to score Kakara (since 2026-11-25 the owner has approved
   `Rekody/whisper-large-v3-turbo-kalenjin` and `Tonykip/whisper-kalenjin-v3-turbo`, both MIT,
   for research evaluation only; Microsoft Paza Whisper's card advises against commercial use;
   docs/14); the Nandi listening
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
  Kenyan-language text. The owner's Nandi `10-owner-candidates.tsv` (2026-11-24) has 55 lines:
  53 sentences from Hollis 1909 (docs/06 licence register) in their **1909 spellings**, and 2 of
  the owner's own sentences. The 274 Hollis *words* that were in it at first moved, with the same
  ids, to the generated `20-verify-words.tsv` (P4, `59221a5`). Recording them as written is fine for voice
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

**Corpus recording flow (R-13, 2026-11-29).** Owner decision 8: 60 minutes each from the owner
and his wife, 20 first; the existing scripts held about 9 minutes. `studio build-corpus-script
--lang kln-nandi` fetches the pinned USIU Kalenjin-Kiswahili zip (the eval builder's pin), keeps
sentences of 4-15 words without digits, deduplicates them (exact and normalised), drops every
text in an eval set, content/ or another script, ranks them by GlotLID P(Nandi) and writes the
top 3,000 to `scripts/kln-nandi/30-corpus-candidates.tsv` (with `NOTICE-USIU-corpus.md`). All
3,000 have Nandi as GlotLID's top label (5,191 of the 22,616 candidates do; Kipsigis is the usual
alternative). The corpus has no dialect labels, so the speaker's three actions per line are the
real filter: **Record**, **Edit text, then record**, or **Skip** as not Nandi / wrong /
unnatural. Skips and edits are saved in `labels.jsonl` as labels for the n-gram dialect
classifier (docs/14 → T7). `studio report` shows speech minutes (silence trimmed) per speaker
against 20 and 60. A recorded line reaches the app only as a `pending_review` phrase (docs/05 →
Studio import). The wife is added with `studio add-speaker` and her own consent (docs/09).

**Listening invites (R-13, decision 14).** The blind A/B page can be shared with Nandi listeners
through `/admin/listening` on staging: `eval_voice` writes a bundle of the rendered clips (never
weights), the owner uploads it and sends each listener an invite link; results show each pair
with the number of listeners (n) and a 95% Wilson interval. With 5 listeners an interval is wide:
report n with every result.

(Superseded 2026-11-24 by the owner's brief for R-09, below: the Kiswahili base is the approved
Sauti TTS, the budget is the $25 research cap, and the recordings have their licence-register row.
Number expansion: the dataset refuses digits, so every line is written as it is said.)

## Own-voice pipeline (R-09)

Built 2026-11-24 (branch `r-09-own-voice-pipeline`). When the owner has recorded enough, one
command on one rented GPU fine-tunes a voice on their own recordings and renders a blind listening
test against their real takes: **Kiswahili first, then Nandi**. Nothing was trained yet: no GPU was
rented and no paid service was called. Runbook with every command and the cost:
[research/voices/RUNPOD.md](../research/voices/RUNPOD.md).

```
studio (Mac) ──► dataset build (Mac) ──rsync──► pipeline (GPU): checks → fetch → self-test + smoke
                                                → finetune → listening test ──rsync──► owner listens
```

| Step | Command (in `research/voices`) | Where |
| --- | --- | --- |
| Dataset | `python -m tamka_voices.dataset build --speaker <id> --lang sw` | Mac (standard library) |
| Plan and checks | `python -m tamka_voices.finetune --config configs/finetune.sw.yaml --speaker <id> --dry-run` | Mac |
| Everything on the GPU | `python -m tamka_voices.pipeline --config configs/finetune.sw.yaml --speaker <id>` | Pod |
| Listening test only | `python -m tamka_voices.eval_voice --config … --speaker <id>` (`--page-only`, `--score`) | Pod / anywhere |
| Budget | `python -m tamka_voices.budget` (then `add` or `settle` with the bill) | Mac |

### Licence check of the base model (2026-11-24)

- **Sauti TTS (`msingiai/dia` @ `c4b95b24`) allows a commercial fine-tune.** Its card (README and
  LICENSING.md at the pinned revision, sha256 equal to `models.lock`) says: "released under
  CC-BY-4.0. You may use it commercially, modify it, and redistribute it, provided you give
  attribution." The base, Dia-1.6B, is Apache-2.0. A fine-tuned voice is an adaptation: it carries
  the attribution (the card's text plus its dataset credits) and says it was changed; the model card
  template does both. The card's open item (Common Voice's current terms, one of its training
  sources) is unchanged and already noted in docs/06.
- **No training code is published for Sauti TTS.** `Msingi-AI/dia-infer` (the pinned runtime,
  Apache-2.0) is inference only. The card's recipe matches `stlohrey/dia-finetuning` (Apache-2.0):
  the `[sw]` → byte 8 language tag dia-infer keeps, AdamW, lr 1e-5, 500 warm-up steps, gradient
  clip 1.0, effective batch 32. Fine-tuning is allowed, so we did not fall back to speaker
  adaptation; we wrote a small trainer **on dia-infer's own model code** (no new dependency):
  `tamka_voices/dia_train.py`. It reproduces that recipe's loss and target layout and adds LoRA.
  A test (`tests/test_dia_train.py`) checks that its parallel training pass gives the same logits,
  position by position, as dia-infer's step-by-step decoder; it ran green on CPU against the pinned
  dia-infer source (torch 2.15 CPU, a tiny random model) and runs again on the pod before training.
- **Speaker adaptation without training** is also measured, as a baseline: `ref-prompt` is stock
  Sauti TTS prompted with 5-10 s of the owner's own training lines (dia-infer's documented
  reference voice). It uses the owner's consented recordings only, never dia-infer's bundled voice
  (the owner's 2026-11-23 decision stands).
- No new model or dataset: Sauti TTS, the DAC codec and Whisper large-v3 are already approved;
  Sauti ASR stays blocked. One new Python dependency, PyYAML (MIT), for the configs.

### What each step does

**Dataset** (`tamka_voices/dataset.py`). Reads the studio (consent, accepted takes, the script)
and refuses without consent to TTS training. Per take: 16-bit mono PCM at 44.1 kHz or more (Dia's
codec rate; never upsampled), no clipped sample, speech found, signal-to-noise ratio of 20 dB or
more, the text still the script's text for that line id (NFC; a changed line must be re-recorded),
not in the Nandi clean eval set, not a placeholder ("Jina langu ni …"), no digits. Then trimmed to
0.2 s of silence around the speech, loudness-normalised (speech RMS to -20 dBFS, peak at most
-1 dBFS), and 0.4-17 s long (Dia's context is 17.8 s). Lines are split train / val / test (5% /
5%, at least 5 and 10 lines) by a seeded hash of the line id, so recording more never moves a line
to another split. Outputs (git-ignored `out/datasets/<speaker>/<lang>/`): the cleaned WAVs, a
manifest with each file's sha256, `rejected.jsonl` (every take left out and why), and a data card
(`datacard.json`, `DATACARD.md`): minutes and lines per split, consent, rules, and coverage against
the course lexicon (which verified words are recorded as their own line or inside a sentence; the
whole lexicon's counts; letters and letter pairs of the course missing from the training lines, a
spelling-based stand-in for sounds: no phoneme inventory is assumed). **Below 20 minutes it refuses**
(exit 3), says how much more to record, and removes any older manifest so a stale dataset can't be
trained on.

**Fine-tune** (`tamka_voices/finetune.py` loop, `tamka_voices/dia_train.py` PyTorch). Config:
`configs/finetune.<lang>.yaml` (every key required, unknown keys refused). Base model pinned by
revision and the weights' sha256, both checked against `models.lock` and the downloaded file; the
codec's sha256 too. LoRA (rank 16 on the decoder; the default, fits a 24 GB card) or full
fine-tuning (48 GB). Steps, batch, gradient accumulation, lr with warm-up and cosine decay,
validation loss every 250 steps, the best weights kept, resumable checkpoints every 500 steps
(weights, optimiser, scheduler, RNG and the data position; the last 2 kept), early stopping,
deterministic seeds (data order exact on resume; GPU kernels aren't bit-exact). **Budget guard**:
the estimate (the training cap `max_gpu_hours` plus `overhead_hours`, at the configured hourly
price) must fit in what's left in `research/voices/budget.json` ($25 minus $0.85 for Step 4 =
**$24.15**), or nothing starts; at the cap the trainer saves and stops. The run's estimate is kept
in the ledger (planned at the start, measured at the end) until the bill settles it. Logs are local
files (`train.log`, `metrics.jsonl`, `run.json`); no external tracker. Export: `model.pth` with the
base model's exact keys (bfloat16; loads in dia-infer like the base), `adapter.pt` (LoRA alone),
and a filled-in model card from `research/voices/model-card-template.md`.

**Listening test** (`tamka_voices/eval_voice.py`). Renders the held-out test lines and every
verified course word (marked "in training" when the owner's take of it was trained on) with each
system (`finetuned`, `ref-prompt`, optionally `stock`), next to the owner's real takes; every clip
trimmed and levelled like the dataset and written at one rate, so in the A/B only the voice
differs. Writes `listen-sheet.csv` (the owner's listen-notes.csv columns: clip_id, language, model,
voice, text, seconds, cer, sounds_right, notes) and `listen.html` (self-contained, no external
requests): seeded random A/B pairs, "Which one is your real recording?" and "Sounds right?" per
clip, the answers and hints hidden until asked for; "Save notes" and "Save A/B" download CSVs;
`--score` counts them (sounds-right rate per system, how often the A/B fooled the owner). Hints
only: Whisper CER for Kiswahili (labelled "hint only"; Nandi gets a transcript and "not reliable",
never a number), and the speech-duration ratio against the real take. Speaker similarity is not
measured: no approved speaker-embedding model (adding one needs the owner's OK and a licence row).

### Gates: a trained voice is research until all of these hold

1. The owner listened to the whole page; the ratings are committed (`research/voices/ratings/`).
2. It passed the owner's listen check (the bar is the owner's, recorded here).
3. The speaker's consent allows a voice in the product (`product_voice` in the studio consent; the
   data card and model card show it).
4. A licence-register row in docs/06 for the voice itself (base model attribution, data, consent).
5. Registered like a model: pinned weights and hashes (a lock file like
   `ml/tamka_ml/tts/kakara.lock.json`) and the model card completed and committed.
6. Moved into `ml/` as a normal task: every clip it makes passes a reviewer listen check, learners
   see "Synthetic voice", native recordings always win. Kiswahili stays native-only in lessons
   until the owner changes that decision.

If the speaker withdraws consent (`studio --delete-speaker`), the trained voice and every copy of
its weights are deleted too.

### How much to record, and what it costs

| | Kiswahili | Nandi |
| --- | --- | --- |
| Usable now (`dataset build --check`, 2026-11-24) | 0.6 min, 21 lines (1 placeholder left out) | 2.3 min, 99 lines (8 left out as noisy) |
| Minimum to train | 20 min | 20 min |
| Still to record | about 19.4 min: about 290 sentences of 6-10 words | about 17.7 min: about 265 sentences |
| Aim | 60 min | 60 min |
| Planned GPU cost (the guard's estimate) | $2.23 (1.5 h training cap + 1 h overhead at $0.89/h) | $2.67 (2 h + 1 h) |

The "usable now" row is a snapshot from 2026-11-24. For current numbers, run `uv run python -m
tamka_voices.studio report` and `dataset build --check`. On 2026-11-25 the studio held 107
accepted Nandi takes (3.3 min of audio) and 22 Kiswahili takes ([docs/14](14-ML-PIPELINE-PLAN.md#audio-recorded-so-far)).
The owner's plan since 2026-11-25 is 60 minutes each from him and his wife in Nandi, 20 first;
Kiswahili stays native-only.

Both runs and their smoke runs: about **$5.30 planned, $3-5 likely**, of the $24.15 left.

### Nandi: the owner's decision

The approved Nandi voice, Kakara, can't be fine-tuned with approved parts alone: it ships
`kakara.pth` and its recipe (`semidark/kikiri-tts`, Apache-2.0) is public, but that recipe trains
with StyleTTS2's helper models, which are not approved. So `configs/finetune.kln-nandi.yaml` uses
the same pipeline on **Sauti TTS**, which `models.lock` registers for Kiswahili only, and it is
refused until the owner sets `base_model.new_language_ok: true`. The options:

1. **Sauti TTS for Nandi** (ready now; no new model): a Swahili-trained model learning Nandi from
   the owner's recordings. The cross-attention adapts too (the text side is new). The listening test
   decides whether it sounds Nandi.
2. **Kakara via kikiri-tts** (likely a better fit: Kalenjin-trained, small, runs on CPU): needs
   `kakara.pth` added to the Kakara pin and the recipe's helper models licence-checked and approved
   first; then a separate task.
