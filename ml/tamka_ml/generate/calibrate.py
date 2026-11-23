"""Calibrate the generation checks on reviewer outcomes (M8-01, owner decision 2026-11-23).

    # 1. reviewer outcomes of generated items, from the API database (no reviewer identities)
    cd apps/api && uv run python -m tamka.trust.export_outcomes > ../../ml/generated/outcomes.jsonl
    # 2. the report
    cd ml && uv run python -m tamka_ml.generate.calibrate --outcomes generated/outcomes.jsonl \\
        [--records generated] [--labels generated/labels] [--min-reviewed 50] \\
        [--target-approval 0.9] [--out reports/generation-calibration.json]

Inputs (docs/06 §4 → Calibration):
- run records `<records>/*.jsonl` (`export.write_records`): a `run` line, then a `draft` line per
  draft (accepted or rejected, with its checks and scores);
- reviewer outcomes (`tamka.trust.export_outcomes`): one line per generated item with its final
  trust and its decisions;
- optional labels `<labels>/*.jsonl`, lines `{"run_id", "index", "good": bool}`, written by a lead
  who read auto-rejected drafts. They are the only way to know a check rejected a good draft.
  `good: true` means usable as drafted (a false rejection); a draft that would need an edit is
  labelled `good: false`, as for reviewed drafts. Optional fields: `label` (`false_rejection` or
  `true_rejection`, which must agree with `good`), `source` (who labelled it, e.g. `owner`),
  `date` and `note`.

Definitions:
- a reviewed draft is an accepted draft whose item is now verified or rejected, or that a
  reviewer edited (whatever its trust now), or a rejected draft with a label. It is good when the
  item was verified with no reviewer edit (approved as drafted) or the label says good. An edited
  draft is bad (owner decision 2026-11-23): it needed a fix, so it counts as not approved in
  `approval_rate_passed`, as a miss in `caught_by_auto_checks` and in the threshold sweeps, and
  the edit counts as soon as it's made (the corrected revision's review doesn't change it).
- `approval_rate_passed`: good ÷ reviewed, among drafts that passed every check.
- `caught_by_auto_checks`: caught ÷ (caught + missed); caught = auto-rejected drafts that are bad
  (an unlabelled rejection counts as bad), missed = drafts that passed every check and reviewers
  rejected or had to edit.
- per check: pass/fail counts, the approval rate of reviewed drafts that passed it, and
  `wrongly_rejected`, the labelled-good drafts that failed it (null with no labelled failures).
- threshold suggestions (chrF++ and confidence, per language): over reviewed drafts that passed
  every other check, the lowest observed score whose passers keep approval ≥ the target.
- `auto_rejections` (M8-06): auto-rejected drafts per rejection tag (`checks.RejectionTag`; a
  draft with two tags counts under both). Records from before tags existed get theirs from the
  reason wording (`checks.legacy_tag`), or "untagged".
- `reviewer_reasons` (M8-06): among drafts that passed every check and were reviewed, how many
  reviewers rejected or edited, and the reject reason codes they gave (a draft counted once per
  code). Reasons only reviewers can give (agreement/grammar) show what the checks miss; the API
  marks which codes those are.

Below `min_reviewed` reviewed drafts (per language for its section) the section has
`measured: false` and every rate, count of wrongly rejected drafts and suggestion is null. Counts
of drafts and decisions are always reported. Nothing is estimated or filled in.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from tamka_ml.generate.checks import legacy_tag

REPO = Path(__file__).resolve().parents[3]
DEFAULT_RECORDS = REPO / "ml" / "generated"
DEFAULT_LABELS = DEFAULT_RECORDS / "labels"
DEFAULT_OUT = REPO / "ml" / "reports" / "generation-calibration.json"
MIN_REVIEWED = 50
TARGET_APPROVAL = 0.9
CHECKS = (
    "lexicon_coverage",
    "length",  # sentence mode only (M8-06); phrase drafts count as not_run
    "back_translation",
    "confidence",
    "characters",
    "grounding",
    "novelty",
)
UNTAGGED = "untagged"
# threshold name in the run record → (check, score key in the draft's `scores`)
SWEEPS = {
    "backtranslation_chrf_min": ("back_translation", "backtranslation_chrf"),
    "confidence_min": ("confidence", "confidence"),
}
Verdict = Literal["approved", "edited", "rejected", "pending"]


class CalibrationError(ValueError):
    pass


@dataclass
class Draft:
    run_id: str
    index: int
    lang: str
    accepted: bool
    item_id: str | None
    checks: dict[str, Any]
    scores: dict[str, Any]
    tags: tuple[str, ...] = ()  # rejection tags of an auto-rejected draft
    verdict: Verdict | None = None  # reviewer outcome of the accepted draft's item
    review_reasons: tuple[str, ...] = ()  # reject reason codes reviewers gave the item
    label: bool | None = None  # lead label of a rejected draft

    @property
    def reviewed(self) -> bool:
        if self.accepted:
            return self.verdict in ("approved", "edited", "rejected")
        return self.label is not None

    @property
    def good(self) -> bool | None:
        """True / False for a reviewed draft; for an unreviewed one, None (an unlabelled
        rejection is treated as bad only in `caught_by_auto_checks`)."""
        if not self.reviewed:
            return None
        return self.verdict == "approved" if self.accepted else bool(self.label)

    def check_passed(self, name: str) -> bool | None:
        passed = self.checks.get(name, {}).get("passed")
        return passed if isinstance(passed, bool) else None


# ───────────── inputs ─────────────


def _jsonl(path: Path) -> Iterable[tuple[int, dict[str, Any]]]:
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            try:
                yield n, json.loads(line)
            except json.JSONDecodeError as exc:
                raise CalibrationError(f"{path}:{n}: not JSON ({exc.msg})") from exc


def _files(path: Path | None) -> list[Path]:
    if path is None or not path.exists():
        return []
    return sorted(path.glob("*.jsonl")) if path.is_dir() else [path]


def read_records(path: Path) -> tuple[list[Draft], dict[str, dict[str, float]], list[str]]:
    """(drafts, latest thresholds per language, run ids) from every run record."""
    drafts: list[Draft] = []
    thresholds: dict[str, tuple[str, dict[str, float]]] = {}
    runs: list[str] = []
    for file in _files(path):
        run: dict[str, Any] | None = None
        for n, line in _jsonl(file):
            if line.get("kind") == "run":
                run = line
                runs.append(run["run_id"])
                lang = run["spec"]["lang"]
                stamp = str(run.get("created_at", ""))
                if lang not in thresholds or stamp >= thresholds[lang][0]:
                    thresholds[lang] = (stamp, dict(run.get("thresholds") or {}))
            elif line.get("kind") == "draft":
                if run is None or line.get("run_id") != run["run_id"]:
                    raise CalibrationError(f"{file}:{n}: draft line before its run line")
                drafts.append(
                    Draft(
                        run_id=run["run_id"],
                        index=int(line["index"]),
                        lang=run["spec"]["lang"],
                        accepted=line["status"] == "accepted",
                        item_id=line.get("item_id"),
                        checks=line.get("checks") or {},
                        scores=line.get("scores") or {},
                        tags=_tags(line),
                    )
                )
    if len(runs) != len(set(runs)):
        raise CalibrationError("a run id appears in more than one run record")
    return drafts, {lang: t for lang, (_, t) in thresholds.items()}, runs


def _tags(line: dict[str, Any]) -> tuple[str, ...]:
    """A rejected draft's tags: `reason_tags` (M8-06 records), else inferred from the reasons."""
    if line.get("status") == "accepted":
        return ()
    if isinstance(line.get("reason_tags"), list):
        return tuple(str(t) for t in line["reason_tags"])
    tags = [legacy_tag(str(m)) for m in line.get("reasons") or []]
    return tuple(dict.fromkeys(t.value if t else UNTAGGED for t in tags)) or (UNTAGGED,)


