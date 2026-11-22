"""Streaks and weekly XP (M3-05). Pure functions: no database access.

- A *streak day* is a local calendar day (the learner's IANA time zone) on which practice time
  adds up to at least the daily goal (`daily_min`).
- The streak counts consecutive streak days ending today, or ending yesterday when today's goal
  isn't met yet: a streak never "breaks" during the day it can still be kept.
- XP per lesson is computed at completion (10 + 1 per accepted answer + 5 for a perfect lesson);
  `xp_week` sums it over the local week starting Monday.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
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
    at: datetime  # when the session ended
    duration_ms: int
    xp: int = 0


def goal_days(sessions: Iterable[Practice], tz: ZoneInfo, daily_min: int) -> set[date]:
    minutes: dict[date, float] = defaultdict(float)
    for s in sessions:
        minutes[local_day(s.at, tz)] += s.duration_ms / 60_000
    return {d for d, m in minutes.items() if m >= daily_min}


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
    goal_met_today: bool


def stats(sessions: list[Practice], tz_name: str | None, daily_min: int, now: datetime) -> Stats:
    tz = zone(tz_name)
    today = local_day(now, tz)
    days = goal_days(sessions, tz, daily_min)
    return Stats(
        streak_days=streak_days(days, today),
        xp_week=xp_this_week(sessions, tz, today),
        goal_met_today=today in days,
    )
