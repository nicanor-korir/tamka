"""M7-03 product analytics and caught errors, against Postgres.

The events the real flows emit (a lesson run, a replay, a review session, a report) carry no
personal data; the documented usage queries give the right numbers on fixture events; the admin
pages are admin-only; caught errors are stored scrubbed and grouped; retention purges; the
append-only guard and the id-shaped CHECKs hold.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant, purge_analytics
from tamka.analytics.events import actor_key
from tamka.analytics.usage import purge, run, usage
from tamka.auth.session import Learner, encode_session
from tamka.core.db import get_session
from tamka.core.settings import Settings, get_settings
from tamka.main import create_app
from tamka.models import AnalyticsEvent, ErrorEvent, Item, Lesson, User
from tamka.observability import api as obs_api
from tamka.storage import InMemoryObjectStore, get_object_store
from tamka.voice.transcode import get_transcoder
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.fakes import fake_transcode
from tests.test_lessons_api import SECRET, attempt, complete, play, right_answer

pytestmark = pytest.mark.usefixtures("require_db")

EMAIL = "wanjiru@example.com"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148"
# Every column an event has. Nothing here can hold an email, an id of a person, an IP address,
# a user agent or free text.
EVENT_COLUMNS = {
    "id", "name", "occurred_at", "actor_key", "learner_kind", "client", "device", "lang",
    "unit_id", "lesson_id", "item_id", "item_type", "context", "verdict", "correct",
    "duration_bucket", "item_count", "reason",
}  # fmt: skip


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_analytics_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_analytics", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


class Clients:
    def __init__(self, engine: Engine, db: Session) -> None:
        self.engine, self.db = engine, db
        self.settings = Settings(
            session_secret=SECRET, fsrs_fuzzing=False, analytics_secret="analytics-test-secret"
        )

    def build(self) -> FastAPI:
        app = create_app()

        def session() -> Iterator[Session]:
            with Session(self.engine, expire_on_commit=False) as s:
                yield s

        app.dependency_overrides[get_session] = session
        app.dependency_overrides[get_settings] = lambda: self.settings
        app.dependency_overrides[get_object_store] = InMemoryObjectStore
        app.dependency_overrides[get_transcoder] = lambda: fake_transcode
        return app

    def app(self, headers: dict[str, str] | None = None) -> TestClient:
        client = TestClient(self.build(), raise_server_exceptions=False)
        client.headers.update(headers or {})
        return client

    def guest(self, headers: dict[str, str] | None = None) -> TestClient:
        client = self.app(headers)
        assert client.post("/v1/session/guest").status_code == 200
        client.headers["X-CSRF-Token"] = client.cookies["tamka_csrf"]
        return client

    def user(self, email: str, *, admin: bool = False) -> TestClient:
        if admin:
            grant(self.db, email, "admin", None, "standard")
        elif self.db.scalar(select(User.id).where(User.email == email)) is None:
            self.db.add(User(email=email))
        self.db.commit()
        uid = self.db.scalar(select(User.id).where(User.email == email))
        assert uid is not None
        client = self.app()
        client.cookies.set("tamka_session", encode_session(Learner("user", uid), self.settings))
        client.cookies.set("tamka_csrf", "csrf-token")
        client.headers["X-CSRF-Token"] = "csrf-token"
        return client


@pytest.fixture
def clients(engine: Engine, db: Session) -> Clients:
    obs_api.client_error_limiter.reset()
    obs_api.client_error_total.reset()
    return Clients(engine, db)


def events(db: Session) -> list[AnalyticsEvent]:
    db.expire_all()
    return list(db.scalars(select(AnalyticsEvent).order_by(AnalyticsEvent.id)))


def me(client: TestClient) -> str:
    return str(client.get("/v1/me").json()["id"])


def flat(row: AnalyticsEvent) -> str:
    return " ".join(str(getattr(row, c.key)) for c in AnalyticsEvent.__table__.columns)


# ───────────── events from the real flows ─────────────


def test_a_lesson_run_emits_started_answers_and_completed_without_pii(
    clients: Clients, db: Session
) -> None:
    learner = clients.guest({"User-Agent": IPHONE})
    guest_id = me(learner)
    run_ = play(learner, db, "sw.u01.l01", wrong_first=1)
    assert complete(learner, "sw.u01.l01", run_.token).status_code == 200

    rows = events(db)
    answers = len(run_.dtos) + 1
    assert [r.name for r in rows] == (
        ["lesson_started"] + ["answer_checked"] * answers + ["lesson_completed"]
    )
    assert {c.key for c in AnalyticsEvent.__table__.columns} == EVENT_COLUMNS
    for r in rows:
        assert (r.learner_kind, r.client, r.device) == ("guest", "web", "mobile")
        assert (r.lang, r.unit_id, r.lesson_id) == ("sw", "sw.u01", "sw.u01.l01")
        assert r.actor_key == actor_key(
            clients.settings, Learner("guest", uuid.UUID(guest_id)), r.occurred_at
        )
        everything = flat(r)
        assert guest_id not in everything and uuid.UUID(guest_id).hex not in everything
        assert "@" not in everything and "iPhone" not in everything
    checked = [r for r in rows if r.name == "answer_checked"]
    assert (checked[0].verdict, checked[0].correct) == ("incorrect", False)
    assert all(r.verdict == "correct" and r.correct for r in checked[1:])
    assert {r.item_id for r in checked} == {d["id"] for d in run_.dtos}
    assert all(r.context == "lesson" and r.duration_bucket == "2-5s" for r in checked)
    assert all(r.item_type for r in checked)
    done = rows[-1]
    assert (done.duration_bucket, done.item_count) == ("1-3m", len(run_.dtos))


def test_replays_log_nothing_and_a_new_run_starts_again(clients: Clients, db: Session) -> None:
    learner = clients.guest()
    lesson = learner.get("/v1/lessons/sw.u01.l01").json()
    first, second = lesson["items"][0], lesson["items"][1]
    key = str(uuid.uuid4())
    item = db.get(Item, first["id"])
    assert item is not None
    for _ in range(2):  # the second is a replay (same idempotency key)
        res = attempt(learner, first, right_answer(first, item), idempotency_key=key)
        assert res.status_code == 200
    item2 = db.get(Item, second["id"])
    assert item2 is not None
    # Queued offline and synced later (lib/offline/sync.ts labels it).
    res = learner.post(
        "/v1/attempts",
        json={
            "item_id": second["id"],
            "item_revision": second["revision"],
            "context": "lesson",
            "answer": right_answer(second, item2),
            "latency_ms": 2300,
            "client": "offline_sync",
        },
    )
    assert res.status_code == 200
    assert [(r.name, r.client) for r in events(db)] == [
        ("lesson_started", "web"),
        ("answer_checked", "web"),
        ("answer_checked", "offline_sync"),
    ]
    res = learner.post(
        "/v1/lessons/sw.u01.l01/complete",
        json={
            "duration_ms": 30_000,
            "lesson_session_id": lesson["lesson_session_id"],
            "client": "offline_sync",
        },
    )
    assert res.status_code == 200
    # Completing again (a retried request) records nothing new.
    again = learner.post(
        "/v1/lessons/sw.u01.l01/complete",
        json={"duration_ms": 30_000, "lesson_session_id": lesson["lesson_session_id"]},
    )
    assert again.status_code == 200
    assert [r.name for r in events(db)][-1] == "lesson_completed"
    assert sum(r.name == "lesson_completed" for r in events(db)) == 1
    assert events(db)[-1].client == "offline_sync"
    # After the completion, the next answer opens a new run.
    assert attempt(learner, first, right_answer(first, item)).status_code == 200
    assert [r.name for r in events(db)][-2:] == ["lesson_started", "answer_checked"]


def test_reviews_and_reports_keep_codes_not_words(clients: Clients, db: Session) -> None:
    learner = clients.guest()
    token = learner.get("/v1/reviews/session", params={"lang": "sw"}).json()["review_session_id"]
    dto = learner.get("/v1/lessons/sw.u01.l01").json()["items"][0]
    item = db.get(Item, dto["id"])
    assert item is not None
    res = attempt(learner, dto, right_answer(dto, item), context="review", latency_ms=12_000)
    assert res.status_code == 200
    res = learner.post(
        "/v1/reviews/complete", json={"duration_ms": 40_000, "review_session_id": token}
    )
    assert res.status_code == 200
    details = f"Wrong word here, email me at {EMAIL} or call 0712345678"
    res = learner.post(
        "/v1/reports", json={"item_id": dto["id"], "reason": "wrong_word", "details": details}
    )
    assert res.status_code == 201, res.text

    rows = events(db)
    assert [r.name for r in rows] == ["answer_checked", "review_completed", "report_sent"]
    review_answer, review, report = rows
    assert (review_answer.context, review_answer.duration_bucket) == ("review", "10-30s")
    assert (review.lang, review.item_count, review.duration_bucket) == ("sw", 1, "0-1m")
    assert review.lesson_id is None and review.item_id is None
    assert (report.reason, report.item_id, report.lesson_id, report.item_type) == (
        "wrong_word",
        dto["id"],
        "sw.u01.l01",
        item.type.value,
    )
    for r in rows:
        assert EMAIL not in flat(r) and "0712345678" not in flat(r) and "Wrong" not in flat(r)


def test_analytics_off_records_nothing(clients: Clients, db: Session) -> None:
    clients.settings = Settings(session_secret=SECRET, fsrs_fuzzing=False, analytics_enabled=False)
    learner = clients.guest()
    run_ = play(learner, db, "sw.u01.l01")
    assert complete(learner, "sw.u01.l01", run_.token).status_code == 200
    assert events(db) == []


def test_the_database_refuses_person_shaped_values(db: Session) -> None:
    base: dict[str, Any] = {
        "name": "answer_checked",
        "actor_key": "a" * 32,
        "learner_kind": "guest",
    }
    for bad in (
        {"item_id": EMAIL},
        {"reason": "my phone is 0712345678"},
        {"lesson_id": "a lesson with words"},
        {"actor_key": str(uuid.uuid4())},
        {"name": "page_viewed"},
    ):
        db.add(AnalyticsEvent(**{**base, **bad}))
        with pytest.raises(DBAPIError, match="check"):
            db.flush()
        db.rollback()


# ───────────── the dashboard queries ─────────────

NOW = datetime(2026, 11, 24, 12, tzinfo=UTC)


def ev(
    name: str, at: datetime, lang: str = "sw", lesson: str | None = "sw.u01.l01", **kw: Any
) -> AnalyticsEvent:
    return AnalyticsEvent(
        name=name,
        occurred_at=at,
        actor_key=kw.pop("actor", "a" * 32),
        learner_kind="guest",
        lang=lang,
        unit_id=lesson.rsplit(".", 1)[0] if lesson else None,
        lesson_id=lesson,
        **kw,
    )


def answer(at: datetime, lang: str, item_type: str, context: str, ok: bool) -> AnalyticsEvent:
    lesson = f"{lang}.u01.l01"
    return ev(
        "answer_checked",
        at,
        lang=lang,
        lesson=lesson,
        item_id=f"{lesson}.i01",
        item_type=item_type,
        context=context,
        verdict="correct" if ok else "incorrect",
        correct=ok,
    )


def seed(db: Session) -> None:
    yesterday, today = NOW - timedelta(days=1), NOW - timedelta(hours=1)
    old = NOW - timedelta(days=10)
    db.add_all(
        [
            ev("lesson_started", yesterday),
            ev("lesson_started", yesterday, actor="b" * 32),
            ev("lesson_completed", yesterday),
            ev("lesson_started", today),
            ev("lesson_started", today, lesson="sw.u01.l02"),
            ev("lesson_completed", today),
            ev("lesson_started", today, lang="ki", lesson="ki.u01.l01"),
            ev("lesson_completed", today, lang="ki", lesson="ki.u01.l01"),
            answer(today, "sw", "choose_meaning", "lesson", True),
            answer(today, "sw", "choose_meaning", "lesson", True),
            answer(today, "sw", "listen_type", "lesson", False),
            answer(today, "sw", "choose_meaning", "review", True),
            answer(today, "ki", "listen_type", "lesson", True),
            answer(today, "ki", "listen_type", "lesson", False),
            ev("review_completed", today, lesson=None, item_count=5, duration_bucket="1-3m"),
            ev("report_sent", today, item_id="sw.u01.l01.i01", reason="spelling"),
            # Outside the 7-day window: not counted.
            ev("lesson_started", old, actor="c" * 32),
            answer(old, "sw", "choose_meaning", "lesson", False),
        ]
    )
    db.commit()


def test_usage_numbers_on_fixture_events(db: Session) -> None:
    seed(db)
    got = usage(db, Settings(session_secret=SECRET), days=7, now=NOW)
    t = got.totals
    assert (t.lessons_started, t.lessons_completed, t.completion_rate) == (5, 3, 0.6)
    assert (t.answers, t.correct, t.accuracy) == (6, 4, 0.6667)
    assert (t.review_sessions, t.cards_reviewed, t.reports) == (1, 5, 1)
    assert (t.reports_per_100_lessons, t.learners) == (33.33, 2)

    assert len(got.by_day) == 8  # 17 Nov … 24 Nov (UTC)
    days = {d.day.isoformat(): d for d in got.by_day}
    assert (days["2026-11-23"].started, days["2026-11-23"].completed) == (2, 1)
    assert (days["2026-11-24"].started, days["2026-11-24"].completed) == (3, 2)
    assert days["2026-11-24"].completion_rate == 0.6667
    assert days["2026-11-20"].completion_rate is None

    assert [lang.lang for lang in got.by_language] == ["ki", "sw"]  # Gĩkũyũ, Kiswahili
    ki, sw = got.by_language
    assert (ki.lessons_started, ki.lessons_completed, ki.completion_rate) == (1, 1, 1.0)
    assert (ki.answers, ki.accuracy, ki.reports_per_100_lessons) == (2, 0.5, 0.0)
    assert (sw.lessons_started, sw.lessons_completed, sw.completion_rate) == (4, 2, 0.5)
    assert (sw.answers, sw.accuracy, sw.review_sessions, sw.cards_reviewed) == (4, 0.75, 1, 5)
    assert (sw.reports, sw.reports_per_100_lessons) == (1, 50.0)

    titles = dict(db.execute(select(Lesson.id, Lesson.title)).tuples().all())
    assert [(r.lesson_id, r.started, r.completed, r.completion_rate) for r in got.by_lesson] == [
        ("sw.u01.l01", 3, 2, 0.6667),
        ("ki.u01.l01", 1, 1, 1.0),
        ("sw.u01.l02", 1, 0, 0.0),
    ]
    assert got.by_lesson[0].title == titles["sw.u01.l01"]

    types = [(r.item_type, r.context, r.answers, r.correct, r.accuracy) for r in got.by_item_type]
    assert types == [
        ("choose_meaning", "lesson", 2, 2, 1.0),
        ("choose_meaning", "review", 1, 1, 1.0),
        ("listen_type", "lesson", 3, 1, 0.3333),
    ]
    # The documented per-language/day query, as an operator would run it.
    rows = run(db, "lesson_completion_by_lang_day", since=NOW - timedelta(days=7), until=NOW)
    assert {(r["lang"], r["day"].isoformat(), r["started"], r["completed"]) for r in rows} == {
        ("sw", "2026-11-23", 2, 1),
        ("sw", "2026-11-24", 2, 1),
        ("ki", "2026-11-24", 1, 1),
    }


def test_usage_and_errors_are_for_admins_only(clients: Clients, db: Session) -> None:
    db.add(ev("lesson_started", datetime.now(UTC) - timedelta(minutes=1)))
    db.commit()
    nobody = clients.app()
    learner = clients.user("learner@example.com")
    admin = clients.user("owner@example.com", admin=True)
    for path in ("/v1/admin/usage", "/v1/admin/errors"):
        assert nobody.get(path).status_code == 401
        res = learner.get(path)
        assert (res.status_code, res.json()["error"]["code"]) == (403, "forbidden_role")
    got = admin.get("/v1/admin/usage?days=30").json()
    assert got["window_days"] == 30 and got["totals"]["lessons_started"] == 1
    assert got["analytics_enabled"] is True and got["key_rotation_days"] == 30
    assert any(r["route"] == "/v1/admin/usage" for r in got["requests"]["routes"])
    for bad in ("/v1/admin/usage?days=0", "/v1/admin/usage?days=91", "/v1/admin/errors?source=x"):
        assert admin.get(bad).status_code == 400, bad


# ───────────── caught errors ─────────────


def test_errors_are_stored_scrubbed_and_grouped(clients: Clients, db: Session) -> None:
    app = clients.build()

    @app.get("/_probe/boom")
    def boom() -> None:
        raise RuntimeError(f"no luck for {EMAIL}")

    assert TestClient(app, raise_server_exceptions=False).get("/_probe/boom").status_code == 500
    browser = clients.app()
    for n in (12, 345):
        res = browser.post(
            "/v1/client-errors",
            json={
                "message": f"Item {n} failed for {EMAIL}",
                "route": "/lesson/sw.u01.l01?x=1",
                "release": "abc1234",
            },
        )
        assert res.status_code == 204
    rows = list(db.scalars(select(ErrorEvent).order_by(ErrorEvent.id)))
    assert [r.source for r in rows] == ["api", "web", "web"]
    assert all(EMAIL not in r.message for r in rows)
    assert rows[0].message == "no luck for [email]" and rows[0].route == "/_probe/boom"

    admin = clients.user("owner@example.com", admin=True)
    page = admin.get("/v1/admin/errors").json()
    assert (page["events"], page["reporter"], page["retention_days"]) == (3, "none", 30)
    web = next(g for g in page["groups"] if g["source"] == "web")
    assert (web["count"], web["route"], web["releases"]) == (2, "/lesson/:id", ["abc1234"])
    assert web["message"] == "Item 345 failed for [email]"  # the newest occurrence
    api = next(g for g in page["groups"] if g["source"] == "api")
    assert (api["kind"], api["status"], api["count"]) == ("RuntimeError", 500, 1)
    assert api["last_request_id"] == rows[0].request_id
    only_api = admin.get("/v1/admin/errors?source=api").json()
    assert [g["source"] for g in only_api["groups"]] == ["api"] and only_api["events"] == 1


# ───────────── retention and the append-only guard ─────────────


def test_purge_keeps_13_months_and_nothing_else_deletes(db: Session) -> None:
    now = datetime.now(UTC)
    db.add_all([ev("lesson_started", now - timedelta(days=500)), ev("lesson_started", now)])
    for age in (40, 1):
        db.add(
            ErrorEvent(
                source="web",
                fingerprint="0" * 16,
                kind="error",
                message="x",
                created_at=now - timedelta(days=age),
            )
        )
    db.commit()
    for stmt in (
        "UPDATE analytics_events SET lang = 'ki'",
        "DELETE FROM analytics_events",
        "TRUNCATE analytics_events",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text(stmt))
        db.rollback()

    assert purge(db, dry_run=True) == (1, 1)
    db.commit()
    assert purge_analytics(db, timedelta(days=400)) == (
        "deleted 1 analytics event(s) older than 400 days and 1 caught error(s) older than 30 days"
    )
    db.commit()
    assert db.scalar(select(func.count()).select_from(AnalyticsEvent)) == 1
    assert db.scalar(select(func.count()).select_from(ErrorEvent)) == 1
    # The purge's permission ended with its transaction.
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("DELETE FROM analytics_events"))
    db.rollback()
