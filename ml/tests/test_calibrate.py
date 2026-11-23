"""M8-01 calibration report on synthetic run records, outcomes and labels.

Every number here is made up for the test; the drafts carry no language text at all (the report
never reads it).
"""

import json
from pathlib import Path
from typing import Any

import pytest

from tamka_ml.generate.calibrate import (
    CalibrationError,
    attach,
    calibrate,
    main,
    read_labels,
    read_outcomes,
    read_records,
    read_review_reasons,
    reject_reasons_of,
    verdict_of,
)

SW_RUN = "2026-11-23T1200Z-aaaaaa"
KLN_RUN = "2026-11-23T1300Z-bbbbbb"
THRESHOLDS = {"coverage_min": 1.0, "backtranslation_chrf_min": 45.0, "confidence_min": 0.7}


def draft(
    run_id: str,
    index: int,
    *,
    accepted: bool,
    chrf: float | None = 60.0,
    confidence: float = 0.9,
    fail: str | None = None,
) -> dict[str, Any]:
    bt: dict[str, Any] = (
        {"passed": None, "status": "unavailable"}
        if chrf is None
        else {"passed": chrf >= 45.0, "chrf": chrf}
    )
    checks: dict[str, dict[str, Any]] = {
        "lexicon_coverage": {"passed": fail != "lexicon_coverage", "value": 1.0},
        "back_translation": bt,
        "confidence": {"passed": confidence >= 0.7, "value": confidence},
        "characters": {"passed": True},
        "grounding": {"passed": True},
        "novelty": {"passed": True},
    }
    lexicon_rate = 1.0 if fail != "lexicon_coverage" else 0.5
    return {
        "kind": "draft",
        "run_id": run_id,
        "index": index,
        "status": "accepted" if accepted else "rejected",
        "item_id": f"sw.u02.l02.g{run_id[-6:]}.{index + 1:02d}" if accepted else None,
        "scores": {
            "coverage": lexicon_rate,
            "backtranslation_chrf": chrf,
            "confidence": confidence,
        },
        "checks": checks,
        "reasons": [] if accepted else ["synthetic"],
    }


def run_line(run_id: str, lang: str) -> dict[str, Any]:
    return {
        "kind": "run",
        "run_id": run_id,
        "created_at": "2026-11-23T12:00:00+00:00",
        "spec": {"lang": lang, "lesson": f"{lang}.u02.l02", "type": "choose_meaning"},
        "thresholds": THRESHOLDS,
    }


def write_jsonl(path: Path, lines: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    return path


def outcome(item_id: str, trust: str, *decisions: str) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "lang": "sw",
        "trust": trust,
        "decisions": [{"decision": d, "reasons": [], "by_lead": False} for d in decisions],
    }


@pytest.fixture
def inputs(tmp_path: Path) -> dict[str, Path]:
    """60 sw drafts (50 reviewed) and 10 Nandi drafts (all approved; back-translation
    unavailable).

    sw accepted (0-39): chrF 50..89; 0 and 1 rejected by reviewers, 2 verified after an edit,
    the rest approved. sw rejected: 40-49 fail back-translation (chrF 30..39; 45-49 labelled
    good, 40-44 unlabelled); 50-54 fail confidence (0.5; 50 and 51 labelled bad); 55-59 fail
    coverage (55-57 labelled bad).
    """
    sw: list[dict[str, Any]] = [run_line(SW_RUN, "sw")]
    sw += [draft(SW_RUN, i, accepted=True, chrf=50.0 + i) for i in range(40)]
    sw += [draft(SW_RUN, 40 + i, accepted=False, chrf=30.0 + i) for i in range(10)]
    sw += [draft(SW_RUN, 50 + i, accepted=False, chrf=80.0, confidence=0.5) for i in range(5)]
    sw += [draft(SW_RUN, 55 + i, accepted=False, fail="lexicon_coverage") for i in range(5)]
    kln = [run_line(KLN_RUN, "kln-nandi")]
    kln += [draft(KLN_RUN, i, accepted=True, chrf=None) for i in range(10)]
    records = tmp_path / "generated"
    write_jsonl(records / f"{SW_RUN}.jsonl", sw)
    write_jsonl(records / f"{KLN_RUN}.jsonl", kln)

    outs = []
    for d in sw[1:41]:
        if d["status"] != "accepted":
            continue
        i = d["index"]
        if i < 2:
            outs.append(outcome(d["item_id"], "rejected", "reject"))
        elif i == 2:
            outs.append(outcome(d["item_id"], "verified", "edit", "approve"))
        else:
            outs.append(outcome(d["item_id"], "verified", "approve", "approve"))
    outs += [outcome(d["item_id"], "verified", "approve") for d in kln[1:]]
    outcomes = write_jsonl(tmp_path / "outcomes.jsonl", outs)

    labels = [{"run_id": SW_RUN, "index": 45 + i, "good": True} for i in range(5)]
    labels += [{"run_id": SW_RUN, "index": i, "good": False} for i in (50, 51, 55, 56, 57)]
    write_jsonl(records / "labels" / "lead.jsonl", labels)
    return {"records": records, "outcomes": outcomes, "labels": records / "labels"}


