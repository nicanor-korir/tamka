"""M3-02 / M3-03 / M3-04 / M3-05 API: languages, enrolments, /me, the learning path and stats."""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.dev.age_cards import age_cards
from tamka.models import Enrolment, Guest, Item, LessonCompletion
from tamka.storage import InMemoryObjectStore
from tests.dbutil import FIXTURE_CONTENT, alembic_config, scratch_database
from tests.test_lessons_api import attempt, make_client, play, right_answer

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_courses") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, FIXTURE_CONTENT)
            db.commit()
        yield eng
        eng.dispose()


@pytest.fixture
def client(engine: Engine) -> TestClient:
    return make_client(engine, InMemoryObjectStore(), pending=False)


@pytest.fixture
def guest(client: TestClient) -> TestClient:
    assert client.post("/v1/session/guest").status_code == 200
    client.headers["X-CSRF-Token"] = client.cookies["tamka_csrf"]
    return client


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def enrol(client: TestClient, **kw: object) -> object:
    body = {"lang": "sw", "goal": "travel", "daily_min": 5, "level": "new", **kw}
    return client.post("/v1/enrolments", json=body)


def finish(client: TestClient, db: Session, lesson_id: str, duration_ms: int) -> dict[str, object]:
    run = play(client, db, lesson_id)
    res = client.post(
        f"/v1/lessons/{lesson_id}/complete",
        json={"duration_ms": duration_ms, "lesson_session_id": run.token},
    )
    assert res.status_code == 200, res.text
    body: dict[str, object] = res.json()
    return body


# ───────────── languages ─────────────


def test_languages(client: TestClient) -> None:
    langs = client.get("/v1/languages").json()
    assert [(x["code"], x["status"]) for x in langs][:3] == [
        ("ki", "core"),
        ("sw", "core"),
        ("kln-nandi", "beta"),
    ]
    assert {x["code"] for x in langs} == {"sw", "ki", "kln-nandi", "sheng", "en-KE"}
    assert set(langs[0]) == {"code", "name", "status", "color_token"}


# ───────────── enrolments and /me ─────────────


def test_enrolment_needs_session_and_csrf(client: TestClient) -> None:
    assert enrol(client).status_code == 401  # type: ignore[attr-defined]
    client.post("/v1/session/guest")
    res = enrol(client)
    assert (res.status_code, res.json()["error"]["code"]) == (403, "csrf_failed")  # type: ignore[attr-defined]


def test_enrol_and_update_keeps_one_row(guest: TestClient, db: Session) -> None:
    first = enrol(guest, timezone="Europe/Berlin").json()  # type: ignore[attr-defined]
    assert first["enrolment"]["lang"] == "sw"
    assert set(first["enrolment"]) == {"lang", "goal", "daily_min", "level", "created_at"}
    again = enrol(guest, goal="family", daily_min=15).json()  # type: ignore[attr-defined]
    assert (again["enrolment"]["goal"], again["enrolment"]["daily_min"]) == ("family", 15)
    me = guest.get("/v1/me").json()
    assert me["kind"] == "guest" and me["roles"] == ["learner"]
    assert me["timezone"] == "Europe/Berlin"
    assert [e["lang"] for e in me["enrolments"]] == ["sw"]
    count = db.scalar(
        select(func.count()).select_from(Enrolment).where(Enrolment.guest_id == me["id"])
    )
    assert count == 1


@pytest.mark.parametrize(
    ("kw", "status", "code"),
    [
        ({"lang": "sheng"}, 400, "language_not_available"),
        ({"lang": "xx"}, 404, "language_not_found"),
        ({"daily_min": 7}, 400, "validation_error"),
        ({"goal": "fame"}, 400, "validation_error"),
        ({"timezone": "Mars/Olympus_Mons"}, 400, "validation_error"),
    ],
)
def test_enrolment_errors(guest: TestClient, kw: dict[str, object], status: int, code: str) -> None:
    res = enrol(guest, **kw)
    assert (res.status_code, res.json()["error"]["code"]) == (status, code)  # type: ignore[attr-defined]


def test_nandi_beta_is_enrollable(guest: TestClient) -> None:
    assert enrol(guest, lang="kln-nandi", goal="family").status_code == 200  # type: ignore[attr-defined]


def test_me_requires_session(client: TestClient) -> None:
    assert client.get("/v1/me").status_code == 401


# ───────────── M3-03 guest sessions ─────────────


