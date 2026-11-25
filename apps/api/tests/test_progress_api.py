"""M8-02: GET /v1/me/progress (docs/05-API.md → Progress), against Postgres and the fixture
content. The numbers themselves are unit-tested in test_progress_summary.py."""

import json
import uuid
from collections.abc import Callable, Iterator
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, func, select, text
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.models import Card, Enrolment, EnrolmentGoal, Item, Lexeme
from tamka.storage import InMemoryObjectStore
from tests.dbutil import FIXTURE_CONTENT, alembic_config, scratch_database
from tests.test_lessons_api import attempt, learn, make_client, play, right_answer, wrong_answer

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_progress") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, FIXTURE_CONTENT)
            db.commit()
        yield eng
        eng.dispose()


def new_guest(engine: Engine, *, lang: str = "sw", **enrol: Any) -> TestClient:
    client = make_client(engine, InMemoryObjectStore(), pending=False)
    assert client.post("/v1/session/guest").status_code == 200
    client.headers["X-CSRF-Token"] = client.cookies["tamka_csrf"]
    body = {"lang": lang, "goal": "family", "daily_min": 10, "level": "new", **enrol}
    assert client.post("/v1/enrolments", json=body).status_code == 200
    return client


@pytest.fixture
def guest(engine: Engine) -> TestClient:
    return new_guest(engine)


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def progress(client: TestClient, lang: str = "sw") -> dict[str, Any]:
    res = client.get("/v1/me/progress", params={"lang": lang})
    assert res.status_code == 200, res.text
    body: dict[str, Any] = res.json()
    return body


def me(client: TestClient) -> str:
    return str(client.get("/v1/me").json()["id"])


# ───────────── contract ─────────────


def test_requires_a_session_and_a_known_language(engine: Engine, guest: TestClient) -> None:
    anon = make_client(engine, InMemoryObjectStore(), pending=False)
    assert anon.get("/v1/me/progress", params={"lang": "sw"}).status_code == 401
    res = guest.get("/v1/me/progress", params={"lang": "xx"})
    assert (res.status_code, res.json()["error"]["code"]) == (404, "language_not_found")
    res = guest.get("/v1/me/progress")
    assert (res.status_code, res.json()["error"]["code"]) == (400, "validation_error")


def test_a_brand_new_learner(guest: TestClient) -> None:
    body = progress(guest)
    assert set(body) == {
        "lang", "timezone", "today", "now", "highlights", "calendar", "week", "skills",
        "weakest_skill", "units", "current_lesson", "reviews_due", "words", "words_total",
    }  # fmt: skip
    h = body["highlights"]
    assert h == {
        "streak_days": 0,
        "longest_streak_days": 0,
        "practised_today": False,
        "words_learned": 0,
        "words_new_this_month": 0,
        "words_strong": 0,
        "minutes_this_month": 0,
        "goal_days_this_month": 0,
        "daily_goal_min": 10,
        "xp_week": 0,
        "answers": 0,
        "accepted": 0,
    }
    assert body["timezone"] == "Africa/Nairobi"
    today = body["today"]
    assert any(d["date"] == today for d in body["calendar"])
    assert body["calendar"][0]["date"] == today[:8] + "01"
    assert not any(d["practised"] for d in body["calendar"])
    assert len(body["week"]) == 7 and all(d["xp"] == 0 for d in body["week"])
    assert [s["id"] for s in body["skills"]] == [
        "reading", "recall", "listening", "spelling", "matching",
    ]  # fmt: skip
    assert all(s["score"] is None for s in body["skills"]) and body["weakest_skill"] is None
    # Units as on the course path: unit 1 current with lesson 1, the rest locked.
    assert body["units"][0]["id"] == "sw.u01" and body["units"][0]["state"] == "current"
    assert all(u["state"] == "locked" for u in body["units"][1:])
    assert body["current_lesson"]["id"] == "sw.u01.l01"
    assert (body["reviews_due"], body["words"], body["words_total"]) == (0, [], 0)


