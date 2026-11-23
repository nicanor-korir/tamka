"""Idempotency key on POST /v1/attempts (owner decision 2026-11-23, raised by M7-02).

A retry with the same key from the same learner returns the original verdict and logs nothing
new: no second attempt, no second FSRS review, no extra XP at completion. A different answer
under a used key is 409 idempotency_key_reused. Keys are scoped to the learner.
"""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.grading import fold
from tamka.lessons import api as lessons_api
from tamka.models import Attempt, ExerciseType, Item, ReviewLog
from tamka.storage import InMemoryObjectStore
from tests.dbutil import FIXTURE_CONTENT, alembic_config, scratch_database
from tests.test_lessons_api import (
    attempt,
    complete,
    item_in_db,
    lesson_item,
    make_client,
    right_answer,
    wrong_answer,
)

pytestmark = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_idempotency") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, FIXTURE_CONTENT)
            db.commit()
        yield eng
        eng.dispose()


def new_guest(engine: Engine) -> TestClient:
    client = make_client(engine, InMemoryObjectStore(), pending=False)
    assert client.post("/v1/session/guest").status_code == 200
    client.headers["X-CSRF-Token"] = client.cookies["tamka_csrf"]
    return client


@pytest.fixture
def guest(engine: Engine) -> TestClient:
    return new_guest(engine)


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def logged(db: Session, key: str) -> int:
    db.expire_all()
    return (
        db.scalar(
            select(func.count())
            .select_from(Attempt)
            .where(Attempt.idempotency_key == uuid.UUID(key))
        )
        or 0
    )


def tilde_item(db: Session) -> Item:
    items = db.scalars(
        select(Item).where(Item.type == ExerciseType.listen_type, Item.lesson_id.like("ki.%"))
    ).all()
    return next(i for i in items if any(c in i.answer["accepted"][0] for c in "ĩũ"))


def test_a_retry_returns_the_original_verdict_and_logs_once(guest: TestClient, db: Session) -> None:
    item = tilde_item(db)
    dto = lesson_item(guest, item.id)
    key = str(uuid.uuid4())
    answer = {"text": fold(item.answer["accepted"][0])}  # "almost": tip and diff in the response
    first = attempt(guest, dto, answer, idempotency_key=key)
    assert first.status_code == 200, first.text
    assert first.json()["verdict"] == "almost" and first.json()["diff"]
    again = attempt(guest, dto, answer, idempotency_key=key)
    assert again.status_code == 200, again.text
    assert again.json() == first.json()
    assert logged(db, key) == 1
    row = db.scalar(select(Attempt).where(Attempt.idempotency_key == uuid.UUID(key)))
    assert row is not None and row.guest_id is not None and row.verdict.value == "almost"


