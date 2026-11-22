"""M2-01 contract tests: GET /v1/lessons/{id}, POST /v1/attempts, POST /v1/session/guest.

Runs against a migrated scratch database loaded with the real content/ via the loader.
"""

import json
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.core.db import get_session
from tamka.core.settings import Settings, get_settings
from tamka.grading import fold
from tamka.main import create_app
from tamka.models import (
    Attempt,
    AudioAsset,
    AudioSource,
    ExerciseType,
    Item,
    ItemRevision,
    TrustStatus,
    Verdict,
)
from tamka.storage import InMemoryObjectStore, get_object_store
from tests.dbutil import API_DIR, alembic_config, scratch_database

pytestmark = pytest.mark.usefixtures("require_db")

SECRET = "test-secret-at-least-16"
ITEM_KEYS = {
    "id", "revision", "type", "prompt", "options", "pairs", "audio_url", "audio_source",
    "audio_status", "trust", "lexemes",
}  # fmt: skip


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_lessons") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, API_DIR.parent.parent / "content")
            db.commit()
        yield eng
        eng.dispose()


@pytest.fixture(scope="module")
def store() -> InMemoryObjectStore:
    return InMemoryObjectStore()


def make_client(engine: Engine, store: InMemoryObjectStore, *, pending: bool) -> TestClient:
    app = create_app()

    def session() -> Iterator[Session]:
        with Session(engine, expire_on_commit=False) as db:
            yield db

    settings = Settings(session_secret=SECRET, serve_pending_content=pending, fsrs_fuzzing=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_object_store] = lambda: store
    return TestClient(app)


@pytest.fixture
def client(engine: Engine, store: InMemoryObjectStore) -> TestClient:
    return make_client(engine, store, pending=False)


@pytest.fixture
def guest(client: TestClient) -> TestClient:
    """A client with a guest session and the CSRF header set."""
    res = client.post("/v1/session/guest")
    assert res.status_code == 200
    client.headers["X-CSRF-Token"] = client.cookies["tamka_csrf"]
    return client


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def item_in_db(db: Session, **where: Any) -> Item:
    stmt = select(Item).filter_by(**where).order_by(Item.id)
    row = db.scalars(stmt).first()
    assert row is not None, where
    return row


def attempt(client: TestClient, item: dict[str, Any], answer: dict[str, Any], **kw: Any) -> Any:
    body = {
        "item_id": item["id"],
        "item_revision": item["revision"],
        "context": "lesson",
        "answer": answer,
        "latency_ms": 2300,
        "hints_used": 0,
        "client_ts": "2026-11-22T11:02:00Z",
        **kw,
    }
    return client.post("/v1/attempts", json=body)


def lesson_item(client: TestClient, item_id: str) -> dict[str, Any]:
    lesson_id = item_id.rsplit(".", 1)[0]
    items = client.get(f"/v1/lessons/{lesson_id}").json()["items"]
    found: dict[str, Any] = next(i for i in items if i["id"] == item_id)
    return found


# ───────────── GET /v1/lessons/{id} ─────────────


def test_lesson_contract_shape(client: TestClient) -> None:
    res = client.get("/v1/lessons/sw.u01.l01")
    assert res.status_code == 200
    body = res.json()
    assert set(body) == {"lesson", "items"}
    assert body["lesson"] == {
        "id": "sw.u01.l01",
        "unit_id": "sw.u01",
        "lang": "sw",
        "position": 1,
        "title": body["lesson"]["title"],
        "est_minutes": body["lesson"]["est_minutes"],
    }
    assert body["items"], "the lesson has verified items"
    for item in body["items"]:
        assert set(item) <= ITEM_KEYS
        assert {"id", "revision", "type", "prompt", "trust", "lexemes", "audio_status"} <= set(item)
        assert all(set(lx) == {"id"} for lx in item["lexemes"])


def test_payload_never_contains_answers(client: TestClient) -> None:
    for lesson in ("sw.u01.l01", "ki.u01.l01", "kln-nandi.u01.l02"):
        raw = client.get(f"/v1/lessons/{lesson}").text
        for leaked in ('"correct"', '"accepted"', '"answer"', '"gloss_en"', '"strict_diacritics"'):
            assert leaked not in raw, (lesson, leaked)


