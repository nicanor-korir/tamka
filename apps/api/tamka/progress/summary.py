"""The progress page's numbers (M8-02), as pure functions: no database access.

Everything is derived from data the app already keeps (no new tables):

- **Activity** (all languages, like the streak on /learn): completed lessons
  (`lesson_completions`) and review sessions (`review_sessions`) as `Practice`. A calendar day is
  *practised* with at least one of them (a streak day, docs/04) and *goal met* when, in some
  course practised that day, its minutes reached that course's daily goal (M8-03b;
  `tamka.progress.goal`). Days are the learner's local days.
- **Skills** (one language): the attempt log, counted by exercise type and verdict
  (`AnswerCount`). See `skills` for the mapping.
- **Units** (one language): servable lessons in course order and the learner's completed ones,
  with the same unlock rule as the course path (the first lesson not done is current).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from tamka.models import ExerciseType, Verdict
from tamka.progress.streaks import (
    GoalOn,
    Practice,
    goal_days,
    local_day,
    minutes_by_day,
    week_start,
)

# ───────────── activity: the month calendar, the week's XP, streaks ─────────────


@dataclass(frozen=True)
class Day:
    day: date
    minutes: int  # whole lesson + review minutes that day (floored, as on /learn)
    practised: bool  # a streak day: at least one completed lesson or review session
    goal_met: bool  # some course practised that day reached its daily goal


def month_bounds(today: date) -> tuple[date, date]:
    """The first and last day of `today`'s month."""
    first = today.replace(day=1)
    following = (first + timedelta(days=32)).replace(day=1)
    return first, following - timedelta(days=1)


def month_days(
    sessions: Sequence[Practice],
    tz: ZoneInfo,
    today: date,
    goals: Mapping[str, int] | GoalOn,
    default_goal: int,
) -> list[Day]:
    """Every day of `today`'s month, first to last (days after today have no practice yet).
    `goals`: {lang: daily goal}, or each course's goal on a day (A14, `DailyGoals`);
    `default_goal` for a course without one. Goal met compares the whole minutes per course, not
    the floored ones, as /learn's ring does."""
    minutes = minutes_by_day(sessions, tz)
    practised = {local_day(s.at, tz) for s in sessions}
    met = goal_days(sessions, tz, goals, default_goal)
    first, last = month_bounds(today)
    out: list[Day] = []
    d = first
    while d <= last:
        m = minutes.get(d, 0.0)
        out.append(Day(d, int(m), d in practised, d in met))
        d += timedelta(days=1)
    return out


@dataclass(frozen=True)
class WeekDay:
    day: date
    xp: int  # lesson XP (reviews earn none, M3-05)
    minutes: int


def week_days(sessions: Sequence[Practice], tz: ZoneInfo, today: date) -> list[WeekDay]:
    """Monday to Sunday of `today`'s local week: XP and minutes per day."""
    start = week_start(today)
    xp: dict[date, int] = {}
    for s in sessions:
        d = local_day(s.at, tz)
        xp[d] = xp.get(d, 0) + s.xp
    minutes = minutes_by_day(sessions, tz)
    days = [start + timedelta(days=i) for i in range(7)]
    return [WeekDay(d, xp.get(d, 0), int(minutes.get(d, 0.0))) for d in days]


def longest_streak(days: Iterable[date]) -> int:
    """The longest run of consecutive practised days ever."""
    best = run = 0
    previous: date | None = None
    for d in sorted(set(days)):
        run = run + 1 if previous is not None and d - previous == timedelta(days=1) else 1
        best = max(best, run)
        previous = d
    return best


# ───────────── skills from the attempt log ─────────────

SkillId = Literal["reading", "recall", "listening", "spelling", "matching"]
SKILLS: tuple[SkillId, ...] = ("reading", "recall", "listening", "spelling", "matching")
MIN_ANSWERS = 5  # fewer answers than this: "not enough answers yet" (score None)
ACCEPTED = (Verdict.correct, Verdict.almost)


@dataclass(frozen=True)
class AnswerCount:
    """How many logged answers had this exercise type, verdict and hint use."""

    kind: ExerciseType
    verdict: Verdict
    hinted: bool  # hints_used > 0 (for match_pairs: at least one wrong tap)
    n: int


@dataclass(frozen=True)
class Skill:
    id: SkillId
    answers: int  # the answers the score is out of
    score: float | None  # 0 to 1; None below MIN_ANSWERS


