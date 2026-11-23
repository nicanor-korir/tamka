"""M4-02 / M4-03: review sessions, completion, summary and the memory curve."""

import itertools
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from fsrs import Card as FsrsCard
from fsrs import Rating, Scheduler, State
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.models import Card, Item, ReviewLog, ReviewSession
from tamka.reviews.api import phase_of, strength_of
from tamka.srs.cards import _store, to_fsrs
from tamka.srs.scheduler import Review, replay
from tamka.storage import InMemoryObjectStore
from tests.dbutil import FIXTURE_CONTENT, alembic_config, scratch_database
from tests.test_lessons_api import attempt, learn, make_client, right_answer

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_reviews") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, FIXTURE_CONTENT)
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
    """Pretend every review (and lesson completion) of this learner happened `days` earlier."""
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
    db.execute(
        text("UPDATE lesson_completions SET completed_at = completed_at - :d WHERE guest_id = :g"),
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
    learn(guest, db, "sw.u01.l01")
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
    learn(guest, db, "sw.u01.l01")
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
    learn(guest, db, "sw.u01.l01")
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
    learn(guest, db, "sw.u01.l01")  # age_cards moves it 30 days back: only the review counts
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
    learn(guest, db, "sw.u01.l01")
    gid = me(guest)
    summary = guest.get("/v1/reviews/summary", params={"lang": "sw"}).json()
    assert set(summary) == {
        "due_now", "due_fading", "due_learning", "due_tomorrow", "due_week", "words",
    }  # fmt: skip
    n = len(summary["words"])
    assert n > 0 and summary["due_now"] == 0
    assert summary["due_week"] >= summary["due_tomorrow"]
    word = summary["words"][0]
    assert set(word) == {"lexeme", "retrievability", "strength", "state", "due"}
    assert {w["state"] for w in summary["words"]} <= {"learning", "review"}
    assert word["strength"] == "strong"  # just practised
    # Half an hour after a lesson its words are due (10-minute learning step) but nothing is
    # fading. Completion gives each word one review (owner decision 2026-11-23), so after a
    # first lesson every word is still in its learning steps.
    learning = sum(w["state"] == "learning" for w in summary["words"])
    assert learning == n
    age_cards(db, gid, 0.02)
    soon = guest.get("/v1/reviews/summary", params={"lang": "sw"}).json()
    assert (soon["due_now"], soon["due_fading"], soon["due_learning"]) == (learning, 0, learning)
    age_cards(db, gid, 30)
    later = guest.get("/v1/reviews/summary", params={"lang": "sw"}).json()
    assert later["due_now"] == n == later["due_fading"] + later["due_learning"]
    by_state = [w["state"] for w in later["words"]]
    assert later["due_learning"] == by_state.count("learning") + by_state.count("relearning")
    assert any(w["strength"] in ("fading", "weak") for w in later["words"])
    rs = [w["retrievability"] for w in later["words"]]
    assert rs == sorted(rs)
    # Counts match the path's reviews_due for the same language, and other languages are 0.
    assert guest.get("/v1/courses/sw/path").json()["stats"]["reviews_due"] == n
    assert guest.get("/v1/courses/ki/path").json()["stats"]["reviews_due"] == 0


EXACT = Scheduler(enable_fuzzing=False)
DAY = timedelta(days=1)


def set_card(db: Session, guest_id: str, lexeme_id: str, ratings: list[Rating], ago: float) -> Card:
    """Replace a card's FSRS state with `ratings` a day apart, the last one `ago` days ago."""
    card = db.scalar(select(Card).where(Card.guest_id == guest_id, Card.lexeme_id == lexeme_id))
    assert card is not None
    last = datetime.now(UTC) - ago * DAY
    reviews = [Review(last - (len(ratings) - 1 - i) * DAY, r) for i, r in enumerate(ratings)]
    _store(card, replay(EXACT, reviews))
    db.commit()
    return card


def test_phase_of_follows_the_fsrs_state() -> None:
    t0 = datetime(2026, 11, 1, tzinfo=UTC)
    learning = replay(EXACT, [Review(t0, Rating.Good)])
    review = replay(EXACT, [Review(t0, Rating.Good), Review(t0 + DAY, Rating.Good)])
    relearning = replay(EXACT, [Review(t0 + 9 * DAY, Rating.Again)], review)
    assert (learning.state, review.state, relearning.state) == (
        State.Learning, State.Review, State.Relearning,
    )  # fmt: skip
    rows = [Card(state=dict(c.to_dict())) for c in (FsrsCard(), learning, review, relearning)]
    assert [phase_of(c) for c in rows] == ["learning", "learning", "review", "relearning"]


def test_summary_splits_still_learning_from_fading(guest: TestClient, db: Session) -> None:
    """The bug: a card still in its learning steps is due within minutes of a lesson; that is
    not fading. Only review-state cards that fell due count as fading."""
    learn(guest, db, "sw.u01.l01")
    gid = me(guest)
    ids = [w["lexeme"]["id"] for w in guest.get("/v1/reviews/summary?lang=sw").json()["words"]]
    assert len(ids) >= 3
    learning, fading, relearning, *rest = ids
    set_card(db, gid, learning, [Rating.Good], ago=1)  # learning step, due 10 min later
    set_card(db, gid, fading, [Rating.Good, Rating.Good], ago=30)  # graduated, long overdue
    set_card(db, gid, relearning, [Rating.Good, Rating.Good, Rating.Again], ago=1)
    for lexeme in rest:  # graduated and not due yet
        set_card(db, gid, lexeme, [Rating.Good, Rating.Easy], ago=0)
    summary = guest.get("/v1/reviews/summary", params={"lang": "sw"}).json()
    states = {w["lexeme"]["id"]: w["state"] for w in summary["words"]}
    assert (states[learning], states[fading], states[relearning]) == (
        "learning", "review", "relearning",
    )  # fmt: skip
    assert {states[x] for x in rest} <= {"review"}
    assert (summary["due_now"], summary["due_fading"], summary["due_learning"]) == (3, 1, 2)
    # The session still serves every due card, learning ones included.
    assert guest.get("/v1/courses/sw/path").json()["stats"]["reviews_due"] == 3


def test_memory_forecast_for_learning_and_relearning_cards(guest: TestClient, db: Session) -> None:
    learn(guest, db, "sw.u01.l01")
    gid = me(guest)
    ids = [w["lexeme"]["id"] for w in guest.get("/v1/reviews/summary?lang=sw").json()["words"]]
    learning, fading, relearning = ids[:3]
    set_card(db, gid, learning, [Rating.Good], ago=1)
    set_card(db, gid, fading, [Rating.Good, Rating.Good], ago=30)
    set_card(db, gid, relearning, [Rating.Good, Rating.Good, Rating.Again], ago=1)
    now = datetime.now(UTC)

    review = guest.get(f"/v1/lexemes/{fading}/memory").json()
    assert (review["state"], review["forecast"]) == ("review", None)

    for lexeme, state in ((learning, "learning"), (relearning, "relearning")):
        mem = guest.get(f"/v1/lexemes/{lexeme}/memory").json()
        assert mem["state"] == state
        fc = mem["forecast"]
        assert fc is not None and set(fc) == {"interval_days", "due", "curve"}
        # A good answer now graduates the card (one learning step left / one relearning step).
        assert fc["interval_days"] >= 1
        due = datetime.fromisoformat(fc["due"])
        assert due - now == pytest.approx(timedelta(days=fc["interval_days"]), abs=timedelta(1))
        rs = [p["r"] for p in fc["curve"]]
        assert len(rs) == 25 and rs[0] == pytest.approx(1.0, abs=1e-3)
        assert all(a >= b for a, b in itertools.pairwise(rs))
        assert datetime.fromisoformat(fc["curve"][0]["t"]) >= now - timedelta(minutes=1)
        assert datetime.fromisoformat(fc["curve"][-1]["t"]) > due


def test_memory_curve(guest: TestClient, db: Session) -> None:
    learn(guest, db, "kln-nandi.u01.l01")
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

    learn(guest, db, "sw.u01.l01")
    gid = uuid.UUID(me(guest))
    assert session(guest).json()["items"] == []
    assert age(db, gid, 30) > 0
    db.commit()
    assert session(guest).json()["items"]
