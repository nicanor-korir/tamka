"""GET /v1/me/progress (M8-02): the progress page in one request. docs/05-API.md → Progress.

Derived from tables the app already keeps; nothing new is stored. A fixed number of queries
whatever the learner's history (no N+1; `tests/test_progress_api.py` counts them):

1. the learner's time zone (`users` / `guests` by primary key) and the language (`languages`);
2. the daily goals of every course with their history (`enrolments` by learner and
   `enrolment_goals`; `tamka.progress.goal`, A14: a past day is judged against that day's goal);
3. completed lessons (with their language, through `lessons` and `units`) and 4. review sessions
   (all languages: the streak, calendar, minutes, XP);
5. the learner's cards in the language with their words (`cards_user_lexeme` /
   `cards_guest_lexeme`, then `lexemes` by primary key);
6. how many of those cards had their first review this month (`review_logs` by card);
7. the attempt log in the language, counted by exercise type, verdict and hint use;
8. the servable lessons of the language in course order.

"Today", the calendar month and the week are the learner's local days: `users.timezone` /
`guests.timezone` (IANA, sent by the browser at enrolment), Africa/Nairobi when unset.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from fsrs import Scheduler
from pydantic import BaseModel
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from tamka.auth.session import AppSettings, CurrentLearner, DbSession, Learner
from tamka.core.errors import ApiError
from tamka.core.settings import Settings
from tamka.courses.api import learner_timezone
from tamka.lessons.service import servable_item, servable_trust
from tamka.models import (
    Attempt,
    Card,
    Item,
    Language,
    Lesson,
    LessonCompletion,
    Lexeme,
    ReviewLog,
    ReviewSession,
    Unit,
)
from tamka.progress import summary
from tamka.progress.goal import DEFAULT_DAILY_GOAL_MIN, daily_goals
from tamka.progress.streaks import Practice, local_day, practice_days, streak_days, zone
from tamka.reviews.api import LexemeOut, WordMemory, phase_of, strength_of
from tamka.srs.cards import to_fsrs
from tamka.srs.scheduler import get_scheduler

router = APIRouter(prefix="/v1", tags=["progress"])

WORDS_MAX = 500  # the words table is capped; `words_total` has the full count
STRONG = 0.85  # docs/04 → Derived values (Strong ≥ 0.85)


# ───────────── schemas ─────────────


class Highlights(BaseModel):
    streak_days: int  # as on /learn: consecutive local days with a lesson or review, all languages
    longest_streak_days: int
    practised_today: bool
    words_learned: int  # words in this language with an FSRS card (servable words only)
    words_new_this_month: int  # of those, first reviewed this local month
    words_strong: int  # retrievability ≥ 0.85 now
    minutes_this_month: int  # lesson + review minutes this local month, all languages
    goal_days_this_month: int  # days this month on which some course's goal was met
    daily_goal_min: int  # this course's own goal (M8-03b)
    xp_week: int  # lesson XP this local week (Monday start), all languages
    answers: int  # graded answers in this language (lessons and reviews)
    accepted: int  # of those, correct or almost


class CalendarDay(BaseModel):
    date: date
    minutes: int
    practised: bool
    goal_met: bool


class WeekDayOut(BaseModel):
    date: date
    xp: int
    minutes: int


class SkillOut(BaseModel):
    id: summary.SkillId
    answers: int
    score: float | None  # 0 to 1; null: fewer than 5 answers ("not enough answers yet")


class UnitOut(BaseModel):
    id: str
    title: str
    lessons_total: int
    lessons_done: int
    state: Literal["done", "current", "locked"]


class LessonRef(BaseModel):
    id: str
    title: str
    unit_id: str
    est_minutes: int


class Progress(BaseModel):
    lang: str
    timezone: str  # the IANA zone the days are counted in
    today: date  # the learner's local date
    now: datetime
    highlights: Highlights
    calendar: list[CalendarDay]  # every day of the current local month
    week: list[WeekDayOut]  # Monday to Sunday of the current local week
    skills: list[SkillOut]
    weakest_skill: summary.SkillId | None
    units: list[UnitOut]
    current_lesson: LessonRef | None  # the first lesson not done (None: all done, or no content)
    reviews_due: int
    words: list[WordMemory]  # weakest first, at most WORDS_MAX
    words_total: int


# ───────────── queries ─────────────


def _owner(model: Any, learner: Learner) -> ColumnElement[bool]:
    """The learner's rows of a progress table (`user_id` or `guest_id`)."""
    return getattr(model, learner.column) == learner.id  # type: ignore[no-any-return]