def test_items_are_in_lesson_order(client: TestClient, db: Session) -> None:
    ids = [i["id"] for i in client.get("/v1/lessons/ki.u01.l01").json()["items"]]
    expected = db.scalars(
        select(Item.id)
        .where(Item.lesson_id == "ki.u01.l01", Item.trust == TrustStatus.verified)
        .order_by(Item.position)
    ).all()
    assert ids == list(expected)


def test_pending_items_never_served_when_flag_off(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    lessons = db.scalars(text("SELECT id FROM lessons ORDER BY id")).all()
    pending = set(db.scalars(select(Item.id).where(Item.trust != TrustStatus.verified)))
    assert pending, "the seeds include pending items (sw unit 2)"
    off = make_client(engine, store, pending=False)
    on = make_client(engine, store, pending=True)
    served_off = {i["id"] for les in lessons for i in off.get(f"/v1/lessons/{les}").json()["items"]}
    served_on = {i["id"] for les in lessons for i in on.get(f"/v1/lessons/{les}").json()["items"]}
    assert served_off.isdisjoint(pending)
    assert pending <= served_on


def test_rejected_items_never_served(
    engine: Engine, store: InMemoryObjectStore, db: Session
) -> None:
    target = item_in_db(db, lesson_id="sw.u01.l01", position=1)
    db.execute(text("UPDATE items SET trust = 'rejected' WHERE id = :i"), {"i": target.id})
    db.commit()
    try:
        on = make_client(engine, store, pending=True)
        ids = [i["id"] for i in on.get("/v1/lessons/sw.u01.l01").json()["items"]]
        assert target.id not in ids
    finally:
        db.execute(text("UPDATE items SET trust = 'verified' WHERE id = :i"), {"i": target.id})
        db.commit()


def test_choice_options_are_shuffled_deterministically(client: TestClient, db: Session) -> None:
    lesson = client.get("/v1/lessons/sw.u01.l01").json()
    again = client.get("/v1/lessons/sw.u01.l01").json()
    assert lesson == again
    shown_first = []
    for dto in lesson["items"]:
        if dto["type"] in ("choose_meaning", "choose_target"):
            authored = db.get(Item, dto["id"])
            assert authored is not None
            assert sorted(dto["options"]) == sorted(authored.answer["options"])
            shown_first.append(
                dto["options"][0] == authored.answer["options"][authored.answer["correct"]]
            )
    assert not all(shown_first), "correct answer must not always be shown first"


def test_audio_url_is_signed_and_native_preferred(
    client: TestClient, db: Session, store: InMemoryObjectStore
) -> None:
    target = item_in_db(db, lesson_id="ki.u01.l01", type=ExerciseType.choose_meaning)
    db.add_all(
        [
            AudioAsset(item_id=target.id, source=AudioSource.synthetic,
                       storage_key=f"audio/ki/{target.id}/synthetic-aaa.opus", sha256="a"),
            AudioAsset(item_id=target.id, source=AudioSource.native,
                       storage_key=f"audio/ki/{target.id}/native-bbb.opus", sha256="b"),
        ]
    )  # fmt: skip
    db.commit()
    dto = lesson_item(client, target.id)
    assert dto["audio_source"] == "native"
    assert dto["audio_url"] == store.presigned_get_url(f"audio/ki/{target.id}/native-bbb.opus")


def test_unknown_lesson_is_404(client: TestClient) -> None:
    res = client.get("/v1/lessons/sw.u99.l01")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "lesson_not_found"


# ───────────── sessions and CSRF ─────────────


def test_guest_session_sets_cookies_and_is_idempotent(client: TestClient) -> None:
    first = client.post("/v1/session/guest").json()["guest_id"]
    assert client.cookies["tamka_session"] and client.cookies["tamka_csrf"]
    assert client.post("/v1/session/guest").json()["guest_id"] == first


def test_attempt_requires_session(client: TestClient) -> None:
    dto = lesson_item(client, "sw.u01.l01.i01")
    res = attempt(client, dto, {"choice": 0})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "auth_required"


def test_attempt_requires_csrf(guest: TestClient) -> None:
    del guest.headers["X-CSRF-Token"]
    res = attempt(guest, lesson_item(guest, "sw.u01.l01.i01"), {"choice": 0})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "csrf_failed"


def test_tampered_session_cookie_is_rejected(guest: TestClient) -> None:
    guest.cookies.set("tamka_session", guest.cookies["tamka_session"] + "x")
    res = attempt(guest, lesson_item(guest, "sw.u01.l01.i01"), {"choice": 0})
    assert res.status_code == 401


# ───────────── POST /v1/attempts ─────────────


def shown_index(dto: dict[str, Any], item: Item) -> int:
    correct_text = item.answer["options"][item.answer["correct"]]
    return int(dto["options"].index(correct_text))


def test_choice_correct_and_logged(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    dto = lesson_item(guest, item.id)
    res = guest.post(
        "/v1/attempts",
        json={"item_id": item.id, "item_revision": dto["revision"], "context": "lesson",
              "answer": {"choice": shown_index(dto, item)}, "latency_ms": 1800, "hints_used": 0,
              "client_ts": "2026-11-22T11:02:00Z"},
        headers={"X-App-Version": "web-0.1.0"},
    )  # fmt: skip
    assert res.status_code == 200, res.text
    body = res.json()
    assert set(body) == {
        "verdict", "correct_answer", "tip", "diff", "explanation", "lexemes", "xp_delta",
        "card_updates",
    }  # fmt: skip
    assert (body["verdict"], body["xp_delta"], body["tip"]) == ("correct", 1, None)
    assert body["correct_answer"] == item.answer["options"][item.answer["correct"]]
    assert body["lexemes"] and set(body["lexemes"][0]) == {"id", "text", "gloss_en"}
    row = db.scalars(select(Attempt).order_by(Attempt.id.desc())).first()
    assert row is not None
    assert (row.item_id, row.verdict.value, row.latency_ms, row.app_version) == (
        item.id, "correct", 1800, "web-0.1.0",
    )  # fmt: skip
    assert row.guest_id is not None and row.user_id is None
    # M2-03: every field of the event log is recorded
    assert row.answer == {"choice": shown_index(dto, item)}
    assert (row.context, row.item_revision, row.hints_used) == ("lesson", dto["revision"], 0)
    assert row.client_ts is not None and row.client_ts.isoformat() == "2026-11-22T11:02:00+00:00"
    assert row.created_at is not None


def test_choice_incorrect(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    dto = lesson_item(guest, item.id)
    wrong = (shown_index(dto, item) + 1) % len(dto["options"])
    body = attempt(guest, dto, {"choice": wrong}).json()
    assert (body["verdict"], body["xp_delta"]) == ("incorrect", 0)
    assert body["correct_answer"] == item.answer["options"][item.answer["correct"]]


def test_listen_type_almost_with_tilde_tip(guest: TestClient, db: Session) -> None:
    items = db.scalars(
        select(Item).where(Item.type == ExerciseType.listen_type, Item.lesson_id.like("ki.%"))
    ).all()
    item = next(i for i in items if any(c in i.answer["accepted"][0] for c in "ĩũ"))
    expected = item.answer["accepted"][0]
    dto = lesson_item(guest, item.id)
    assert "accepted" not in json.dumps(dto)
    body = attempt(guest, dto, {"text": fold(expected)}).json()
    assert body["verdict"] == "almost"
    assert body["tip"] == f"Mind the tilde: {expected}"
    assert body["diff"] and body["diff"][0]["got"] in "iu"
    assert body["xp_delta"] == 1
    exact = attempt(guest, dto, {"text": expected.lower()}).json()
    assert exact["verdict"] == "correct"


def test_match_pairs(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, type=ExerciseType.match_pairs, lesson_id="kln-nandi.u01.l02")
    dto = lesson_item(guest, item.id)
    left = {t["text"]: t["id"] for t in dto["pairs"]["left"]}
    right = {t["text"]: t["id"] for t in dto["pairs"]["right"]}
    pairs = [[left[a], right[b]] for a, b in item.answer["pairs"]]
    assert attempt(guest, dto, {"pairs": pairs}).json()["verdict"] == "correct"
    swapped = [[pairs[0][0], pairs[1][1]], [pairs[1][0], pairs[0][1]], *pairs[2:]]
    assert attempt(guest, dto, {"pairs": swapped}).json()["verdict"] == "incorrect"
    bad = attempt(guest, dto, {"pairs": [["nope", "nope"]]})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_answer"


def test_answer_shape_must_match_item_type(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    res = attempt(guest, lesson_item(guest, item.id), {"text": "Habari"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "invalid_answer"


def test_body_validation_error(guest: TestClient) -> None:
    res = guest.post("/v1/attempts", json={"item_id": "x", "context": "lesson", "answer": {}})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "validation_error"


def test_pending_item_is_not_found_when_flag_off(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, trust=TrustStatus.pending_review)
    res = attempt(guest, {"id": item.id, "revision": item.revision}, {"choice": 0})
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "item_not_found"


def test_unknown_revision_is_409(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    res = attempt(guest, {"id": item.id, "revision": 99}, {"choice": 0})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "revision_conflict"


def test_old_revision_is_graded_against_its_snapshot(guest: TestClient, db: Session) -> None:
    """A learner who loaded revision 1 is graded on revision 1 even after an edit."""
    item = item_in_db(db, lesson_id="ki.u01.l01", type=ExerciseType.choose_meaning)
    dto = lesson_item(guest, item.id)
    right_index = shown_index(dto, item)
    snap = db.get(ItemRevision, (item.id, 1))
    assert snap is not None
    new_answer = dict(
        item.answer, correct=(item.answer["correct"] + 1) % len(item.answer["options"])
    )
    db.add(
        ItemRevision(
            item_id=item.id,
            revision=2,
            type=item.type,
            prompt=item.prompt,
            answer=new_answer,
            lexeme_ids=snap.lexeme_ids,
            content_hash="test",
        )
    )
    db.execute(
        text("UPDATE items SET revision = 2, answer = CAST(:a AS jsonb) WHERE id = :i"),
        {"a": json.dumps(new_answer), "i": item.id},
    )
    db.commit()
    try:
        assert attempt(guest, dto, {"choice": right_index}).json()["verdict"] == "correct"
    finally:
        db.execute(
            text("UPDATE items SET revision = 1, answer = CAST(:a AS jsonb) WHERE id = :i"),
            {"a": json.dumps(item.answer), "i": item.id},
        )
        db.execute(
            text("DELETE FROM item_revisions WHERE item_id = :i AND revision = 2"), {"i": item.id}
        )
        db.commit()


def test_attempts_count_matches_requests(guest: TestClient, db: Session) -> None:
    before = db.scalar(select(func.count()).select_from(Attempt))
    item = item_in_db(db, lesson_id="sw.u01.l01", type=ExerciseType.choose_meaning)
    dto = lesson_item(guest, item.id)
    for _ in range(3):
        attempt(guest, dto, {"choice": 0})
    assert db.scalar(select(func.count()).select_from(Attempt)) == (before or 0) + 3


# ───────────── POST /v1/lessons/{id}/complete (M2-06) ─────────────


def right_answer(dto: dict[str, Any], item: Item) -> dict[str, Any]:
    if item.type in (ExerciseType.choose_meaning, ExerciseType.choose_target):
        return {"choice": shown_index(dto, item)}
    if item.type is ExerciseType.listen_type:
        return {"text": item.answer["accepted"][0]}
    left = {t["text"]: t["id"] for t in dto["pairs"]["left"]}
    right = {t["text"]: t["id"] for t in dto["pairs"]["right"]}
    return {"pairs": [[left[a], right[b]] for a, b in item.answer["pairs"]]}


def wrong_answer(dto: dict[str, Any], item: Item) -> dict[str, Any]:
    if "choice" in (ans := right_answer(dto, item)):
        return {"choice": (ans["choice"] + 1) % len(dto["options"])}
    if "text" in ans:
        return {"text": "x"}
    p = ans["pairs"]
    return {"pairs": [[p[0][0], p[1][1]], [p[1][0], p[0][1]], *p[2:]]}


def play(
    client: TestClient, db: Session, lesson_id: str, *, wrong_first: int = 0, latency: int = 3000
) -> tuple[list[dict[str, Any]], str]:
    """Answer every item right (the first `wrong_first` items wrong, then right). Returns the
    item DTOs and the started_at timestamp."""
    started_at = db.scalar(text("SELECT clock_timestamp()")).isoformat()
    db.commit()
    dtos = client.get(f"/v1/lessons/{lesson_id}").json()["items"]
    for n, dto in enumerate(dtos):
        item = db.get(Item, dto["id"])
        assert item is not None
        if n < wrong_first:
            attempt(client, dto, wrong_answer(dto, item), latency_ms=latency)
        res = attempt(client, dto, right_answer(dto, item), latency_ms=latency)
        assert res.json()["verdict"] == "correct", (dto["id"], res.json())
    return dtos, started_at


def complete(client: TestClient, lesson_id: str, started_at: str) -> Any:
    return client.post(
        f"/v1/lessons/{lesson_id}/complete",
        json={"duration_ms": 95_000, "started_at": started_at},
    )


def test_complete_perfect_lesson(guest: TestClient, db: Session) -> None:
    dtos, started = play(guest, db, "sw.u01.l01")
    res = complete(guest, "sw.u01.l01", started)
    assert res.status_code == 200, res.text
    body = res.json()
    assert set(body) == {"xp", "accuracy", "duration_ms", "new_words", "streak"}
    assert body["xp"] == 10 + len(dtos) + 5
    assert (body["accuracy"], body["duration_ms"], body["streak"]) == (1.0, 95_000, None)
    lexeme_ids = []
    for dto in dtos:
        for lx in dto["lexemes"]:
            if lx["id"] not in lexeme_ids:
                lexeme_ids.append(lx["id"])
    assert [w["lexeme"]["id"] for w in body["new_words"]] == lexeme_ids
    assert all(set(w["lexeme"]) == {"id", "text", "gloss_en"} for w in body["new_words"])


def test_next_review_dates_come_from_fsrs(guest: TestClient, db: Session) -> None:
    from fsrs import Scheduler

    from tamka.srs.scheduler import Review, rating_for, replay

    _, started = play(guest, db, "ki.u01.l01")
    body = complete(guest, "ki.u01.l01", started).json()
    word = body["new_words"][0]["lexeme"]["id"]
    rows = db.execute(
        text(
            "SELECT a.created_at, a.verdict, i.type, a.latency_ms, a.hints_used FROM attempts a "
            "JOIN items i ON i.id = a.item_id JOIN item_lexemes il ON il.item_id = a.item_id "
            "WHERE il.lexeme_id = :lx AND a.created_at >= :s ORDER BY a.created_at, a.id"
        ),
        {"lx": word, "s": started},
    ).all()
    reviews = [
        Review(r[0], rating_for(Verdict(r[1]), ExerciseType(r[2]), r[3], r[4])) for r in rows
    ]
    expected = replay(Scheduler(desired_retention=0.9, enable_fuzzing=False), reviews).due
    got = body["new_words"][0]["next_review_at"]
    assert datetime.fromisoformat(got) == expected
    assert expected > rows[-1][0]


def test_mistakes_lower_accuracy_and_drop_the_bonus(guest: TestClient, db: Session) -> None:
    dtos, started = play(guest, db, "sw.u01.l01", wrong_first=2)
    body = complete(guest, "sw.u01.l01", started).json()
    n = len(dtos)
    assert body["accuracy"] == round((n - 2) / n, 4)
    assert body["xp"] == 10 + n  # one accepted answer per item, no perfect bonus


def test_complete_is_recorded_once(guest: TestClient, db: Session) -> None:
    _, started = play(guest, db, "kln-nandi.u01.l02")
    first = complete(guest, "kln-nandi.u01.l02", started).json()
    again = complete(guest, "kln-nandi.u01.l02", started).json()
    assert first == again
    count = db.scalar(
        text("SELECT count(*) FROM lesson_completions WHERE lesson_id = 'kln-nandi.u01.l02' "
             "AND completed_at >= :s"),
        {"s": started},
    )  # fmt: skip
    assert count == 1


def test_words_met_before_are_not_new(guest: TestClient, db: Session) -> None:
    _, first_run = play(guest, db, "kln-nandi.u01.l01")
    assert complete(guest, "kln-nandi.u01.l01", first_run).json()["new_words"]
    _, second_run = play(guest, db, "kln-nandi.u01.l01")
    assert complete(guest, "kln-nandi.u01.l01", second_run).json()["new_words"] == []


def test_complete_errors(guest: TestClient, db: Session) -> None:
    now = db.scalar(text("SELECT clock_timestamp()")).isoformat()
    res = complete(guest, "sw.u01.l01", now)
    assert (res.status_code, res.json()["error"]["code"]) == (400, "no_attempts")
    assert complete(guest, "sw.u99.l01", now).json()["error"]["code"] == "lesson_not_found"
    naive = guest.post(
        "/v1/lessons/sw.u01.l01/complete",
        json={"duration_ms": 1, "started_at": "2026-11-22T11:00:00"},
    )
    assert (naive.status_code, naive.json()["error"]["code"]) == (400, "validation_error")