def test_progress_survives_a_new_tab_and_clearing_cookies_starts_fresh(
    guest: TestClient, engine: Engine, db: Session
) -> None:
    enrol(guest)
    finish(guest, db, "sw.u01.l01", 60_000)
    cookies = dict(guest.cookies)
    # A "new tab": a fresh client with the same cookies sees the same guest and progress.
    tab = make_client(engine, InMemoryObjectStore(), pending=False)
    for name, value in cookies.items():
        tab.cookies.set(name, value)
    assert tab.get("/v1/me").json()["id"] == guest.get("/v1/me").json()["id"]
    lessons = tab.get("/v1/courses/sw/path").json()["units"][0]["lessons"]
    assert lessons[0]["state"] == "done"
    # Cleared cookies: no session, and a new guest starts from the beginning.
    fresh = make_client(engine, InMemoryObjectStore(), pending=False)
    assert fresh.get("/v1/me").status_code == 401
    new_id = fresh.post("/v1/session/guest").json()["guest_id"]
    assert new_id != cookies.get("tamka_session")
    assert fresh.get("/v1/courses/sw/path").json()["units"][0]["lessons"][0]["state"] == "current"


def test_session_for_a_deleted_guest_is_ignored(guest: TestClient, db: Session) -> None:
    me = guest.get("/v1/me").json()
    db.execute(text("DELETE FROM guests WHERE id = :g"), {"g": me["id"]})
    db.commit()
    assert guest.get("/v1/me").status_code == 401
    assert db.get(Guest, me["id"]) is None


# ───────────── M3-04 path ─────────────


def test_path_without_session(client: TestClient) -> None:
    path = client.get("/v1/courses/sw/path").json()
    states = [ls["state"] for u in path["units"] for ls in u["lessons"]]
    assert states[0] == "current"
    assert set(states[1:]) == {"locked"}
    assert path["stats"] == {
        "streak_days": 0,
        "xp_week": 0,
        "reviews_due": 0,
        "practised_today": False,
        "minutes_today": 0,
        "goal_met_today": False,
        "daily_min": 10,
    }
    assert set(path["units"][0]) == {
        "id",
        "title",
        "subtitle",
        "has_guidebook",
        "word_count",
        "lessons",
    }
    assert path["units"][0]["has_guidebook"] is True
    assert set(path["units"][0]["lessons"][0]) == {
        "id",
        "title",
        "state",
        "est_minutes",
        "key_phrase",
    }


def test_finishing_a_lesson_unlocks_the_next(guest: TestClient, db: Session) -> None:
    enrol(guest, daily_min=5)
    result = finish(guest, db, "sw.u01.l01", 6 * 60_000)
    path = guest.get("/v1/courses/sw/path").json()
    lessons = [ls for u in path["units"] for ls in u["lessons"]]
    assert [ls["state"] for ls in lessons[:3]] == ["done", "current", "locked"]
    assert sum(ls["state"] == "current" for ls in lessons) == 1
    stats = path["stats"]
    assert stats["xp_week"] == result["xp"]
    assert (stats["streak_days"], stats["goal_met_today"], stats["daily_min"]) == (1, True, 5)
    assert (stats["practised_today"], stats["minutes_today"]) == (True, 6)


def test_a_short_lesson_keeps_the_streak_but_not_the_minutes_goal(
    guest: TestClient, db: Session
) -> None:
    """Owner decision 2026-11-23: one completed lesson makes a streak day; the daily minutes are
    a separate goal (the ring on /learn)."""
    enrol(guest, daily_min=10)
    finish(guest, db, "sw.u01.l01", 2 * 60_000)
    stats = guest.get("/v1/courses/sw/path").json()["stats"]
    assert (stats["streak_days"], stats["practised_today"]) == (1, True)
    assert (stats["minutes_today"], stats["goal_met_today"]) == (2, False)
    assert stats["xp_week"] > 0


def learner_id(client: TestClient) -> uuid.UUID:
    return uuid.UUID(client.get("/v1/me").json()["id"])


def test_an_unfinished_lesson_stays_current_and_makes_nothing_due(
    guest: TestClient, db: Session
) -> None:
    """The owner's /learn on 2026-11-22 (item 5): 4 of 7 Nandi items answered, no /complete.
    Nothing completed the lesson: it stays current, with no XP and no streak. Not a merge or
    time-zone bug. Since the owner's decision of 2026-11-23 cards are written at completion, so
    no word falls due from the unfinished lesson either."""
    enrol(guest, lang="kln-nandi", daily_min=10, timezone="Europe/Berlin")
    lesson = guest.get("/v1/lessons/kln-nandi.u01.l01").json()
    assert len(lesson["items"]) > 4
    for dto in lesson["items"][:4]:
        item = db.get(Item, dto["id"])
        assert item is not None
        assert attempt(guest, dto, right_answer(dto, item)).json()["verdict"] == "correct"
    age_cards(db, learner_id(guest), 1)  # the learning step (minutes) has passed
    db.commit()

    path = guest.get("/v1/courses/kln-nandi/path").json()
    states = [ls["state"] for u in path["units"] for ls in u["lessons"]]
    assert states[:2] == ["current", "locked"]
    stats = path["stats"]
    assert (stats["xp_week"], stats["streak_days"], stats["practised_today"]) == (0, 0, False)
    assert stats["reviews_due"] == 0