def test_after_a_lesson(guest: TestClient, db: Session) -> None:
    run = play(guest, db, "sw.u01.l01", wrong_first=1)
    done = guest.post(
        "/v1/lessons/sw.u01.l01/complete",
        json={"duration_ms": 6 * 60_000, "lesson_session_id": run.token},
    ).json()
    body = progress(guest)
    h = body["highlights"]
    gid = me(guest)

    # Activity: one streak day, today; the lesson's minutes and XP.
    assert (h["streak_days"], h["longest_streak_days"], h["practised_today"]) == (1, 1, True)
    today = next(d for d in body["calendar"] if d["date"] == body["today"])
    assert (today["practised"], today["minutes"], today["goal_met"]) == (True, 6, False)
    assert (h["minutes_this_month"], h["goal_days_this_month"]) == (6, 0)
    assert h["xp_week"] == done["xp"] and sum(d["xp"] for d in body["week"]) == done["xp"]

    # Answers: every attempt of the run (one wrong first, then all right).
    answered = len(run.dtos) + 1
    assert (h["answers"], h["accepted"]) == (answered, len(run.dtos))
    reading = next(s for s in body["skills"] if s["id"] == "reading")
    meanings = sum(1 for d in run.dtos if d["type"] == "choose_meaning")
    assert reading["answers"] == meanings + (run.dtos[0]["type"] == "choose_meaning")

    # Words: one card per word of the lesson, weakest first, all new this month.
    cards = db.scalar(text("SELECT count(*) FROM cards WHERE guest_id = :g"), {"g": uuid.UUID(gid)})
    db.commit()
    assert cards and h["words_learned"] == body["words_total"] == len(body["words"]) == cards
    assert h["words_new_this_month"] == cards
    rs = [w["retrievability"] for w in body["words"]]
    assert rs == sorted(rs)
    assert {w["lexeme"]["id"] for w in body["words"]} == set(
        db.scalars(select(Card.lexeme_id).where(Card.guest_id == uuid.UUID(gid)))
    )

    # Units: lesson 1 done, lesson 2 current.
    assert body["units"][0]["lessons_done"] == 1 and body["units"][0]["state"] == "current"
    assert body["current_lesson"]["id"] == "sw.u01.l02"


def test_goal_met_uses_the_enrolments_daily_goal(engine: Engine, db: Session) -> None:
    client = new_guest(engine, daily_min=5)
    run = play(client, db, "sw.u01.l01")
    res = client.post(
        "/v1/lessons/sw.u01.l01/complete",
        json={"duration_ms": 6 * 60_000, "lesson_session_id": run.token},
    )
    assert res.status_code == 200
    body = progress(client)
    assert body["highlights"]["daily_goal_min"] == 5
    assert body["highlights"]["goal_days_this_month"] == 1
    assert next(d for d in body["calendar"] if d["date"] == body["today"])["goal_met"]


def test_each_course_has_its_own_goal(engine: Engine, db: Session) -> None:
    """M8-03b: /progress shows the course's own goal; the all-languages calendar marks a day goal
    met when some course practised that day met its own goal; /learn's ring counts the course's
    minutes against its goal. PATCH /v1/enrolments/{lang} changes one course only."""
    client = new_guest(engine, daily_min=5)
    nandi_in = {"lang": "kln-nandi", "goal": "travel", "daily_min": 20, "level": "new"}
    assert client.post("/v1/enrolments", json=nandi_in).status_code == 200
    run = play(client, db, "sw.u01.l01")
    res = client.post(
        "/v1/lessons/sw.u01.l01/complete",
        json={"duration_ms": 6 * 60_000, "lesson_session_id": run.token},
    )
    assert res.status_code == 200
    sw, nandi = progress(client, "sw"), progress(client, "kln-nandi")
    assert (sw["highlights"]["daily_goal_min"], nandi["highlights"]["daily_goal_min"]) == (5, 20)
    for body in (sw, nandi):  # the calendar is every language's: Kiswahili met its 5 minutes
        assert body["highlights"]["goal_days_this_month"] == 1
        assert next(d for d in body["calendar"] if d["date"] == body["today"])["goal_met"]
    ring_sw = client.get("/v1/courses/sw/path").json()["stats"]
    ring_nandi = client.get("/v1/courses/kln-nandi/path").json()["stats"]
    assert (ring_sw["daily_min"], ring_sw["minutes_today"], ring_sw["goal_met_today"]) == (
        5,
        6,
        True,
    )
    assert (ring_nandi["daily_min"], ring_nandi["minutes_today"]) == (20, 0)
    assert ring_nandi["goal_met_today"] is False

    # Raising Kiswahili's goal un-meets today; Nandi is untouched.
    res = client.patch("/v1/enrolments/sw", json={"daily_min": 15, "goal": "school"})
    assert res.status_code == 200, res.text
    assert res.json()["enrolment"] | {"created_at": None} == {
        "lang": "sw",
        "goal": "school",
        "daily_min": 15,
        "level": "new",
        "created_at": None,
    }
    assert progress(client, "sw")["highlights"]["goal_days_this_month"] == 0
    assert client.get("/v1/courses/kln-nandi/path").json()["stats"]["daily_min"] == 20
    goals = {
        e["lang"]: (e["daily_min"], e["goal"]) for e in client.get("/v1/me").json()["enrolments"]
    }
    assert goals == {"sw": (15, "school"), "kln-nandi": (20, "travel")}

    # Validation: a course they haven't started, nulls, unknown values and keys.
    res = client.patch("/v1/enrolments/ki", json={"daily_min": 10})
    assert (res.status_code, res.json()["error"]["code"]) == (404, "not_enrolled")
    for bad in ({"daily_min": None}, {"daily_min": 7}, {"goal": "fame"}, {"level": "some"}):
        res = client.patch("/v1/enrolments/sw", json=bad)
        assert (res.status_code, res.json()["error"]["code"]) == (400, "validation_error"), bad
    del client.headers["X-CSRF-Token"]
    assert client.patch("/v1/enrolments/sw", json={"daily_min": 5}).status_code == 403