def report(inputs: dict[str, Path], **kw: Any) -> dict[str, Any]:
    drafts, thresholds, runs = read_records(inputs["records"])
    warnings = attach(drafts, read_outcomes(inputs["outcomes"]), read_labels(inputs["labels"]))
    assert warnings == []
    return calibrate(drafts, thresholds, runs=runs, inputs={}, **kw)


def test_verdicts() -> None:
    assert verdict_of(outcome("x", "verified", "approve", "approve")) == "approved"
    assert verdict_of(outcome("x", "verified", "edit", "approve")) == "edited"
    assert verdict_of(outcome("x", "rejected", "reject")) == "rejected"
    assert verdict_of(outcome("x", "pending_review", "approve", "revoke")) == "pending"
    # Edited drafts are bad as soon as a reviewer edits them (owner decision 2026-11-23), even
    # while the corrected revision is still in review.
    assert verdict_of(outcome("x", "pending_review", "edit")) == "edited"
    assert verdict_of(outcome("x", "rejected", "edit", "reject")) == "rejected"


def test_an_edit_still_in_review_counts_as_bad(inputs: dict[str, Path]) -> None:
    outs = [json.loads(x) for x in inputs["outcomes"].read_text(encoding="utf-8").splitlines()]
    edited = next(o for o in outs if any(d["decision"] == "edit" for d in o["decisions"]))
    edited["trust"] = "pending_review"  # corrected revision not verified yet
    edited["decisions"] = edited["decisions"][:1]
    write_jsonl(inputs["outcomes"], outs)
    sw = report(inputs)["languages"]["sw"]
    # Same numbers as when the corrected revision was verified: the edit is what counts.
    assert sw["reviewed"]["edited"] == 1 and sw["n_reviewed"] == 50
    assert sw["approval_rate_passed"] == round(37 / 40, 4)


def test_no_outcomes_is_not_measured(inputs: dict[str, Path]) -> None:
    drafts, thresholds, runs = read_records(inputs["records"])
    attach(drafts, {}, {})
    r = calibrate(drafts, thresholds, runs=runs, inputs={})
    o = r["overall"]
    assert (o["measured"], o["n_drafts"], o["n_reviewed"], o["awaiting_review"]) == (
        False,
        70,
        0,
        50,
    )
    assert o["approval_rate_passed"] is None and o["caught_by_auto_checks"] is None
    assert all(c["approval_rate_passed"] is None for c in o["checks"].values())
    sw = r["languages"]["sw"]["thresholds"]["backtranslation_chrf_min"]
    assert sw == {"current": 45.0, "suggested": None, "status": "insufficient_data"}


def test_below_min_reviewed_is_not_measured(inputs: dict[str, Path]) -> None:
    r = report(inputs, min_reviewed=61)  # 60 reviewed overall
    assert r["overall"]["n_reviewed"] == 60 and r["overall"]["measured"] is False
    assert r["overall"]["caught_by_auto_checks"] is None
    assert r["overall"]["checks"]["back_translation"]["wrongly_rejected"] is None


def test_measured_rates(inputs: dict[str, Path]) -> None:
    r = report(inputs)
    o, sw, kln = r["overall"], r["languages"]["sw"], r["languages"]["kln-nandi"]
    assert (o["measured"], o["n_reviewed"], sw["n_reviewed"], kln["n_reviewed"]) == (
        True,
        60,
        50,
        10,
    )
    assert sw["reviewed"] == {
        "approved": 37,
        "edited": 1,
        "rejected": 2,
        "labelled_good": 5,
        "labelled_bad": 5,
    }
    assert sw["approval_rate_passed"] == 0.925  # 37 of 40
    assert o["approval_rate_passed"] == 0.94  # (37 + 10) of 50
    # caught: 5 unlabelled back-translation + 5 confidence + 5 coverage; missed: 2 rejected + 1 edit
    assert (sw["caught"], sw["missed"], sw["caught_by_auto_checks"]) == (15, 3, 0.8333)
    assert o["caught_by_auto_checks"] == 0.8333
    assert kln["measured"] is False and kln["approval_rate_passed"] is None