def test_ageing_cards_leaves_completions_and_xp_alone(guest: TestClient, db: Session) -> None:
    """tamka.dev.age_cards shifts cards and review logs only: a finished lesson stays done."""
    enrol(guest, daily_min=5)
    result = finish(guest, db, "sw.u01.l01", 6 * 60_000)
    learner = learner_id(guest)
    before = db.scalars(
        select(LessonCompletion.completed_at).where(LessonCompletion.guest_id == learner)
    ).all()
    assert age_cards(db, learner, 30) > 0
    db.commit()
    db.expire_all()
    after = db.scalars(
        select(LessonCompletion.completed_at).where(LessonCompletion.guest_id == learner)
    ).all()
    assert after == before
    path = guest.get("/v1/courses/sw/path").json()
    assert [ls["state"] for ls in path["units"][0]["lessons"]][:2] == ["done", "current"]
    assert path["stats"]["xp_week"] == result["xp"]
    assert path["stats"]["reviews_due"] > 0


def test_lessons_without_servable_items_are_hidden(client: TestClient, db: Session) -> None:
    ids = {
        ls["id"] for u in client.get("/v1/courses/sw/path").json()["units"] for ls in u["lessons"]
    }
    assert "sw.u01.l02" in ids
    db.execute(text("UPDATE items SET trust = 'pending_review' WHERE lesson_id = 'sw.u01.l02'"))
    db.commit()
    try:
        path = client.get("/v1/courses/sw/path").json()
        ids = {ls["id"] for u in path["units"] for ls in u["lessons"]}
        assert "sw.u01.l02" not in ids
    finally:
        db.execute(text("UPDATE items SET trust = 'verified' WHERE lesson_id = 'sw.u01.l02'"))
        db.commit()


def test_unknown_language_path_is_404(client: TestClient) -> None:
    res = client.get("/v1/courses/xx/path")
    assert (res.status_code, res.json()["error"]["code"]) == (404, "language_not_found")


# ───────────── unit guidebook ─────────────


def test_guidebook_returns_content_markdown_and_verified_phrases(
    client: TestClient, db: Session
) -> None:
    res = client.get("/v1/units/kln-nandi.u01/guidebook")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["unit"] == {
        "id": "kln-nandi.u01",
        "lang": "kln-nandi",
        "position": 1,
        "title": "Greetings",
        "subtitle": "Hello, how are you, goodbye",
    }
    stored = db.scalar(text("SELECT guidebook_md FROM units WHERE id = 'kln-nandi.u01'"))
    assert body["markdown"] == stored.strip()
    ids = [p["id"] for p in body["phrases"]]
    assert "kln-nandi.chamgei" in ids
    assert len(ids) == len(set(ids))
    assert {p["trust"] for p in body["phrases"]} == {"verified"}
    assert set(body["phrases"][0]) == {"id", "text", "gloss_en", "trust"}


def test_guidebook_hides_unverified_phrases(client: TestClient, db: Session) -> None:
    db.execute(text("UPDATE lexemes SET trust = 'pending_review' WHERE id = 'kln-nandi.chamgei'"))
    db.commit()
    try:
        ids = [p["id"] for p in client.get("/v1/units/kln-nandi.u01/guidebook").json()["phrases"]]
        assert "kln-nandi.chamgei" not in ids
    finally:
        db.execute(text("UPDATE lexemes SET trust = 'verified' WHERE id = 'kln-nandi.chamgei'"))
        db.commit()


def test_guidebook_errors(client: TestClient, db: Session) -> None:
    res = client.get("/v1/units/xx.u99/guidebook")
    assert (res.status_code, res.json()["error"]["code"]) == (404, "unit_not_found")
    old = db.scalar(text("SELECT guidebook_md FROM units WHERE id = 'sw.u02'"))
    db.execute(text("UPDATE units SET guidebook_md = NULL WHERE id = 'sw.u02'"))
    db.commit()
    try:
        res = client.get("/v1/units/sw.u02/guidebook")
        assert (res.status_code, res.json()["error"]["code"]) == (404, "guidebook_not_found")
        units = {u["id"]: u for u in client.get("/v1/courses/sw/path").json()["units"]}
        assert units["sw.u02"]["has_guidebook"] is False
        assert units["sw.u01"]["has_guidebook"] is True
    finally:
        db.execute(text("UPDATE units SET guidebook_md = :md WHERE id = 'sw.u02'"), {"md": old})
        db.commit()
