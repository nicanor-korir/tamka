"""The learner's daily goal in minutes: the one place progress reads it (M8-02).

The goal is the enrolment's `daily_min` (5/10/15/20, chosen in onboarding), as on /learn's ring.
M8-03 Settings keeps it there: "Daily goal" in /settings (`PATCH /v1/me/settings {daily_min}`)
writes it to every enrolment of the learner, so /settings, /learn and /progress agree. If the goal
ever moves (e.g. into `users.settings`), change this function and /progress follows. Nothing else
in `tamka.progress` reads `daily_min`.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.auth.session import Learner
from tamka.models import Enrolment

DEFAULT_DAILY_GOAL_MIN = 10  # the enrolments.daily_min default


def daily_goal_minutes(db: Session, learner: Learner, lang: str) -> int:
    """The daily goal for `lang`: the enrolment's `daily_min`, else the default (10)."""
    owner = getattr(Enrolment, learner.column) == learner.id
    goal = db.scalar(select(Enrolment.daily_min).where(owner, Enrolment.lang == lang))
    return int(goal) if goal else DEFAULT_DAILY_GOAL_MIN
