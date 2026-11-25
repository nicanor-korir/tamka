"""Languages, enrolments, the learning path and /me (M3-02, M3-04, M3-05).

docs/05-API.md → Session and auth, Courses and lessons.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tamka.account.deletion import GRACE
from tamka.account.settings import hears_native_only
from tamka.auth.phone_number import mask_phone
from tamka.auth.session import (
    AppSettings,
    Csrf,
    CurrentLearner,
    DbSession,
    Learner,
    optional_learner,
)
from tamka.core.errors import ApiError
from tamka.courses.phrases import (
    ServedItem,
    clips_for,
    daily_index,
    key_lexeme,
    served_items,
    taught_lexemes,
)
from tamka.lessons.service import servable_item, servable_trust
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
    ReviewerLanguage,
    ReviewSession,
    Unit,
    User,
    UserRoleGrant,
)
from tamka.progress.goal import record_goal
from tamka.progress.streaks import Practice, is_valid_timezone, local_day, stats, zone
from tamka.storage import ObjectStore, get_object_store

router = APIRouter(prefix="/v1", tags=["courses"])
MaybeLearner = Annotated[Learner | None, Depends(optional_learner)]
Store = Annotated[ObjectStore, Depends(get_object_store)]

# Why the learner is learning (onboarding, /settings; M8-03b). It only personalises copy.
Goal = Literal["family", "travel", "work", "school", "culture", "other"]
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


class EnrolmentPatch(BaseModel):
    """PATCH /v1/enrolments/{lang}: the course's own daily goal and learning reason (M8-03b)."""

    model_config = ConfigDict(extra="forbid")

    daily_min: Literal[5, 10, 15, 20] | None = None
    goal: Goal | None = None


class EnrolmentOut(BaseModel):
    lang: str
    goal: Goal | None
    daily_min: int
    level: Level
    created_at: datetime


class EnrolmentResult(BaseModel):
    enrolment: EnrolmentOut


class KeyPhrase(BaseModel):
    """A verified word or phrase from served content, with its clip when there is one
    (tamka.courses.phrases)."""

    id: str  # lexeme id
    text: str
    gloss_en: str
    trust: Literal["verified", "pending_review", "ai_generated"]  # verified unless dev flag
    audio_url: str | None = None  # signed (1 h); the lexeme's clip, else an item clip of it
    audio_source: Literal["native", "synthetic"] | None = None


class PathLesson(BaseModel):
    id: str
    title: str
    state: Literal["done", "current", "locked"]
    est_minutes: int
    key_phrase: KeyPhrase | None  # the lesson's first target phrase (design pass)


class PathUnit(BaseModel):
    id: str
    title: str
    subtitle: str | None
    has_guidebook: bool  # GET /units/{id}/guidebook has something to show
    word_count: int  # distinct verified words the unit's servable items teach
    lessons: list[PathLesson]


class PhraseOfTheDay(BaseModel):
    date: date  # the learner's local date (UTC without a session)
    lang: str
    phrase: KeyPhrase
    lesson_id: str  # the first lesson that teaches it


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


class DeletionPolicy(BaseModel):
    """What "Delete account" does (M8-03): deactivated now, final after `grace_days`, then
    `final_action` (ACCOUNT_DELETION_FINAL_ACTION). /settings words its dialog from this."""

    grace_days: int
    final_action: Literal["retain", "anonymise"]


class ReviewerLanguageOut(BaseModel):
    lang: str
    is_lead: bool
    # A4 (C-01): the dialect or area they gave when they signed up (their own words), if kept.
    area: str | None = None


class Me(BaseModel):
    kind: Literal["guest", "user"]
    id: uuid.UUID
    email: str | None = None
    phone_masked: str | None = None  # M8-05: the account's sign-in number, masked
    roles: list[str]
    timezone: str
    # What the learner changed (M8-03; defaults filled in by GET /v1/me/settings).
    settings: dict[str, Any]
    enrolments: list[EnrolmentOut]
    created_at: datetime | None = None  # "Learning since" (M8-03)
    reviewer_languages: list[ReviewerLanguageOut] | None = None  # reviewers only (M8-03)
    deletion_policy: DeletionPolicy | None = None  # accounts only (M8-03)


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


