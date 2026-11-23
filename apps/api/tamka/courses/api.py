"""Languages, enrolments, the learning path and /me (M3-02, M3-04, M3-05).

docs/05-API.md → Session and auth, Courses and lessons.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tamka.auth.session import (
    AppSettings,
    Csrf,
    CurrentLearner,
    DbSession,
    Learner,
    optional_learner,
)
from tamka.core.errors import ApiError
from tamka.lessons.service import servable_trust
from tamka.models import (
    Card,
    Enrolment,
    Guest,
    Item,
    ItemLexeme,
    Language,
    Lesson,
    LessonCompletion,
    Lexeme,
    ReviewSession,
    Unit,
    User,
    UserRoleGrant,
)
from tamka.progress.streaks import Practice, is_valid_timezone, stats

router = APIRouter(prefix="/v1", tags=["courses"])
MaybeLearner = Annotated[Learner | None, Depends(optional_learner)]

Goal = Literal["family", "travel", "work", "culture"]
Level = Literal["new", "some"]
DAILY_MINUTES = (5, 10, 15, 20)
ENROLLABLE = ("core", "beta")


# ───────────── schemas ─────────────


class LanguageOut(BaseModel):
    code: str
    name: str
    status: Literal["core", "beta", "coming_soon"]
    color_token: str


class EnrolmentIn(BaseModel):
    lang: str = Field(max_length=16)
    goal: Goal
    daily_min: int
    level: Level
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("daily_min")
    @classmethod
    def _minutes(cls, v: int) -> int:
        if v not in DAILY_MINUTES:
            raise ValueError(f"daily_min must be one of {DAILY_MINUTES}")
        return v

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        if v is not None and not is_valid_timezone(v):
            raise ValueError("timezone must be an IANA zone such as Africa/Nairobi")
        return v


class EnrolmentOut(BaseModel):
    lang: str
    goal: Goal | None
    daily_min: int
    level: Level
    created_at: datetime


class EnrolmentResult(BaseModel):
    enrolment: EnrolmentOut


class PathLesson(BaseModel):
    id: str
    title: str
    state: Literal["done", "current", "locked"]
    est_minutes: int


class PathUnit(BaseModel):
    id: str
    title: str
    subtitle: str | None
    has_guidebook: bool  # GET /units/{id}/guidebook has something to show
    lessons: list[PathLesson]


class PathStats(BaseModel):
    streak_days: int  # consecutive local days with a completed lesson or review session
    xp_week: int
    reviews_due: int
    practised_today: bool  # today counts for the streak already
    minutes_today: int  # whole lesson + review minutes today, for the daily-goal ring
    goal_met_today: bool  # minutes today >= daily_min (the ring is full)
    daily_min: int


class CoursePath(BaseModel):
    units: list[PathUnit]
    stats: PathStats


class GuidebookUnit(BaseModel):
    id: str
    lang: str
    position: int
    title: str
    subtitle: str | None


class Phrase(BaseModel):
    id: str
    text: str
    gloss_en: str
    trust: Literal["verified", "pending_review", "ai_generated"]


class Guidebook(BaseModel):
    unit: GuidebookUnit
    markdown: str
    phrases: list[Phrase]


class Me(BaseModel):
    kind: Literal["guest", "user"]
    id: uuid.UUID
    email: str | None = None
    roles: list[str]
    timezone: str
    settings: dict[str, Any]
    enrolments: list[EnrolmentOut]


# ───────────── helpers ─────────────


def _owner(model: Any, learner: Learner) -> Any:
    return getattr(model, learner.column) == learner.id


def _enrolment_out(e: Enrolment) -> EnrolmentOut:
    return EnrolmentOut(
        lang=e.lang,
        goal=e.goal,  # type: ignore[arg-type]
        daily_min=e.daily_min,
        level=e.level,  # type: ignore[arg-type]
        created_at=e.created_at,
    )


def _identity(db: Session, learner: Learner) -> User | Guest | None:
    if learner.kind == "user":
        return db.get(User, learner.id)
    return db.get(Guest, learner.id)


def learner_timezone(db: Session, learner: Learner) -> str:
    row = _identity(db, learner)
    return row.timezone if row is not None else "Africa/Nairobi"


def _set_timezone(db: Session, learner: Learner, tz: str) -> None:
    row = _identity(db, learner)
    if row is not None:
        row.timezone = tz


def learner_stats(
    db: Session, learner: Learner, daily_min: int, now: datetime, lang: str
) -> PathStats:
    """Streak, daily minutes and XP across all practice (lessons and reviews, docs/04); reviews
    due in `lang`."""
    lessons = db.execute(
        select(
            LessonCompletion.completed_at, LessonCompletion.duration_ms, LessonCompletion.xp
        ).where(_owner(LessonCompletion, learner))
    ).all()
    reviews = db.execute(
        select(ReviewSession.completed_at, ReviewSession.duration_ms).where(
            _owner(ReviewSession, learner)
        )
    ).all()
    practice = [Practice(r[0], r[1], r[2]) for r in lessons] + [
        Practice(r[0], r[1], 0) for r in reviews
    ]
    s = stats(practice, learner_timezone(db, learner), daily_min, now)
    due = db.scalar(
        select(func.count())
        .select_from(Card)
        .join(Lexeme, Lexeme.id == Card.lexeme_id)
        .where(_owner(Card, learner), Card.due <= now, Lexeme.lang == lang)
    )
    return PathStats(
        streak_days=s.streak_days,
        xp_week=s.xp_week,
        reviews_due=int(due or 0),
        practised_today=s.practised_today,
        minutes_today=int(s.minutes_today),
        goal_met_today=s.goal_met_today,
        daily_min=daily_min,
    )


# ───────────── routes ─────────────


@router.get("/languages", response_model=list[LanguageOut])
def list_languages(db: DbSession) -> list[LanguageOut]:
    order = {"core": 0, "beta": 1, "coming_soon": 2}
    rows = sorted(db.scalars(select(Language)), key=lambda r: (order.get(r.status, 9), r.code))
    return [
        LanguageOut(code=r.code, name=r.name, status=r.status, color_token=r.color_token)  # type: ignore[arg-type]
        for r in rows
    ]


@router.post("/enrolments", response_model=EnrolmentResult)
def enrol(
    body: EnrolmentIn,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
) -> EnrolmentResult:
    """Enrol (or update the enrolment) in a language. One enrolment per learner and language."""
    lang = db.get(Language, body.lang)
    if lang is None:
        raise ApiError(404, "language_not_found", f"Language {body.lang} does not exist")
    if lang.status not in ENROLLABLE:
        raise ApiError(400, "language_not_available", f"{lang.name} is coming soon")
    row = db.scalar(
        select(Enrolment).where(_owner(Enrolment, learner), Enrolment.lang == lang.code)
    )
    if row is None:
        row = Enrolment(**{learner.column: learner.id}, lang=lang.code)
        db.add(row)
    row.goal, row.daily_min, row.level = body.goal, body.daily_min, body.level
    if body.timezone:
        _set_timezone(db, learner, body.timezone)
    db.commit()
    db.refresh(row)
    return EnrolmentResult(enrolment=_enrolment_out(row))


@router.get("/courses/{lang}/path", response_model=CoursePath)
def course_path(
    lang: str, db: DbSession, settings: AppSettings, learner: MaybeLearner
) -> CoursePath:
    """Units and lessons in order. A lesson unlocks when the previous one is done; exactly one
    lesson is `current` (the first not done). Lessons with no servable items are hidden."""
    if db.get(Language, lang) is None:
        raise ApiError(404, "language_not_found", f"Language {lang} does not exist")
    servable = set(
        db.scalars(
            select(Item.lesson_id).where(Item.trust.in_(servable_trust(settings))).distinct()
        )
    )
    done: set[str] = set()
    daily_min = 10
    if learner is not None:
        done = set(
            db.scalars(select(LessonCompletion.lesson_id).where(_owner(LessonCompletion, learner)))
        )
        enrolment = db.scalar(
            select(Enrolment).where(_owner(Enrolment, learner), Enrolment.lang == lang)
        )
        if enrolment is not None:
            daily_min = enrolment.daily_min

    units_out: list[PathUnit] = []
    current_given = False
    for unit in db.scalars(select(Unit).where(Unit.lang == lang).order_by(Unit.position)):
        lessons_out: list[PathLesson] = []
        for lesson in db.scalars(
            select(Lesson).where(Lesson.unit_id == unit.id).order_by(Lesson.position)
        ):
            if lesson.id not in servable:
                continue
            if lesson.id in done:
                state: Literal["done", "current", "locked"] = "done"
            elif not current_given:
                state, current_given = "current", True
            else:
                state = "locked"
            lessons_out.append(
                PathLesson(
                    id=lesson.id, title=lesson.title, state=state, est_minutes=lesson.est_minutes
                )
            )
        if lessons_out:
            units_out.append(
                PathUnit(
                    id=unit.id,
                    title=unit.title,
                    subtitle=unit.subtitle,
                    has_guidebook=bool((unit.guidebook_md or "").strip()),
                    lessons=lessons_out,
                )
            )

    now = datetime.now(UTC)
    path_stats = (
        learner_stats(db, learner, daily_min, now, lang)
        if learner is not None
        else PathStats(
            streak_days=0,
            xp_week=0,
            reviews_due=0,
            practised_today=False,
            minutes_today=0,
            goal_met_today=False,
            daily_min=daily_min,
        )
    )
    return CoursePath(units=units_out, stats=path_stats)


@router.get("/units/{unit_id}/guidebook", response_model=Guidebook)
def unit_guidebook(unit_id: str, db: DbSession, settings: AppSettings) -> Guidebook:
    """The unit's guidebook (content/ `guidebook_md`, rendered by the client) and the phrases its
    servable items practise, in course order. `404 guidebook_not_found` when the unit has none."""
    unit = db.get(Unit, unit_id)
    if unit is None:
        raise ApiError(404, "unit_not_found", f"Unit {unit_id} does not exist")
    markdown = (unit.guidebook_md or "").strip()
    if not markdown:
        raise ApiError(404, "guidebook_not_found", f"Unit {unit_id} has no guidebook")
    trust = servable_trust(settings)
    rows = db.execute(
        select(Lexeme)
        .join(ItemLexeme, ItemLexeme.lexeme_id == Lexeme.id)
        .join(Item, Item.id == ItemLexeme.item_id)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .where(Lesson.unit_id == unit.id, Item.trust.in_(trust), Lexeme.trust.in_(trust))
        .order_by(Lesson.position, Item.position, Lexeme.id)
    ).scalars()
    phrases: dict[str, Phrase] = {}
    for lx in rows:
        if lx.id not in phrases:
            phrases[lx.id] = Phrase(
                id=lx.id,
                text=lx.text,
                gloss_en=lx.gloss_en,
                trust=lx.trust.value,  # type: ignore[arg-type]
            )
    return Guidebook(
        unit=GuidebookUnit(
            id=unit.id,
            lang=unit.lang,
            position=unit.position,
            title=unit.title,
            subtitle=unit.subtitle,
        ),
        markdown=markdown,
        phrases=list(phrases.values()),
    )


@router.get("/me", response_model=Me, response_model_exclude_none=True)
def me(learner: CurrentLearner, db: DbSession) -> Me:
    enrolments = db.scalars(
        select(Enrolment).where(_owner(Enrolment, learner)).order_by(Enrolment.created_at)
    ).all()
    email: str | None = None
    roles: list[str] = ["learner"]
    settings: dict[str, Any] = {}
    if learner.kind == "user":
        user = db.get(User, learner.id)
        if user is not None:
            email, settings = user.email, dict(user.settings)
            roles += [
                str(r.value)
                for r in db.scalars(
                    select(UserRoleGrant.role).where(UserRoleGrant.user_id == learner.id)
                )
                if str(r.value) != "learner"
            ]
    return Me(
        kind=learner.kind,
        id=learner.id,
        email=email,
        roles=roles,
        timezone=learner_timezone(db, learner),
        settings=settings,
        enrolments=[_enrolment_out(e) for e in enrolments],
    )
