"""Dev/test tool: pretend a learner's reviews happened N days ago, so cards fall due.

    uv run python -m tamka.dev.age_cards <learner_id> <days>

Used by the review e2e (a browser test can't wait days). Refuses to run in staging/production.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from datetime import timedelta

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from tamka.core.db import get_engine
from tamka.core.settings import get_settings
from tamka.models import Card
from tamka.srs.cards import _store, to_fsrs


def age_cards(db: Session, learner_id: uuid.UUID, days: float) -> int:
    shift = timedelta(days=days)
    cards = db.scalars(
        select(Card).where(or_(Card.guest_id == learner_id, Card.user_id == learner_id))
    ).all()
    for card in cards:
        fc = to_fsrs(card)
        fc.due -= shift
        if fc.last_review is not None:
            fc.last_review -= shift
        _store(card, fc)
    db.execute(
        text(
            "UPDATE review_logs SET reviewed_at = reviewed_at - :d WHERE card_id IN "
            "(SELECT id FROM cards WHERE guest_id = :l OR user_id = :l)"
        ),
        {"d": shift, "l": learner_id},
    )
    return len(cards)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka.dev.age_cards", description=__doc__)
    parser.add_argument("learner_id", type=uuid.UUID)
    parser.add_argument("days", type=float)
    args = parser.parse_args(argv)
    if get_settings().env in ("staging", "production"):
        print("refusing to age cards outside local/test", file=sys.stderr)
        return 2
    with Session(get_engine()) as db:
        n = age_cards(db, args.learner_id, args.days)
        db.commit()
    print(f"aged {n} cards by {args.days} days")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
