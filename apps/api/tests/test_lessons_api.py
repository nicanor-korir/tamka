"""M2-01 contract tests: GET /v1/lessons/{id}, POST /v1/attempts, POST /v1/session/guest.

Runs against a migrated scratch database loaded with the real content/ via the loader.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.core.db import get_session
from tamka.core.settings import Settings, get_settings
from tamka.grading import fold
from tamka.lessons.service import RESUME_WINDOW, issue_lesson_session, unfinished_run
from tamka.main import create_app
from tamka.models import (
    Attempt,
    AudioAsset,
    AudioSource,
    ExerciseType,
    Item,
    ItemRevision,
    TrustStatus,
)
from tamka.storage import InMemoryObjectStore, get_object_store
from tamka.voice.transcode import get_transcoder
from tests.dbutil import FIXTURE_CONTENT, alembic_config, scratch_database
from tests.fakes import fake_transcode

pytestmark = pytest.mark.usefixtures("require_db")

SECRET = "test-secret-at-least-16"
ITEM_KEYS = {
    "id", "revision", "type", "prompt", "options", "pairs", "audio_url", "audio_source",
    "audio_status", "trust", "origin", "checked_by", "lexemes",
}  # fmt: skip


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_lessons") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, FIXTURE_CONTENT)
            db.commit()
        yield eng
        eng.dispose()


@pytest.fixture(scope="module")
def store() -> InMemoryObjectStore:
    return InMemoryObjectStore()


def make_client(
    engine: Engine, store: InMemoryObjectStore, *, pending: bool, content_dir: Path | None = None
) -> TestClient:
    """`content_dir`: the content/ tree word review reads topics and source forms from (R-10)."""
    app = create_app()

    def session() -> Iterator[Session]:
        with Session(engine, expire_on_commit=False) as db:
            yield db

    settings = Settings(
        session_secret=SECRET,
        serve_pending_content=pending,
        fsrs_fuzzing=False,
        content_dir=str(content_dir) if content_dir else None,
    )
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_object_store] = lambda: store
    app.dependency_overrides[get_transcoder] = lambda: fake_transcode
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
    assert set(body) == {"lesson", "items", "lesson_session_id"}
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
        assert {
            "id",
            "revision",
            "type",
            "prompt",
            "trust",
            "origin",
            "lexemes",
            "audio_status",
        } <= set(item)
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
    assert lesson["items"] == again["items"]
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
            AudioAsset(item_id=target.id, source=AudioSource.synthetic, listen_status="approved",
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
        "verdict", "correct_answer", "tip", "diff", "explanation", "lexemes", "hints_used",
        "xp_delta", "card_updates",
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


def tiles(dto: dict[str, Any]) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    return (
        {t["text"]: t for t in dto["pairs"]["left"]},
        {t["text"]: t for t in dto["pairs"]["right"]},
    )


def test_pair_keys_match_within_a_pair_only(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, type=ExerciseType.match_pairs, lesson_id="kln-nandi.u01.l02")
    left, right = tiles(lesson_item(guest, item.id))
    for a, b in item.answer["pairs"]:
        assert left[a]["key"] == right[b]["key"]
    keys = [left[a]["key"] for a, _ in item.answer["pairs"]]
    assert len(set(keys)) == len(keys)


def test_match_pairs_tap_log(guest: TestClient, db: Session) -> None:
    item = item_in_db(db, type=ExerciseType.match_pairs, lesson_id="kln-nandi.u01.l02")
    dto = lesson_item(guest, item.id)
    left, right = tiles(dto)
    (a0, b0), (a1, b1), *_ = item.answer["pairs"]
    good = [[left[a]["id"], right[b]["id"]] for a, b in item.answer["pairs"]]
    clean = attempt(guest, dto, {"taps": good}).json()
    assert (clean["verdict"], clean["hints_used"]) == ("correct", 0)

    # Two wrong taps first: still correct in the end, and the server counts the hints itself.
    wrong_then_right = [[left[a0]["id"], right[b1]["id"]], [left[a1]["id"], right[b0]["id"]], *good]
    body = attempt(guest, dto, {"taps": wrong_then_right}, hints_used=0).json()
    assert (body["verdict"], body["hints_used"]) == ("correct", 2)
    row = db.scalars(select(Attempt).order_by(Attempt.id.desc())).first()
    assert row is not None and row.hints_used == 2  # logged with the server's count

    bad = attempt(guest, dto, {"taps": [["nope", "nope"]]})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_answer"


def test_tampered_tap_log_claiming_all_correct_is_incorrect(guest: TestClient, db: Session) -> None:
    """A client that marks every tap as right can't change the server's verdict."""
    item = item_in_db(db, type=ExerciseType.match_pairs, lesson_id="kln-nandi.u01.l02")
    dto = lesson_item(guest, item.id)
    left, right = tiles(dto)
    pairs = item.answer["pairs"]
    # Every left tile tapped with the *next* pair's right tile: no real match, zero hints claimed.
    shifted = [
        [left[pairs[i][0]]["id"], right[pairs[(i + 1) % len(pairs)][1]]["id"]]
        for i in range(len(pairs))
    ]
    body = attempt(guest, dto, {"taps": shifted}, hints_used=0).json()
    assert body["verdict"] == "incorrect"
    assert body["hints_used"] == len(pairs)
    # The same matched pair repeated n times doesn't count as n matches.
    first = [left[pairs[0][0]]["id"], right[pairs[0][1]]["id"]]
    assert attempt(guest, dto, {"taps": [first] * len(pairs)}).json()["verdict"] == "incorrect"
    # A verdict or other extra field in the answer is refused outright.
    forged = attempt(guest, dto, {"taps": shifted, "verdict": "correct"})
    assert forged.status_code == 400
    # The old {pairs} shape is gone.
    assert attempt(guest, dto, {"pairs": shifted}).status_code == 400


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
    left, right = tiles(dto)
    return {"taps": [[left[a]["id"], right[b]["id"]] for a, b in item.answer["pairs"]]}


def wrong_answer(dto: dict[str, Any], item: Item) -> dict[str, Any]:
    if "choice" in (ans := right_answer(dto, item)):
        return {"choice": (ans["choice"] + 1) % len(dto["options"])}
    if "text" in ans:
        return {"text": "x"}
    t = ans["taps"]
    return {"taps": [[t[0][0], t[1][1]], [t[1][0], t[0][1]]]}


@dataclass
class Run:
    dtos: list[dict[str, Any]]
    token: str  # lesson_session_id from GET /lessons/{id}
    started: str  # DB clock just before the run, for SQL filters in tests


def play(
    client: TestClient, db: Session, lesson_id: str, *, wrong_first: int = 0, latency: int = 3000
) -> Run:
    """Answer every item right (the first `wrong_first` items wrong first, then right)."""
    started = db.scalar(text("SELECT clock_timestamp()")).isoformat()
    db.commit()
    lesson = client.get(f"/v1/lessons/{lesson_id}").json()
    for n, dto in enumerate(lesson["items"]):
        item = db.get(Item, dto["id"])
        assert item is not None
        if n < wrong_first:
            attempt(client, dto, wrong_answer(dto, item), latency_ms=latency)
        res = attempt(client, dto, right_answer(dto, item), latency_ms=latency)
        assert res.json()["verdict"] == "correct", (dto["id"], res.json())
    return Run(lesson["items"], lesson["lesson_session_id"], started)


def complete(client: TestClient, lesson_id: str, token: str) -> Any:
    return client.post(
        f"/v1/lessons/{lesson_id}/complete",
        json={"duration_ms": 95_000, "lesson_session_id": token},
    )


def test_complete_perfect_lesson(guest: TestClient, db: Session) -> None:
    run = play(guest, db, "sw.u01.l01")
    res = complete(guest, "sw.u01.l01", run.token)
    assert res.status_code == 200, res.text
    body = res.json()
    assert set(body) == {"xp", "accuracy", "duration_ms", "new_words", "streak"}
    assert body["xp"] == 10 + len(run.dtos) + 5
    assert (body["accuracy"], body["duration_ms"], body["streak"]) == (1.0, 95_000, None)
    lexeme_ids = []
    for dto in run.dtos:
        for lx in dto["lexemes"]:
            if lx["id"] not in lexeme_ids:
                lexeme_ids.append(lx["id"])
    assert [w["lexeme"]["id"] for w in body["new_words"]] == lexeme_ids
    assert all(set(w["lexeme"]) == {"id", "text", "gloss_en"} for w in body["new_words"])


def test_next_review_dates_come_from_fsrs(guest: TestClient, db: Session) -> None:
    """New words report the due date of the learner's stored FSRS card (M4-01), which a later
    review then uses."""
    run = play(guest, db, "ki.u01.l01")
    body = complete(guest, "ki.u01.l01", run.token).json()
    me = guest.get("/v1/me").json()["id"]
    for word in body["new_words"]:
        due = db.scalar(
            text("SELECT due FROM cards WHERE guest_id = :g AND lexeme_id = :lx"),
            {"g": me, "lx": word["lexeme"]["id"]},
        )
        assert due is not None
        assert datetime.fromisoformat(word["next_review_at"]) == due
        assert due > datetime.fromisoformat(run.started)


def test_mistakes_lower_accuracy_and_drop_the_bonus(guest: TestClient, db: Session) -> None:
    run = play(guest, db, "sw.u01.l01", wrong_first=2)
    body = complete(guest, "sw.u01.l01", run.token).json()
    n = len(run.dtos)
    assert body["accuracy"] == round((n - 2) / n, 4)
    assert body["xp"] == 10 + n  # one accepted answer per item, no perfect bonus


def test_complete_is_recorded_once(guest: TestClient, db: Session) -> None:
    run = play(guest, db, "kln-nandi.u01.l02")
    first = complete(guest, "kln-nandi.u01.l02", run.token).json()
    again = complete(guest, "kln-nandi.u01.l02", run.token).json()
    assert first == again
    count = db.scalar(
        text(
            "SELECT count(*) FROM lesson_completions WHERE lesson_id = 'kln-nandi.u01.l02' "
            "AND completed_at >= :s"
        ),
        {"s": run.started},
    )
    assert count == 1


def test_words_met_before_are_not_new(guest: TestClient, db: Session) -> None:
    first = play(guest, db, "kln-nandi.u01.l01")
    assert complete(guest, "kln-nandi.u01.l01", first.token).json()["new_words"]
    second = play(guest, db, "kln-nandi.u01.l01")
    assert complete(guest, "kln-nandi.u01.l01", second.token).json()["new_words"] == []


def test_lesson_session_uses_the_server_clock_with_30s_slack(
    guest: TestClient, db: Session
) -> None:
    """The browser's clock plays no part. The server's own start time gets 30 s of slack for
    API vs database clock differences; beyond that, attempts aren't counted."""
    run = play(guest, db, "sw.u01.l01")
    last = db.scalar(text("SELECT max(created_at) FROM attempts"))
    assert last is not None
    within = issue_lesson_session(SECRET, "sw.u01.l01", last + timedelta(seconds=20))
    assert complete(guest, "sw.u01.l01", within).status_code == 200
    beyond = issue_lesson_session(SECRET, "sw.u01.l01", last + timedelta(seconds=60))
    res = complete(guest, "sw.u01.l01", beyond)
    assert (res.status_code, res.json()["error"]["code"]) == (400, "no_attempts")
    assert run.token  # the real token from GET is accepted too (other tests)


