"""Reviews (M4-02, M4-03): due-card sessions, the review summary and the "why now" memory curve.

docs/05-API.md → Reviews (FSRS). Review answers go through POST /v1/attempts with
context "review", which updates the cards (tamka.srs.cards).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fsrs import Card as FsrsCard
from fsrs import Rating, Scheduler, State
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from tamka.account.settings import PlayerPrefs, learner_settings, player_prefs
from tamka.analytics.events import AnalyticsDep, ContentRef, session_bucket
from tamka.auth.session import AppSettings, Csrf, CurrentLearner, DbSession, Learner
from tamka.core.errors import ApiError
from tamka.courses.api import learner_timezone
from tamka.lessons import service
from tamka.lessons.api import ItemDTO
from tamka.models import (
    Attempt,
    Card,
    ExerciseType,
    Item,
    ItemLexeme,
    Language,
    Lexeme,
    ReviewLog,
    ReviewSession,
)
from tamka.progress.streaks import zone
from tamka.srs.cards import to_fsrs
from tamka.srs.scheduler import get_scheduler
from tamka.storage import ObjectStore, get_object_store
from tamka.trust.provenance import item_origins

router = APIRouter(prefix="/v1", tags=["reviews"])
Store = Annotated[ObjectStore, Depends(get_object_store)]

SESSION_MAX = 20
STRONG, FADING = 0.85, 0.60
Strength = Literal["strong", "fading", "weak"]
Phase = Literal["learning", "review", "relearning"]
Mode = Literal["mixed", "listening"]
MIXED_TYPES = (ExerciseType.choose_meaning, ExerciseType.choose_target, ExerciseType.listen_type)


def phase_of(card: Card) -> Phase:
    """The FSRS state: `learning` (still in its first short steps after a lesson), `review`
    (graduated; it falls due when its chance of recall drops to the target, i.e. it is fading) or
    `relearning` (forgotten in a review, back in short steps)."""
    state = to_fsrs(card).state
    if state is State.Review:
        return "review"
    return "relearning" if state is State.Relearning else "learning"


def strength_of(r: float) -> Strength:
    """docs/04 → Derived values: Strong ≥ 0.85, Fading 0.60 to 0.85, Weak < 0.60."""
    if r >= STRONG:
        return "strong"
    return "fading" if r >= FADING else "weak"


# ───────────── schemas ─────────────


class LexemeOut(BaseModel):
    id: str
    text: str
    gloss_en: str


class ReviewSessionOut(BaseModel):
    items: list[ItemDTO]
    review_session_id: str
    prefs: PlayerPrefs  # the learner's player settings (M8-03)


class ReviewCompleteIn(BaseModel):
    duration_ms: int = Field(ge=0, le=6 * 3600 * 1000)
    review_session_id: str = Field(min_length=10, max_length=400)


class ReviewCompleteOut(BaseModel):
    reviewed: int
    accuracy: float = Field(ge=0, le=1)
    duration_ms: int
    due_now: int


class WordMemory(BaseModel):
    lexeme: LexemeOut
    retrievability: float
    strength: Strength
    state: Phase
    due: datetime


class ReviewSummary(BaseModel):
    due_now: int
    due_fading: int  # due, in review state: recall has dropped to the target
    due_learning: int  # due, in learning or relearning state: short steps, not forgetting
    due_tomorrow: int
    due_week: int
    words: list[WordMemory]


class CurvePoint(BaseModel):
    t: datetime
    r: float


class ReviewPoint(BaseModel):
    at: datetime
    rating: int


class Forecast(BaseModel):
    """What one more good answer now would do (learning and relearning cards only)."""

    interval_days: float
    due: datetime
    curve: list[CurvePoint]


class LexemeMemory(BaseModel):
    lexeme: LexemeOut
    state: Phase
    curve: list[CurvePoint]
    reviews: list[ReviewPoint]
    due: datetime
    retrievability: float
    target: float  # desired retention (the 90% line)
    forecast: Forecast | None


# ───────────── helpers ─────────────


def _owner(model: Any, learner: Learner) -> ColumnElement[bool]:
    column = model.user_id if learner.kind == "user" else model.guest_id
    return column == learner.id  # type: ignore[no-any-return]


def _require_lang(db: Session, lang: str) -> None:
    if db.get(Language, lang) is None:
        raise ApiError(404, "language_not_found", f"Language {lang} does not exist")


def _cards(db: Session, learner: Learner, lang: str, settings: Any) -> list[tuple[Card, Lexeme]]:
    """The learner's cards in `lang` whose word is still servable (a word a reviewer rejected or
    sent back to review drops out of reviews until it's verified again; CLAUDE.md rule 1)."""
    rows = db.execute(
        select(Card, Lexeme)
        .join(Lexeme, Lexeme.id == Card.lexeme_id)
        .where(
            _owner(Card, learner),
            Lexeme.lang == lang,
            Lexeme.trust.in_(service.servable_trust(settings)),
        )
    ).all()
    return [(r[0], r[1]) for r in rows]


