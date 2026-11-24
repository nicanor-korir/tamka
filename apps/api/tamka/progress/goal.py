"""The learner's daily goals in minutes: the one place progress reads them (M8-02, M8-03b).

Each course has its own goal: the enrolment's `daily_min` (5/10/15/20), chosen in onboarding for
that course and changed per course in /settings (`PATCH /v1/enrolments/{lang}`), as on /learn's
ring. /progress shows the course's goal and marks a calendar day "goal met" when the goal of any
course practised that day was met (`tamka.progress.streaks.goal_days`). If the goals ever move,
change these functions and /progress follows. Nothing else in `tamka.progress` reads `daily_min`.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.auth.session import Learner
from tamka.models import Enrolment

DEFAULT_DAILY_GOAL_MIN = 10  # the enrolments.daily_min default


def daily_goals(db: Session, learner: Learner) -> dict[str, int]:
    """{lang: daily goal} for every course the learner is enrolled in (one query)."""
    owner = getattr(Enrolment, learner.column) == learner.id
    return {
        lang: int(mins)
        for lang, mins in db.execute(select(Enrolment.lang, Enrolment.daily_min).where(owner))
        if mins
    }


def daily_goal_minutes(goals: dict[str, int], lang: str) -> int:
    """The daily goal for `lang`: its enrolment's `daily_min`, else the default (10)."""
    return goals.get(lang, DEFAULT_DAILY_GOAL_MIN)
