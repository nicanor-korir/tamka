"""Generation calibration reports in the database (M8-01; docs/06 §4 → Calibration).

The report comes from `ml/tamka_ml/generate/calibrate.py` (committed at
`ml/reports/generation-calibration.json`) and is imported with the eval runs:

    uv run python -m tamka.evals.load ../../evals/results \\
        --calibration ../../ml/reports/generation-calibration.json

A report id is a hash of its content, so a report is imported once and never changes. /quality
reads the newest report (by `created_at`) and shows its `caught_by_auto_checks` only when it was
measured on at least `MIN_REVIEWED` reviewed drafts (owner decision 2026-11-23); otherwise the
KPI is null ("Not measured yet"). The same bar applies to "What the auto-checks miss" (M8-06):
reviewer reject reasons on drafts that passed every check, from the report's `reviewer_reasons`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, TypeGuard

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.models import GenerationCalibration
from tamka.trust.reasons import REVIEWER_ONLY_REASONS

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
    if "reviewer_reasons" in overall and not _reviewer_reasons_ok(overall["reviewer_reasons"]):
        raise CalibrationLoadError(f"{report_id}: malformed reviewer_reasons")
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


def _measured_latest(db: Session) -> GenerationCalibration | None:
    """The newest report, when it is measured on at least MIN_REVIEWED reviewed drafts."""
    latest = db.scalars(
        select(GenerationCalibration).order_by(GenerationCalibration.created_at.desc()).limit(1)
    ).first()
    if latest is None or not latest.measured or latest.n_reviewed < MIN_REVIEWED:
        return None
    return latest


def caught_by_auto_checks(db: Session) -> float | None:
    """The newest report's share of bad drafts caught by the checks, or None below the bar."""
    latest = _measured_latest(db)
    return latest.caught_by_auto_checks if latest is not None else None


def _reviewer_reasons_ok(rr: Any) -> TypeGuard[dict[str, Any]]:
    counts = ("reviewed", "rejected", "edited", "rejected_without_reason")
    return (
        isinstance(rr, dict)
        and all(isinstance(rr.get(k), int) and rr[k] >= 0 for k in counts)
        and isinstance(rr.get("reasons"), dict)
        and all(isinstance(k, str) and isinstance(v, int) for k, v in rr["reasons"].items())
    )


def auto_check_misses(db: Session) -> dict[str, Any] | None:
    """What reviewers rejected among generated drafts that passed every automatic check (M8-06),
    from the newest report, by reject reason code; reviewer-only codes (agreement/grammar) are
    marked. None below the bar, or when the report predates the breakdown (M8-01)."""
    latest = _measured_latest(db)
    if latest is None:
        return None
    rr = (latest.report.get("overall") or {}).get("reviewer_reasons")
    if not _reviewer_reasons_ok(rr):
        return None
    reviewed: int = rr["reviewed"]
    reasons = [
        {
            "reason": code,
            "drafts": n,
            "share": round(n / reviewed, 4) if reviewed else None,
            "reviewer_only": code in REVIEWER_ONLY_REASONS,
        }
        for code, n in sorted(rr["reasons"].items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    return {
        "report_id": latest.id,
        "reviewed": reviewed,
        "rejected": rr["rejected"],
        "edited": rr["edited"],
        "rejected_without_reason": rr["rejected_without_reason"],
        "reasons": reasons,
    }
