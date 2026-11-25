"""M8-02: the progress page's numbers as pure functions (calendar, week, streaks, skills, units)."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from tamka.models import ExerciseType, Verdict
from tamka.progress.goal import CourseGoal, DailyGoals
from tamka.progress.streaks import Practice
from tamka.progress.summary import (
    MIN_ANSWERS,
    AnswerCount,
    LessonRow,
    Skill,
    accuracy,
    longest_streak,
    month_bounds,
    month_days,
    skills,
    unit_progress,
    weakest_skill,
    week_days,
)

NAIROBI = ZoneInfo("Africa/Nairobi")
MIN = 60_000
T = ExerciseType
V = Verdict


def at(y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=NAIROBI)


# ───────────── calendar ─────────────


def test_month_bounds_cover_short_and_long_months() -> None:
    assert month_bounds(date(2026, 11, 24)) == (date(2026, 11, 1), date(2026, 11, 30))
    assert month_bounds(date(2026, 2, 3)) == (date(2026, 2, 1), date(2026, 2, 28))
    assert month_bounds(date(2028, 2, 29)) == (date(2028, 2, 1), date(2028, 2, 29))
    assert month_bounds(date(2026, 12, 31)) == (date(2026, 12, 1), date(2026, 12, 31))


def test_month_days_none_practised_goal_met() -> None:
    sessions = [
        Practice(at(2026, 11, 3, 9), 4 * MIN),  # practised, under the goal
        Practice(at(2026, 11, 4, 9), 6 * MIN),
        Practice(at(2026, 11, 4, 19), 5 * MIN),  # 11 minutes in two sessions: goal met
        Practice(at(2026, 10, 31, 9), 30 * MIN),  # last month: not on this calendar
    ]
    days = month_days(sessions, NAIROBI, date(2026, 11, 24), {}, 10)
    assert (
        len(days) == 30 and days[0].day == date(2026, 11, 1) and days[-1].day == date(2026, 11, 30)
    )
    by = {d.day.day: d for d in days}
    assert (by[3].practised, by[3].goal_met, by[3].minutes) == (True, False, 4)
    assert (by[4].practised, by[4].goal_met, by[4].minutes) == (True, True, 11)
    assert (by[5].practised, by[5].goal_met, by[5].minutes) == (False, False, 0)


def test_goal_compares_whole_minutes_not_floored_ones() -> None:
    """9.6 minutes shows as 9 and doesn't meet a 10-minute goal; 10.4 shows 10 and meets it."""
    sessions = [
        Practice(at(2026, 11, 2, 9), 9 * MIN + 36_000),
        Practice(at(2026, 11, 3, 9), 10 * MIN + 24_000),
    ]
    by = {d.day.day: d for d in month_days(sessions, NAIROBI, date(2026, 11, 24), {}, 10)}
    assert (by[2].minutes, by[2].goal_met) == (9, False)
    assert (by[3].minutes, by[3].goal_met) == (10, True)


def test_calendar_days_are_the_learners_local_days() -> None:
    """21:30Z on 30 Nov is 00:30 on 1 Dec in Nairobi: December's calendar, not November's."""
    late = Practice(datetime(2026, 11, 30, 21, 30, tzinfo=UTC), 5 * MIN)
    dec = month_days([late], NAIROBI, date(2026, 12, 1), {}, 10)
    assert dec[0].practised
    nov = month_days([late], NAIROBI, date(2026, 11, 30), {}, 10)
    assert not any(d.practised for d in nov)
    utc = month_days([late], ZoneInfo("UTC"), date(2026, 11, 30), {}, 10)
    assert utc[-1].practised


def test_week_days_run_monday_to_sunday_with_xp_and_minutes() -> None:
    sessions = [
        Practice(at(2026, 11, 23, 8), 5 * MIN, xp=20),  # Monday
        Practice(at(2026, 11, 24, 8), 3 * MIN, xp=15),  # Tuesday (today)
        Practice(at(2026, 11, 24, 18), 2 * MIN, xp=0),  # a review: minutes, no XP
        Practice(at(2026, 11, 22, 8), 5 * MIN, xp=40),  # last Sunday: last week
    ]
    week = week_days(sessions, NAIROBI, date(2026, 11, 24))
    assert [d.day for d in week] == [date(2026, 11, 23 + i) for i in range(7)]
    assert [(d.xp, d.minutes) for d in week[:3]] == [(20, 5), (15, 5), (0, 0)]
    assert sum(d.xp for d in week) == 35