def test_activity_counts_every_language_words_and_skills_do_not(
    guest: TestClient, db: Session
) -> None:
    learn(guest, db, "sw.u01.l01")
    nandi = progress(guest, "kln-nandi")
    h = nandi["highlights"]
    assert (h["streak_days"], h["practised_today"]) == (1, True)  # the streak is per learner
    assert (h["words_learned"], h["answers"], nandi["words"]) == (0, 0, [])
    assert nandi["units"][0]["id"] == "kln-nandi.u01"
    assert nandi["current_lesson"]["id"] == "kln-nandi.u01.l01"


def test_today_is_the_learners_local_date(engine: Engine) -> None:
    """Kiritimati is UTC+14: its date is ahead of UTC most of the day."""
    zone = "Pacific/Kiritimati"
    client = new_guest(engine, timezone=zone)
    before = datetime.now(ZoneInfo(zone)).date().isoformat()
    body = progress(client)
    after = datetime.now(ZoneInfo(zone)).date().isoformat()
    assert body["timezone"] == zone and body["today"] in (before, after)
    assert datetime.fromisoformat(body["now"]).tzinfo is not None


def test_words_that_stop_being_servable_drop_out(guest: TestClient, db: Session) -> None:
    learn(guest, db, "sw.u01.l01")
    first = progress(guest)["words"][0]["lexeme"]["id"]
    lexeme = db.get(Lexeme, first)
    assert lexeme is not None
    old = lexeme.trust
    db.execute(text("UPDATE lexemes SET trust = 'pending_review' WHERE id = :i"), {"i": first})
    db.commit()
    try:
        body = progress(guest)
        assert first not in {w["lexeme"]["id"] for w in body["words"]}
        assert body["highlights"]["words_learned"] == body["words_total"]
    finally:
        db.execute(
            text("UPDATE lexemes SET trust = :t WHERE id = :i"), {"t": old.value, "i": first}
        )
        db.commit()


# ───────────── no N+1: the query count doesn't grow with history ─────────────


def statements(engine: Engine, call: Callable[[], object]) -> int:
    count = 0

    def on_execute(*_: object, **__: object) -> None:
        nonlocal count
        count += 1

    event.listen(engine, "before_cursor_execute", on_execute)
    try:
        call()
    finally:
        event.remove(engine, "before_cursor_execute", on_execute)
    return count


def test_query_count_is_constant(engine: Engine, guest: TestClient, db: Session) -> None:
    learn(guest, db, "sw.u01.l01")
    small = statements(engine, lambda: progress(guest))
    # More history: a second lesson, a wrong answer, a review answer.
    learn(guest, db, "sw.u01.l02", wrong_first=2)
    dto = guest.get("/v1/lessons/sw.u01.l01").json()["items"][0]
    item = db.get(Item, dto["id"])
    assert item is not None
    attempt(guest, dto, wrong_answer(dto, item), context="review")
    attempt(guest, dto, right_answer(dto, item), context="review")
    big = statements(engine, lambda: progress(guest))
    assert big == small, (small, big)
    assert small <= 12, small


# ───────────── goal history (A14, C-01) ─────────────