def test_timing_fields_may_differ_on_a_retry(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    dto = lesson_item(guest, item.id)
    key = str(uuid.uuid4())
    first = attempt(guest, dto, right_answer(dto, item), idempotency_key=key, latency_ms=900)
    again = attempt(
        guest, dto, right_answer(dto, item), idempotency_key=key, latency_ms=5000,
        client_ts="2026-11-23T08:00:00Z",
    )  # fmt: skip
    assert (first.status_code, again.status_code) == (200, 200)
    assert again.json() == first.json()
    assert logged(db, key) == 1


def test_a_reused_key_with_another_answer_is_409(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    dto = lesson_item(guest, item.id)
    key = str(uuid.uuid4())
    assert attempt(guest, dto, right_answer(dto, item), idempotency_key=key).status_code == 200
    res = attempt(guest, dto, wrong_answer(dto, item), idempotency_key=key)
    assert res.status_code == 409, res.text
    assert res.json()["error"]["code"] == "idempotency_key_reused"
    items = guest.get("/v1/lessons/sw.u01.l01").json()["items"]
    other = next(d for d in items if d["id"] != item.id)
    res = attempt(guest, other, {"choice": 0}, idempotency_key=key)
    assert res.status_code == 409
    res = attempt(guest, dto, right_answer(dto, item), idempotency_key=key, context="review")
    assert res.status_code == 409
    assert logged(db, key) == 1


def test_keys_are_scoped_to_the_learner(engine: Engine, db: Session) -> None:
    """Two learners can't see or replay each other's attempts, even with the same key."""
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    first, second = new_guest(engine), new_guest(engine)
    key = str(uuid.uuid4())
    dto = lesson_item(first, item.id)
    right = attempt(first, dto, right_answer(dto, item), idempotency_key=key)
    wrong = attempt(second, dto, wrong_answer(dto, item), idempotency_key=key)
    assert (right.status_code, wrong.status_code) == (200, 200)
    assert (right.json()["verdict"], wrong.json()["verdict"]) == ("correct", "incorrect")
    assert logged(db, key) == 2
    owners = db.scalars(
        select(Attempt.guest_id).where(Attempt.idempotency_key == uuid.UUID(key))
    ).all()
    assert len(set(owners)) == 2


def test_without_a_key_every_request_is_logged(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    dto = lesson_item(guest, item.id)
    before = db.scalar(select(func.count()).select_from(Attempt)) or 0
    attempt(guest, dto, right_answer(dto, item))
    attempt(guest, dto, right_answer(dto, item))
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Attempt)) == before + 2


def test_a_key_must_be_a_uuid(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    dto = lesson_item(guest, item.id)
    res = attempt(guest, dto, right_answer(dto, item), idempotency_key="not-a-uuid")
    assert (res.status_code, res.json()["error"]["code"]) == (400, "validation_error")


def test_a_retried_review_answer_reviews_the_cards_once(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    dto = lesson_item(guest, item.id)
    key = str(uuid.uuid4())
    first = attempt(
        guest, dto, right_answer(dto, item), idempotency_key=key, context="review", latency_ms=3000
    )
    assert first.status_code == 200, first.text
    assert first.json()["card_updates"]
    again = attempt(
        guest, dto, right_answer(dto, item), idempotency_key=key, context="review", latency_ms=3000
    )
    assert again.json() == first.json()
    db.expire_all()
    row = db.scalar(select(Attempt).where(Attempt.idempotency_key == uuid.UUID(key)))
    assert row is not None
    logs = db.scalar(
        select(func.count()).select_from(ReviewLog).where(ReviewLog.attempt_id == row.id)
    )
    assert logs == len(first.json()["card_updates"])  # one review per lexeme, not two
    assert logged(db, key) == 1


def test_retried_answers_earn_no_extra_xp(guest: TestClient, db: Session) -> None:
    lesson = guest.get("/v1/lessons/sw.u01.l01").json()
    for dto in lesson["items"]:
        item = db.get(Item, dto["id"])
        assert item is not None
        key = str(uuid.uuid4())
        for _ in range(2):  # the queue retried every answer
            res = attempt(guest, dto, right_answer(dto, item), idempotency_key=key)
            assert res.json()["verdict"] == "correct", res.text
    res = complete(guest, "sw.u01.l01", lesson["lesson_session_id"])
    assert res.status_code == 200, res.text
    assert res.json()["xp"] == 10 + len(lesson["items"]) + 5


def test_a_concurrent_duplicate_is_replayed(
    guest: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two requests with one key racing: the loser hits the unique index and replays the winner."""
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    dto = lesson_item(guest, item.id)
    key = str(uuid.uuid4())
    first = attempt(guest, dto, right_answer(dto, item), idempotency_key=key)
    real = lessons_api._prior_attempt
    calls: list[int] = []

    def miss_first(*args: Any) -> Any:  # the loser's first look happens before the winner commits
        calls.append(1)
        return None if len(calls) == 1 else real(*args)

    monkeypatch.setattr(lessons_api, "_prior_attempt", miss_first)
    again = attempt(guest, dto, right_answer(dto, item), idempotency_key=key)
    assert again.status_code == 200, again.text
    assert again.json() == first.json()
    assert len(calls) == 2
    assert logged(db, key) == 1


def test_the_openapi_schema_documents_the_key(guest: TestClient) -> None:
    schema = guest.get("/openapi.json").json()
    props = schema["components"]["schemas"]["AttemptIn"]["properties"]
    assert props["idempotency_key"]["anyOf"][0] == {"type": "string", "format": "uuid"}
    assert "idempotency_key" not in schema["components"]["schemas"]["AttemptIn"].get("required", [])
