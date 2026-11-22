"""M4-01: FSRS cards per (learner, lexeme): rating mapping, creation, review logs, persistence."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from fsrs import Card as FsrsCard
from fsrs import Rating, Scheduler
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.models import Card, ExerciseType, Item, ReviewLog, Verdict
from tamka.srs.scheduler import rating_for
from tamka.storage import InMemoryObjectStore
from tests.dbutil import API_DIR, alembic_config, scratch_database
from tests.test_lessons_api import (
    attempt,
    item_in_db,
    lesson_item,
    make_client,
    right_answer,
    wrong_answer,
)

pytestmark = pytest.mark.usefixtures("require_db")

CHOOSE, LISTEN, PAIRS = (
    ExerciseType.choose_meaning,
    ExerciseType.listen_type,
    ExerciseType.match_pairs,
)


# ───────────── rating mapping (pure) ─────────────


@pytest.mark.parametrize(
    ("verdict", "kind", "latency", "hints", "rating"),
    [
        (Verdict.incorrect, CHOOSE, 900, 0, Rating.Again),
        (Verdict.incorrect, LISTEN, None, 0, Rating.Again),
        (Verdict.almost, CHOOSE, 900, 0, Rating.Hard),
        (Verdict.almost, LISTEN, 1500, 0, Rating.Hard),
        (Verdict.correct, PAIRS, 4000, 2, Rating.Hard),  # wrong taps are hints
        (Verdict.correct, CHOOSE, 1999, 1, Rating.Hard),  # a hint beats speed
        (Verdict.correct, CHOOSE, 1999, 0, Rating.Easy),  # under 2 s for choose
        (Verdict.correct, CHOOSE, 2000, 0, Rating.Good),
        (Verdict.correct, ExerciseType.choose_target, 1200, 0, Rating.Easy),
        (Verdict.correct, LISTEN, 4999, 0, Rating.Easy),  # under 5 s for typed
        (Verdict.correct, LISTEN, 5000, 0, Rating.Good),
        (Verdict.correct, PAIRS, 500, 0, Rating.Good),  # no Easy for match_pairs
        (Verdict.correct, CHOOSE, None, 0, Rating.Good),  # unknown latency isn't fast
    ],
)
def test_rating_mapping(
    verdict: Verdict, kind: ExerciseType, latency: int | None, hints: int, rating: Rating
) -> None:
    assert rating_for(verdict, kind, latency, hints) is rating


def test_ratings_order_due_dates_monotonically() -> None:
    """docs/10: Again/Hard/Good/Easy update `due` monotonically (from the same card state)."""
    sched = Scheduler(enable_fuzzing=False)
    t0 = datetime(2026, 11, 1, 9, tzinfo=UTC)
    card = FsrsCard()
    for rating, gap in ((Rating.Good, 0), (Rating.Good, 1), (Rating.Good, 3)):
        card, _ = sched.review_card(card, rating, t0 + timedelta(days=gap))
    later = t0 + timedelta(days=10)
    dues = [sched.review_card(card, r, later)[0].due for r in Rating]
    assert dues == sorted(dues) and len(set(dues)) == 4


# ───────────── cards through the API ─────────────


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_cards") as url:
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


def cards_of(db: Session, guest_id: str) -> list[Card]:
    db.expire_all()
    return list(db.scalars(select(Card).where(Card.guest_id == guest_id).order_by(Card.lexeme_id)))


def answer(guest: TestClient, db: Session, item: Item, *, right: bool, **kw: Any) -> Any:
    dto = lesson_item(guest, item.id)
    body = right_answer(dto, item) if right else wrong_answer(dto, item)
    return attempt(guest, dto, body, **kw).json()


def test_wrong_first_answer_creates_no_card(guest: TestClient, db: Session) -> None:
    me = guest.get("/v1/me").json()["id"]
    item = item_in_db(db, lesson_id="sw.u01.l01", type=CHOOSE)
    res = answer(guest, db, item, right=False)
    assert res["verdict"] == "incorrect" and res["card_updates"] == []
    assert cards_of(db, me) == []


def test_first_correct_answer_creates_a_card_and_log(guest: TestClient, db: Session) -> None:
    me = guest.get("/v1/me").json()["id"]
    item = item_in_db(db, lesson_id="sw.u01.l01", type=CHOOSE)
    res = answer(guest, db, item, right=True, latency_ms=3000)
    lexemes = [lx["id"] for lx in res["lexemes"]]
    assert [u["lexeme_id"] for u in res["card_updates"]] == sorted(lexemes)
    cards = cards_of(db, me)
    assert [c.lexeme_id for c in cards] == sorted(lexemes)
    card = cards[0]
    assert card.last_review is not None and card.due > card.last_review
    assert datetime.fromisoformat(res["card_updates"][0]["due"]) == card.due
    logs = db.scalars(select(ReviewLog).where(ReviewLog.card_id == card.id)).all()
    assert len(logs) == 1
    assert (logs[0].rating, logs[0].retrievability_before, logs[0].attempt_id is not None) == (
        int(Rating.Good), None, True,
    )  # fmt: skip


def test_later_attempts_review_the_card(guest: TestClient, db: Session) -> None:
    me = guest.get("/v1/me").json()["id"]
    item = item_in_db(db, lesson_id="sw.u01.l01", type=CHOOSE)
    answer(guest, db, item, right=True, latency_ms=3000)
    first_due = cards_of(db, me)[0].due
    answer(guest, db, item, right=False)
    card = cards_of(db, me)[0]
    logs = db.scalars(
        select(ReviewLog).where(ReviewLog.card_id == card.id).order_by(ReviewLog.id)
    ).all()
    assert [lg.rating for lg in logs] == [int(Rating.Good), int(Rating.Again)]
    assert logs[1].retrievability_before is not None and 0 < logs[1].retrievability_before <= 1
    assert logs[1].elapsed_days is not None and logs[1].elapsed_days >= 0
    assert card.due <= first_due + timedelta(minutes=10)


def test_card_state_survives_a_reload(guest: TestClient, db: Session) -> None:
    me = guest.get("/v1/me").json()["id"]
    item = item_in_db(db, lesson_id="ki.u01.l01", type=CHOOSE)
    answer(guest, db, item, right=True, latency_ms=1000)  # fast → Easy
    card = cards_of(db, me)[0]
    restored = FsrsCard.from_dict(json.loads(json.dumps(card.state)))  # JSON round trip
    assert restored.due == card.due
    assert restored.stability == pytest.approx(card.stability)
    assert restored.difficulty == pytest.approx(card.difficulty)
    assert restored.last_review == card.last_review
    # A new request (fresh client, same cookies) keeps scheduling from the stored state.
    answer(guest, db, item, right=True, latency_ms=3000)
    assert (
        db.scalar(select(func.count()).select_from(ReviewLog).where(ReviewLog.card_id == card.id))
        == 2
    )


def test_lesson_complete_reports_the_stored_card_due(guest: TestClient, db: Session) -> None:
    from tests.test_lessons_api import complete, play

    me = guest.get("/v1/me").json()["id"]
    run = play(guest, db, "kln-nandi.u01.l01")
    body = complete(guest, "kln-nandi.u01.l01", run.token).json()
    due = {c.lexeme_id: c.due for c in cards_of(db, me)}
    for word in body["new_words"]:
        assert datetime.fromisoformat(word["next_review_at"]) == due[word["lexeme"]["id"]]