def _retrievability(scheduler: Scheduler, card: Card, now: datetime) -> float:
    fsrs_card = to_fsrs(card)
    if fsrs_card.last_review is None:
        return 0.0
    return float(scheduler.get_card_retrievability(fsrs_card, now))


def _review_token_key(lang: str) -> str:
    return f"review:{lang}"


def _pick_item(
    db: Session, learner: Learner, lexeme_id: str, mode: Mode, settings: Any
) -> Item | None:
    """One servable item practising only this lexeme: listening items need audio; the type the
    learner saw least recently comes first (so reviews rotate between exercise types)."""
    types = (ExerciseType.listen_type,) if mode == "listening" else MIXED_TYPES
    single = (
        select(ItemLexeme.item_id)
        .group_by(ItemLexeme.item_id)
        .having(func.count() == 1)
        .scalar_subquery()
    )
    last_seen = (
        select(Attempt.item_id, func.max(Attempt.created_at).label("seen"))
        .where(_owner(Attempt, learner))
        .group_by(Attempt.item_id)
        .subquery()
    )
    candidates = db.execute(
        select(Item, last_seen.c.seen)
        .join(ItemLexeme, ItemLexeme.item_id == Item.id)
        .outerjoin(last_seen, last_seen.c.item_id == Item.id)
        .where(
            ItemLexeme.lexeme_id == lexeme_id,
            Item.id.in_(single),
            Item.type.in_(types),
            service.servable_item(settings),
        )
    ).all()
    usable = [
        (item, seen)
        for item, seen in candidates
        if item.type is not ExerciseType.listen_type or item.audio_status == "ready"
    ]
    if not usable:
        return None
    usable.sort(key=lambda r: (r[1] is not None, r[1] or datetime.min.replace(tzinfo=UTC), r[0].id))
    chosen: Item = usable[0][0]
    return chosen


# ───────────── routes ─────────────


@router.get("/reviews/session", response_model=ReviewSessionOut, response_model_exclude_none=True)
def review_session(
    learner: CurrentLearner,
    db: DbSession,
    settings: AppSettings,
    store: Store,
    lang: Annotated[str, Query(max_length=16)],
    mode: Mode = "mixed",
) -> Any:
    """Due cards in `lang`, lowest retrievability first (max 20), each as one item."""
    _require_lang(db, lang)
    now = datetime.now(UTC)
    scheduler = get_scheduler(settings)
    cards = _cards(db, learner, lang, settings)
    due = [(card, lexeme) for card, lexeme in cards if card.due <= now]
    due.sort(key=lambda cl: (_retrievability(scheduler, cl[0], now), cl[1].id))
    items: list[Item] = []
    for _card, lexeme in due:
        item = _pick_item(db, learner, lexeme.id, mode, settings)
        if item is not None and item.id not in {i.id for i in items}:
            items.append(item)
        if len(items) == SESSION_MAX:
            break
    ids = [i.id for i in items]
    lexemes = service.lexeme_ids_by_item(db, ids)
    prefs = learner_settings(db, learner)
    audio = service.best_audio_by_item(db, ids, native_only=prefs.native_audio_only)
    origins = item_origins(db, ids)
    return {
        "items": [
            service.item_dto(
                i,
                lexemes[i.id],
                audio.get(i.id),
                store,
                settings.session_secret,
                origins[i.id],
                native_only=prefs.native_audio_only,
            )
            for i in items
        ],
        "review_session_id": service.issue_lesson_session(
            settings.session_secret, _review_token_key(lang)
        ),
        "prefs": player_prefs(prefs).model_dump(),
    }


