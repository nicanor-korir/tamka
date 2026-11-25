"""One command on the rented GPU: check, fetch, fine-tune, then the listening test (R-09).

    uv run --extra gpu python -m tamka_voices.pipeline --config configs/finetune.sw.yaml \\
        --speaker ID

In order, stopping at the first problem (before money is spent wherever it can):

1. **Checks**: the config, models.lock (approved, pinned, hashes), the dataset synced from the Mac
   (above its minimum, every file matching the manifest) and the budget (`budget.json`: the run's
   estimate must fit in what's left).
2. **GPU**: CUDA visible, enough memory for the method (LoRA 16 GB, full 40 GB).
3. **Models**: `fetch_models` for the base model and the ASR hint model, at their pins.
4. **Self-test**: `tests/test_dia_train.py` (the training maths against dia-infer's own decoder,
   on a tiny model; seconds), then a **smoke run**: 6 steps, export, 2 listening texts, in its own
   run folder. Skip with --no-smoke once it has passed on this machine.
5. **Fine-tune** (`finetune`; resumes by itself if the run folder has checkpoints; skipped if the
   run is already exported).
6. **Listening test** (`eval_voice`): clips, listen-sheet.csv, listen.html.
7. Prints what to copy back. Then delete the pod (research/voices/RUNPOD.md).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from tamka_voices import DEFAULT_LOCK, DEFAULT_OUT, VOICES_DIR
from tamka_voices.budget import BudgetError, load_ledger
from tamka_voices.dataset import DatasetError
from tamka_voices.finetune import (
    FinetuneError,
    dataset_dir_for,
    latest_checkpoint,
    preflight,
    run_dir_for,
    smoke_config,
    train_and_export,
)
from tamka_voices.ftconfig import ConfigError, FinetuneConfig, load_config
from tamka_voices.lock import LockError, load_lock

MIN_VRAM_GB = {"lora": 16.0, "full": 40.0}


def check_gpu(cfg: FinetuneConfig) -> str:
    import torch

    if not torch.cuda.is_available():
        raise FinetuneError("no CUDA GPU visible (nvidia-smi; a CUDA 13 driver for torch 2.13)")
    props = torch.cuda.get_device_properties(0)
    vram = props.total_memory / 2**30
    need = MIN_VRAM_GB[cfg.method]
    if vram < need:
        raise FinetuneError(f"{props.name} has {vram:.0f} GB; {cfg.method} needs {need:.0f} GB")
    return f"{props.name}, {vram:.0f} GB, torch {torch.__version__}, CUDA {torch.version.cuda}"


def fetch(cfg: FinetuneConfig) -> None:
    from tamka_voices.fetch_models import HfHub
    from tamka_voices.fetch_models import run as fetch_run

    lock = load_lock(DEFAULT_LOCK)
    names = [cfg.base_model.name] + ([cfg.listen.asr_hint] if cfg.listen.asr_hint else [])
    fetch_run(lock, DEFAULT_OUT, HfHub(), names)


def train(cfg: FinetuneConfig, out: Path) -> None:
    lock = load_lock(DEFAULT_LOCK)
    ledger = load_ledger(cfg.budget.ledger_path())
    dataset_dir = dataset_dir_for(cfg, out)
    rows, card, plan = preflight(cfg, lock, dataset_dir, ledger)
    print(json.dumps(plan, indent=2))
    run_dir = run_dir_for(cfg, out)
    record = run_dir / "run.json"
    if (run_dir / "export" / "model.pth").exists() and record.exists():
        status = json.loads(record.read_text("utf-8")).get("status", "")
        if status == "done":
            print(f"{cfg.run_name}: already trained and exported; skipping training")
            return
    resume = latest_checkpoint(run_dir) is not None
    code = train_and_export(cfg, lock, ledger, rows, card, dataset_dir, resume, out)
    if code != 0:
        raise FinetuneError(f"finetune {cfg.run_name} failed (see {run_dir / 'train.log'})")


def listen(cfg: FinetuneConfig, out: Path, limit: int | None = None) -> None:
    from tamka_voices.eval_voice import run_listening

    asr_name = None if limit is not None else cfg.listen.asr_hint
    rows = run_listening(cfg, load_lock(DEFAULT_LOCK), out, limit=limit, asr_name=asr_name)
    print(f"listening test: {len(rows)} clips in {run_dir_for(cfg, out) / 'listen'}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--speaker")
    ap.add_argument("--no-smoke", action="store_true", help="skip the self-test and smoke run")
    ap.add_argument("--no-fetch", action="store_true", help="models are already in out/models")
    args = ap.parse_args(argv)
    started = time.monotonic()
    out = DEFAULT_OUT
    try:
        cfg = load_config(args.config).with_speaker(args.speaker)
        lock = load_lock(DEFAULT_LOCK)
        ledger = load_ledger(cfg.budget.ledger_path())
        print(f"1/6 checks: {cfg.run_name} ({cfg.lang}, {cfg.method})")
        preflight(cfg, lock, dataset_dir_for(cfg, out), ledger)
        print(
            f"   budget: estimate ${cfg.budget.estimate_usd:.2f}, "
            f"${ledger.remaining_usd:.2f} left of ${ledger.cap_usd:.2f}"
        )
        print(f"2/6 GPU: {check_gpu(cfg)}")
        if not args.no_fetch:
            print("3/6 models")
            fetch(cfg)
        if not args.no_smoke:
            print("4/6 self-test and smoke run")
            subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "tests/test_dia_train.py"],
                cwd=VOICES_DIR,
                check=True,
            )
            smoke = smoke_config(cfg)
            train(smoke, out)
            listen(smoke, out, limit=2)
        print("5/6 fine-tune")
        train(cfg, out)
        print("6/6 listening test")
        listen(cfg, out)
    except (ConfigError, LockError, DatasetError, BudgetError, FinetuneError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError:
        print("error: the self-test failed; nothing was trained", file=sys.stderr)
        return 2
    hours = (time.monotonic() - started) / 3600
    run_dir = run_dir_for(cfg, out)
    print(
        f"done in {hours:.2f} h. Copy back (research/voices/RUNPOD.md → Pull results):\n"
        f"  {run_dir}/listen/  {run_dir}/export/MODEL_CARD.md  {run_dir}/export/adapter.pt\n"
        f"  {run_dir}/run.json  {run_dir}/train.log  {run_dir}/metrics.jsonl  budget.json\n"
        "Then DELETE THE POD."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