def test_longest_streak() -> None:
    assert longest_streak([]) == 0
    assert longest_streak([date(2026, 11, 1)]) == 1
    days = [date(2026, 10, d) for d in (1, 2, 3, 5, 6, 7, 8, 20)] + [date(2026, 10, 3)]
    assert longest_streak(days) == 4
    # Across a month end.
    assert longest_streak([date(2026, 10, 31), date(2026, 11, 1), date(2026, 11, 2)]) == 3


# ───────────── skills ─────────────


def by_id(scored: list[Skill]) -> dict[str, Skill]:
    return {s.id: s for s in scored}


def test_skill_mapping_from_exercise_types() -> None:
    counts = [
        AnswerCount(T.choose_meaning, V.correct, False, 8),
        AnswerCount(T.choose_meaning, V.incorrect, False, 2),
        AnswerCount(T.choose_target, V.correct, True, 3),  # a hint: still accepted
        AnswerCount(T.choose_target, V.incorrect, False, 3),
        AnswerCount(T.listen_type, V.correct, False, 4),
        AnswerCount(T.listen_type, V.almost, False, 4),  # heard right, a tilde missing
        AnswerCount(T.listen_type, V.incorrect, False, 2),
        AnswerCount(T.match_pairs, V.correct, False, 3),
        AnswerCount(T.match_pairs, V.correct, True, 2),  # finished, with wrong taps
        AnswerCount(T.speak_compare, V.correct, False, 9),  # self-assessed: not a skill
        AnswerCount(T.choose_meaning, V.skipped, False, 5),  # "Can't listen now": not counted
    ]
    s = by_id(skills(counts))
    assert (s["reading"].answers, s["reading"].score) == (10, 0.8)
    assert (s["recall"].answers, s["recall"].score) == (6, 0.5)
    assert (s["listening"].answers, s["listening"].score) == (10, 0.8)
    # Spelling: of the 8 heard right, 4 were typed exactly.
    assert (s["spelling"].answers, s["spelling"].score) == (8, 0.5)
    assert (s["matching"].answers, s["matching"].score) == (5, 0.6)


def test_a_skill_needs_enough_answers_to_be_scored() -> None:
    few = [AnswerCount(T.choose_meaning, V.correct, False, MIN_ANSWERS - 1)]
    s = by_id(skills(few))
    assert (s["reading"].answers, s["reading"].score) == (MIN_ANSWERS - 1, None)
    assert all(x.score is None and x.answers == 0 for x in skills([]))


def test_weakest_skill_needs_two_measured_skills() -> None:
    one = skills([AnswerCount(T.choose_meaning, V.incorrect, False, 9)])
    assert weakest_skill(one) is None
    two = skills(
        [
            AnswerCount(T.choose_meaning, V.correct, False, 9),
            AnswerCount(T.choose_meaning, V.incorrect, False, 1),
            AnswerCount(T.listen_type, V.correct, False, 3),
            AnswerCount(T.listen_type, V.almost, False, 3),
        ]
    )
    # Listening 100 %, reading 90 %, spelling 50 % (3 of 6 exact).
    assert weakest_skill(two) == "spelling"


def test_weakest_skill_ties_go_to_the_surer_signal() -> None:
    scored = [Skill("reading", 10, 0.5), Skill("recall", 20, 0.5), Skill("listening", 5, None)]
    assert weakest_skill(scored) == "recall"


def test_accuracy_counts_graded_answers_only() -> None:
    counts = [
        AnswerCount(T.choose_meaning, V.correct, False, 3),
        AnswerCount(T.listen_type, V.almost, False, 1),
        AnswerCount(T.listen_type, V.incorrect, False, 1),
        AnswerCount(T.speak_compare, V.correct, False, 4),
        AnswerCount(T.choose_target, V.skipped, False, 2),
    ]
    assert accuracy(counts) == (5, 4)
    assert accuracy([]) == (0, 0)


# ───────────── units ─────────────


def row(unit: str, lesson: str) -> LessonRow:
    return LessonRow(unit, f"Unit {unit}", lesson, f"Lesson {lesson}", 5)


