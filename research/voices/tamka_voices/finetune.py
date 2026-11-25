"""Fine-tune a TTS voice on the owner's own recordings (GPU machine; R-09, docs/12).

    uv run python -m tamka_voices.finetune --config configs/finetune.sw.yaml --speaker ID --dry-run
    uv run --extra gpu python -m tamka_voices.finetune --config configs/finetune.sw.yaml \\
        --speaker ID [--resume]                                    # --resume: after a stop

Before anything runs it checks: the config (`ftconfig`), the base model and codec in models.lock
(approved, pinned revision, weights sha256), the dataset (`tamka_voices.dataset`: built, above its
minimum, files matching the manifest), and the budget: the run's estimate (max GPU hours plus
overhead, at the configured price) must fit in what's left in `budget.json`, or it refuses.
`--dry-run` stops there and prints the plan; it needs no GPU.

The loop (this module, standard library) drives a backend (`dia_train.DiaTrainBackend`, PyTorch):
deterministic data order (a seeded shuffle per epoch), validation loss every `eval.every_steps`,
the best weights kept in `checkpoints/best/`, resumable checkpoints (weights, optimiser, scheduler,
RNG and the data cursor) every `checkpoints.every_steps` (the last `keep_last` kept), early
stopping, and a hard stop at `budget.max_gpu_hours` of wall-clock (it saves first). A `STOP` file
in the run folder, Ctrl+C or SIGTERM also stop it cleanly. The chosen checkpoint is exported to
`export/` (merged weights for dia-infer, the adapter, a filled-in model card).

Everything is logged to files in `out/finetune/<run_name>/` (train.log, metrics.jsonl, run.json):
no external tracker. The run's cost estimate is kept up to date in the budget ledger.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import random
import shutil
import signal
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType
from typing import Any, Protocol

from tamka_voices import DEFAULT_LOCK, DEFAULT_OUT, VOICES_DIR
from tamka_voices.budget import BudgetError, Ledger, load_ledger
from tamka_voices.dataset import DatasetError, load_dataset, verify_files
from tamka_voices.ftconfig import (
    ConfigError,
    FinetuneConfig,
    check_against_lock,
    load_config,
)
from tamka_voices.lock import Lock, LockError, load_lock

MODEL_CARD_TEMPLATE = VOICES_DIR / "model-card-template.md"
STATE_FILE = "state.json"


class FinetuneError(RuntimeError):
    pass


@dataclass(frozen=True)
class StepStats:
    loss: float
    lr: float
    grad_norm: float


class TrainBackend(Protocol):
    """What the loop needs from a model. `dia_train.DiaTrainBackend` is the real one."""

    def prepare(
        self, train: Sequence[dict[str, Any]], val: Sequence[dict[str, Any]], dataset_dir: Path
    ) -> None:
        """Load the base model, set up LoRA or full fine-tuning, encode the audio (cached)."""

    def train_step(self, micro_batches: Sequence[Sequence[str]]) -> StepStats:
        """One optimiser step over `grad_accum` micro-batches of clip ids."""
        ...

    def validate(self) -> float:
        """Mean loss on the validation clips (no sampling: deterministic)."""
        ...

    def save(self, ckpt_dir: Path, with_optimizer: bool) -> None: ...

    def load(self, ckpt_dir: Path) -> None: ...

    def export(self, ckpt_dir: Path, out_dir: Path) -> dict[str, Any]:
        """Weights for inference (dia-infer layout) in `out_dir`; returns file names and hashes."""
        ...

    def describe(self) -> dict[str, Any]: ...


@dataclass
class RunState:
    step: int = 0
    epoch: int = 0
    cursor: int = 0  # position in the epoch's shuffled order
    best_val: float | None = None
    best_step: int | None = None
    evals_since_best: int = 0
    elapsed_s: float = 0.0  # wall-clock of every session of this run so far
    config_sha256: str = ""
    manifest_sha256: str = ""
    sessions: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> RunState:
        return cls(**{f.name: data[f.name] for f in dataclasses.fields(cls) if f.name in data})


class DataOrder:
    """Train clip ids in a seeded shuffle per epoch; the cursor makes it resumable exactly."""

    def __init__(self, ids: Sequence[str], seed: int, state: RunState) -> None:
        if not ids:
            raise FinetuneError("no training clips")
        self.ids = sorted(ids)
        self.seed = seed
        self.state = state
        self._order = self._epoch_order(state.epoch)

    def _epoch_order(self, epoch: int) -> list[str]:
        order = list(self.ids)
        random.Random(f"{self.seed}:{epoch}").shuffle(order)
        return order

    def take(self, n: int) -> list[str]:
        out: list[str] = []
        while len(out) < n:
            if self.state.cursor >= len(self._order):
                self.state.epoch += 1
                self.state.cursor = 0
                self._order = self._epoch_order(self.state.epoch)
            out.append(self._order[self.state.cursor])
            self.state.cursor += 1
        return out


def lr_lambda(warmup: int, total: int, min_ratio: float) -> Callable[[int], float]:
    """The learning-rate factor per step: linear warm-up, then cosine decay to `min_ratio` of the
    peak at `total` steps (the backend hands it to torch's LambdaLR)."""

    def factor(step: int) -> float:
        if warmup and step < warmup:
            return (step + 1) / warmup
        progress = min(1.0, (step - warmup) / max(1, total - warmup))
        return min_ratio + (1 - min_ratio) * 0.5 * (1 + math.cos(math.pi * progress))

    return factor


def run_dir_for(cfg: FinetuneConfig, out: Path = DEFAULT_OUT) -> Path:
    return out / "finetune" / cfg.run_name


def dataset_dir_for(cfg: FinetuneConfig, out: Path = DEFAULT_OUT) -> Path:
    return out / "datasets" / cfg.speaker_id / cfg.lang


def _step_dirs(ckpt_root: Path) -> list[Path]:
    if not ckpt_root.is_dir():
        return []
    dirs = [
        p
        for p in ckpt_root.glob("step-*")
        if p.is_dir() and not p.name.endswith(".part") and (p / STATE_FILE).exists()
    ]
    return sorted(dirs, key=lambda p: int(p.name.split("-")[1]))


def latest_checkpoint(run_dir: Path) -> Path | None:
    dirs = _step_dirs(run_dir / "checkpoints")
    return dirs[-1] if dirs else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def plan(cfg: FinetuneConfig, train_lines: int, train_minutes: float) -> dict[str, Any]:
    clips_per_step = cfg.train.batch_size * cfg.train.grad_accum
    return {
        "run_name": cfg.run_name,
        "lang": cfg.lang,
        "speaker": cfg.speaker,
        "method": cfg.method,
        "base_model": f"{cfg.base_model.name}@{cfg.base_model.revision[:8]}",
        "train_lines": train_lines,
        "train_minutes": round(train_minutes, 2),
        "max_steps": cfg.train.max_steps,
        "clips_per_step": clips_per_step,
        "epochs": round(cfg.train.max_steps * clips_per_step / max(1, train_lines), 1),
        "gpu": cfg.budget.gpu,
        "price_usd_per_hour": cfg.budget.price_usd_per_hour,
        "max_gpu_hours": cfg.budget.max_gpu_hours,
        "overhead_hours": cfg.budget.overhead_hours,
        "estimate_usd": cfg.budget.estimate_usd,
    }


def preflight(
    cfg: FinetuneConfig, lock: Lock, dataset_dir: Path, ledger: Ledger, verify: bool = True
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """Every check before a GPU second is spent. Returns (manifest rows, data card, plan)."""
    check_against_lock(cfg, lock)
    rows, card = load_dataset(dataset_dir)
    if card.get("lang") != cfg.lang or card.get("speaker") != cfg.speaker:
        raise DatasetError(f"{dataset_dir} is for {card.get('speaker')}/{card.get('lang')}")
    minutes = float(card["totals"]["minutes"])
    if minutes < cfg.dataset.min_minutes:
        raise DatasetError(
            f"{minutes:.1f} min in the dataset, the config needs {cfg.dataset.min_minutes:.0f}"
        )
    if verify:
        verify_files(dataset_dir, rows)
    train = [r for r in rows if r["split"] == "train"]
    val = [r for r in rows if r["split"] == "val"]
    if not train or not val:
        raise DatasetError("the dataset needs train and val clips")
    train_minutes = sum(float(r["seconds"]) for r in train) / 60
    the_plan = plan(cfg, len(train), train_minutes)
    ledger.check(cfg.budget.estimate_usd, f"run {cfg.run_name}", run_id=cfg.run_name)
    return rows, card, the_plan


def smoke_config(cfg: FinetuneConfig) -> FinetuneConfig:
    """A few steps end to end, to check the GPU stack before the real run (its own run folder)."""
    return dataclasses.replace(
        cfg,
        run_name=f"{cfg.run_name}-smoke",
        train=dataclasses.replace(cfg.train, max_steps=6, log_every=1, warmup_steps=2),
        eval=dataclasses.replace(cfg.eval, every_steps=3, early_stop_patience=0),
        checkpoints=dataclasses.replace(cfg.checkpoints, every_steps=3, keep_last=1),
        budget=dataclasses.replace(cfg.budget, max_gpu_hours=0.25, overhead_hours=0.0),
    )


class Trainer:
    """The training loop. Pure Python: the backend does the tensor work."""

    def __init__(
        self,
        cfg: FinetuneConfig,
        backend: TrainBackend,
        run_dir: Path,
        ledger: Ledger,
        clock: Callable[[], float] = time.monotonic,
        log: Callable[[str], None] = print,
    ) -> None:
        self.cfg = cfg
        self.backend = backend
        self.run_dir = run_dir
        self.ckpt_root = run_dir / "checkpoints"
        self.ledger = ledger
        self.clock = clock
        self._print = log
        self.stop_requested: str | None = None
        self.state = RunState(config_sha256=cfg.sha256)

    # logging -------------------------------------------------------------------------------
    def log(self, message: str) -> None:
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        with (self.run_dir / "train.log").open("a", encoding="utf-8") as f:
            f.write(f"{stamp} {message}\n")
        self._print(message)

    def metric(self, row: dict[str, Any]) -> None:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        with (self.run_dir / "metrics.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

    # checkpoints ---------------------------------------------------------------------------
    def _save_dir(self, final: Path, with_optimizer: bool, extra: dict[str, Any]) -> None:
        part = final.with_name(final.name + ".part")
        if part.exists():
            shutil.rmtree(part)
        part.mkdir(parents=True)
        self.backend.save(part, with_optimizer=with_optimizer)
        _write_json(part / STATE_FILE, {**self.state.to_json(), **extra})
        old = final.with_name(final.name + ".old")
        if final.exists():
            if old.exists():
                shutil.rmtree(old)
            final.rename(old)
        part.rename(final)
        if old.exists():
            shutil.rmtree(old)

    def save_step(self) -> Path:
        target = self.ckpt_root / f"step-{self.state.step:06d}"
        self._save_dir(target, self.cfg.checkpoints.save_optimizer, {"kind": "step"})
        for stale in _step_dirs(self.ckpt_root)[: -self.cfg.checkpoints.keep_last]:
            shutil.rmtree(stale)
        self.log(f"checkpoint {target.name}")
        return target

    def save_best(self) -> None:
        self._save_dir(self.ckpt_root / "best", False, {"kind": "best"})

    def export_choice(self) -> Path | None:
        if self.cfg.checkpoints.export == "best" and (self.ckpt_root / "best").exists():
            return self.ckpt_root / "best"
        return latest_checkpoint(self.run_dir)

    # budget --------------------------------------------------------------------------------
    def elapsed(self, t0: float) -> float:
        return self.state.elapsed_s + (self.clock() - t0)

    def record_planned(self) -> None:
        """At the start: the whole planned cost counts against the cap (if the pod dies, it
        still does) until the run ends cleanly or the bill settles it."""
        b = self.cfg.budget
        self.ledger.record_estimate(
            self.cfg.run_name,
            b.estimate_usd,
            b.estimate_hours,
            f"{self.cfg.run_name}: planned {b.max_gpu_hours} h training + {b.overhead_hours} h "
            f"overhead at ${b.price_usd_per_hour}/h on {b.gpu} (estimate; settle with the bill)",
        )
        self.ledger.save()

    def record_measured(self) -> None:
        """At a clean end: training wall-clock so far plus the overhead allowance."""
        b = self.cfg.budget
        hours = self.state.elapsed_s / 3600 + b.overhead_hours
        self.ledger.record_estimate(
            self.cfg.run_name,
            hours * b.price_usd_per_hour,
            hours,
            f"{self.cfg.run_name}: {self.state.elapsed_s / 3600:.2f} h training + "
            f"{b.overhead_hours} h overhead at ${b.price_usd_per_hour}/h on {b.gpu} "
            "(estimate; settle with the bill)",
        )
        self.ledger.save()

    # the loop ------------------------------------------------------------------------------
    def resume(self) -> None:
        ckpt = latest_checkpoint(self.run_dir)
        if ckpt is None:
            raise FinetuneError(f"--resume: no checkpoint in {self.ckpt_root}")
        saved = json.loads((ckpt / STATE_FILE).read_text("utf-8"))
        state = RunState.from_json(saved)
        if state.config_sha256 != self.cfg.sha256:
            raise FinetuneError(
                f"{ckpt.name} was trained with another config (sha256 "
                f"{state.config_sha256[:12]}); use a new run_name for a changed config"
            )
        if state.manifest_sha256 != self.state.manifest_sha256:
            raise FinetuneError(f"{ckpt.name} was trained on another dataset; use a new run_name")
        self.backend.load(ckpt)
        self.state = state
        self.log(f"resumed from {ckpt.name} (step {state.step}, epoch {state.epoch})")

    def run(
        self,
        train: Sequence[dict[str, Any]],
        val: Sequence[dict[str, Any]],
        dataset_dir: Path,
        manifest_sha256: str,
        resume: bool,
    ) -> dict[str, Any]:
        t0 = self.clock()
        self.state.manifest_sha256 = manifest_sha256
        existing = latest_checkpoint(self.run_dir)
        if existing is not None and not resume:
            raise FinetuneError(
                f"{self.run_dir} already has checkpoints: pass --resume to carry on, or change "
                "run_name for a new run"
            )
        stop_file = self.run_dir / "STOP"
        if resume and stop_file.exists():
            stop_file.unlink()
            self.log("removed the STOP file from the last session")
        self.record_planned()
        self.backend.prepare(train, val, dataset_dir)
        if resume:
            self.resume()
        session: dict[str, Any] = {
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "from_step": self.state.step,
        }
        order = DataOrder([r["id"] for r in train], self.cfg.train.seed, self.state)
        t, e, c, b = self.cfg.train, self.cfg.eval, self.cfg.checkpoints, self.cfg.budget
        reason = "max_steps"
        saved_at = self.state.step
        while self.state.step < t.max_steps:
            if self.elapsed(t0) >= b.max_gpu_hours * 3600:
                reason = "max_gpu_hours"
                self.log(f"stopping: {b.max_gpu_hours} GPU hours reached")
                break
            if stop_file.exists():
                reason = "stop_file"
                self.log("stopping: STOP file found")
                break
            if self.stop_requested:
                reason = self.stop_requested
                self.log(f"stopping: {reason}")
                break
            micro = [order.take(t.batch_size) for _ in range(t.grad_accum)]
            stats = self.backend.train_step(micro)
            self.state.step += 1
            step = self.state.step
            if not math.isfinite(stats.loss):
                raise FinetuneError(
                    f"step {step}: loss is {stats.loss}; stopping (last good "
                    f"checkpoint step {saved_at})"
                )
            if step % t.log_every == 0 or step == 1:
                self.metric(
                    {
                        "kind": "train",
                        "step": step,
                        "loss": round(stats.loss, 5),
                        "lr": stats.lr,
                        "grad_norm": round(stats.grad_norm, 4),
                        "epoch": self.state.epoch,
                        "elapsed_s": round(self.elapsed(t0), 1),
                    }
                )
                self.log(f"step {step}/{t.max_steps} loss {stats.loss:.4f} lr {stats.lr:.2e}")
            if step % e.every_steps == 0:
                val_loss = self.backend.validate()
                best = self.state.best_val is None or val_loss < self.state.best_val
                if best:
                    self.state.best_val, self.state.best_step = val_loss, step
                    self.state.evals_since_best = 0
                else:
                    self.state.evals_since_best += 1
                self.metric(
                    {"kind": "val", "step": step, "val_loss": round(val_loss, 5), "best": best}
                )
                self.log(f"step {step} val loss {val_loss:.4f}" + (" (best)" if best else ""))
                if best and c.keep_best:
                    self.state.elapsed_s = self.elapsed(t0)
                    t0 = self.clock()
                    self.save_best()
                if e.early_stop_patience and self.state.evals_since_best >= e.early_stop_patience:
                    reason = "early_stop"
                    self.log(f"stopping: no better val loss in {e.early_stop_patience} evals")
                    break
            if step % c.every_steps == 0:
                self.state.elapsed_s = self.elapsed(t0)
                t0 = self.clock()
                self.save_step()
                saved_at = step
        self.state.elapsed_s = self.elapsed(t0)
        t0 = self.clock()
        if self.state.step != saved_at or latest_checkpoint(self.run_dir) is None:
            self.save_step()
        session.update(
            {
                "ended_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "to_step": self.state.step,
                "reason": reason,
            }
        )
        self.state.sessions.append(session)
        latest = latest_checkpoint(self.run_dir)
        if latest is not None:  # keep the session list with the newest checkpoint
            _write_json(latest / STATE_FILE, {**self.state.to_json(), "kind": "step"})
        self.record_measured()
        return {
            "reason": reason,
            "step": self.state.step,
            "best_step": self.state.best_step,
            "best_val": self.state.best_val,
            "elapsed_hours": round(self.state.elapsed_s / 3600, 3),
        }


BackendFactory = Callable[[FinetuneConfig, Lock, Path, Path, Callable[[str], None]], TrainBackend]


def dia_backend(
    cfg: FinetuneConfig, lock: Lock, model_dir: Path, run_dir: Path, log: Callable[[str], None]
) -> TrainBackend:
    """The real backend (PyTorch, the `gpu` extra); imported only here."""
    from tamka_voices.dia_train import DiaTrainBackend

    return DiaTrainBackend(cfg, lock, model_dir, run_dir, log)


def fill_model_card(
    template: str,
    cfg: FinetuneConfig,
    card: dict[str, Any],
    result: dict[str, Any],
    exported: dict[str, Any],
    lock: Lock,
    backend_info: dict[str, Any],
) -> str:
    base = next(m for m in lock.raw["models"] if m["name"] == cfg.base_model.name)
    codec = lock.raw.get("components", [])
    codec_attr = next((c["attribution"] for c in codec if c["name"] == cfg.base_model.codec), "")
    hours = float(result.get("elapsed_hours") or 0.0)
    cost = (hours + cfg.budget.overhead_hours) * cfg.budget.price_usd_per_hour
    values = {
        "run_name": cfg.run_name,
        "lang": cfg.lang,
        "speaker": cfg.speaker_id,
        "date": datetime.now(UTC).date().isoformat(),
        "base_model": f"{base['repo_id']} ({cfg.base_model.name})",
        "base_revision": cfg.base_model.revision,
        "base_licence": base["licence"],
        "base_attribution": base["attribution"],
        "codec_attribution": codec_attr,
        "method": cfg.method
        if cfg.method == "full"
        else (
            f"LoRA rank {cfg.lora.rank}, alpha {cfg.lora.alpha:g}, on "
            + ", ".join(f"`{t}`" for t in cfg.lora.targets)
        ),
        "config": f"{cfg.path.name} (sha256 {cfg.sha256[:12]})",
        "consent_version": str(card["consent"]["version"]),
        "consent_date": str(card["consent"]["date"]),
        "consent_product_voice": "yes" if card["consent"]["product_voice"] else "no",
        "consent_share": "yes" if card["consent"]["share_recordings"] else "no",
        "data_minutes": f"{card['totals']['minutes']:.1f}",
        "data_lines": str(card["totals"]["lines"]),
        "splits": ", ".join(
            f"{k} {v['lines']} lines / {v['minutes']:.1f} min" for k, v in card["splits"].items()
        ),
        "manifest_sha256": str(card.get("manifest_sha256")),
        "steps": str(result["step"]),
        "stop_reason": str(result["reason"]),
        "best_step": str(result.get("best_step")),
        "best_val": f"{result['best_val']:.4f}" if result.get("best_val") is not None else "n/a",
        "gpu": cfg.budget.gpu,
        "gpu_hours": f"{hours:.2f}",
        "cost_estimate": f"{cost:.2f}",
        "hardware": json.dumps(backend_info, ensure_ascii=False),
        "files": "\n".join(
            f"| `{name}` | `{digest}` |"
            for name, digest in sorted(exported.get("files", {}).items())
        ),
        "exported_checkpoint": str(exported.get("checkpoint")),
    }
    text = template
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def main(
    argv: list[str] | None = None,
    make_backend: BackendFactory | None = None,
    out: Path = DEFAULT_OUT,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--speaker", help="the studio speaker id (overrides the config)")
    ap.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    ap.add_argument("--resume", action="store_true", help="carry on from the newest checkpoint")
    ap.add_argument("--dry-run", action="store_true", help="checks and the plan only (no GPU)")
    ap.add_argument("--smoke", action="store_true", help="6 steps end to end, own run folder")
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config).with_speaker(args.speaker)
        if args.smoke:
            cfg = smoke_config(cfg)
        lock = load_lock(args.lock)
        ledger = load_ledger(cfg.budget.ledger_path())
        dataset_dir = dataset_dir_for(cfg, out)
        rows, card, the_plan = preflight(cfg, lock, dataset_dir, ledger, verify=not args.dry_run)
    except (ConfigError, LockError, DatasetError, BudgetError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(the_plan, indent=2))
    if args.dry_run:
        print(
            f"dry run: checks passed; estimated ${cfg.budget.estimate_usd:.2f} of "
            f"${ledger.remaining_usd:.2f} left"
        )
        return 0
    return train_and_export(
        cfg, lock, ledger, rows, card, dataset_dir, args.resume, out, make_backend
    )


def train_and_export(
    cfg: FinetuneConfig,
    lock: Lock,
    ledger: Ledger,
    rows: Sequence[dict[str, Any]],
    card: dict[str, Any],
    dataset_dir: Path,
    resume: bool,
    out: Path,
    make_backend: BackendFactory | None = None,
    clock: Callable[[], float] = time.monotonic,
    install_signals: bool = True,
) -> int:
    run_dir = run_dir_for(cfg, out)
    model_dir = out / "models" / cfg.base_model.name
    factory = make_backend or dia_backend
    trainer = Trainer(
        cfg, factory(cfg, lock, model_dir, run_dir, print), run_dir, ledger, clock=clock
    )
    backend = trainer.backend

    def on_signal(signum: int, _frame: FrameType | None) -> None:
        trainer.stop_requested = signal.Signals(signum).name.lower()

    if install_signals:
        signal.signal(signal.SIGTERM, on_signal)
        signal.signal(signal.SIGINT, on_signal)
    record: dict[str, Any] = {
        "run_name": cfg.run_name,
        "status": "running",
        "config": cfg.to_json(),
        "config_sha256": cfg.sha256,
        "dataset": {
            "dir": str(dataset_dir),
            "manifest_sha256": card.get("manifest_sha256"),
            "minutes": card["totals"]["minutes"],
            "lines": card["totals"]["lines"],
            "splits": card["splits"],
            "consent": card["consent"],
        },
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    _write_json(run_dir / "run.json", record)
    train = [r for r in rows if r["split"] == "train"]
    val = [r for r in rows if r["split"] == "val"]
    try:
        result = trainer.run(train, val, dataset_dir, str(card.get("manifest_sha256")), resume)
    except FinetuneError as exc:
        record.update({"status": "failed", "error": str(exc)})
        _write_json(run_dir / "run.json", record)
        print(f"error: {exc}", file=sys.stderr)
        return 1
    chosen = trainer.export_choice()
    if chosen is None:
        raise FinetuneError("no checkpoint to export")  # pragma: no cover - run() always saves
    exported = backend.export(chosen, run_dir / "export")
    exported["checkpoint"] = chosen.name
    info = backend.describe()
    template = MODEL_CARD_TEMPLATE.read_text("utf-8")
    (run_dir / "export" / "MODEL_CARD.md").write_text(
        fill_model_card(template, cfg, card, result, exported, lock, info), encoding="utf-8"
    )
    record.update(
        {
            "status": "done"
            if result["reason"] in ("max_steps", "early_stop")
            else f"stopped:{result['reason']}",
            "result": result,
            "export": exported,
            "backend": info,
            "ended_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
    )
    _write_json(run_dir / "run.json", record)
    print(
        f"exported {chosen.name} to {run_dir / 'export'} ({result['reason']}, step "
        f"{result['step']}, {result['elapsed_hours']} h)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
