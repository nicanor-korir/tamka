"""Import eval runs into the database (M6-03; docs/06 → Output).

    uv run python -m tamka.evals.load ../../evals/results \\
        [--calibration ../../ml/reports/generation-calibration.json]

Reads every `{run_id}.json` the harness wrote (`ml/tamka_ml/evals/run.py`). Runs are immutable:
one already imported is skipped, and a file whose content changed under the same id is an error.
Unfrozen runs (`sets_frozen: false`) are drafts and are refused. Model routes are picked only from
clean or public-heldout results, never from smoke sets (a harness check is not a benchmark), and
never for `dict-baseline` (a floor, not something to route to).

`--calibration` also imports a generation calibration report (M8-01, `tamka.evals.calibration`):
once per report id, like a run.

Word-knowledge probe records (P6, `probe-<id>.json` with `kind: "word-probe"`, written to the same
directory by `python -m tamka_ml.evals.probe`) are imported into `word_probe_runs`
(`tamka.evals.probe`), also once per id; they pick no route.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from tamka.core.db import get_engine
from tamka.evals.calibration import CalibrationLoadError, import_calibration
from tamka.evals.probe import ProbeLoadError, import_probe, is_probe
from tamka.models import EvalResult, EvalRun, ModelRoute

ROUTE_SPLITS = ("clean", "public-heldout")  # in order of preference
NOT_ROUTABLE = frozenset({"dict-baseline"})
ROUTE_METRIC = "chrf++"


class EvalLoadError(ValueError):
    pass


@dataclass
class LoadReport:
    imported: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    routes: list[tuple[str, str, str]] = field(default_factory=list)  # (lang, task, system)
    probes: list[str] = field(default_factory=list)  # word-probe runs imported (P6)


def _result_row(run_id: str, r: dict[str, Any]) -> EvalResult:
    ok = r.get("status", "ok") == "ok"
    ci = r.get("ci") or [None, None]
    return EvalResult(
        run_id=run_id,
        system_id=r["system_id"],
        lang_pair=r["lang_pair"],
        split=r["split"],
        task=r.get("task", "translate"),
        metric=r["metric"],
        status="ok" if ok else "unsupported",
        value=r["value"] if ok else None,
        n=r["n"],
        ci_low=ci[0] if ok else None,
        ci_high=ci[1] if ok else None,
        set_name=r.get("set"),
        ref_in_lexicon=r.get("ref_in_lexicon"),
    )


def import_run(db: Session, record: dict[str, Any]) -> bool:
    """Insert one run. False when it is already there (unchanged)."""
    run_id = record["run_id"]
    if not record.get("sets_frozen", False):
        raise EvalLoadError(f"{run_id}: sets were not frozen; draft runs are never published")
    existing = db.get(EvalRun, run_id)
    if existing is not None:
        if existing.git_sha != record["git_sha"] or existing.config != record["config"]:
            raise EvalLoadError(f"{run_id}: already imported with different content")
        return False
    db.add(
        EvalRun(
            id=run_id,
            config=record["config"],
            git_sha=record["git_sha"],
            sets_manifest_sha=record["sets_manifest_sha"],
            sets_frozen=True,
            git_dirty=bool(record.get("git_dirty", False)),
            hardware=record.get("hardware"),
            timings_s=record.get("timings_s"),
            created_at=datetime.fromisoformat(record["created_at"]),
        )
    )
    db.flush()
    db.add_all(_result_row(run_id, r) for r in record["results"])
    db.flush()
    return True


def pick_routes(db: Session, run_id: str) -> list[tuple[str, str, str]]:
    """Best chrF++ per (target language, task) on the best available split of this run."""
    rows = db.scalars(
        select(EvalResult).where(
            EvalResult.run_id == run_id,
            EvalResult.metric == ROUTE_METRIC,
            EvalResult.status == "ok",
            EvalResult.split.in_(ROUTE_SPLITS),
            EvalResult.system_id.not_in(NOT_ROUTABLE),
        )
    ).all()
    best: dict[tuple[str, str], EvalResult] = {}
    for r in rows:
        key = (r.lang_pair.split("-", 1)[1], r.task)
        current = best.get(key)
        rank = (ROUTE_SPLITS.index(r.split), -(r.value or 0.0))
        if current is None or rank < (
            ROUTE_SPLITS.index(current.split),
            -(current.value or 0.0),
        ):
            best[key] = r
    picks = []
    for (lang, task), r in sorted(best.items()):
        db.execute(delete(ModelRoute).where(ModelRoute.lang == lang, ModelRoute.task == task))
        db.add(ModelRoute(lang=lang, task=task, system_id=r.system_id, run_id=run_id))
        picks.append((lang, task, r.system_id))
    db.flush()
    return picks


def load_results(db: Session, path: Path) -> LoadReport:
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    report = LoadReport()
    for file in files:
        record = json.loads(file.read_text(encoding="utf-8"))
        if is_probe(record):
            if import_probe(db, record):
                report.probes.append(record["run_id"])
            else:
                report.skipped.append(record["run_id"])
            continue
        if import_run(db, record):
            report.imported.append(record["run_id"])
            report.routes += pick_routes(db, record["run_id"])
        else:
            report.skipped.append(record["run_id"])
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka.evals.load", description=__doc__)
    parser.add_argument("path", type=Path, help="evals/results or one run JSON")
    parser.add_argument(
        "--calibration", type=Path, help="a generation calibration report JSON (M8-01)"
    )
    args = parser.parse_args(argv)
    with Session(get_engine()) as db:
        try:
            report = load_results(db, args.path)
            calibration = (
                import_calibration(db, json.loads(args.calibration.read_text(encoding="utf-8")))
                if args.calibration
                else None
            )
        except (EvalLoadError, CalibrationLoadError, ProbeLoadError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        db.commit()
    print(
        f"imported {len(report.imported)} run(s) and {len(report.probes)} probe run(s), "
        f"skipped {len(report.skipped)} already loaded"
    )
    for lang, task, system in report.routes:
        print(f"  route {lang}/{task} -> {system}")
    if calibration is not None:
        print(f"calibration report {'imported' if calibration else 'already loaded'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