def _practice(db: Session, learner: Learner) -> tuple[list[Practice], set[str]]:
    """Every completed lesson and review session (all languages, each with its language), and
    the completed lesson ids."""
    lessons = db.execute(
        select(
            LessonCompletion.completed_at,
            LessonCompletion.duration_ms,
            LessonCompletion.xp,
            LessonCompletion.lesson_id,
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
    practice = [Practice(r[0], r[1], r[2], r[4]) for r in lessons] + [
        Practice(r[0], r[1], 0, r[2]) for r in reviews
    ]
    return practice, {r[3] for r in lessons}


def _cards(
    db: Session, learner: Learner, lang: str, settings: Settings
) -> list[tuple[Card, LexemeOut]]:
    """The learner's cards in `lang` whose word is servable (as /reviews/summary), with the
    word's text and gloss (not the whole lexeme row: no embedding)."""
    rows = db.execute(
        select(Card, Lexeme.id, Lexeme.text, Lexeme.gloss_en)
        .join(Lexeme, Lexeme.id == Card.lexeme_id)
        .where(
            _owner(Card, learner),
            Lexeme.lang == lang,
            Lexeme.trust.in_(servable_trust(settings)),
        )
    ).all()
    return [(r[0], LexemeOut(id=r[1], text=r[2], gloss_en=r[3])) for r in rows]


def _new_this_month(
    db: Session, learner: Learner, lang: str, settings: Settings, since: datetime
) -> int:
    """Cards (servable words in `lang`) whose first review was at or after `since`."""
    first = (
        select(Card.id)
        .join(Lexeme, Lexeme.id == Card.lexeme_id)
        .join(ReviewLog, ReviewLog.card_id == Card.id)
        .where(
            _owner(Card, learner),
            Lexeme.lang == lang,
            Lexeme.trust.in_(servable_trust(settings)),
        )
        .group_by(Card.id)
        .having(func.min(ReviewLog.reviewed_at) >= since)
        .subquery()
    )
    return int(db.scalar(select(func.count()).select_from(first)) or 0)


def _answer_counts(db: Session, learner: Learner, lang: str) -> list[summary.AnswerCount]:
    """The attempt log in `lang`, counted by exercise type, verdict and hint use (grouped by plain
    columns; the hinted share is a FILTER aggregate)."""
    rows = db.execute(
        select(
            Item.type,
            Attempt.verdict,
            func.count(),
            func.count().filter(Attempt.hints_used > 0),
        )
        .select_from(Attempt)
        .join(Item, Item.id == Attempt.item_id)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(_owner(Attempt, learner), Unit.lang == lang)
        .group_by(Item.type, Attempt.verdict)
    ).all()
    out: list[summary.AnswerCount] = []
    for kind, verdict, n, hinted in rows:
        if hinted:
            out.append(summary.AnswerCount(kind, verdict, True, int(hinted)))
        if n - hinted:
            out.append(summary.AnswerCount(kind, verdict, False, int(n - hinted)))
    return out


def _lessons(db: Session, lang: str, settings: Settings) -> list[summary.LessonRow]:
    """Servable lessons of `lang` in course order (lessons with no servable item are hidden, as
    on the course path)."""
    has_item = select(Item.id).where(Item.lesson_id == Lesson.id, servable_item(settings)).exists()
    rows = db.execute(
        select(Unit.id, Unit.title, Lesson.id, Lesson.title, Lesson.est_minutes)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Unit.lang == lang, has_item)
        .order_by(Unit.position, Lesson.position)
    ).all()
    return [summary.LessonRow(*r) for r in rows]


def _retrievability(scheduler: Scheduler, card: Card, now: datetime) -> float:
    fsrs_card = to_fsrs(card)
    if fsrs_card.last_review is None:
        return 0.0
    return float(scheduler.get_card_retrievability(fsrs_card, now))


# ───────────── route ─────────────


@router.get("/me/progress", response_model=Progress)
def my_progress(
    learner: CurrentLearner,
    db: DbSession,
    settings: AppSettings,
    lang: Annotated[str, Query(max_length=16)],
) -> Progress:
    """Streak, the month calendar, the week's XP, skills, units and words for `lang`. Activity
    (streak, calendar, minutes, XP) counts all languages, as the streak on /learn does; words,
    skills, accuracy and units are per language. Guests have progress too (their session)."""
    if db.get(Language, lang) is None:
        raise ApiError(404, "language_not_found", f"Language {lang} does not exist")
    now = datetime.now(UTC)
    tz_name = learner_timezone(db, learner)
    tz = zone(tz_name)
    today = local_day(now, tz)
    goals = daily_goals(db, learner, today)
    goal = goals.current(lang)

    practice, done = _practice(db, learner)
    days = practice_days(practice, tz)
    calendar = summary.month_days(practice, tz, today, goals, DEFAULT_DAILY_GOAL_MIN)
    week = summary.week_days(practice, tz, today)
    month_start = datetime.combine(calendar[0].day, time.min, tzinfo=tz)
    month_minutes = (
        sum(s.duration_ms for s in practice if local_day(s.at, tz) >= calendar[0].day) // 60_000
    )

    scheduler = get_scheduler(settings)
    words = sorted(
        (
            WordMemory(
                lexeme=lexeme,
                retrievability=round(r := _retrievability(scheduler, card, now), 4),
                strength=strength_of(r),
                state=phase_of(card),
                due=card.due,
            )
            for card, lexeme in _cards(db, learner, lang, settings)
        ),
        key=lambda w: (w.retrievability, w.lexeme.id),
    )

    counts = _answer_counts(db, learner, lang)
    answers, accepted = summary.accuracy(counts)
    scored = summary.skills(counts)
    units, current = summary.unit_progress(_lessons(db, lang, settings), done)

    return Progress(
        lang=lang,
        timezone=tz.key,
        today=today,
        now=now,
        highlights=Highlights(
            streak_days=streak_days(days, today),
            longest_streak_days=summary.longest_streak(days),
            practised_today=today in days,
            words_learned=len(words),
            words_new_this_month=_new_this_month(db, learner, lang, settings, month_start),
            words_strong=sum(1 for w in words if w.retrievability >= STRONG),
            minutes_this_month=int(month_minutes),
            goal_days_this_month=sum(1 for d in calendar if d.goal_met),
            daily_goal_min=goal,
            xp_week=sum(d.xp for d in week),
            answers=answers,
            accepted=accepted,
        ),
        calendar=[
            CalendarDay(date=d.day, minutes=d.minutes, practised=d.practised, goal_met=d.goal_met)
            for d in calendar
        ],
        week=[WeekDayOut(date=d.day, xp=d.xp, minutes=d.minutes) for d in week],
        skills=[SkillOut(id=s.id, answers=s.answers, score=s.score) for s in scored],
        weakest_skill=summary.weakest_skill(scored),
        units=[
            UnitOut(
                id=u.id,
                title=u.title,
                lessons_total=u.lessons_total,
                lessons_done=u.lessons_done,
                state=u.state,
            )
            for u in units
        ],
        current_lesson=LessonRef(
            id=current.lesson_id,
            title=current.lesson_title,
            unit_id=current.unit_id,
            est_minutes=current.est_minutes,
        )
        if current
        else None,
        reviews_due=sum(1 for w in words if w.due <= now),
        words=words[:WORDS_MAX],
        words_total=len(words),
    )


__all__ = ["Progress", "router"]
