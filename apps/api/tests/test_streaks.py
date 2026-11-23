"""M3-05: streak days are local days with a completed lesson or review session (owner decision
2026-11-23); the daily minutes are a separate goal. DST and midnight edges (docs/10 must-haves)."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from tamka.progress.streaks import (
    Practice,
    goal_days,
    is_valid_timezone,
    local_day,
    practice_days,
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
        Practice(at(NAIROBI, 2026, 11, 20, 23, 50), 1 * MIN),
        Practice(at(NAIROBI, 2026, 11, 21, 0, 10), 1 * MIN),
    ]
    days = practice_days(sessions, NAIROBI)
    assert days == {date(2026, 11, 20), date(2026, 11, 21)}
    assert streak_days(days, date(2026, 11, 21)) == 2


def test_one_short_session_is_a_streak_day_whatever_the_minutes() -> None:
    """A day counts with one completed lesson or review, even far below the daily goal."""
    s = stats([Practice(at(NAIROBI, 2026, 11, 21, 9), 30_000)], "Africa/Nairobi", 20,
              at(NAIROBI, 2026, 11, 21, 10))  # fmt: skip
    assert (s.streak_days, s.practised_today, s.goal_met_today) == (1, True, False)
    assert s.minutes_today == 0.5


def test_a_review_session_alone_keeps_the_streak() -> None:
    """Reviews are Practice too (xp 0): a review-only day is a streak day."""
    lesson = Practice(at(NAIROBI, 2026, 11, 20, 18), 5 * MIN, xp=20)
    review = Practice(at(NAIROBI, 2026, 11, 21, 7), 2 * MIN, xp=0)
    s = stats([lesson, review], "Africa/Nairobi", 10, at(NAIROBI, 2026, 11, 21, 12))
    assert (s.streak_days, s.practised_today, s.xp_week) == (2, True, 20)


def test_a_lesson_just_after_local_midnight_counts_for_the_new_day() -> None:
    """00:05 in Nairobi is 21:05Z the day before: it belongs to the learner's new day."""
    yesterday = Practice(at(NAIROBI, 2026, 11, 20, 20), 5 * MIN)
    after_midnight = Practice(datetime(2026, 11, 20, 21, 5, tzinfo=UTC), 5 * MIN)
    assert local_day(after_midnight.at, NAIROBI) == date(2026, 11, 21)
    now = at(NAIROBI, 2026, 11, 21, 0, 6)
    s = stats([yesterday, after_midnight], "Africa/Nairobi", 10, now)
    assert (s.streak_days, s.practised_today, s.minutes_today) == (2, True, 5)
    # Just before it, the new day hadn't started: today not done yet, streak still 1.
    before = stats([yesterday], "Africa/Nairobi", 10, at(NAIROBI, 2026, 11, 21, 0, 4))
    assert (before.streak_days, before.practised_today) == (1, False)


def test_day_boundaries_follow_the_learners_zone() -> None:
    """The same two sessions are one day in Berlin and two days in Nairobi."""
    a = Practice(datetime(2026, 11, 20, 20, 30, tzinfo=UTC), 1 * MIN)  # 23:30 EAT, 21:30 CET
    b = Practice(datetime(2026, 11, 20, 21, 30, tzinfo=UTC), 1 * MIN)  # 00:30 EAT, 22:30 CET
    now = datetime(2026, 11, 20, 22, 0, tzinfo=UTC)  # 01:00 EAT on the 21st, 23:00 CET on the 20th
    assert stats([a, b], "Africa/Nairobi", 10, now).streak_days == 2
    assert stats([a, b], "Europe/Berlin", 10, now).streak_days == 1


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
    days = practice_days(sessions, BERLIN)
    assert days == {date(2026, 3, 28), date(2026, 3, 29), date(2026, 3, 30)}
    assert streak_days(days, date(2026, 3, 30)) == 3


def test_berlin_fall_back_counts_one_day() -> None:
    # DST ends 2026-10-25 03:00 → 02:00 (that day has 25 hours); 02:30 happens twice.
    first = datetime(2026, 10, 25, 0, 30, tzinfo=UTC)  # 02:30 CEST
    second = datetime(2026, 10, 25, 1, 30, tzinfo=UTC)  # 02:30 CET
    sessions = [Practice(first, 5 * MIN), Practice(second, 5 * MIN)]
    assert practice_days(sessions, BERLIN) == {date(2026, 10, 25)}
    assert goal_days(sessions, BERLIN, daily_min=10) == {date(2026, 10, 25)}  # minutes add up


def test_goal_minutes_add_up_within_a_day() -> None:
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
    assert (s.practised_today, s.minutes_today) == (True, 10)


def test_unknown_timezone_falls_back_to_nairobi() -> None:
    assert zone("Mars/Olympus_Mons") == NAIROBI
    assert zone(None) == NAIROBI
    assert not is_valid_timezone("Mars/Olympus_Mons")
    assert is_valid_timezone("Europe/Berlin")