def verdict_of(outcome: dict[str, Any]) -> Verdict:
    """Final trust + decisions → rejected; edited (a reviewer edited the draft: bad, owner
    decision 2026-11-23, even while the corrected revision is still in review); approved
    (verified, never edited); or pending (still in review, or revoked back to review)."""
    trust = outcome.get("trust")
    if trust == "rejected":
        return "rejected"
    if any(d.get("decision") == "edit" for d in outcome.get("decisions") or []):
        return "edited"
    if trust == "verified":
        return "approved"
    return "pending"


def read_outcomes(path: Path | None) -> dict[str, Verdict]:
    out: dict[str, Verdict] = {}
    for file in _files(path):
        for _, line in _jsonl(file):
            out[line["item_id"]] = verdict_of(line)
    return out


def reject_reasons_of(outcome: dict[str, Any]) -> tuple[str, ...]:
    """The reason codes of a rejected item's reject decisions, in order, each once."""
    if outcome.get("trust") != "rejected":
        return ()
    codes = [
        str(r)
        for d in outcome.get("decisions") or []
        if d.get("decision") == "reject"
        for r in d.get("reasons") or []
    ]
    return tuple(dict.fromkeys(codes))


def read_review_reasons(path: Path | None) -> dict[str, tuple[str, ...]]:
    """item id → reject reason codes, for the generated items reviewers rejected."""
    out: dict[str, tuple[str, ...]] = {}
    for file in _files(path):
        for _, line in _jsonl(file):
            reasons = reject_reasons_of(line)
            if reasons:
                out[line["item_id"]] = reasons
    return out