@router.post("/reviews/complete", response_model=ReviewCompleteOut)
def complete_review(
    body: ReviewCompleteIn,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
    settings: AppSettings,
    analytics: AnalyticsDep,
) -> ReviewCompleteOut:
    """Record a finished review session (its minutes count toward the streak)."""
    lang = _token_lang(settings.session_secret, body.review_session_id)
    started = service.read_lesson_session(
        settings.session_secret, body.review_session_id, _review_token_key(lang)
    )
    previous = db.scalar(
        select(func.max(ReviewSession.completed_at)).where(
            _owner(ReviewSession, learner),
            ReviewSession.lang == lang,
            ReviewSession.completed_at < started,
        )
    )
    since = started - service.LESSON_SESSION_SLACK
    if previous is not None and previous > since:
        since = previous
    rows = (
        db.scalars(
            select(Attempt)
            .join(Item, Item.id == Attempt.item_id)
            .join(ItemLexeme, ItemLexeme.item_id == Item.id)
            .join(Lexeme, Lexeme.id == ItemLexeme.lexeme_id)
            .where(
                _owner(Attempt, learner),
                Attempt.context == "review",
                Attempt.created_at >= since,
                Lexeme.lang == lang,
            )
            .order_by(Attempt.created_at, Attempt.id)
        )
        .unique()
        .all()
    )
    if not rows:
        raise ApiError(400, "no_attempts", "No review answers in this session.")
    first: dict[str, Attempt] = {}
    for att in rows:
        first.setdefault(att.item_id, att)
    accuracy = round(sum(a.verdict in service.ACCEPTED for a in first.values()) / len(first), 4)
    already = db.scalar(
        select(ReviewSession.id).where(
            _owner(ReviewSession, learner),
            ReviewSession.lang == lang,
            ReviewSession.completed_at >= started,
        )
    )
    if already is None:
        db.add(
            ReviewSession(
                **{learner.column: learner.id},
                lang=lang,
                reviewed=len(first),
                accuracy=accuracy,
                duration_ms=body.duration_ms,
            )
        )
        analytics.emit(
            db,
            learner,
            "review_completed",
            ref=ContentRef(lang=lang),
            duration_bucket=session_bucket(body.duration_ms),
            item_count=len(first),
        )
        db.commit()
    now = datetime.now(UTC)
    due_now = sum(1 for card, _ in _cards(db, learner, lang, settings) if card.due <= now)
    return ReviewCompleteOut(
        reviewed=len(first), accuracy=accuracy, duration_ms=body.duration_ms, due_now=due_now
    )


def _token_lang(secret: str, token: str) -> str:
    """The language of a review session token (signed, so it can't be swapped)."""
    try:
        key = service.lesson_session_key(secret, token)
    except service.InvalidLessonSession as exc:
        raise ApiError(400, "invalid_review_session", str(exc)) from exc
    if not key.startswith("review:"):
        raise ApiError(400, "invalid_review_session", "not a review session")
    return key.removeprefix("review:")


def _local_day_end(day: date, tz_name: str) -> datetime:
    tz = zone(tz_name)
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)