def test_per_check(inputs: dict[str, Path]) -> None:
    sw = report(inputs)["languages"]["sw"]["checks"]
    bt = sw["back_translation"]
    assert (bt["passed"], bt["failed"], bt["unavailable"]) == (50, 10, 0)
    assert bt["approval_rate_passed"] == round(37 / 45, 4)  # 40 accepted + 5 labelled bad
    assert (bt["labelled_failed"], bt["wrongly_rejected"]) == (5, 5)
    assert (sw["confidence"]["labelled_failed"], sw["confidence"]["wrongly_rejected"]) == (2, 0)
    assert sw["lexicon_coverage"]["wrongly_rejected"] == 0
    assert sw["characters"]["wrongly_rejected"] is None  # no labelled failure: not measured
    nandi = report(inputs, min_reviewed=10)["languages"]["kln-nandi"]["checks"]
    assert nandi["back_translation"]["unavailable"] == 10


def test_wrongly_rejected_only_from_labels(inputs: dict[str, Path]) -> None:
    drafts, thresholds, runs = read_records(inputs["records"])
    attach(drafts, read_outcomes(inputs["outcomes"]), {})
    r = calibrate(drafts, thresholds, runs=runs, inputs={}, min_reviewed=40)
    checks = r["languages"]["sw"]["checks"]
    assert all(c["wrongly_rejected"] is None for c in checks.values())
    # Without labels every auto-rejection counts as bad: 20 caught, 3 missed.
    assert r["languages"]["sw"]["caught_by_auto_checks"] == round(20 / 23, 4)


def test_threshold_suggestions(inputs: dict[str, Path]) -> None:
    sw = report(inputs)["languages"]["sw"]["thresholds"]
    chrf = sw["backtranslation_chrf_min"]
    # Pool: 40 accepted + 5 labelled-good drafts at chrF 35..39 → 42 of 45 good at 35.
    assert (chrf["status"], chrf["suggested"], chrf["kept_at_suggested"]) == ("ok", 35.0, 45)
    assert chrf["approval_at_current"] == 0.925
    strict = report(inputs, target=0.95)["languages"]["sw"]["thresholds"]
    assert strict["backtranslation_chrf_min"]["suggested"] == 52.0  # 37 of 38
    conf = sw["confidence_min"]
    assert (conf["suggested"], conf["n"]) == (0.9, 42)  # 0.5 keeps 37 of 42 (< 0.9)
    assert (
        report(inputs, target=1.01)["languages"]["sw"]["thresholds"]["confidence_min"]["status"]
        == "target_not_reached"
    )
    nandi = report(inputs, min_reviewed=10)["languages"]["kln-nandi"]["thresholds"]
    assert nandi["backtranslation_chrf_min"]["status"] == "no_scores"


def test_labels_validation(tmp_path: Path, inputs: dict[str, Path]) -> None:
    bad = write_jsonl(tmp_path / "l1" / "x.jsonl", [{"run_id": SW_RUN, "index": 1, "good": "y"}])
    with pytest.raises(CalibrationError, match="true or false"):
        read_labels(bad.parent)
    clash = [{"run_id": SW_RUN, "index": 41, "good": g} for g in (True, False)]
    with pytest.raises(CalibrationError, match="conflicting"):
        read_labels(write_jsonl(tmp_path / "l2" / "x.jsonl", clash).parent)
    mismatch = [{"run_id": SW_RUN, "index": 41, "good": False, "label": "false_rejection"}]
    with pytest.raises(CalibrationError, match="agree with `good`"):
        read_labels(write_jsonl(tmp_path / "l3" / "x.jsonl", mismatch).parent)
    owner = [
        {
            "run_id": SW_RUN,
            "index": 41,
            "good": True,
            "label": "false_rejection",
            "source": "owner",
            "date": "2026-11-23",
        }
    ]
    assert read_labels(write_jsonl(tmp_path / "l4" / "x.jsonl", owner).parent) == {
        (SW_RUN, 41): True
    }
    drafts, _, _ = read_records(inputs["records"])
    warnings = attach(drafts, {}, {(SW_RUN, 0): True, ("nope", 0): False})
    assert len(warnings) == 2 and "accepted" in warnings[0]
    assert next(d for d in drafts if d.index == 0 and d.run_id == SW_RUN).label is None


def test_report_id_is_stable(inputs: dict[str, Path]) -> None:
    assert report(inputs)["report_id"] == report(inputs)["report_id"]
    assert report(inputs)["report_id"] != report(inputs, min_reviewed=40)["report_id"]


