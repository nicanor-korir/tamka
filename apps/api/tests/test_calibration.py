"""M8-01: reviewer outcomes of generated items, and the calibration report behind /quality's
"Caught by auto-checks".

The reports here are synthetic (numbers made up for the test) except the committed one,
`ml/reports/generation-calibration.json`, which is imported as is.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant
from tamka.evals.calibration import CalibrationLoadError, import_calibration
from tamka.evals.load import main
from tamka.models import Item
from tamka.trust.export_outcomes import outcomes
from tests.dbutil import API_DIR, loaded_template, scratch_database
from tests.test_trust import CONTENT, as_user, client, decide, queue

pytestmark = pytest.mark.usefixtures("require_db")

COMMITTED = API_DIR.parent.parent / "ml" / "reports" / "generation-calibration.json"
RUN = "2026-11-23T1200Z-abc123"


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_calibration_tpl", CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_calibration", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def calibration(
    report_id: str,
    *,
    n_reviewed: int,
    caught: float | None,
    min_reviewed: int = 50,
    created_at: str = "2026-11-23T12:00:00+00:00",
) -> dict[str, Any]:
    measured = n_reviewed >= min_reviewed
    return {
        "report_id": report_id,
        "created_at": created_at,
        "kind": "generation-calibration",
        "version": 1,
        "min_reviewed": min_reviewed,
        "target_approval": 0.9,
        "inputs": {"runs": [RUN], "outcome_items": n_reviewed, "labels": 0},
        "overall": {
            "measured": measured,
            "n_reviewed": n_reviewed,
            "caught_by_auto_checks": caught if measured else None,
        },
        "languages": {},
    }


def kpi(engine: Engine) -> Any:
    return client(engine).get("/v1/quality").json()["kpis"]["auto_check_reject_share"]


# ───────────── outcomes export ─────────────


def _mark_generated(db: Session, item_id: str) -> None:
    item = db.get(Item, item_id)
    assert item is not None
    item.provenance = {"source": "gen", "run_id": RUN, "scores": {"confidence": 0.9}}
    db.commit()


def test_export_outcomes(engine: Engine, db: Session) -> None:
    lead = as_user(engine, db, "lead@example.com", reviewer=["sw"])
    grant(db, "lead@example.com", "reviewer", "sw", "standard", lead=True)
    other = as_user(engine, db, "other@example.com", reviewer=["sw"])
    db.commit()
    assert outcomes(db) == []  # authored content only
    tasks = queue(lead).json()["tasks"][:3]
    assert len(tasks) == 3
    for t in tasks:
        _mark_generated(db, t["item_id"])
    approved, rejected, waiting = tasks
    assert decide(lead, approved["id"], "approve").json()["item_trust"] == "verified"
    res = decide(other, rejected["id"], "reject", reasons=["unnatural"]).json()
    assert res["item_trust"] == "rejected"
    decide(other, waiting["id"], "approve")

    db.expire_all()
    lines = {line["item_id"]: line for line in outcomes(db)}
    assert set(lines) == {t["item_id"] for t in tasks}
    a = lines[approved["item_id"]]
    assert (a["lang"], a["run_id"], a["trust"], a["needs_lead"]) == ("sw", RUN, "verified", False)
    assert a["decisions"] == [
        {
            "decision": "approve",
            "reasons": [],
            "by_lead": True,
            "task_kind": "new_content",
            "item_revision": 1,
        }
    ]
    r = lines[rejected["item_id"]]
    assert r["trust"] == "rejected"
    assert [(d["decision"], d["reasons"], d["by_lead"]) for d in r["decisions"]] == [
        ("reject", ["unnatural"], False)
    ]
    assert lines[waiting["item_id"]]["trust"] == "pending_review"
    dumped = json.dumps(list(lines.values()))
    assert "example.com" not in dumped and "reviewer_id" not in dumped and "dialect" not in dumped


# ───────────── calibration reports and /quality ─────────────


def test_kpi_null_until_measured(engine: Engine, db: Session) -> None:
    assert kpi(engine) is None
    assert import_calibration(db, calibration("calib-000000000001", n_reviewed=12, caught=None))
    db.commit()
    assert kpi(engine) is None
    newer = "2026-11-24T12:00:00+00:00"
    import_calibration(
        db, calibration("calib-000000000002", n_reviewed=60, caught=0.8333, created_at=newer)
    )
    db.commit()
    assert kpi(engine) == pytest.approx(0.8333, abs=1e-4)
    # A report measured on fewer than 50 drafts (a lower --min-reviewed) never reaches /quality.
    newest = "2026-11-25T12:00:00+00:00"
    low = calibration(
        "calib-000000000003", n_reviewed=20, caught=0.5, min_reviewed=10, created_at=newest
    )
    import_calibration(db, low)
    db.commit()
    assert kpi(engine) is None


def misses(engine: Engine) -> Any:
    return client(engine).get("/v1/quality").json()["auto_check_misses"]


def reviewer_reasons(reasons: dict[str, int], **counts: int) -> dict[str, Any]:
    base = {"reviewed": 40, "rejected": 3, "edited": 1, "rejected_without_reason": 0}
    return {**base, **counts, "reasons": reasons}


def test_auto_check_misses_null_until_measured(engine: Engine, db: Session) -> None:
    """M8-06: reviewer reasons on drafts that passed every check, behind the same bar."""
    assert misses(engine) is None
    small = calibration("calib-000000000011", n_reviewed=12, caught=None)
    small["overall"]["reviewer_reasons"] = reviewer_reasons({"agreement_grammar": 2})
    import_calibration(db, small)
    db.commit()
    assert misses(engine) is None  # not measured: "Not measured yet", no numbers

    m8_01 = calibration(
        "calib-000000000012", n_reviewed=60, caught=0.8, created_at="2026-11-24T12:00:00+00:00"
    )  # no reviewer_reasons: a report from before the breakdown
    import_calibration(db, m8_01)
    db.commit()
    assert misses(engine) is None

    measured = calibration(
        "calib-000000000013", n_reviewed=60, caught=0.8, created_at="2026-11-25T12:00:00+00:00"
    )
    measured["overall"]["reviewer_reasons"] = reviewer_reasons(
        {"spelling": 1, "agreement_grammar": 3}, rejected=3, edited=2
    )
    import_calibration(db, measured)
    db.commit()
    got = misses(engine)
    assert {k: got[k] for k in ("report_id", "reviewed", "rejected", "edited")} == {
        "report_id": "calib-000000000013",
        "reviewed": 40,
        "rejected": 3,
        "edited": 2,
    }
    assert got["reasons"] == [
        {"reason": "agreement_grammar", "drafts": 3, "share": 0.075, "reviewer_only": True},
        {"reason": "spelling", "drafts": 1, "share": 0.025, "reviewer_only": False},
    ]


def test_malformed_reviewer_reasons_are_refused(db: Session) -> None:
    report = calibration("calib-000000000021", n_reviewed=60, caught=0.8)
    report["overall"]["reviewer_reasons"] = {"reviewed": "many", "reasons": {}}
    with pytest.raises(CalibrationLoadError, match="malformed reviewer_reasons"):
        import_calibration(db, report)


def test_export_keeps_the_reviewer_only_reason(engine: Engine, db: Session) -> None:
    lead = as_user(engine, db, "lead@example.com", reviewer=["sw"])
    db.commit()
    task = queue(lead).json()["tasks"][0]
    _mark_generated(db, task["item_id"])
    decide(lead, task["id"], "reject", reasons=["agreement_grammar", "unnatural"])
    db.expire_all()
    (line,) = outcomes(db)
    assert line["trust"] == "rejected"
    assert line["decisions"][0]["reasons"] == ["agreement_grammar", "unnatural"]


def test_reports_are_immutable_and_checked(db: Session) -> None:
    report = calibration("calib-000000000001", n_reviewed=60, caught=0.8)
    assert import_calibration(db, report) is True
    assert import_calibration(db, report) is False
    with pytest.raises(CalibrationLoadError, match="different content"):
        import_calibration(db, {**report, "target_approval": 0.95})
    with pytest.raises(CalibrationLoadError, match="not a generation-calibration"):
        import_calibration(db, {**report, "kind": "eval"})
    unmeasured_value = calibration("calib-000000000002", n_reviewed=10, caught=None)
    unmeasured_value["overall"]["caught_by_auto_checks"] = 0.5
    with pytest.raises(CalibrationLoadError, match="isn't measured"):
        import_calibration(db, unmeasured_value)
    lying = calibration("calib-000000000003", n_reviewed=10, caught=None)
    lying["overall"]["measured"] = True
    with pytest.raises(CalibrationLoadError, match="disagrees"):
        import_calibration(db, lying)


def test_cli_imports_the_committed_report(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tamka.evals.load.get_engine", lambda: engine)
    results = tmp_path / "results"
    results.mkdir()
    assert main([str(results), "--calibration", str(COMMITTED)]) == 0
    assert main([str(results), "--calibration", str(COMMITTED)]) == 0  # idempotent
    committed = json.loads(COMMITTED.read_text(encoding="utf-8"))
    expected = committed["overall"]["caught_by_auto_checks"]
    if not committed["overall"]["measured"] or committed["overall"]["n_reviewed"] < 50:
        expected = None
    assert kpi(engine) == expected
    assert main([str(results), "--calibration", str(tmp_path / "missing.json")]) == 1
