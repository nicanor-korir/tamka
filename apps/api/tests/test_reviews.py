"""M4-02 / M4-03: review sessions, completion, summary and the memory curve."""

import itertools
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from fsrs import Scheduler
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.models import Card, Item, ReviewLog, ReviewSession
from tamka.reviews.api import strength_of
from tamka.srs.cards import _store, to_fsrs
from tamka.storage import InMemoryObjectStore
from tests.dbutil import API_DIR, alembic_config, scratch_database
from tests.test_lessons_api import attempt, make_client, play, right_answer

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_reviews") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, API_DIR.parent.parent / "content")
            db.commit()
        yield eng
        eng.dispose()


@pytest.fixture
def guest(engine: Engine) -> TestClient:
    client = make_client(engine, InMemoryObjectStore(), pending=False)
    client.post("/v1/session/guest")
    client.headers["X-CSRF-Token"] = client.cookies["tamka_csrf"]
    return client


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def me(client: TestClient) -> str:
    return str(client.get("/v1/me").json()["id"])


def age_cards(db: Session, guest_id: str, days: float) -> None:
    """Pretend every review of this learner happened `days` earlier."""
    shift = timedelta(days=days)
    for card in db.scalars(select(Card).where(Card.guest_id == guest_id)):
        fc = to_fsrs(card)
        fc.due -= shift
        if fc.last_review is not None:
            fc.last_review -= shift
        _store(card, fc)
    db.execute(
        text(
            "UPDATE review_logs SET reviewed_at = reviewed_at - :d WHERE card_id IN "
            "(SELECT id FROM cards WHERE guest_id = :g)"
        ),
        {"d": shift, "g": guest_id},
    )
    db.commit()


def session(client: TestClient, lang: str = "sw", mode: str = "mixed") -> Any:
    return client.get("/v1/reviews/session", params={"lang": lang, "mode": mode})


# ───────────── M4-02 session ─────────────


def test_session_requires_a_learner_and_a_language(engine: Engine, guest: TestClient) -> None:
    anon = make_client(engine, InMemoryObjectStore(), pending=False)
    assert session(anon).status_code == 401
    res = session(guest, lang="xx")
    assert (res.status_code, res.json()["error"]["code"]) == (404, "language_not_found")


def test_nothing_due_means_an_empty_session(guest: TestClient, db: Session) -> None:
    body = session(guest).json()
    assert body["items"] == [] and body["review_session_id"]


def test_due_cards_become_one_item_each_weakest_first(guest: TestClient, db: Session) -> None:
    play(guest, db, "sw.u01.l01")
    gid = me(guest)
    age_cards(db, gid, 30)
    body = session(guest).json()
    items = body["items"]
    assert 0 < len(items) <= 20
    assert all(i["type"] in ("choose_meaning", "choose_target", "listen_type") for i in items)
    assert all(len(i["lexemes"]) == 1 for i in items)
    raw = str(body)
    assert "'correct'" not in raw and "'accepted'" not in raw
    # Weakest first: retrievability of each item's lexeme is non-decreasing.
    sched = Scheduler(enable_fuzzing=False)
    now = datetime.now(UTC)
    rs = []
    for i in items:
        card = db.scalar(
            select(Card).where(Card.guest_id == gid, Card.lexeme_id == i["lexemes"][0]["id"])
        )
        assert card is not None
        rs.append(sched.get_card_retrievability(to_fsrs(card), now))
    assert rs == sorted(rs)
    assert len({i["lexemes"][0]["id"] for i in items}) == len(items)


def test_answering_a_review_updates_due_dates_and_logs(guest: TestClient, db: Session) -> None:
    play(guest, db, "sw.u01.l01")
    gid = me(guest)
    age_cards(db, gid, 30)
    items = session(guest).json()["items"]
    target = items[0]
    lexeme = target["lexemes"][0]["id"]
    before = db.scalar(select(Card).where(Card.guest_id == gid, Card.lexeme_id == lexeme))
    assert before is not None
    old_due, logs_before = before.due, len(before_logs := db.scalars(
        select(ReviewLog).where(ReviewLog.card_id == before.id)).all())  # fmt: skip
    assert before_logs
    item = db.get(Item, target["id"])
    assert item is not None
    res = attempt(guest, target, right_answer(target, item), context="review", latency_ms=3000)
    assert res.status_code == 200 and res.json()["verdict"] == "correct"
    db.expire_all()
    after = db.get(Card, before.id)
    assert after is not None and after.due > datetime.now(UTC) > old_due
    logs = db.scalars(select(ReviewLog).where(ReviewLog.card_id == before.id)).all()
    assert len(logs) == logs_before + 1
    assert logs[-1].retrievability_before is not None and logs[-1].retrievability_before < 0.9
    # The reviewed word is no longer due.
    assert lexeme not in {i["lexemes"][0]["id"] for i in session(guest).json()["items"]}


def test_listening_mode_needs_audio(guest: TestClient, db: Session) -> None:
    play(guest, db, "sw.u01.l01")
    age_cards(db, me(guest), 30)
    assert session(guest, mode="listening").json()["items"] == []  # no audio in the test DB
    db.execute(text("UPDATE items SET audio_status = 'ready' WHERE type = 'listen_type'"))
    db.commit()
    try:
        items = session(guest, mode="listening").json()["items"]
        assert items and {i["type"] for i in items} == {"listen_type"}
    finally:
        db.execute(text("UPDATE items SET audio_status = 'missing' WHERE type = 'listen_type'"))
        db.commit()


