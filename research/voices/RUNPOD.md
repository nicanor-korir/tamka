# RUNPOD.md: train and test your own voice on one rented GPU (R-09)

The whole run, Kiswahili first and then Nandi, from your Mac. The Claude sandbox can't reach
Runpod, so you run every command yourself (in Claude Code, prefix it with `!`). Pipeline and
gates: [docs/12 → Own-voice pipeline](../../docs/12-OWN-VOICES.md#own-voice-pipeline-r-09).

💻 = on your Mac. ☁️ = on the pod (over SSH). Replace `SPEAKER` with your studio speaker name
(the folder under `studio/recordings/`) and `LANG` with `sw` (or `kln-nandi` later).

## Cost, before you start

| Run | GPU | Planned (the guard's estimate) | Likely |
| --- | --- | --- | --- |
| Kiswahili (`configs/finetune.sw.yaml`) | RTX 4090 24 GB at $0.89/h | 1.5 h training cap + 1.0 h overhead = **$2.23** | 1.5-2.5 h of pod time, **$1.35-2.25** |
| Smoke run before it (6 steps) | same pod | 0.25 h = $0.22 | about 10 minutes |
| Nandi (`configs/finetune.kln-nandi.yaml`, after the owner's base-model decision) | same | 2.0 h + 1.0 h = **$2.67** | about the same as Kiswahili |
| **Both** | | **about $5.30** | **$3-5** |

Budget: **$25** for all research GPU time, **$24.15 left** (Step 4 cost $0.85). The ledger is
`research/voices/budget.json`; `finetune` and `pipeline` refuse to start a run whose estimate is
more than what's left. What the estimate covers: the training cap (`budget.max_gpu_hours`: the
trainer saves and stops there, whatever its step) plus the overhead allowance (`overhead_hours`:
installing, downloading 10 GB of models, encoding, exporting, rendering the listening clips). The
pod bills from the moment it starts until you **delete** it, so the one thing that can overspend is
a pod left running: step 8 is not optional.

Throughput is an estimate until the first run: a LoRA step (8 clips of 1-6 s) on a 4090 should take
under a second, so 3,000 steps is roughly 30-50 minutes. `train.log` prints the real pace.

## 0. On the Mac: is there enough to train? (free)

💻 From the repo root:

```sh
cd research/voices
uv run python -m tamka_voices.studio report                           # what you've recorded
uv run python -m tamka_voices.dataset build --speaker SPEAKER --lang LANG
```

`dataset build` checks every accepted take, trims and levels it, splits the lines into
train / val / test, and writes `out/datasets/SPEAKER/LANG/` with a data card
(`DATACARD.md`: minutes, lines, which course words are covered, what was left out and why).
Below **20 minutes** of usable speech it refuses and tells you how much more to record. 60 minutes
is the aim. Re-run it after every recording session: unchanged takes are reused.

💻 Then the dry run (no GPU, no money): config, models.lock, dataset and budget checks, and the plan.

```sh
uv run python -m tamka_voices.finetune --config configs/finetune.LANG.yaml --speaker SPEAKER --dry-run
uv run python -m tamka_voices.budget                                  # spent and left
```

## 1. SSH key (once)

💻 If you don't have the key yet:

```sh
ssh-keygen -t ed25519 -f ~/.ssh/tamka_runpod -C tamka-runpod
cat ~/.ssh/tamka_runpod.pub
```

Paste the public key in Runpod → Settings → SSH Public Keys. The private key never leaves the Mac.

## 2. Create the pod

💻 (runpodctl 1.14 flags; check with `runpodctl create pod --help` if a flag is refused.)

```sh
! runpodctl create pod --name tamka-voices-r09 \
    --gpuType "NVIDIA GeForce RTX 4090" --gpuCount 1 --secureCloud --cost 0.99 \
    --imageName "runpod/pytorch:2.8.0-py3.11-cuda12.8.1-cudnn-devel-ubuntu22.04" \
    --containerDiskSize 80 --volumeSize 0 --ports "22/tcp"
! runpodctl get pod                 # note the pod id; wait for RUNNING
! runpodctl get pod POD_ID -a       # the public IP and the port mapped to 22
```

- **GPU**: one RTX 4090 24 GB (as the Step 4 run). LoRA needs 16 GB; `method: full` needs 48 GB
  (an A6000 or L40S, about twice the price; change the config's price before the dry run).
- **Image**: any image with SSH works. `uv` brings Python 3.12, PyTorch 2.13 and its CUDA 13
  libraries itself; the image's own PyTorch isn't used. What matters is the **driver**: step 3
  checks `nvidia-smi` says CUDA 13.x. If it doesn't, delete the pod and create another.
- **Disk**: 80 GB container disk (wheels about 8 GB, models about 10 GB, two exported voices about
  6.5 GB, the rest headroom). No network volume: nothing stays on Runpod after the run.
- `--cost 0.99` refuses a machine above $0.99/h. Put the hourly price you actually get into
  `budget.price_usd_per_hour` if it's lower, for an honest estimate.

💻 Keep these for the next steps (the values from `get pod -a`):

```sh
export POD=POD_ID IP=PUBLIC_IP PORT=SSH_PORT
alias pod='ssh -i ~/.ssh/tamka_runpod -p $PORT root@$IP'
```

## 3. Set up the pod

💻 Check the card and install rsync and uv:

```sh
pod 'nvidia-smi && df -h / && apt-get update -qq && apt-get install -y -qq rsync tmux'
pod 'curl -LsSf https://astral.sh/uv/install.sh | sh'
```

`nvidia-smi` must show the RTX 4090 and "CUDA Version: 13.x".

## 4. Send the code and the dataset

The repository is private, so the code goes over SSH from your checkout (only what the run needs:
`research/voices` and `content/`; your raw takes are **not** sent, only the cleaned dataset).

💻 From the repo root:

```sh
git archive --format=tar HEAD research/voices content | pod 'mkdir -p /workspace/tamka && tar -x -C /workspace/tamka'
rsync -az -e "ssh -i ~/.ssh/tamka_runpod -p $PORT" research/voices/budget.json \
    root@$IP:/workspace/tamka/research/voices/budget.json
rsync -az -e "ssh -i ~/.ssh/tamka_runpod -p $PORT" research/voices/out/datasets/SPEAKER/LANG/ \
    root@$IP:/workspace/tamka/research/voices/out/datasets/SPEAKER/LANG/
```

(`git archive HEAD` sends the committed code: commit or stash local changes first. The pipeline
re-checks every dataset file against the manifest's sha256 after the copy.)

## 5. The one command: train and test

💻 Start it inside tmux on the pod, so a dropped SSH connection doesn't stop it:

```sh
pod -t 'cd /workspace/tamka/research/voices && tmux new -s r09 ". ~/.local/bin/env && uv sync --locked --extra gpu && uv run --extra gpu python -m tamka_voices.pipeline --config configs/finetune.LANG.yaml --speaker SPEAKER 2>&1 | tee pipeline.log"'
```

It runs, in order, and stops at the first problem: checks (config, models.lock, dataset, budget)
→ the GPU → fetching Sauti TTS, the codec and Whisper at their pins → a self-test of the training
maths against dia-infer's own decoder (seconds) and a 6-step smoke run with a 2-text listening page
→ the fine-tune → the listening test. Detach with Ctrl+B then D; reattach with
`pod -t 'tmux attach -t r09'`; watch with `pod 'tail -f /workspace/tamka/research/voices/pipeline.log'`.

If the pod or the connection dies: run the same command again. Training resumes from its newest
checkpoint (weights, optimiser, data position), finished steps are skipped, and the GPU-hours cap
counts every session. To stop early on purpose: `pod 'touch /workspace/tamka/research/voices/out/finetune/RUN_NAME/STOP'`
(it saves first), or Ctrl+C in tmux.

If it stops with "CUDA out of memory": on the pod, edit `configs/finetune.LANG.yaml` to set
`train.gradient_checkpointing: true` (or `batch_size: 2` with `grad_accum: 4`, the same 8 clips a
step) **and a new `run_name`** (a resumed run refuses a changed config), then run the command again.

## 6. Pull the results back

💻 Everything except the large weights (`model.pth` is rebuilt from the pinned base model plus
`adapter.pt`; pull it too only if you want it, 3.2 GB):

```sh
rsync -az -e "ssh -i ~/.ssh/tamka_runpod -p $PORT" \
    --exclude 'checkpoints/' --exclude 'codes/' --exclude 'export/model.pth' \
    root@$IP:/workspace/tamka/research/voices/out/finetune/ research/voices/out/finetune/
rsync -az -e "ssh -i ~/.ssh/tamka_runpod -p $PORT" \
    root@$IP:/workspace/tamka/research/voices/budget.json research/voices/budget.json
rsync -az -e "ssh -i ~/.ssh/tamka_runpod -p $PORT" \
    root@$IP:/workspace/tamka/research/voices/pipeline.log research/voices/out/finetune/
ls research/voices/out/finetune/RUN_NAME/listen/listen.html     # check it arrived
```

## 7. Delete the pod (not just stop it)

💻

```sh
! runpodctl remove pod $POD
! runpodctl get pod                 # must list nothing
```

Check the Runpod billing page shows no running pod.

## 8. Settle the budget, listen, record

💻 Replace the run's estimates with the bill (Runpod → Billing; both the run and its smoke run):

```sh
cd research/voices
uv run python -m tamka_voices.budget settle --run RUN_NAME --usd 1.84 --note "Runpod bill"
uv run python -m tamka_voices.budget settle --run RUN_NAME-smoke --usd 0.00 --note "in the bill above"
```

💻 Open `out/finetune/RUN_NAME/listen/listen.html` in a browser (headphones). For each pair, pick
which one is your real recording and say whether each clip sounds right; then the texts with no
recording of yours. Press **Save notes (CSV)** and **Save A/B (CSV)**, then "Show answers and
hints". Count them:

```sh
uv run python -m tamka_voices.eval_voice --config configs/finetune.LANG.yaml --speaker SPEAKER \
    --score ~/Downloads/listen-notes.csv --ab ~/Downloads/ab-notes.csv
```

Copy the ratings into `ratings/<date>-owner-RUN_NAME.csv` (the columns of the Step 4 ratings: no
free-text notes), fill in the **TO FILL** parts of `out/finetune/RUN_NAME/export/MODEL_CARD.md`,
and commit `budget.json` and the ratings. The voice stays research-only until every gate in
docs/12 → Own-voice pipeline is met.

## Nandi

The same steps with `LANG=kln-nandi`, after the owner decides the Nandi base model
(`configs/finetune.kln-nandi.yaml` refuses until `base_model.new_language_ok: true`; docs/12 →
Own-voice pipeline → Nandi). Run it on a new pod, or on the same pod straight after Kiswahili (send
the Nandi dataset in step 4, then run step 5 with the Nandi config before step 6).