ROWS = [row("u1", "l1"), row("u1", "l2"), row("u2", "l3"), row("u2", "l4"), row("u3", "l5")]


def test_units_for_a_brand_new_learner() -> None:
    units, current = unit_progress(ROWS, set())
    assert [(u.id, u.lessons_done, u.lessons_total, u.state) for u in units] == [
        ("u1", 0, 2, "current"),
        ("u2", 0, 2, "locked"),
        ("u3", 0, 1, "locked"),
    ]
    assert current is not None and current.lesson_id == "l1"


def test_units_done_current_locked() -> None:
    units, current = unit_progress(ROWS, {"l1", "l2", "l3", "other-language-lesson"})
    assert [(u.id, u.lessons_done, u.state) for u in units] == [
        ("u1", 2, "done"),
        ("u2", 1, "current"),
        ("u3", 0, "locked"),
    ]
    assert current is not None and current.lesson_id == "l4"


def test_every_lesson_done_has_no_current_lesson() -> None:
    units, current = unit_progress(ROWS, {r.lesson_id for r in ROWS})
    assert current is None and all(u.state == "done" for u in units)
    assert unit_progress([], set()) == ([], None)


def test_calendar_goal_met_by_any_course_with_its_own_goal() -> None:
    """M8-03b: a calendar day is goal met when some course practised that day met its own goal."""
    sessions = [
        Practice(at(2026, 11, 3, 9), 6 * MIN, lang="sw"),  # sw goal 5: met
        Practice(at(2026, 11, 4, 9), 6 * MIN, lang="sw"),
        Practice(at(2026, 11, 4, 10), 6 * MIN, lang="kln-nandi"),  # 6 + 6, but neither meets 10
    ]
    by = {d.day.day: d for d in month_days(sessions, NAIROBI, date(2026, 11, 24), {"sw": 5}, 10)}
    assert (by[3].goal_met, by[4].goal_met, by[4].minutes) == (True, True, 12)
    strict = {"sw": 10, "kln-nandi": 10}
    by = {d.day.day: d for d in month_days(sessions, NAIROBI, date(2026, 11, 24), strict, 10)}
    assert (by[3].goal_met, by[4].goal_met) == (False, False)


# ───────────── goal history (A14, C-01) ─────────────


def test_a_past_day_keeps_the_goal_it_had() -> None:
    """A14: Kiswahili's goal was 5 until 10 Nov, then 20. Six minutes met the goal on 3 Nov
    and no longer do on 12 Nov; today always uses the current goal (as /learn's ring)."""
    today = date(2026, 11, 24)
    sw = CourseGoal(current=20, history=((date(2026, 11, 1), 5), (date(2026, 11, 10), 20)))
    goals = DailyGoals(today=today, courses={"sw": sw})
    assert [goals("sw", date(2026, 11, d)) for d in (1, 9, 10, 23, 24)] == [5, 5, 20, 20, 20]
    assert goals("sw", date(2026, 10, 20)) == 5  # before the first change: the first goal
    assert goals("kln-nandi", today) is None and goals.current("kln-nandi") == 10
    sessions = [
        Practice(at(2026, 11, 3, 9), 6 * MIN, lang="sw"),
        Practice(at(2026, 11, 12, 9), 6 * MIN, lang="sw"),
        Practice(at(2026, 11, 13, 9), 6 * MIN, lang="kln-nandi"),  # not enrolled: default 10
        Practice(at(2026, 11, 14, 9), 11 * MIN, lang="kln-nandi"),
    ]
    by = {d.day.day: d for d in month_days(sessions, NAIROBI, today, goals, 10)}
    assert (by[3].goal_met, by[12].goal_met, by[13].goal_met, by[14].goal_met) == (
        True,
        False,
        False,
        True,
    )


def test_a_course_without_history_uses_its_current_goal() -> None:
    goals = DailyGoals(today=date(2026, 11, 24), courses={"sw": CourseGoal(current=15)})
    assert goals("sw", date(2026, 11, 2)) == 15 and goals.current("sw") == 15
    # A change made "today" in a zone ahead of the stored rows still wins for today.
    ahead = CourseGoal(current=5, history=((date(2026, 11, 25), 5),))
    assert ahead.on(date(2026, 11, 24), today=date(2026, 11, 24)) == 5