# `label` → the `good` it must come with
LABELS = {"false_rejection": True, "true_rejection": False}


def read_labels(path: Path | None) -> dict[tuple[str, int], bool]:
    labels: dict[tuple[str, int], bool] = {}
    for file in _files(path):
        for n, line in _jsonl(file):
            good = line.get("good")
            if not isinstance(good, bool):
                raise CalibrationError(f"{file}:{n}: `good` must be true or false")
            kind = line.get("label")
            if kind is not None and LABELS.get(kind) is not good:
                raise CalibrationError(
                    f"{file}:{n}: `label` must be one of {sorted(LABELS)} and agree with `good`"
                )
            key = (str(line["run_id"]), int(line["index"]))
            if labels.get(key, good) != good:
                raise CalibrationError(f"{file}:{n}: conflicting labels for {key[0]} #{key[1]}")
            labels[key] = good
    return labels


def attach(
    drafts: Sequence[Draft],
    outcomes: dict[str, Verdict],
    labels: dict[tuple[str, int], bool],
    reasons: dict[str, tuple[str, ...]] | None = None,
) -> list[str]:
    """Join outcomes, reviewer reject reasons and labels onto the drafts; return warnings
    (labels that don't apply)."""
    warnings: list[str] = []
    by_key = {(d.run_id, d.index): d for d in drafts}
    for d in drafts:
        if d.accepted and d.item_id is not None:
            d.verdict = outcomes.get(d.item_id, "pending")
            if d.verdict == "rejected":
                d.review_reasons = (reasons or {}).get(d.item_id, ())
    for key, good in labels.items():
        target = by_key.get(key)
        if target is None:
            warnings.append(f"label for unknown draft {key[0]} #{key[1]} ignored")
        elif target.accepted:
            warnings.append(
                f"label for accepted draft {key[0]} #{key[1]} ignored (reviewers decide)"
            )
        else:
            target.label = good
    return warnings


# ───────────── metrics ─────────────