def test_complete_errors(guest: TestClient, db: Session) -> None:
    fresh = guest.get("/v1/lessons/sw.u01.l01").json()["lesson_session_id"]
    res = complete(guest, "sw.u01.l01", fresh)
    assert (res.status_code, res.json()["error"]["code"]) == (400, "no_attempts")
    assert complete(guest, "sw.u99.l01", fresh).json()["error"]["code"] == "lesson_not_found"
    other = complete(guest, "sw.u01.l02", fresh)
    assert (other.status_code, other.json()["error"]["code"]) == (400, "invalid_lesson_session")
    tampered = complete(guest, "sw.u01.l01", fresh[:-2] + "xx")
    assert tampered.json()["error"]["code"] == "invalid_lesson_session"
    forged = issue_lesson_session("not-the-server-secret!!", "sw.u01.l01")
    assert complete(guest, "sw.u01.l01", forged).json()["error"]["code"] == "invalid_lesson_session"
    missing = guest.post("/v1/lessons/sw.u01.l01/complete", json={"duration_ms": 1})
    assert (missing.status_code, missing.json()["error"]["code"]) == (400, "validation_error")


def learn(client: TestClient, db: Session, lesson_id: str, **kw: Any) -> Any:
    """Play a lesson and complete it: cards are written at completion (owner decision
    2026-11-23)."""
    run = play(client, db, lesson_id, **kw)
    res = complete(client, lesson_id, run.token)
    assert res.status_code == 200, res.text
    return res.json()


