"""M3-05: streak days are local days; DST and midnight edges (docs/10 must-haves)."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from tamka.progress.streaks import (
    Practice,
    goal_days,
    is_valid_timezone,
    local_day,
    stats,
    streak_days,
    week_start,
    zone,
)

NAIROBI = ZoneInfo("Africa/Nairobi")
BERLIN = ZoneInfo("Europe/Berlin")
MIN = 60_000


def at(tz: ZoneInfo, y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=tz)


def test_2350_and_0010_nairobi_are_two_days() -> None:
    sessions = [
        Practice(at(NAIROBI, 2026, 11, 20, 23, 50), 5 * MIN),
        Practice(at(NAIROBI, 2026, 11, 21, 0, 10), 5 * MIN),
    ]
    days = goal_days(sessions, NAIROBI, daily_min=5)
    assert days == {date(2026, 11, 20), date(2026, 11, 21)}
    assert streak_days(days, date(2026, 11, 21)) == 2


def test_same_instants_in_utc_land_on_the_learners_days() -> None:
    """20:50Z and 21:10Z are 23:50 and 00:10 in Nairobi (UTC+3)."""
    a = datetime(2026, 11, 20, 20, 50, tzinfo=UTC)
    b = datetime(2026, 11, 20, 21, 10, tzinfo=UTC)
    assert local_day(a, NAIROBI) != local_day(b, NAIROBI)
    assert local_day(a, BERLIN) == local_day(b, BERLIN)


def test_berlin_spring_forward_does_not_break_the_streak() -> None:
    # DST starts 2026-03-29 02:00 (that day has 23 hours).
    sessions = [
        Practice(at(BERLIN, 2026, 3, 28, 23, 30), 10 * MIN),
        Practice(at(BERLIN, 2026, 3, 29, 23, 30), 10 * MIN),
        Practice(at(BERLIN, 2026, 3, 30, 0, 30), 10 * MIN),
    ]
    days = goal_days(sessions, BERLIN, daily_min=10)
    assert days == {date(2026, 3, 28), date(2026, 3, 29), date(2026, 3, 30)}
    assert streak_days(days, date(2026, 3, 30)) == 3


def test_berlin_fall_back_counts_one_day() -> None:
    # DST ends 2026-10-25 03:00 → 02:00 (that day has 25 hours); 02:30 happens twice.
    first = datetime(2026, 10, 25, 0, 30, tzinfo=UTC)  # 02:30 CEST
    second = datetime(2026, 10, 25, 1, 30, tzinfo=UTC)  # 02:30 CET
    days = goal_days([Practice(first, 5 * MIN), Practice(second, 5 * MIN)], BERLIN, daily_min=10)
    assert days == {date(2026, 10, 25)}


def test_minutes_add_up_within_a_day() -> None:
    sessions = [Practice(at(NAIROBI, 2026, 11, 21, h), 4 * MIN) for h in (8, 12, 18)]
    assert goal_days(sessions, NAIROBI, daily_min=10) == {date(2026, 11, 21)}
    assert goal_days(sessions, NAIROBI, daily_min=15) == set()


def test_streak_survives_until_today_ends() -> None:
    days = {date(2026, 11, 19), date(2026, 11, 20)}
    assert streak_days(days, date(2026, 11, 21)) == 2  # today not done yet: still 2
    assert streak_days(days, date(2026, 11, 22)) == 0  # a missed day resets
    assert streak_days(days | {date(2026, 11, 21)}, date(2026, 11, 21)) == 3


def test_week_starts_on_monday() -> None:
    assert week_start(date(2026, 11, 22)) == date(2026, 11, 16)  # Sunday → Monday
    assert week_start(date(2026, 11, 16)) == date(2026, 11, 16)


def test_stats_combines_streak_and_weekly_xp() -> None:
    now = at(NAIROBI, 2026, 11, 22, 9)
    sessions = [
        Practice(now - timedelta(days=d), 10 * MIN, xp=20) for d in range(0, 9)
    ]  # 9 consecutive days incl. today; week Mon 16 → Sun 22 has 7 of them
    s = stats(sessions, "Africa/Nairobi", daily_min=10, now=now)
    assert (s.streak_days, s.xp_week, s.goal_met_today) == (9, 140, True)


def test_unknown_timezone_falls_back_to_nairobi() -> None:
    assert zone("Mars/Olympus_Mons") == NAIROBI
    assert zone(None) == NAIROBI
    assert not is_valid_timezone("Mars/Olympus_Mons")
    assert is_valid_timezone("Europe/Berlin")