def learner_practice(db: Session, learner: Learner) -> list[Practice]:
    """Every completed lesson and review session, all languages, each with its language."""
    lessons = db.execute(
        select(
            LessonCompletion.completed_at,
            LessonCompletion.duration_ms,
            LessonCompletion.xp,
            Unit.lang,
        )
        .join(Lesson, Lesson.id == LessonCompletion.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(_owner(LessonCompletion, learner))
    ).all()
    reviews = db.execute(
        select(ReviewSession.completed_at, ReviewSession.duration_ms, ReviewSession.lang).where(
            _owner(ReviewSession, learner)
        )
    ).all()
    return [Practice(r[0], r[1], r[2], r[3]) for r in lessons] + [
        Practice(r[0], r[1], 0, r[2]) for r in reviews
    ]


def learner_stats(
    db: Session, learner: Learner, daily_min: int, now: datetime, lang: str
) -> PathStats:
    """Streak and XP across all practice (lessons and reviews, docs/04); the daily-goal ring is
    this course's minutes today against this course's goal (M8-03b); reviews due in `lang`."""
    practice = learner_practice(db, learner)
    s = stats(practice, learner_timezone(db, learner), daily_min, now, lang=lang)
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
    # A14: the goal from today (the learner's local date) on, so past days keep theirs.
    record_goal(db, row, local_day(datetime.now(UTC), zone(learner_timezone(db, learner))))
    db.commit()
    db.refresh(row)
    return EnrolmentResult(enrolment=_enrolment_out(row))


@router.patch("/enrolments/{lang}", response_model=EnrolmentResult)
def update_enrolment(
    lang: str,
    body: EnrolmentPatch,
    learner: CurrentLearner,
    _csrf: Annotated[None, Csrf],
    db: DbSession,
) -> EnrolmentResult:
    """Change a course's own daily goal (`daily_min`: 5, 10, 15 or 20) and learning reason
    (`goal`), any subset (M8-03b; /settings). `404 not_enrolled` for a course the learner hasn't
    started; `null` isn't a value (`400 validation_error`)."""
    row = db.scalar(select(Enrolment).where(_owner(Enrolment, learner), Enrolment.lang == lang))
    if row is None:
        raise ApiError(404, "not_enrolled", f"You aren't learning {lang}.")
    sent = body.model_fields_set
    for key in sent:
        if getattr(body, key) is None:
            raise ApiError(400, "validation_error", f"{key} can't be null.")
    if "daily_min" in sent:
        row.daily_min = int(body.daily_min or row.daily_min)
        # A14: from today on; the days before keep the goal they had.
        record_goal(db, row, local_day(datetime.now(UTC), zone(learner_timezone(db, learner))))
    if "goal" in sent:
        row.goal = body.goal
    db.commit()
    db.refresh(row)
    return EnrolmentResult(enrolment=_enrolment_out(row))


def key_phrases(
    db: Session,
    store: ObjectStore,
    ids: list[str],
    items: list[ServedItem],
    *,
    native_only: bool,
) -> dict[str, KeyPhrase]:
    """KeyPhrase per lexeme id (servable words only: `items` are servable, so are their words).
    `native_only`: the learner's "Native recordings only" (`hears_native_only`)."""
    if not ids:
        return {}
    rows = {lx.id: lx for lx in db.scalars(select(Lexeme).where(Lexeme.id.in_(ids)))}
    clips = clips_for(
        db, {i: rows[i].text for i in ids if i in rows}, items, native_only=native_only
    )
    out: dict[str, KeyPhrase] = {}
    for i in ids:
        lx = rows.get(i)
        if lx is None:
            continue
        clip = clips.get(i)
        out[i] = KeyPhrase(
            id=lx.id,
            text=lx.text,
            gloss_en=lx.gloss_en,
            trust=lx.trust.value,  # type: ignore[arg-type]
            audio_url=store.presigned_get_url(clip.storage_key) if clip else None,
            audio_source=clip.source.value if clip else None,
        )
    return out


@router.get("/courses/{lang}/path", response_model=CoursePath)
def course_path(
    lang: str, db: DbSession, settings: AppSettings, store: Store, learner: MaybeLearner
) -> CoursePath:
    """Units and lessons in order. A lesson unlocks when the previous one is done; exactly one
    lesson is `current` (the first not done). Lessons with no servable items are hidden. Each
    lesson carries its key phrase and each unit its word count (from servable items only)."""
    if db.get(Language, lang) is None:
        raise ApiError(404, "language_not_found", f"Language {lang} does not exist")
    items = served_items(db, settings, [lang])
    by_lesson: dict[str, list[ServedItem]] = {}
    by_unit: dict[str, list[ServedItem]] = {}
    for si in items:
        by_lesson.setdefault(si.lesson_id, []).append(si)
        by_unit.setdefault(si.unit_id, []).append(si)
    keys = {lid: key_lexeme(group) for lid, group in by_lesson.items()}
    phrases = key_phrases(
        db,
        store,
        [k for k in dict.fromkeys(keys.values()) if k],
        items,
        native_only=hears_native_only(db, learner),
    )
    servable = set(by_lesson)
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
            key = keys.get(lesson.id)
            lessons_out.append(
                PathLesson(
                    id=lesson.id,
                    title=lesson.title,
                    state=state,
                    est_minutes=lesson.est_minutes,
                    key_phrase=phrases.get(key) if key else None,
                )
            )
        if lessons_out:
            units_out.append(
                PathUnit(
                    id=unit.id,
                    title=unit.title,
                    subtitle=unit.subtitle,
                    has_guidebook=bool((unit.guidebook_md or "").strip()),
                    word_count=len(taught_lexemes(by_unit.get(unit.id, []))),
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


@router.get("/courses/{lang}/phrase-of-the-day", response_model=PhraseOfTheDay)
def phrase_of_the_day(
    lang: str, db: DbSession, settings: AppSettings, store: Store, learner: MaybeLearner
) -> PhraseOfTheDay:
    """One verified word or phrase the course teaches, the same for everyone on a given date and a
    different one the next day (deterministic: a hash of the language and the date). The date is
    the learner's local date (their time zone; guests have one since migration 0003), or UTC
    without a session. `404 no_phrases` when the language has nothing servable yet."""
    if db.get(Language, lang) is None:
        raise ApiError(404, "language_not_found", f"Language {lang} does not exist")
    items = served_items(db, settings, [lang])
    words = taught_lexemes(items)
    if not words:
        raise ApiError(404, "no_phrases", f"Nothing to show for {lang} yet")
    now = datetime.now(UTC)
    today = now.astimezone(zone(learner_timezone(db, learner))).date() if learner else now.date()
    ordered = sorted(words)
    pick = ordered[daily_index(lang, today, len(ordered))]
    phrase = key_phrases(db, store, [pick], items, native_only=hears_native_only(db, learner))[pick]
    lesson_id = next(si.lesson_id for si in items if pick in si.lexeme_ids)
    return PhraseOfTheDay(date=today, lang=lang, phrase=phrase, lesson_id=lesson_id)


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
        .where(Lesson.unit_id == unit.id, servable_item(settings), Lexeme.trust.in_(trust))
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
def me(learner: CurrentLearner, db: DbSession, app: AppSettings) -> Me:
    enrolments = db.scalars(
        select(Enrolment).where(_owner(Enrolment, learner)).order_by(Enrolment.created_at)
    ).all()
    email: str | None = None
    phone_masked: str | None = None
    roles: list[str] = ["learner"]
    reviewer_langs: list[ReviewerLanguageOut] | None = None
    row = _identity(db, learner)
    settings: dict[str, Any] = dict(row.settings) if row is not None else {}
    if isinstance(row, User):
        email = row.email
        phone_masked = mask_phone(row.phone) if row.phone else None
        roles += [
            str(r.value)
            for r in db.scalars(
                select(UserRoleGrant.role).where(UserRoleGrant.user_id == learner.id)
            )
            if str(r.value) != "learner"
        ]
        if "reviewer" in roles:
            leads: dict[str, bool] = {}
            areas: dict[str, str] = {}
            for rl in db.scalars(
                select(ReviewerLanguage)
                .where(ReviewerLanguage.user_id == learner.id)
                .order_by(ReviewerLanguage.lang, ReviewerLanguage.dialect)
            ):
                leads[rl.lang] = leads.get(rl.lang, False) or rl.is_lead
                if rl.area and rl.lang not in areas:
                    areas[rl.lang] = rl.area
            reviewer_langs = [
                ReviewerLanguageOut(lang=k, is_lead=v, area=areas.get(k))
                for k, v in sorted(leads.items())
            ]
    return Me(
        kind=learner.kind,
        id=learner.id,
        email=email,
        phone_masked=phone_masked,
        roles=roles,
        timezone=row.timezone if row is not None else "Africa/Nairobi",
        settings=settings,
        enrolments=[_enrolment_out(e) for e in enrolments],
        created_at=row.created_at if row is not None else None,
        reviewer_languages=reviewer_langs,
        deletion_policy=DeletionPolicy(
            grace_days=GRACE.days, final_action=app.account_deletion_final_action
        )
        if learner.kind == "user"
        else None,
    )