@router.get("/reviews/summary", response_model=ReviewSummary)
def review_summary(
    learner: CurrentLearner,
    db: DbSession,
    settings: AppSettings,
    lang: Annotated[str, Query(max_length=16)],
) -> ReviewSummary:
    """Due now / by the end of tomorrow / within 7 days (local days), and every word's memory."""
    _require_lang(db, lang)
    scheduler = get_scheduler(settings)
    now = datetime.now(UTC)
    tz_name = learner_timezone(db, learner)
    today = now.astimezone(zone(tz_name)).date()
    end_tomorrow = _local_day_end(today + timedelta(days=1), tz_name)
    end_week = _local_day_end(today + timedelta(days=7), tz_name)
    cards = _cards(db, learner, lang, settings)
    words = sorted(
        (
            WordMemory(
                lexeme=LexemeOut(id=lx.id, text=lx.text, gloss_en=lx.gloss_en),
                retrievability=round(r := _retrievability(scheduler, card, now), 4),
                strength=strength_of(r),
                state=phase_of(card),
                due=card.due,
            )
            for card, lx in cards
        ),
        key=lambda w: (w.retrievability, w.lexeme.id),
    )
    due = [c for c, _ in cards if c.due <= now]
    fading = sum(1 for c in due if phase_of(c) == "review")
    return ReviewSummary(
        due_now=len(due),
        due_fading=fading,
        due_learning=len(due) - fading,
        due_tomorrow=sum(1 for c, _ in cards if now < c.due <= end_tomorrow),
        due_week=sum(1 for c, _ in cards if now < c.due <= end_week),
        words=words,
    )


@router.get("/lexemes/{lexeme_id}/memory", response_model=LexemeMemory)
def lexeme_memory(
    lexeme_id: str, learner: CurrentLearner, db: DbSession, settings: AppSettings
) -> LexemeMemory:
    """The forgetting curve R(t) from the last review to past the due date, plus past reviews.
    Learning and relearning cards also get the forecast after one more good answer now."""
    row = db.execute(
        select(Card, Lexeme)
        .join(Lexeme, Lexeme.id == Card.lexeme_id)
        .where(
            _owner(Card, learner),
            Card.lexeme_id == lexeme_id,
            Lexeme.trust.in_(service.servable_trust(settings)),
        )
    ).first()
    if row is None:
        raise ApiError(404, "card_not_found", f"No memory of {lexeme_id} yet")
    card, lexeme = row
    scheduler = get_scheduler(settings)
    now = datetime.now(UTC)
    fsrs_card = to_fsrs(card)
    start = fsrs_card.last_review or now
    end = max(card.due, now) + (card.due - start)
    curve = _curve(scheduler, fsrs_card, start, end)
    phase = phase_of(card)
    forecast = None
    if phase != "review":
        # Deterministic (no fuzz): the interval a Good answer now would earn.
        exact = Scheduler(desired_retention=settings.fsrs_desired_retention, enable_fuzzing=False)
        after, _ = exact.review_card(fsrs_card, Rating.Good, now)
        forecast = Forecast(
            interval_days=round((after.due - now).total_seconds() / 86400, 4),
            due=after.due,
            curve=_curve(exact, after, now, after.due + (after.due - now)),
        )
    reviews = [
        ReviewPoint(at=log.reviewed_at, rating=log.rating)
        for log in db.scalars(
            select(ReviewLog).where(ReviewLog.card_id == card.id).order_by(ReviewLog.reviewed_at)
        )
    ]
    return LexemeMemory(
        lexeme=LexemeOut(id=lexeme.id, text=lexeme.text, gloss_en=lexeme.gloss_en),
        state=phase,
        curve=curve,
        reviews=reviews,
        due=card.due,
        retrievability=round(_retrievability(scheduler, card, now), 4),
        target=settings.fsrs_desired_retention,
        forecast=forecast,
    )


def _curve(
    scheduler: Scheduler, card: FsrsCard, start: datetime, end: datetime
) -> list[CurvePoint]:
    """25 points of R(t) from `start` to `end`."""
    steps = 24
    return [
        CurvePoint(
            t=(t := start + (end - start) * i / steps),
            r=round(float(scheduler.get_card_retrievability(card, t)), 4),
        )
        for i in range(steps + 1)
    ]
