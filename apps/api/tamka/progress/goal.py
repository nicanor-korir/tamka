"""The learner's daily goals in minutes: the one place progress reads them (M8-02, M8-03b, A14).

Each course has its own goal: the enrolment's `daily_min` (5/10/15/20), chosen in onboarding for
that course and changed per course in /settings (`PATCH /v1/enrolments/{lang}`), as on /learn's
ring. /progress shows the course's goal and marks a calendar day "goal met" when the goal of any
course practised that day was met (`tamka.progress.streaks.goal_days`).

Goal history (A14, C-01; `enrolment_goals`, migration 0023): every change is stored with the
learner's local date it took effect (`record_goal`), so a past day is judged against the goal of
that day, not today's. Today (and later) always uses the current `daily_min`, as /learn does. A day
before a course's first stored change uses that first change; a course with no stored history
(rows made before 0023 are backfilled; tests may insert enrolments by hand) uses `daily_min`.
"""

from __future__ import annotations

import bisect
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from tamka.auth.session import Learner
from tamka.models import Enrolment, EnrolmentGoal

DEFAULT_DAILY_GOAL_MIN = 10  # the enrolments.daily_min default


@dataclass(frozen=True)
class CourseGoal:
    current: int  # enrolments.daily_min
    # (effective_on, daily_min), oldest first; empty: no stored history
    history: tuple[tuple[date, int], ...] = ()

    def on(self, day: date, today: date) -> int:
        """The goal that applied on `day`."""
        if day >= today or not self.history:
            return self.current
        days = [d for d, _ in self.history]
        i = bisect.bisect_right(days, day) - 1
        return self.history[max(i, 0)][1]


@dataclass(frozen=True)
class DailyGoals:
    """Every course's goal over time, for one learner; `today` is their local date."""

    today: date
    courses: dict[str, CourseGoal] = field(default_factory=dict)

    def current(self, lang: str) -> int:
        """Today's goal for `lang`: its `daily_min`, else the default (10)."""
        course = self.courses.get(lang)
        return course.current if course else DEFAULT_DAILY_GOAL_MIN

    def __call__(self, lang: str, day: date) -> int | None:
        """The goal of `lang` on `day` (None: not enrolled; the caller's default applies)."""
        course = self.courses.get(lang)
        return course.on(day, self.today) if course else None


def daily_goals(db: Session, learner: Learner, today: date) -> DailyGoals:
    """Every course the learner is enrolled in, with its goal history (one query)."""
    owner = getattr(Enrolment, learner.column) == learner.id
    current: dict[str, int] = {}
    history: dict[str, list[tuple[date, int]]] = defaultdict(list)
    for lang, mins, effective, then in db.execute(
        select(
            Enrolment.lang, Enrolment.daily_min, EnrolmentGoal.effective_on, EnrolmentGoal.daily_min
        )
        .outerjoin(EnrolmentGoal, EnrolmentGoal.enrolment_id == Enrolment.id)
        .where(owner)
        .order_by(Enrolment.lang, EnrolmentGoal.effective_on)
    ):
        current[lang] = int(mins) if mins else DEFAULT_DAILY_GOAL_MIN
        if effective is not None:
            history[lang].append((effective, int(then)))
    return DailyGoals(
        today=today,
        courses={
            lang: CourseGoal(current=mins, history=tuple(history.get(lang, ())))
            for lang, mins in current.items()
        },
    )


def record_goal(db: Session, enrolment: Enrolment, day: date) -> None:
    """Store `enrolment.daily_min` as the goal from `day` (the learner's local date) on: one row
    per course and day, so a second change the same day replaces the first. Rows dated after
    `day` (only possible after a time-zone change moved "today" back) are dropped: the change is
    the newest. Nothing is written when the goal in effect on `day` is already this one. Flushes;
    the caller commits."""
    db.flush()  # a new enrolment needs its id
    db.execute(
        delete(EnrolmentGoal).where(
            EnrolmentGoal.enrolment_id == enrolment.id, EnrolmentGoal.effective_on > day
        )
    )
    newest = db.scalar(
        select(EnrolmentGoal.daily_min)
        .where(EnrolmentGoal.enrolment_id == enrolment.id, EnrolmentGoal.effective_on <= day)
        .order_by(EnrolmentGoal.effective_on.desc())
        .limit(1)
    )
    if newest == enrolment.daily_min:
        return
    stmt = insert(EnrolmentGoal).values(
        enrolment_id=enrolment.id, effective_on=day, daily_min=enrolment.daily_min
    )
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=[EnrolmentGoal.enrolment_id, EnrolmentGoal.effective_on],
            set_={"daily_min": stmt.excluded.daily_min},
        )
    )
