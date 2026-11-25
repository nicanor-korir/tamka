"""Streaks, the daily-minutes goal and weekly XP (M3-05). Pure functions: no database access.

- A *streak day* is a local calendar day (the learner's IANA time zone) on which at least one
  lesson or review session was completed (owner decision 2026-11-23). Minutes don't matter.
- The streak counts consecutive streak days ending today, or ending yesterday when the learner
  hasn't practised yet today: a streak never "breaks" during the day it can still be kept.
- The *daily goal* is separate and per course (M8-03b): today's lesson and review minutes in a
  course against that course's `daily_min`, shown as a progress ring on /learn. Meeting it doesn't
  change the streak. A day counts as "goal met" on the all-languages calendar (/progress) when
  the goal of any course practised that day was met (`goal_days`).
- XP per lesson is computed at completion (10 + 1 per accepted answer + 5 for a perfect lesson);
  `xp_week` sums it over the local week starting Monday.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TZ = "Africa/Nairobi"


def zone(name: str | None) -> ZoneInfo:
    """The learner's zone, falling back to Nairobi for unknown or missing names."""
    try:
        return ZoneInfo(name or DEFAULT_TZ)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TZ)


def is_valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def local_day(at: datetime, tz: ZoneInfo) -> date:
    if at.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return at.astimezone(tz).date()


@dataclass(frozen=True)
class Practice:
    """A completed lesson or review session."""

    at: datetime  # when the session ended
    duration_ms: int
    xp: int = 0
    lang: str | None = None  # the course it was in (None: unknown, counted under no course)


def practice_days(sessions: Iterable[Practice], tz: ZoneInfo) -> set[date]:
    """Local days with at least one completed session: the streak days."""
    return {local_day(s.at, tz) for s in sessions}


def minutes_by_day(sessions: Iterable[Practice], tz: ZoneInfo) -> dict[date, float]:
    minutes: dict[date, float] = defaultdict(float)
    for s in sessions:
        minutes[local_day(s.at, tz)] += s.duration_ms / 60_000
    return minutes


# A course's goal on a day (A14: goals change over time; `tamka.progress.goal.DailyGoals`), or
# None when the learner isn't enrolled in it (the default applies).
GoalOn = Callable[[str, date], "int | None"]


def goal_days(
    sessions: Iterable[Practice],
    tz: ZoneInfo,
    goals: Mapping[str, int] | GoalOn,
    default: int,
) -> set[date]:
    """Local days on which some course's minutes reached that course's daily goal *of that day*
    (`goals`: {lang: minutes}, the same every day, or a `GoalOn` for goals that changed; `default`
    for a course without one). Per course, not summed: ten minutes of Kiswahili and ten of Nandi
    don't meet a 15-minute Kiswahili goal."""
    goal_on: GoalOn = goals if callable(goals) else (lambda lang, _day: goals.get(lang))
    per: dict[tuple[date, str | None], float] = defaultdict(float)
    for s in sessions:
        per[(local_day(s.at, tz), s.lang)] += s.duration_ms / 60_000
    met: set[date] = set()
    for (d, lang), m in per.items():
        goal = goal_on(lang, d) if lang else None
        if m >= (goal if goal is not None else default):
            met.add(d)
    return met


def streak_days(days: set[date], today: date) -> int:
    end = today if today in days else today - timedelta(days=1)
    count = 0
    while end in days:
        count += 1
        end -= timedelta(days=1)
    return count


def week_start(today: date) -> date:
    return today - timedelta(days=today.weekday())  # Monday


def xp_this_week(sessions: Iterable[Practice], tz: ZoneInfo, today: date) -> int:
    start = week_start(today)
    return sum(s.xp for s in sessions if start <= local_day(s.at, tz) <= today)


@dataclass(frozen=True)
class Stats:
    streak_days: int
    xp_week: int
    practised_today: bool  # today is a streak day
    minutes_today: float  # lesson + review minutes today in the course (the daily-goal ring)
    goal_met_today: bool  # minutes_today >= daily_min


def stats(
    sessions: list[Practice],
    tz_name: str | None,
    daily_min: int,
    now: datetime,
    *,
    lang: str | None = None,
) -> Stats:
    """Streak and XP over every session; the ring's minutes only in `lang` (the course whose
    `daily_min` it is; None: every session)."""
    tz = zone(tz_name)
    today = local_day(now, tz)
    days = practice_days(sessions, tz)
    course = [s for s in sessions if lang is None or s.lang == lang]
    minutes = minutes_by_day(course, tz).get(today, 0.0)
    return Stats(
        streak_days=streak_days(days, today),
        xp_week=xp_this_week(sessions, tz, today),
        practised_today=today in days,
        minutes_today=minutes,
        goal_met_today=minutes >= daily_min,
    )
