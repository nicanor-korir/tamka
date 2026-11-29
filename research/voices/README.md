# research/voices — stock voices for verified lesson text

Plan and results: [`docs/12-OWN-VOICES.md`](../../docs/12-OWN-VOICES.md). Why a rented GPU:
[ADR 0006](../../docs/adr/0006-own-voices-on-rented-gpu.md). Licences:
[`docs/06` → Licence register](../../docs/06-ML-AND-EVALS.md) and [`models.lock`](models.lock).

| Script | Where | What it does |
| --- | --- | --- |
| `tamka_voices.fetch_models` | GPU | Downloads every `approved` model in `models.lock` at its pinned revision (re-checking the card licence first) and writes each file's sha256 back into `models.lock` |
| `tamka_voices.synth_stock` | GPU | Kiswahili → Sauti TTS, Nandi → Kakara (all three voices). Verified, signed text only. `out/clips/…/*.wav` (24 kHz mono) + `out/manifest.jsonl`. `--asr-gate whisper-large-v3` re-rolls Kiswahili takes above 0.1 CER (up to 4, keeps the best; each attempt's CER in `params.gate`) |
| `tamka_voices.check_asr` | GPU | Whisper large-v3 (and Sauti ASR, while it's blocked: recorded as blocked) → `out/asr.jsonl`. CER for Kiswahili; Nandi gets a transcript and "not reliable - no Kalenjin recogniser yet", never a number |
| `tamka_voices.build_listen` | anywhere | `out/listen.html`: one row per clip, audio embedded, error rate, blank "Sounds right?" / "Notes", "Save as CSV". No external requests |
| `tamka_voices.studio` | the owner's Mac | The **voice recording studio**: a local page (127.0.0.1 only) for recording the owner's own voice as future TTS training data; `report` prints the totals. Recordings are git-ignored. Guide: [`studio/README.md`](studio/README.md) |

**Own-voice pipeline (R-09).** Runbook with every command and the cost: [`RUNPOD.md`](RUNPOD.md);
design and gates: [docs/12 → Own-voice pipeline](../../docs/12-OWN-VOICES.md#own-voice-pipeline-r-09).

| Script | Where | What it does |
| --- | --- | --- |
| `tamka_voices.dataset build --speaker ID --lang sw` | Mac | Accepted studio takes → checked, trimmed, levelled, split by line (seeded) → `out/datasets/ID/sw/` with a sha256 manifest and a data card (minutes, course-word coverage). Refuses below 20 minutes and says how much more to record |
| `tamka_voices.finetune --config configs/finetune.sw.yaml --speaker ID` | GPU (`--dry-run` on the Mac) | Fine-tunes Sauti TTS (LoRA by default) on the dataset: pinned base, resumable checkpoints, local logs, and a budget guard against `budget.json` |
| `tamka_voices.eval_voice --config … --speaker ID` | GPU (`--page-only`, `--score` anywhere) | Renders held-out lines and verified course words, next to the owner's real takes: `listen-sheet.csv` and a blind A/B `listen.html` |
| `tamka_voices.pipeline --config … --speaker ID` | GPU | All of it in one command: checks, fetch, self-test and smoke run, fine-tune, listening test |
| `tamka_voices.budget` | Mac | The research GPU budget: spent, open estimates, left; `settle` a run with its bill |

`configs/finetune.<lang>.yaml` holds every setting of a run (dataset rules, training, listening,
budget). `budget.json` (committed) is the ledger: $25 cap. `model-card-template.md` is filled in
on export.

`out/` is git-ignored. `models.lock` is committed (with the file hashes after a fetch).

## On the Mac (no GPU, no PyTorch)

```sh
cd research/voices
uv sync --locked                 # dev tools only; no torch
uv run pytest                    # every model call is mocked (test_dia_train.py needs torch: skipped)
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

## On the GPU machine (Step 4)

Needs a CUDA 13 driver (`nvidia-smi` shows "CUDA Version: 13.x"; torch 2.13 as pinned by dia-infer),
≥ 16 GB VRAM (24 GB recommended), ≥ 50 GB free disk. Before starting, `models.lock` must say
`approved` for `dac-44khz` (the owner's call; Sauti TTS can't run without it).

```sh
nvidia-smi && df -h .            # report the card, VRAM, driver/CUDA and free disk
curl -LsSf https://astral.sh/uv/install.sh | sh
git clone https://github.com/nicanor-korir/tamka && cd tamka/research/voices   # the reviewed commit
uv sync --locked --extra gpu     # ~6-8 GB of wheels (torch + CUDA 13 libraries)
uv run python -m tamka_voices.fetch_models      # ~10 GB: Sauti 6.4, Whisper 3.1, Kakara 0.3, DAC 0.3
uv run python -m tamka_voices.synth_stock       # ~28 texts; Kakara in 3 voices
# Optional, as the Sauti card recommends: re-roll Kiswahili takes Whisper can't read (up to 4).
uv run python -m tamka_voices.synth_stock --langs sw --force --asr-gate whisper-large-v3
uv run python -m tamka_voices.check_asr
uv run python -m tamka_voices.build_listen
```

Then copy back `out/listen.html`, `out/manifest.jsonl`, `out/asr.jsonl`, `out/clips/` and
`models.lock` (commit the lock with its file hashes), and **stop the pod**. The models are public,
so `HF_TOKEN` isn't needed; if it is set, huggingface_hub reads it from the environment and it is
never written to a file.

## Encrypted backup of recordings and voice weights

Owner decision 12 (2026-11-25, [docs/14](../../docs/14-ML-PIPELINE-PLAN.md#owner-decisions-2026-11-25)): recordings and trained weights stay local. They never go to Hugging Face, git or any cloud. There is **one encrypted copy on an external drive**. It holds two git-ignored folders:
- `research/voices/studio/recordings/`: takes, `metadata.csv`, `takes.jsonl`, `consent.json`
- `research/voices/out/finetune/`: trained weights, adapters, model cards, run logs

The copy is a macOS encrypted sparse bundle (AES-256; macOS asks for the password and can keep it in your Keychain). Replace `EXTERNAL` with the drive's name as it appears in `/Volumes/`. Run the commands from the repository root on your Mac. They were not run by the agent: the sandbox can't reach your drive.

**Once:** create the encrypted bundle (20 GB maximum; it only takes the space it uses). Choose a password and keep it in your password manager. Without it the backup can't be opened.

```sh
hdiutil create -size 20g -type SPARSEBUNDLE -fs APFS -encryption AES-256 \
  -volname TamkaVoices /Volumes/EXTERNAL/tamka-voices.sparsebundle
```

**Each time** (after a recording session, and after every training run is copied back from the pod):

```sh
hdiutil attach /Volumes/EXTERNAL/tamka-voices.sparsebundle          # asks for the password; mounts /Volumes/TamkaVoices
mkdir -p /Volumes/TamkaVoices/recordings /Volumes/TamkaVoices/finetune
rsync -a --delete research/voices/studio/recordings/ /Volumes/TamkaVoices/recordings/
rsync -a --delete research/voices/out/finetune/ /Volumes/TamkaVoices/finetune/
rsync -an --delete --itemize-changes research/voices/studio/recordings/ /Volumes/TamkaVoices/recordings/   # check: prints nothing
hdiutil detach /Volumes/TamkaVoices
```

- `--delete` makes the backup an exact mirror. That is deliberate: when a speaker withdraws consent (`studio --delete-speaker`), the next backup run deletes their recordings and voices from the drive too. Run a backup straight after any withdrawal.
- The trailing `/` on each source folder matters: it copies the folder's contents, not the folder itself.
- Restore: attach the bundle, then the same `rsync -a` with source and destination swapped.
- If `out/finetune/` doesn't exist yet (no training run so far), skip that `rsync` line.

## Listening ratings

`ratings/<date>-<who>.csv`: what a listener said about each clip of `listen.html` (`clip_id`,
`language`, `model`, `voice`, `text`, `cer`, `sounds_right` yes/no). Only those columns are kept:
no free-text notes, no personal data. `ratings/2026-11-24-owner.csv` is the owner's pass over the
Step 4 clips; the results and the decisions they led to are in docs/12 → Listening results.
