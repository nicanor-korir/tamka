"""FSRS cards per (learner, lexeme) (M4-01, ADR 0003).

- A card is created on a lexeme's first *accepted* exposure (correct or almost); wrong answers
  before that don't create one.
- Every later attempt on an item that practises the lexeme reviews the card with the M4-01
  rating (tamka.srs.scheduler.rating_for) and writes a review_logs row, including the
  retrievability just before the review (used by the "why now" chart).
- Card state is stored as fsrs.Card.to_dict() in `cards.state`, with due/stability/difficulty/
  last_review copied into columns for querying.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from fsrs import Card as FsrsCard
from fsrs import Rating, Scheduler
from sqlalchemy import ColumnElement, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tamka.auth.session import Learner
from tamka.models import Card, ExerciseType, ItemLexeme, ReviewLog, Verdict
from tamka.srs.scheduler import rating_for

ACCEPTED = (Verdict.correct, Verdict.almost)


@dataclass(frozen=True)
class CardUpdate:
    lexeme_id: str
    due: datetime
    rating: Rating
    created: bool


def _owner(learner: Learner) -> ColumnElement[bool]:
    column = Card.user_id if learner.kind == "user" else Card.guest_id
    return column == learner.id


def load_card(db: Session, learner: Learner, lexeme_id: str, *, lock: bool = False) -> Card | None:
    stmt = select(Card).where(_owner(learner), Card.lexeme_id == lexeme_id)
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def to_fsrs(card: Card) -> FsrsCard:
    return FsrsCard.from_dict(card.state)  # type: ignore[arg-type]


def _store(row: Card, fsrs_card: FsrsCard) -> None:
    row.state = dict(fsrs_card.to_dict())
    row.due = fsrs_card.due
    row.stability = fsrs_card.stability
    row.difficulty = fsrs_card.difficulty
    row.last_review = fsrs_card.last_review


def review_lexemes(
    db: Session,
    learner: Learner,
    item_id: str,
    item_type: ExerciseType,
    verdict: Verdict,
    latency_ms: int | None,
    hints_used: int,
    attempt_id: int | None,
    scheduler: Scheduler,
    at: datetime | None = None,
) -> list[CardUpdate]:
    """Apply one attempt to the cards of every lexeme the item practises. Caller commits."""
    now = (at or datetime.now(UTC)).astimezone(UTC)
    rating = rating_for(verdict, item_type, latency_ms, hints_used)
    lexeme_ids = db.scalars(
        select(ItemLexeme.lexeme_id)
        .where(ItemLexeme.item_id == item_id)
        .order_by(ItemLexeme.lexeme_id)
    ).all()
    updates: list[CardUpdate] = []
    for lexeme_id in lexeme_ids:
        row = load_card(db, learner, lexeme_id, lock=True)
        created = False
        if row is None:
            if verdict not in ACCEPTED:
                continue  # first correct exposure creates the card
            row = _create(db, learner, lexeme_id)
            created = row.last_review is None
        before = to_fsrs(row)
        retrievability = (
            scheduler.get_card_retrievability(before, now)
            if before.last_review is not None
            else None
        )
        elapsed = (now - before.last_review).total_seconds() / 86400 if before.last_review else None
        after, _ = scheduler.review_card(before, rating, now)
        _store(row, after)
        db.add(
            ReviewLog(
                card_id=row.id,
                attempt_id=attempt_id,
                rating=int(rating),
                elapsed_days=elapsed,
                scheduled_days=(after.due - now).total_seconds() / 86400,
                retrievability_before=retrievability,
                reviewed_at=now,
            )
        )
        updates.append(CardUpdate(lexeme_id, after.due, rating, created))
    db.flush()
    return updates


def _create(db: Session, learner: Learner, lexeme_id: str) -> Card:
    """Insert a new card, or return the one a concurrent request just created."""
    fresh = FsrsCard()
    row = Card(**{learner.column: learner.id}, lexeme_id=lexeme_id, state={}, due=fresh.due)
    _store(row, fresh)
    try:
        with db.begin_nested():
            db.add(row)
    except IntegrityError:
        existing = load_card(db, learner, lexeme_id, lock=True)
        if existing is None:
            raise
        return existing
    return row