def test_past_days_keep_the_goal_they_had(engine: Engine, db: Session) -> None:
    """A14: raising a course's goal today doesn't un-meet a day it was met on. Each change is
    stored with the learner's local date (one row per day: a second change replaces the first)."""
    client = new_guest(engine, daily_min=5)
    gid = uuid.UUID(me(client))
    enrolment = db.scalars(select(Enrolment).where(Enrolment.guest_id == gid)).one()
    body = progress(client)
    today = date.fromisoformat(body["today"])
    [first] = db.scalars(select(EnrolmentGoal).where(EnrolmentGoal.enrolment_id == enrolment.id))
    assert (first.effective_on, first.daily_min) == (today, 5)

    # The goal was 5 from the start of the month; six minutes of Kiswahili on day 1 met it.
    month_start = today.replace(day=1)
    db.execute(
        text("UPDATE enrolment_goals SET effective_on = :d WHERE enrolment_id = :e"),
        {"d": month_start, "e": enrolment.id},
    )
    nairobi = ZoneInfo("Africa/Nairobi")
    practised = datetime.combine(month_start, time(9, 0), tzinfo=nairobi)
    db.execute(
        text(
            "INSERT INTO lesson_completions (guest_id, lesson_id, xp, accuracy, duration_ms,"
            " completed_at) VALUES (:g, 'sw.u01.l01', 10, 1, :ms, :at)"
        ),
        {"g": gid, "ms": 6 * 60_000, "at": practised},
    )
    db.commit()
    assert client.patch("/v1/enrolments/sw", json={"daily_min": 15}).status_code == 200
    assert client.patch("/v1/enrolments/sw", json={"daily_min": 20}).status_code == 200
    db.expire_all()
    rows = db.execute(
        select(EnrolmentGoal.effective_on, EnrolmentGoal.daily_min)
        .where(EnrolmentGoal.enrolment_id == enrolment.id)
        .order_by(EnrolmentGoal.effective_on)
    ).all()
    expected = [(month_start, 5), (today, 20)] if month_start < today else [(today, 20)]
    assert [tuple(r) for r in rows] == expected
    body = progress(client)
    assert body["highlights"]["daily_goal_min"] == 20
    first_day = body["calendar"][0]
    if month_start < today:  # on the 1st, day 1 is today: today's goal applies
        assert first_day["goal_met"] is True and first_day["minutes"] == 6
        assert body["highlights"]["goal_days_this_month"] == 1
    # The same goal again writes nothing; the export lists the history.
    assert client.patch("/v1/enrolments/sw", json={"daily_min": 20}).status_code == 200
    db.expire_all()
    n = db.scalar(
        select(func.count())
        .select_from(EnrolmentGoal)
        .where(EnrolmentGoal.enrolment_id == enrolment.id)
    )
    assert n == len(expected)
    exported = client.get("/v1/me/export").json()
    [course] = exported["enrolments"]
    assert course["daily_min_history"][-1] == {"effective_on": today.isoformat(), "daily_min": 20}


# ───────────── indexes (A13, C-01) ─────────────

# The progress reads and the index each table must be read through (not a sequential scan).
PROGRESS_INDEXES = {
    "attempts": {"attempts_guest_time", "attempts_user_time"},
    "lesson_completions": {"lesson_completions_guest", "lesson_completions_user"},
    "review_sessions": {"review_sessions_guest", "review_sessions_user"},
    "review_logs": {"review_logs_card"},
}


def _scans(plan: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield plan
    for child in plan.get("Plans", []):
        yield from _scans(child)


def test_the_progress_reads_use_their_indexes(
    engine: Engine, guest: TestClient, db: Session
) -> None:
    """A13: EXPLAIN every statement /v1/me/progress and /v1/courses/{lang}/path run against the
    four history tables, with sequential scans off: each of those tables is read through its new
    index (a plan that can only scan the table shows a Seq Scan even then)."""
    learn(guest, db, "sw.u01.l01")
    captured: list[tuple[str, Any]] = []

    def on_execute(_conn: Any, _cursor: Any, statement: str, params: Any, *_: Any) -> None:
        captured.append((statement, params))

    event.listen(engine, "before_cursor_execute", on_execute)
    try:
        progress(guest)
        assert guest.get("/v1/courses/sw/path").status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", on_execute)
    seen: dict[str, set[str]] = {}
    with engine.connect() as conn:  # rolled back on close: SET LOCAL ends with it
        conn.exec_driver_sql("SET LOCAL enable_seqscan = off")
        for statement, params in captured:
            if not statement.lstrip().upper().startswith("SELECT"):
                continue
            if not any(t in statement for t in PROGRESS_INDEXES):
                continue
            row = conn.exec_driver_sql(f"EXPLAIN (FORMAT JSON) {statement}", params).scalar_one()
            plan = (row if isinstance(row, list) else json.loads(row))[0]["Plan"]
            for node in _scans(plan):
                table = node.get("Relation Name")
                if table not in PROGRESS_INDEXES:
                    continue
                index = node.get("Index Name")
                if index is None:  # a bitmap heap scan: its index is the child's
                    index = next(
                        (c.get("Index Name") for c in _scans(node) if c.get("Index Name")), None
                    )
                assert node["Node Type"] != "Seq Scan", (table, statement)
                seen.setdefault(table, set()).add(str(index))
    # Every read of these tables went through an index, and the new ones are the ones used.
    assert {t: bool(i & PROGRESS_INDEXES[t]) for t, i in seen.items()} == dict.fromkeys(
        PROGRESS_INDEXES, True
    ), seen
