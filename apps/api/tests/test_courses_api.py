"""M3-02 / M3-03 / M3-04 / M3-05 API: languages, enrolments, /me, the learning path and stats."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.models import Enrolment, Guest
from tamka.storage import InMemoryObjectStore
from tests.dbutil import API_DIR, alembic_config, scratch_database
from tests.test_lessons_api import make_client, play

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_courses") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, API_DIR.parent.parent / "content")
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
        "goal_met_today": False,
        "daily_min": 10,
    }
    assert set(path["units"][0]) == {"id", "title", "subtitle", "lessons"}
    assert set(path["units"][0]["lessons"][0]) == {"id", "title", "state", "est_minutes"}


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


def test_short_practice_doesnt_meet_the_goal(guest: TestClient, db: Session) -> None:
    enrol(guest, daily_min=10)
    finish(guest, db, "sw.u01.l01", 2 * 60_000)
    stats = guest.get("/v1/courses/sw/path").json()["stats"]
    assert (stats["streak_days"], stats["goal_met_today"]) == (0, False)
    assert stats["xp_week"] > 0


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
