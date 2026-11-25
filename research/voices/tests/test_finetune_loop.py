"""tamka_voices.finetune: the loop, checkpoints, resume, the budget guard and the GPU-hours cap.

The backend is a fake (no PyTorch): its "weights" are a counter, so resuming exactly is visible.
The real backend's maths is tested in test_dia_train.py (skipped without torch).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from tamka_voices.budget import BudgetError, load_ledger
from tamka_voices.dataset import load_dataset
from tamka_voices.finetune import (
    DataOrder,
    FinetuneError,
    RunState,
    StepStats,
    TrainBackend,
    Trainer,
    latest_checkpoint,
    lr_lambda,
    main,
    preflight,
    run_dir_for,
    smoke_config,
)
from tamka_voices.ftconfig import FinetuneConfig
from tamka_voices.lock import Lock
from tests.voice_helpers import SPEAKER, built_dataset, make_config


class FakeBackend:
    def __init__(
        self,
        run_dir: Path,
        stop_after: int | None = None,
        val_losses: Sequence[float] | None = None,
        losses: Sequence[float] | None = None,
    ) -> None:
        self.run_dir = run_dir
        self.weights = 0
        self.batches: list[list[list[str]]] = []
        self.prepared = 0
        self.stop_after = stop_after
        self.val_losses = list(val_losses or [])
        self.losses = list(losses or [])
        self.saved: list[str] = []

    def prepare(
        self, train: Sequence[dict[str, Any]], val: Sequence[dict[str, Any]], dataset_dir: Path
    ) -> None:
        self.prepared += 1
        self.n_val = len(val)

    def train_step(self, micro_batches: Sequence[Sequence[str]]) -> StepStats:
        self.batches.append([list(m) for m in micro_batches])
        self.weights += 1
        if self.stop_after is not None and self.weights == self.stop_after:
            (self.run_dir / "STOP").write_text("", "utf-8")
        loss = self.losses.pop(0) if self.losses else 1.0 / self.weights
        return StepStats(loss=loss, lr=1e-4, grad_norm=0.5)

    def validate(self) -> float:
        return self.val_losses.pop(0) if self.val_losses else 1.0 / self.weights

    def save(self, ckpt_dir: Path, with_optimizer: bool) -> None:
        (ckpt_dir / "trainable.json").write_text(json.dumps({"weights": self.weights}), "utf-8")
        if with_optimizer:
            (ckpt_dir / "optimizer.json").write_text("{}", "utf-8")
        self.saved.append(ckpt_dir.name)

    def load(self, ckpt_dir: Path) -> None:
        self.weights = json.loads((ckpt_dir / "trainable.json").read_text("utf-8"))["weights"]

    def export(self, ckpt_dir: Path, out_dir: Path) -> dict[str, Any]:
        out_dir.mkdir(parents=True, exist_ok=True)
        weights = json.loads((ckpt_dir / "trainable.json").read_text("utf-8"))["weights"]
        (out_dir / "model.pth").write_text(f"weights {weights}", "utf-8")
        digest = hashlib.sha256((out_dir / "model.pth").read_bytes()).hexdigest()
        return {"dir": str(out_dir), "files": {"model.pth": digest}}

    def describe(self) -> dict[str, Any]:
        return {"device": "fake", "trainable_params": 1}


def _cfg(tmp_path: Path, content_dir: Path, **train: Any) -> FinetuneConfig:
    overrides = {
        "train": {"max_steps": 12, "batch_size": 2, "grad_accum": 2, "log_every": 1, **train},
        "eval": {"every_steps": 3, "early_stop_patience": 0},
        "checkpoints": {"every_steps": 4, "keep_last": 2},
    }
    cfg, _paths = built_dataset(tmp_path, content_dir, n=12, overrides=overrides)
    return cfg


def _run(
    cfg: FinetuneConfig,
    tmp_path: Path,
    backend: FakeBackend,
    resume: bool = False,
    clock: Callable[[], float] | None = None,
) -> tuple[Trainer, dict[str, Any]]:
    out = tmp_path / "out"
    rows, card = load_dataset(out / "datasets" / SPEAKER / cfg.lang)
    ledger = load_ledger(cfg.budget.ledger_path())
    trainer = Trainer(
        cfg,
        backend,
        run_dir_for(cfg, out),
        ledger,
        log=lambda _: None,
        **({"clock": clock} if clock else {}),
    )
    train = [r for r in rows if r["split"] == "train"]
    val = [r for r in rows if r["split"] == "val"]
    ds = out / "datasets" / SPEAKER / cfg.lang
    result = trainer.run(train, val, ds, str(card["manifest_sha256"]), resume)
    return trainer, result


def test_runs_to_max_steps_with_checkpoints_and_logs(tmp_path: Path, content_dir: Path) -> None:
    cfg = _cfg(tmp_path, content_dir)
    run_dir = run_dir_for(cfg, tmp_path / "out")
    backend = FakeBackend(run_dir)
    _trainer, result = _run(cfg, tmp_path, backend)
    assert result["reason"] == "max_steps" and result["step"] == 12
    assert backend.prepared == 1 and backend.weights == 12
    # Every step is 2 micro-batches of 2 clip ids.
    assert all(len(b) == 2 and all(len(m) == 2 for m in b) for b in backend.batches)
    steps = sorted(p.name for p in (run_dir / "checkpoints").glob("step-*"))
    assert steps == ["step-000008", "step-000012"]  # keep_last 2 of 4, 8, 12
    assert (run_dir / "checkpoints" / "best" / "state.json").exists()
    assert not list((run_dir / "checkpoints").glob("*.part"))
    metrics = [json.loads(x) for x in (run_dir / "metrics.jsonl").read_text("utf-8").splitlines()]
    assert sum(1 for m in metrics if m["kind"] == "train") == 12
    assert [m["step"] for m in metrics if m["kind"] == "val"] == [3, 6, 9, 12]
    assert "step 12/12" in (run_dir / "train.log").read_text("utf-8")
    state = json.loads((run_dir / "checkpoints" / "step-000012" / "state.json").read_text())
    assert state["step"] == 12 and state["config_sha256"] == cfg.sha256
    assert state["sessions"][0]["reason"] == "max_steps"


def test_resume_continues_exactly(tmp_path: Path, content_dir: Path) -> None:
    whole = tmp_path / "whole"
    split = tmp_path / "split"
    whole.mkdir()
    split.mkdir()
    cfg_a = _cfg(whole, content_dir)
    ref = FakeBackend(run_dir_for(cfg_a, whole / "out"))
    _run(cfg_a, whole, ref)

    cfg_b = _cfg(split, content_dir)
    first = FakeBackend(run_dir_for(cfg_b, split / "out"), stop_after=6)
    _trainer, result = _run(cfg_b, split, first)
    assert result["reason"] == "stop_file" and result["step"] == 6
    with pytest.raises(FinetuneError, match="pass --resume"):
        _run(cfg_b, split, FakeBackend(run_dir_for(cfg_b, split / "out")))
    second = FakeBackend(run_dir_for(cfg_b, split / "out"))
    _trainer, result = _run(cfg_b, split, second, resume=True)
    assert result["reason"] == "max_steps" and result["step"] == 12
    assert second.weights == 12
    # Same data order as the uninterrupted run, step for step.
    assert first.batches + second.batches == ref.batches
    state = json.loads(
        (latest_checkpoint(run_dir_for(cfg_b, split / "out")) / "state.json").read_text()  # type: ignore[operator]
    )
    assert [s["reason"] for s in state["sessions"]] == ["stop_file", "max_steps"]


def test_resume_refuses_a_changed_config(tmp_path: Path, content_dir: Path) -> None:
    cfg = _cfg(tmp_path, content_dir)
    run_dir = run_dir_for(cfg, tmp_path / "out")
    _run(cfg, tmp_path, FakeBackend(run_dir, stop_after=4))
    changed = make_config(
        tmp_path,
        "sw",
        {
            "train": {
                "max_steps": 12,
                "batch_size": 2,
                "grad_accum": 2,
                "log_every": 1,
                "lr": 2e-4,
            },
            "eval": {"every_steps": 3, "early_stop_patience": 0},
            "checkpoints": {"every_steps": 4, "keep_last": 2},
            "dataset": {
                "min_minutes": 0.01,
                "recommended_minutes": 0.02,
                "split": {"min_val_lines": 1, "min_test_lines": 1},
            },
        },
    )
    with pytest.raises(FinetuneError, match="another config"):
        _run(changed, tmp_path, FakeBackend(run_dir), resume=True)


def test_gpu_hours_cap_stops_and_saves(tmp_path: Path, content_dir: Path) -> None:
    cfg = _cfg(tmp_path, content_dir)
    capped = make_config(
        tmp_path,
        "sw",
        {
            "train": {"max_steps": 12, "batch_size": 2, "grad_accum": 2, "log_every": 1},
            "eval": {"every_steps": 3, "early_stop_patience": 0},
            "checkpoints": {"every_steps": 100, "keep_last": 2},
            "budget": {"max_gpu_hours": 0.5},
            "dataset": {
                "min_minutes": 0.01,
                "recommended_minutes": 0.02,
                "split": {"min_val_lines": 1, "min_test_lines": 1},
            },
        },
    )
    assert cfg.lang == capped.lang
    ticks = iter(range(0, 10**6, 300))  # every clock read is 5 minutes later
    run_dir = run_dir_for(capped, tmp_path / "out")
    _t, result = _run(capped, tmp_path, FakeBackend(run_dir), clock=lambda: float(next(ticks)))
    assert result["reason"] == "max_gpu_hours"
    assert 0 < result["step"] < 12
    assert latest_checkpoint(run_dir) is not None  # saved before stopping


def test_early_stop(tmp_path: Path, content_dir: Path) -> None:
    cfg = _cfg(tmp_path, content_dir)
    patient = make_config(
        tmp_path,
        "sw",
        {
            "train": {"max_steps": 12, "batch_size": 2, "grad_accum": 2, "log_every": 1},
            "eval": {"every_steps": 2, "early_stop_patience": 2},
            "checkpoints": {"every_steps": 4, "keep_last": 2},
            "dataset": {
                "min_minutes": 0.01,
                "recommended_minutes": 0.02,
                "split": {"min_val_lines": 1, "min_test_lines": 1},
            },
        },
    )
    assert cfg.lang == patient.lang
    run_dir = run_dir_for(patient, tmp_path / "out")
    backend = FakeBackend(run_dir, val_losses=[1.0, 0.9, 0.95, 0.97, 0.5])
    _t, result = _run(patient, tmp_path, backend)
    assert result["reason"] == "early_stop" and result["step"] == 8
    assert result["best_step"] == 4 and result["best_val"] == 0.9


def test_non_finite_loss_stops(tmp_path: Path, content_dir: Path) -> None:
    cfg = _cfg(tmp_path, content_dir)
    run_dir = run_dir_for(cfg, tmp_path / "out")
    with pytest.raises(FinetuneError, match="loss is nan"):
        _run(cfg, tmp_path, FakeBackend(run_dir, losses=[1.0, float("nan")]))


def test_budget_ledger_planned_then_measured(tmp_path: Path, content_dir: Path) -> None:
    cfg = _cfg(tmp_path, content_dir)
    run_dir = run_dir_for(cfg, tmp_path / "out")
    _run(cfg, tmp_path, FakeBackend(run_dir))
    ledger = load_ledger(cfg.budget.ledger_path())
    entry = next(e for e in ledger.entries if e["id"] == f"run:{cfg.run_name}")
    assert entry["kind"] == "estimate"
    # Measured at the end: seconds of training + the overhead allowance (1 h), not the plan.
    assert entry["usd"] == pytest.approx(cfg.budget.overhead_hours * 0.89, abs=0.02)


def test_preflight_refuses_before_any_gpu_time(
    tmp_path: Path, content_dir: Path, lock: Lock
) -> None:
    cfg = _cfg(tmp_path, content_dir)
    ledger_path = cfg.budget.ledger_path()
    data = json.loads(ledger_path.read_text("utf-8"))
    data["entries"].append({"id": "big", "date": "2026-11-24", "kind": "spent", "usd": 23.5})
    ledger_path.write_text(json.dumps(data), "utf-8")
    ds = tmp_path / "out" / "datasets" / SPEAKER / "sw"
    with pytest.raises(BudgetError, match="more than the"):
        preflight(cfg, lock, ds, load_ledger(ledger_path))
    made: list[str] = []

    def factory(*_args: Any) -> TrainBackend:
        made.append("backend")
        return FakeBackend(tmp_path)

    argv = ["--config", str(cfg.path), "--speaker", SPEAKER]
    assert main(argv, make_backend=factory, out=tmp_path / "out") == 2
    assert made == []  # refused before a backend (a GPU) was touched


def test_main_end_to_end_with_export_and_model_card(
    tmp_path: Path, content_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _cfg(tmp_path, content_dir)
    out = tmp_path / "out"
    run_dir = run_dir_for(cfg, out)

    def factory(*_args: Any) -> TrainBackend:
        return FakeBackend(run_dir)

    argv = ["--config", str(cfg.path), "--speaker", SPEAKER]
    assert main([*argv, "--dry-run"], make_backend=factory, out=out) == 0
    assert '"estimate_usd": 2.23' in capsys.readouterr().out
    assert not run_dir.exists()  # a dry run trains nothing
    assert main(argv, make_backend=factory, out=out) == 0
    record = json.loads((run_dir / "run.json").read_text("utf-8"))
    assert record["status"] == "done" and record["export"]["checkpoint"] == "best"
    assert (run_dir / "export" / "model.pth").read_text("utf-8") == "weights 12"
    card = (run_dir / "export" / "MODEL_CARD.md").read_text("utf-8")
    assert "{{" not in card
    assert "Sauti TTS (msingiai/dia) by Msingi-AI, CC BY 4.0" in card
    assert "Descript Audio Codec" in card
    assert f"# Model card: {cfg.run_name} (own voice, sw)" in card
    assert "voice in the product **yes**" in card


def test_smoke_config_is_small_and_separate(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    smoke = smoke_config(cfg)
    assert smoke.run_name == f"{cfg.run_name}-smoke"
    assert smoke.train.max_steps == 6 and smoke.budget.estimate_usd < 0.5


def test_data_order_is_seeded_per_epoch() -> None:
    state = RunState()
    order = DataOrder(["c", "a", "b", "d"], seed=3, state=state)
    epoch0 = order.take(4)
    assert sorted(epoch0) == ["a", "b", "c", "d"] and state.epoch == 0
    nxt = order.take(2)
    assert state.epoch == 1 and state.cursor == 2
    again = DataOrder(["a", "b", "c", "d"], seed=3, state=RunState())
    assert again.take(6) == [*epoch0, *nxt]


def test_lr_schedule() -> None:
    f = lr_lambda(warmup=10, total=110, min_ratio=0.1)
    assert f(0) == pytest.approx(0.1) and f(9) == pytest.approx(1.0)
    assert f(10) == pytest.approx(1.0)
    assert f(60) == pytest.approx(0.55)
    assert f(110) == pytest.approx(0.1) and f(500) == pytest.approx(0.1)