def skills(counts: Iterable[AnswerCount]) -> list[Skill]:
    """Skill scores from every logged answer (lessons and reviews), by exercise type:

    - **reading** (choose_meaning: read a phrase, pick its meaning): accepted / answers;
    - **recall** (choose_target: see the meaning, pick the phrase): accepted / answers;
    - **listening** (listen_type: hear it, type it): accepted (correct or almost) / answers;
    - **spelling** (listen_type again): of the answers heard right, the share typed exactly
      (`correct`; an `almost` is a missing tilde or accent, or a one-letter typo);
    - **matching** (match_pairs): the share matched with no wrong tap.

    `skipped` answers and speak_compare (self-assessed, nothing graded or stored) don't count.
    """
    total: dict[SkillId, int] = dict.fromkeys(SKILLS, 0)
    good: dict[SkillId, int] = dict.fromkeys(SKILLS, 0)
    for c in counts:
        if c.verdict is Verdict.skipped or c.n <= 0:
            continue
        accepted = c.verdict in ACCEPTED
        if c.kind is ExerciseType.choose_meaning:
            total["reading"] += c.n
            good["reading"] += c.n if accepted else 0
        elif c.kind is ExerciseType.choose_target:
            total["recall"] += c.n
            good["recall"] += c.n if accepted else 0
        elif c.kind is ExerciseType.listen_type:
            total["listening"] += c.n
            if accepted:
                good["listening"] += c.n
                total["spelling"] += c.n
                good["spelling"] += c.n if c.verdict is Verdict.correct else 0
        elif c.kind is ExerciseType.match_pairs:
            total["matching"] += c.n
            good["matching"] += c.n if c.verdict is Verdict.correct and not c.hinted else 0
    return [
        Skill(s, total[s], round(good[s] / total[s], 4) if total[s] >= MIN_ANSWERS else None)
        for s in SKILLS
    ]


def weakest_skill(scored: Sequence[Skill]) -> SkillId | None:
    """The lowest-scoring measured skill, once at least two are measured (one score has nothing
    to be weaker than). Ties: the one with more answers (the surer signal), then SKILLS order."""
    measured = [s for s in scored if s.score is not None]
    if len(measured) < 2:
        return None
    return min(measured, key=lambda s: (s.score, -s.answers, SKILLS.index(s.id))).id


def accuracy(counts: Iterable[AnswerCount]) -> tuple[int, int]:
    """(answers, accepted) over every graded answer: correct or almost counts as accepted."""
    answers = accepted = 0
    for c in counts:
        if c.verdict is Verdict.skipped or c.kind is ExerciseType.speak_compare:
            continue
        answers += c.n
        accepted += c.n if c.verdict in ACCEPTED else 0
    return answers, accepted


# ───────────── units ─────────────

UnitState = Literal["done", "current", "locked"]


@dataclass(frozen=True)
class LessonRow:
    """A servable lesson in course order (unit position, then lesson position)."""

    unit_id: str
    unit_title: str
    lesson_id: str
    lesson_title: str
    est_minutes: int


@dataclass(frozen=True)
class UnitProgress:
    id: str
    title: str
    lessons_total: int
    lessons_done: int
    state: UnitState


def unit_progress(
    rows: Sequence[LessonRow], done: set[str]
) -> tuple[list[UnitProgress], LessonRow | None]:
    """Units with their done counts, and the current lesson (the first not done, as on the course
    path). A unit is done when all its lessons are, current when it holds the current lesson, and
    locked otherwise."""
    current = next((r for r in rows if r.lesson_id not in done), None)
    order: list[str] = []
    titles: dict[str, str] = {}
    totals: dict[str, int] = {}
    dones: dict[str, int] = {}
    for r in rows:
        if r.unit_id not in titles:
            order.append(r.unit_id)
            titles[r.unit_id] = r.unit_title
        totals[r.unit_id] = totals.get(r.unit_id, 0) + 1
        dones[r.unit_id] = dones.get(r.unit_id, 0) + (r.lesson_id in done)
    out: list[UnitProgress] = []
    for uid in order:
        state: UnitState
        if dones[uid] == totals[uid]:
            state = "done"
        elif current is not None and current.unit_id == uid:
            state = "current"
        else:
            state = "locked"
        out.append(UnitProgress(uid, titles[uid], totals[uid], dones[uid], state))
    return out, current