def test_review_complete_records_the_session_and_counts_for_the_streak(
    guest: TestClient, db: Session
) -> None:
    guest.post(
        "/v1/enrolments", json={"lang": "sw", "goal": "travel", "daily_min": 5, "level": "new"}
    )
    play(guest, db, "sw.u01.l01")  # no lesson completion posted: only reviews will count
    gid = me(guest)
    age_cards(db, gid, 30)
    body = session(guest).json()
    for dto in body["items"]:
        item = db.get(Item, dto["id"])
        assert item is not None
        attempt(guest, dto, right_answer(dto, item), context="review", latency_ms=3000)
    payload = {"duration_ms": 6 * 60_000, "review_session_id": body["review_session_id"]}
    res = guest.post("/v1/reviews/complete", json=payload)
    assert res.status_code == 200, res.text
    out = res.json()
    assert (out["reviewed"], out["accuracy"], out["due_now"]) == (len(body["items"]), 1.0, 0)
    assert guest.post("/v1/reviews/complete", json=payload).json() == out  # idempotent
    rows = db.scalars(select(ReviewSession).where(ReviewSession.guest_id == gid)).all()
    assert len(rows) == 1 and rows[0].lang == "sw"
    stats = guest.get("/v1/courses/sw/path").json()["stats"]
    assert (stats["goal_met_today"], stats["streak_days"], stats["reviews_due"]) == (True, 1, 0)


def test_review_complete_rejects_lesson_tokens_and_empty_sessions(
    guest: TestClient, db: Session
) -> None:
    lesson_token = guest.get("/v1/lessons/sw.u01.l01").json()["lesson_session_id"]
    res = guest.post(
        "/v1/reviews/complete", json={"duration_ms": 1, "review_session_id": lesson_token}
    )
    assert (res.status_code, res.json()["error"]["code"]) == (400, "invalid_review_session")
    empty = session(guest).json()["review_session_id"]
    res = guest.post("/v1/reviews/complete", json={"duration_ms": 1, "review_session_id": empty})
    assert res.json()["error"]["code"] == "no_attempts"


# ───────────── M4-03 summary and memory ─────────────


def test_strength_thresholds() -> None:
    assert [strength_of(r) for r in (0.99, 0.85, 0.849, 0.6, 0.599, 0.1)] == [
        "strong", "strong", "fading", "fading", "weak", "weak",
    ]  # fmt: skip


def test_summary_counts_and_words(guest: TestClient, db: Session) -> None:
    play(guest, db, "sw.u01.l01")
    gid = me(guest)
    summary = guest.get("/v1/reviews/summary", params={"lang": "sw"}).json()
    assert set(summary) == {"due_now", "due_tomorrow", "due_week", "words"}
    n = len(summary["words"])
    assert n > 0 and summary["due_now"] == 0
    assert summary["due_week"] >= summary["due_tomorrow"]
    word = summary["words"][0]
    assert set(word) == {"lexeme", "retrievability", "strength", "due"}
    assert word["strength"] == "strong"  # just practised
    age_cards(db, gid, 30)
    later = guest.get("/v1/reviews/summary", params={"lang": "sw"}).json()
    assert later["due_now"] == n
    assert any(w["strength"] in ("fading", "weak") for w in later["words"])
    rs = [w["retrievability"] for w in later["words"]]
    assert rs == sorted(rs)
    # Counts match the path's reviews_due for the same language, and other languages are 0.
    assert guest.get("/v1/courses/sw/path").json()["stats"]["reviews_due"] == n
    assert guest.get("/v1/courses/ki/path").json()["stats"]["reviews_due"] == 0


def test_memory_curve(guest: TestClient, db: Session) -> None:
    play(guest, db, "kln-nandi.u01.l01")
    res = guest.get("/v1/lexemes/kln-nandi.chamgei/memory")
    assert res.status_code == 200, res.text
    mem = res.json()
    assert mem["target"] == 0.9 and mem["lexeme"]["text"] == "Chamgei"
    rs = [p["r"] for p in mem["curve"]]
    assert len(rs) == 25 and rs[0] == pytest.approx(1.0, abs=1e-3)
    assert all(a >= b for a, b in itertools.pairwise(rs))  # forgetting only goes down
    assert mem["reviews"] and {"at", "rating"} == set(mem["reviews"][0])
    missing = guest.get("/v1/lexemes/sw.asante/memory")
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "card_not_found")


def test_age_cards_cli_refuses_production(monkeypatch: pytest.MonkeyPatch) -> None:
    from tamka.core.settings import get_settings
    from tamka.dev import age_cards as cli

    prod = {
        "ENV": "production",
        "EMAIL_PROVIDER": "resend",
        "RESEND_API_KEY": "re_test",
        "SESSION_SECRET": "s" * 32,
        "SERVE_PENDING_CONTENT": "false",  # a local .env may turn it on
    }
    for key, value in prod.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        assert cli.main([str(uuid.uuid4()), "1"]) == 2
    finally:
        for key in prod:
            monkeypatch.delenv(key)
        get_settings.cache_clear()


def test_age_cards_makes_cards_due(guest: TestClient, db: Session) -> None:
    from tamka.dev.age_cards import age_cards as age

    play(guest, db, "sw.u01.l01")
    gid = uuid.UUID(me(guest))
    assert session(guest).json()["items"] == []
    assert age(db, gid, 30) > 0
    db.commit()
    assert session(guest).json()["items"]