def test_cli_writes_the_report(inputs: dict[str, Path], tmp_path: Path, capsys: Any) -> None:
    out = tmp_path / "reports" / "calibration.json"
    args = ["--records", str(inputs["records"]), "--outcomes", str(inputs["outcomes"])]
    assert main([*args, "--labels", str(inputs["labels"]), "--out", str(out)]) == 0
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["overall"]["caught_by_auto_checks"] == 0.8333
    assert saved["inputs"] == {
        "runs": [SW_RUN, KLN_RUN],
        "outcome_items": 50,
        "labels": 10,
    }
    printed = capsys.readouterr().out
    assert "overall" in printed and "backtranslation_chrf_min" in printed
    assert main(["--records", str(inputs["records"]), "--outcomes", "missing.jsonl"]) == 1


# ───────────── M8-06: rejection tags and reviewer reasons ─────────────


def test_auto_rejections_by_tag(inputs: dict[str, Path]) -> None:
    """M8-01 records have messages only: tags come from the wording, else "untagged"."""
    run = "2026-11-24T1200Z-cccccc"
    tagged = draft(run, 0, accepted=False, chrf=30.0)
    tagged |= {
        "reasons": ["back-translation chrF++ 30.0 < 45.0", "4 words; a sentence has 2 to 3"],
        "reason_tags": ["back_translation_low", "length"],
    }
    tagged["checks"]["length"] = {"passed": False, "words": 4, "min": 2, "max": 3}
    legacy = draft(run, 1, accepted=False, confidence=0.5)
    legacy["reasons"] = ["confidence 0.5 < 0.7"]
    write_jsonl(inputs["records"] / f"{run}.jsonl", [run_line(run, "sw"), tagged, legacy])
    sw = report(inputs)["languages"]["sw"]
    assert sw["auto_rejections"] == {
        "untagged": 20,  # the fixture's "synthetic" reasons
        "back_translation_low": 1,
        "length": 1,
        "low_confidence": 1,
    }
    length = sw["checks"]["length"]
    assert (length["passed"], length["failed"], length["not_run"]) == (0, 1, 61)
    assert sw["checks"]["back_translation"]["not_run"] == 0


SW_ITEM = f"sw.u02.l02.g{SW_RUN[-6:]}"


def test_reviewer_reasons_on_drafts_that_passed(inputs: dict[str, Path]) -> None:
    lines = [json.loads(x) for x in inputs["outcomes"].read_text("utf-8").splitlines()]
    reasons = {
        f"{SW_ITEM}.01": ["agreement_grammar"],
        f"{SW_ITEM}.02": ["spelling", "agreement_grammar"],
    }
    for line in lines:
        if line["item_id"] in reasons:
            line["decisions"] = [
                {"decision": "approve", "reasons": [], "by_lead": False},
                {"decision": "reject", "reasons": reasons[line["item_id"]], "by_lead": True},
            ]
    write_jsonl(inputs["outcomes"], lines)
    assert read_review_reasons(inputs["outcomes"]) == {k: tuple(v) for k, v in reasons.items()}
    assert reject_reasons_of(outcome("x", "verified", "approve")) == ()

    drafts, thresholds, runs = read_records(inputs["records"])
    attach(
        drafts,
        read_outcomes(inputs["outcomes"]),
        read_labels(inputs["labels"]),
        read_review_reasons(inputs["outcomes"]),
    )
    r = calibrate(drafts, thresholds, runs=runs, inputs={})
    assert r["languages"]["sw"]["reviewer_reasons"] == {
        "reviewed": 40,
        "rejected": 2,
        "edited": 1,
        "rejected_without_reason": 0,
        "reasons": {"agreement_grammar": 2, "spelling": 1},
    }
    assert r["overall"]["reviewer_reasons"]["reviewed"] == 50  # + 10 Nandi drafts
    # Counts are reported even when the section isn't measured (the API decides what to show).
    small = calibrate(drafts, thresholds, runs=runs, inputs={}, min_reviewed=1000)
    assert small["overall"]["measured"] is False
    assert small["overall"]["reviewer_reasons"]["reasons"] == {
        "agreement_grammar": 2,
        "spelling": 1,
    }


def test_cli_reports_reviewer_reasons(inputs: dict[str, Path], tmp_path: Path, capsys: Any) -> None:
    out = tmp_path / "calibration.json"
    args = ["--records", str(inputs["records"]), "--outcomes", str(inputs["outcomes"])]
    assert main([*args, "--labels", str(inputs["labels"]), "--out", str(out)]) == 0
    saved = json.loads(out.read_text(encoding="utf-8"))
    rr = saved["overall"]["reviewer_reasons"]
    # the fixture's two rejections carry no reason code
    assert (rr["rejected"], rr["rejected_without_reason"], rr["reasons"]) == (2, 2, {})
    assert "passed the checks, then reviewers rejected 2 and edited 1" in capsys.readouterr().out
