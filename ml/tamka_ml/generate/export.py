"""Write accepted drafts into content/ and every draft into the run record.

- Accepted drafts are appended to the target lesson (after its existing items) as
  `trust: pending_review` items with ids `<lesson>.g<run-short>.<nn>` and an item `provenance`
  ({source: "gen", …}). Existing items are never changed. The unit file is written back with
  2-space indent, like `tamka.content.export` (a file in another layout is reformatted).
- `<records_dir>/<run_id>.jsonl`: one `run` line, then one `draft` line per draft, accepted or
  rejected, with its checks, scores and reasons (negative examples for later DPO). Since M8-06
  every reason also has a stable tag: `rejections` [{tag, message}] and `reason_tags`.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tamka_ml.generate.checks import Outcome


class ExportError(ValueError):
    pass


REVIEW_NOTE = (
    "Generated draft (tamka_ml.generate, run {run_id}). TODO(native reviewer): check the meaning, "
    "spelling and naturalness before approving."
)


def run_short(run_id: str) -> str:
    """The 6-hex suffix of a run id ("2026-11-23T1200Z-ab12cd" → "ab12cd")."""
    short = run_id.rsplit("-", 1)[-1]
    if len(short) != 6 or any(c not in "0123456789abcdef" for c in short):
        raise ExportError(f"run id {run_id!r} must end in -<6 lowercase hex>")
    return short


def item_id(lesson_id: str, run_id: str, n: int) -> str:
    return f"{lesson_id}.g{run_short(run_id)}.{n:02d}"


def finalize(
    outcomes: Sequence[Outcome],
    *,
    lesson_id: str,
    run_id: str,
    provenance_base: dict[str, Any],
    taken: set[str],
) -> list[dict[str, Any]]:
    """Give each accepted outcome its id, trust and provenance (in place); return the items."""
    items: list[dict[str, Any]] = []
    for outcome in outcomes:
        if not outcome.accepted or outcome.item is None:
            continue
        iid = item_id(lesson_id, run_id, len(items) + 1)
        if iid in taken:
            raise ExportError(f"item id {iid} already exists; use a new run id")
        item = {
            "id": iid,
            **outcome.item,
            "trust": "pending_review",
            "notes": REVIEW_NOTE.format(run_id=run_id),
            "provenance": {
                **provenance_base,
                "scores": outcome.scores,
                "checks": outcome.checks,
                **({"needs_lead": True} if outcome.needs_lead else {}),
            },
        }
        outcome.item = item
        items.append(item)
    return items


def append_items(path: Path, lesson_id: str, items: Sequence[dict[str, Any]]) -> None:
    text = path.read_text(encoding="utf-8")
    unit = json.loads(text)
    lesson = next((les for les in unit["lessons"] if les["id"] == lesson_id), None)
    if lesson is None:
        raise ExportError(f"{path}: no lesson {lesson_id}")
    lesson["items"].extend(items)
    end = "\n" if text.endswith("\n") else ""
    path.write_text(json.dumps(unit, ensure_ascii=False, indent=2) + end, encoding="utf-8")


def write_records(path: Path, run: dict[str, Any], outcomes: Sequence[Outcome]) -> None:
    lines = [{"kind": "run", **run}]
    for i, o in enumerate(outcomes):
        lines.append(
            {
                "kind": "draft",
                "run_id": run["run_id"],
                "index": i,
                "status": "accepted" if o.accepted else "rejected",
                "item_id": o.item["id"] if o.accepted and o.item and "id" in o.item else None,
                "draft": o.draft.raw,
                "target": o.draft.target,
                "english": o.draft.english,
                "item": o.item,
                "scores": o.scores,
                "checks": o.checks,
                "reasons": o.reasons,
                # M8-06: each reason with its stable tag (checks.RejectionTag), and the tags
                "rejections": [r.as_dict() for r in o.rejections],
                "reason_tags": o.tags,
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8"
    )
