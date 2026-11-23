"""Export reviewer outcomes of generated items for the calibration report (M8-01).

    uv run python -m tamka.trust.export_outcomes > ../../ml/generated/outcomes.jsonl

One JSON line per generated item (`items.provenance.source = "gen"`), ordered by id:

    {"item_id", "lang", "run_id", "trust", "revision", "needs_lead",
     "decisions": [{"decision", "reasons", "by_lead", "task_kind", "item_revision"}]}

Decisions are in the order they were made. No reviewer identities, emails, dialects, corrections
or timestamps: only whether the reviewer is a lead for the language (today). Reasons are the
fixed reject codes (`tamka.trust.reasons.REASONS`, reviewer-only `agreement_grammar` included);
free text (a revoke's reason) is left out.
`ml/tamka_ml/generate/calibrate.py` reads this file.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.core.db import get_engine
from tamka.models import Item, Lesson, ReviewDecision, ReviewTask, Unit
from tamka.trust.reasons import REASONS
from tamka.trust.service import lead_reviewers


def outcomes(db: Session) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Item, Unit.lang)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Item.provenance["source"].astext == "gen")
        .order_by(Item.id)
    ).all()
    if not rows:
        return []
    decisions: dict[str, list[dict[str, Any]]] = {}
    leads = {lang: lead_reviewers(db, lang) for lang in {lang for _, lang in rows}}
    langs = {item.id: lang for item, lang in rows}
    for d, item_id, kind in db.execute(
        select(ReviewDecision, ReviewTask.item_id, ReviewTask.kind)
        .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
        .where(ReviewTask.item_id.in_(list(langs)))
        .order_by(ReviewDecision.created_at, ReviewDecision.id)
    ).all():
        if item_id is None:  # never: the filter is on item ids
            continue
        decisions.setdefault(item_id, []).append(
            {
                "decision": d.decision.value,
                "reasons": [r for r in d.reasons if r in REASONS],
                "by_lead": d.reviewer_id in leads[langs[item_id]],
                "task_kind": kind.value,
                "item_revision": d.item_revision,
            }
        )
    return [
        {
            "item_id": item.id,
            "lang": lang,
            "run_id": (item.provenance or {}).get("run_id"),
            "trust": item.trust.value,
            "revision": item.revision,
            "needs_lead": bool((item.provenance or {}).get("needs_lead")),
            "decisions": decisions.get(item.id, []),
        }
        for item, lang in rows
    ]


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="python -m tamka.trust.export_outcomes",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    ).parse_args(argv)
    with Session(get_engine()) as db:
        lines = outcomes(db)
    for line in lines:
        sys.stdout.write(json.dumps(line, ensure_ascii=False) + "\n")
    print(f"exported {len(lines)} generated item(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