# ───────────── resuming an unfinished lesson (owner decision 2026-11-23) ─────────────


def count_cards(db: Session, guest_id: str) -> int:
    n = db.scalar(text("SELECT count(*) FROM cards WHERE guest_id = :g"), {"g": guest_id})
    db.commit()
    return int(n or 0)


def test_leaving_after_4_of_7_creates_no_due_cards_and_resuming_continues_at_item_5(
    guest: TestClient, db: Session
) -> None:
    lesson_id = "kln-nandi.u01.l01"
    me = guest.get("/v1/me").json()["id"]
    first = guest.get(f"/v1/lessons/{lesson_id}").json()
    assert "resume" not in first and len(first["items"]) == 7
    for dto in first["items"][:4]:
        item = db.get(Item, dto["id"])
        assert item is not None
        res = attempt(guest, dto, right_answer(dto, item)).json()
        assert res["verdict"] == "correct" and res["card_updates"] == []

    # The learner leaves: their answers are logged, but no cards exist and nothing is due.
    assert count_cards(db, me) == 0
    summary = guest.get("/v1/reviews/summary", params={"lang": "kln-nandi"}).json()
    assert (summary["due_now"], summary["words"]) == (0, [])
    assert guest.get("/v1/courses/kln-nandi/path").json()["stats"]["reviews_due"] == 0

    # Reopening continues at item 5, with the run's original start time.
    again = guest.get(f"/v1/lessons/{lesson_id}").json()
    done = [d["id"] for d in first["items"][:4]]
    assert again["resume"] == {"done_item_ids": done}
    remaining = [d for d in again["items"] if d["id"] not in done]
    assert remaining[0]["id"] == first["items"][4]["id"] and len(remaining) == 3

    for dto in remaining:
        item = db.get(Item, dto["id"])
        assert item is not None
        attempt(guest, dto, right_answer(dto, item))
    res = complete(guest, lesson_id, again["lesson_session_id"])
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["accuracy"], body["xp"]) == (1.0, 10 + 7 + 5)  # the whole lesson counts
    lexemes = {lx["id"] for d in first["items"] for lx in d["lexemes"]}
    assert count_cards(db, me) == len(lexemes)
    # Completed: the next visit is a fresh run.
    assert "resume" not in guest.get(f"/v1/lessons/{lesson_id}").json()