def _count(values: Iterable[str]) -> dict[str, int]:
    """value → count, most frequent first (ties by value)."""
    counts: dict[str, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _sweep(
    drafts: Sequence[Draft], check: str, score: str, current: float | None, target: float
) -> dict[str, Any]:
    others = [c for c in CHECKS if c != check]
    pool = [
        (float(d.scores[score]), bool(d.good))
        for d in drafts
        if d.reviewed
        and isinstance(d.scores.get(score), int | float)
        and all(d.check_passed(c) is not False for c in others)
    ]
    out: dict[str, Any] = {"current": current, "n": len(pool), "suggested": None}
    if not pool:
        return {**out, "status": "no_scores"}
    at_current = [g for s, g in pool if current is not None and s >= current]
    out["approval_at_current"] = _rate(sum(at_current), len(at_current))
    for t in sorted({s for s, _ in pool}):
        kept = [g for s, g in pool if s >= t]
        approval = sum(kept) / len(kept)
        if approval >= target:
            return {
                **out,
                "status": "ok",
                "suggested": t,
                "approval_at_suggested": round(approval, 4),
                "kept_at_suggested": len(kept),
            }
    return {**out, "status": "target_not_reached"}


def section(
    drafts: Sequence[Draft],
    *,
    min_reviewed: int,
    target: float,
    thresholds: dict[str, float] | None = None,
) -> dict[str, Any]:
    reviewed = [d for d in drafts if d.reviewed]
    measured = len(reviewed) >= min_reviewed
    passed = [d for d in reviewed if d.accepted]
    caught = sum(1 for d in drafts if not d.accepted and d.good is not True)
    missed = sum(1 for d in passed if d.good is False)

    def m(value: Any) -> Any:
        return value if measured else None

    checks: dict[str, Any] = {}
    for name in CHECKS:
        rev_pass = [d for d in reviewed if d.check_passed(name) is True]
        lab_fail = [d for d in drafts if d.label is not None and d.check_passed(name) is False]
        checks[name] = {
            "passed": sum(1 for d in drafts if d.check_passed(name) is True),
            "failed": sum(1 for d in drafts if d.check_passed(name) is False),
            "unavailable": sum(
                1 for d in drafts if name in d.checks and d.check_passed(name) is None
            ),
            "not_run": sum(1 for d in drafts if name not in d.checks),
            "reviewed_passed": len(rev_pass),
            "approval_rate_passed": m(_rate(sum(1 for d in rev_pass if d.good), len(rev_pass))),
            "labelled_failed": len(lab_fail),
            "wrongly_rejected": m(sum(1 for d in lab_fail if d.label) if lab_fail else None),
        }

    out: dict[str, Any] = {
        "measured": measured,
        "n_drafts": len(drafts),
        "n_accepted": sum(1 for d in drafts if d.accepted),
        "n_rejected": sum(1 for d in drafts if not d.accepted),
        "n_reviewed": len(reviewed),
        "reviewed": {
            "approved": sum(1 for d in passed if d.verdict == "approved"),
            "edited": sum(1 for d in passed if d.verdict == "edited"),
            "rejected": sum(1 for d in passed if d.verdict == "rejected"),
            "labelled_good": sum(1 for d in drafts if d.label is True),
            "labelled_bad": sum(1 for d in drafts if d.label is False),
        },
        "awaiting_review": sum(1 for d in drafts if d.accepted and not d.reviewed),
        "unlabelled_rejections": sum(1 for d in drafts if not d.accepted and d.label is None),
        "approval_rate_passed": m(_rate(sum(1 for d in passed if d.good), len(passed))),
        "caught_by_auto_checks": m(_rate(caught, caught + missed)),
        "caught": m(caught),
        "missed": m(missed),
        "checks": checks,
        "auto_rejections": _count(t for d in drafts if not d.accepted for t in d.tags),
        "reviewer_reasons": {
            "reviewed": len(passed),
            "rejected": sum(1 for d in passed if d.verdict == "rejected"),
            "edited": sum(1 for d in passed if d.verdict == "edited"),
            "rejected_without_reason": sum(
                1 for d in passed if d.verdict == "rejected" and not d.review_reasons
            ),
            "reasons": _count(r for d in passed for r in d.review_reasons),
        },
    }
    if thresholds is not None:
        suggestions: dict[str, Any] = {}
        for name, (check, score) in SWEEPS.items():
            current = thresholds.get(name)
            if not measured:
                suggestions[name] = {
                    "current": current,
                    "suggested": None,
                    "status": "insufficient_data",
                }
            else:
                suggestions[name] = _sweep(drafts, check, score, current, target)
        out["thresholds"] = suggestions
    return out


def calibrate(
    drafts: Sequence[Draft],
    thresholds: dict[str, dict[str, float]],
    *,
    runs: Sequence[str],
    inputs: dict[str, Any],
    min_reviewed: int = MIN_REVIEWED,
    target: float = TARGET_APPROVAL,
    now: datetime | None = None,
) -> dict[str, Any]:
    langs = sorted({d.lang for d in drafts})
    body: dict[str, Any] = {
        "kind": "generation-calibration",
        "version": 1,
        "min_reviewed": min_reviewed,
        "target_approval": target,
        "inputs": {"runs": sorted(runs), **inputs},
        "overall": section(drafts, min_reviewed=min_reviewed, target=target),
        "languages": {
            lang: section(
                [d for d in drafts if d.lang == lang],
                min_reviewed=min_reviewed,
                target=target,
                thresholds=thresholds.get(lang, {}),
            )
            for lang in langs
        },
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
    stamp = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    return {"report_id": f"calib-{digest}", "created_at": stamp, **body}


# ───────────── output ─────────────


def _fmt(v: Any) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def table(report: dict[str, Any]) -> str:
    lines = [
        f"Generation calibration {report['report_id']} (min reviewed {report['min_reviewed']}"
        f", target approval {report['target_approval']})",
        "",
    ]
    head = ("scope", "drafts", "accepted", "reviewed", "measured", "approval", "caught")
    rows = [head]
    scopes = [("overall", report["overall"]), *report["languages"].items()]
    for name, s in scopes:
        rows.append(
            (
                name,
                _fmt(s["n_drafts"]),
                _fmt(s["n_accepted"]),
                _fmt(s["n_reviewed"]),
                "yes" if s["measured"] else "no",
                _fmt(s["approval_rate_passed"]),
                _fmt(s["caught_by_auto_checks"]),
            )
        )
    widths = [max(len(r[i]) for r in rows) for i in range(len(head))]
    lines += ["  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)) for r in rows]
    for name, s in report["languages"].items():
        lines += [
            "",
            f"{name}: check  passed/failed/unavailable  approval(passers)  wrongly rejected",
        ]
        for check, c in s["checks"].items():
            lines.append(
                f"  {check:<17} {c['passed']}/{c['failed']}/{c['unavailable']:<10} "
                f"{_fmt(c['approval_rate_passed']):<18} {_fmt(c['wrongly_rejected'])}"
            )
        for t, v in s.get("thresholds", {}).items():
            lines.append(
                f"  {t}: current {_fmt(v['current'])}, suggested {_fmt(v['suggested'])}"
                f" ({v['status'].replace('_', ' ')})"
            )
        auto = s.get("auto_rejections") or {}
        lines.append(
            "  auto-rejected by tag: "
            + (", ".join(f"{t} {n}" for t, n in auto.items()) if auto else "none")
        )
        rr = s.get("reviewer_reasons") or {}
        given = rr.get("reasons") or {}
        lines.append(
            f"  passed the checks, then reviewers rejected {rr.get('rejected', 0)} and edited "
            f"{rr.get('edited', 0)} of {rr.get('reviewed', 0)}; reasons: "
            + (", ".join(f"{r} {n}" for r, n in given.items()) if given else "none")
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tamka_ml.generate.calibrate",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--records", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument("--outcomes", type=Path, default=None, help="export_outcomes JSONL")
    parser.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    parser.add_argument("--min-reviewed", type=int, default=MIN_REVIEWED)
    parser.add_argument("--target-approval", type=float, default=TARGET_APPROVAL)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    if args.outcomes is not None and not args.outcomes.exists():
        print(f"error: {args.outcomes} does not exist", file=sys.stderr)
        return 1
    try:
        drafts, thresholds, runs = read_records(args.records)
        outcomes = read_outcomes(args.outcomes)
        reasons = read_review_reasons(args.outcomes)
        labels = read_labels(args.labels)
    except CalibrationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for warning in attach(drafts, outcomes, labels, reasons):
        print(f"warning: {warning}", file=sys.stderr)
    report = calibrate(
        drafts,
        thresholds,
        runs=runs,
        inputs={"outcome_items": len(outcomes), "labels": len(labels)},
        min_reviewed=args.min_reviewed,
        target=args.target_approval,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(table(report))
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
