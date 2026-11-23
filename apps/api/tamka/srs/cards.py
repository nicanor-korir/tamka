"""FSRS cards per (learner, lexeme) (M4-01, ADR 0003).

- **Lessons** (owner decision 2026-11-23): cards are created or updated once, in one batch, when
  the lesson is completed (`apply_lesson_run`, from `POST /lessons/{id}/complete`). Answers in an
  unfinished lesson only log attempts, so leaving a lesson half-way creates no due cards. Each
  lexeme practised in the run gets one review, rated by its *first* attempt in the run (the M4-01
  mapping, tamka.srs.scheduler.rating_for): the first try is the honest recall signal; re-queued
  retries come straight after seeing the answer.
- **Reviews** (`context: "review"` attempts): every answer reviews the cards of the item's
  lexemes (`review_lexemes`); a card is created on a lexeme's first accepted answer.
- Every review writes a review_logs row, including the retrievability just before the review
  (used by the "why now" chart).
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
from tamka.models import Attempt, Card, ExerciseType, ItemLexeme, ReviewLog, Verdict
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


def review_card(
    db: Session,
    learner: Learner,
    lexeme_id: str,
    rating: Rating,
    attempt_id: int | None,
    scheduler: Scheduler,
    now: datetime,
    *,
    create: bool,
) -> CardUpdate | None:
    """Review a lexeme's card with `rating` at `now` (created if `create`). Caller commits."""
    row = load_card(db, learner, lexeme_id, lock=True)
    created = False
    if row is None:
        if not create:
            return None
        row = _create(db, learner, lexeme_id)
        created = row.last_review is None
    before = to_fsrs(row)
    retrievability = (
        scheduler.get_card_retrievability(before, now) if before.last_review is not None else None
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
    return CardUpdate(lexeme_id, after.due, rating, created)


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
    """Apply one review answer to the cards of every lexeme the item practises (a card is created
    on the first accepted answer). Caller commits."""
    now = (at or datetime.now(UTC)).astimezone(UTC)
    rating = rating_for(verdict, item_type, latency_ms, hints_used)
    lexeme_ids = db.scalars(
        select(ItemLexeme.lexeme_id)
        .where(ItemLexeme.item_id == item_id)
        .order_by(ItemLexeme.lexeme_id)
    ).all()
    updates: list[CardUpdate] = []
    for lexeme_id in lexeme_ids:
        update = review_card(
            db,
            learner,
            lexeme_id,
            rating,
            attempt_id,
            scheduler,
            now,
            create=verdict in ACCEPTED,
        )
        if update is not None:
            updates.append(update)
    db.flush()
    return updates


def apply_lesson_run(
    db: Session,
    learner: Learner,
    run: list[tuple[Attempt, ExerciseType]],
    scheduler: Scheduler,
    at: datetime | None = None,
) -> list[CardUpdate]:
    """Create or update the cards of every lexeme practised in a completed lesson run, in one
    batch. `run` is the run's attempts in time order. Each lexeme gets one review at `at` (the
    completion time), rated by its first attempt in the run; the review log points at that
    attempt. Caller commits."""
    now = (at or datetime.now(UTC)).astimezone(UTC)
    item_ids = list(dict.fromkeys(att.item_id for att, _ in run))
    lexemes_by_item: dict[str, list[str]] = {}
    for item_id, lexeme_id in db.execute(
        select(ItemLexeme.item_id, ItemLexeme.lexeme_id)
        .where(ItemLexeme.item_id.in_(item_ids))
        .order_by(ItemLexeme.item_id, ItemLexeme.lexeme_id)
    ):
        lexemes_by_item.setdefault(item_id, []).append(lexeme_id)
    first: dict[str, tuple[Rating, int]] = {}
    for att, item_type in run:
        rating = rating_for(att.verdict, item_type, att.latency_ms, att.hints_used)
        for lexeme_id in lexemes_by_item.get(att.item_id, []):
            first.setdefault(lexeme_id, (rating, att.id))
    updates = [
        review_card(db, learner, lexeme_id, rating, attempt_id, scheduler, now, create=True)
        for lexeme_id, (rating, attempt_id) in first.items()
    ]
    db.flush()
    return [u for u in updates if u is not None]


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