def test_resume_counts_items_missed_twice_as_done_and_ignores_old_runs(
    guest: TestClient, db: Session
) -> None:
    lesson_id = "sw.u01.l02"
    dtos = guest.get(f"/v1/lessons/{lesson_id}").json()["items"]
    one, two = db.get(Item, dtos[0]["id"]), db.get(Item, dtos[1]["id"])
    assert one is not None and two is not None
    attempt(guest, dtos[0], wrong_answer(dtos[0], one))  # missed once: re-queued, not done
    attempt(guest, dtos[1], wrong_answer(dtos[1], two))
    attempt(guest, dtos[1], wrong_answer(dtos[1], two))  # missed twice: done, as in the player
    resume = guest.get(f"/v1/lessons/{lesson_id}").json()["resume"]
    assert resume == {"done_item_ids": [dtos[1]["id"]]}

    # A run left more than 24 h ago isn't resumed (and its answers never became cards).
    me = guest.get("/v1/me").json()["id"]
    later = datetime.now(UTC) + RESUME_WINDOW + timedelta(hours=1)
    assert unfinished_run(db, "guest_id", UUID(me), lesson_id, later) is None
    assert unfinished_run(db, "guest_id", UUID(me), lesson_id, datetime.now(UTC)) is not None


def test_without_a_session_there_is_nothing_to_resume(client: TestClient) -> None:
    assert "resume" not in client.get("/v1/lessons/sw.u01.l01").json()


def test_offline_answer_key_only_when_asked_and_matches_server_grading(
    guest: TestClient, db: Session
) -> None:
    """M7-02: ?offline=1 adds a provisional-grading key; the server still re-grades (rule 8)."""
    plain = guest.get("/v1/lessons/sw.u01.l01").json()["items"]
    assert not any("answer_key" in i for i in plain)
    items = guest.get("/v1/lessons/sw.u01.l01", params={"offline": 1}).json()["items"]
    by_type = {i["type"]: i for i in items}
    choice = by_type["choose_meaning"]
    row = db.get(Item, choice["id"])
    assert row is not None
    assert choice["answer_key"] == {"correct": shown_index(choice, row)}
    # The key's index is the right answer as shown: the server agrees.
    res = attempt(guest, choice, {"choice": choice["answer_key"]["correct"]})
    assert res.json()["verdict"] == "correct"
    typed = by_type["listen_type"]
    trow = db.get(Item, typed["id"])
    assert trow is not None
    assert typed["answer_key"] == {"accepted": trow.answer["accepted"], "strict": False}
    # A client that grades itself "correct" from the key doesn't decide anything: a wrong text is
    # still wrong on the server.
    assert attempt(guest, typed, {"text": "nothing like it"}).json()["verdict"] == "incorrect"
    assert "answer_key" not in by_type["match_pairs"]  # tiles carry pair keys already
