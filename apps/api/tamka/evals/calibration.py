"""Generation calibration reports in the database (M8-01; docs/06 §4 → Calibration).

The report comes from `ml/tamka_ml/generate/calibrate.py` (committed at
`ml/reports/generation-calibration.json`) and is imported with the eval runs:

    uv run python -m tamka.evals.load ../../evals/results \\
        --calibration ../../ml/reports/generation-calibration.json

A report id is a hash of its content, so a report is imported once and never changes. /quality
reads the newest report (by `created_at`) and shows its `caught_by_auto_checks` only when it was
measured on at least `MIN_REVIEWED` reviewed drafts (owner decision 2026-11-23); otherwise the
KPI is null ("Not measured yet").
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.models import GenerationCalibration

KIND = "generation-calibration"
VERSION = 1
MIN_REVIEWED = 50  # the API's bar, whatever --min-reviewed the report was computed with


class CalibrationLoadError(ValueError):
    pass


def import_calibration(db: Session, report: dict[str, Any]) -> bool:
    """Insert one report. False when it is already there (unchanged)."""
    if report.get("kind") != KIND or report.get("version") != VERSION:
        raise CalibrationLoadError(f"not a {KIND} v{VERSION} report")
    report_id = report["report_id"]
    overall = report["overall"]
    measured = bool(overall["measured"])
    caught = overall.get("caught_by_auto_checks")
    if measured != (overall["n_reviewed"] >= report["min_reviewed"]):
        raise CalibrationLoadError(f"{report_id}: `measured` disagrees with n_reviewed")
    if not measured and caught is not None:
        raise CalibrationLoadError(f"{report_id}: a value on a report that isn't measured")
    existing = db.get(GenerationCalibration, report_id)
    if existing is not None:
        if existing.report != report:
            raise CalibrationLoadError(f"{report_id}: already imported with different content")
        return False
    db.add(
        GenerationCalibration(
            id=report_id,
            created_at=datetime.fromisoformat(report["created_at"]),
            min_reviewed=report["min_reviewed"],
            n_reviewed=overall["n_reviewed"],
            measured=measured,
            caught_by_auto_checks=caught,
            report=report,
        )
    )
    db.flush()
    return True


def caught_by_auto_checks(db: Session) -> float | None:
    """The newest report's share of bad drafts caught by the checks, or None below the bar."""
    latest = db.scalars(
        select(GenerationCalibration).order_by(GenerationCalibration.created_at.desc()).limit(1)
    ).first()
    if latest is None or not latest.measured or latest.n_reviewed < MIN_REVIEWED:
        return None
    return latest.caught_by_auto_checks
