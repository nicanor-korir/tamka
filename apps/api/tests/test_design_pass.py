"""Design pass (owner 2026-11-23): the landing demo item, key phrases and word counts on the path,
the phrase of the day, lexicon examples and the word page. Everything comes from served content
(tests/fixtures/content), never made up."""

from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, delete, func, select
from sqlalchemy.orm import Session

from alembic import command
from tamka.content.load import load_content
from tamka.courses.phrases import daily_index, english_text, target_text
from tamka.models import Attempt, AudioAsset, AudioSource, ExerciseType, Item, Lexeme, TrustStatus
from tamka.storage import InMemoryObjectStore
from tests.dbutil import FIXTURE_CONTENT, alembic_config, scratch_database
from tests.test_lessons_api import make_client, play

STORE = InMemoryObjectStore()


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database("tamka_test_design") as url:
        command.upgrade(alembic_config(url), "head")
        eng = create_engine(url)
        with Session(eng) as db:
            load_content(db, FIXTURE_CONTENT)
            db.commit()
        yield eng
        eng.dispose()


@pytest.fixture
def client(engine: Engine) -> TestClient:
    return make_client(engine, STORE, pending=False)


@pytest.fixture
def guest(client: TestClient) -> TestClient:
    assert client.post("/v1/session/guest").status_code == 200
    client.headers["X-CSRF-Token"] = client.cookies["tamka_csrf"]
    return client


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def _clip(db: Session, **kw: object) -> AudioAsset:
    kw.setdefault("listen_status", "approved")  # P2: only approved synthetic clips are served
    asset = AudioAsset(source=AudioSource.synthetic, sha256="x", **kw)
    db.add(asset)
    db.commit()
    return asset


def _drop_clips(db: Session) -> None:
    db.execute(delete(AudioAsset))
    db.commit()


# ───────────── pure helpers ─────────────


def test_target_and_english_text_per_item_type() -> None:
    cm = ExerciseType.choose_meaning
    assert target_text(cm, {"text": "Chamgei"}, {"options": ["Hello"], "correct": 0}) == "Chamgei"
    assert english_text(cm, {"text": "Chamgei"}, {"options": ["Hello"], "correct": 0}) == "Hello"
    ct = ExerciseType.choose_target
    answer = {"options": ["Saisere", "Chamgei"], "correct": 1}
    assert target_text(ct, {"text_en": "Hello"}, answer) == "Chamgei"
    assert english_text(ct, {"text_en": "Hello"}, answer) == "Hello"
    lt = ExerciseType.listen_type
    assert target_text(lt, {"hint_en": "Thank you"}, {"accepted": ["Asante"]}) == "Asante"
    assert english_text(lt, {"hint_en": "Thank you"}, {"accepted": ["Asante"]}) == "Thank you"
    assert target_text(ExerciseType.match_pairs, {}, {"pairs": [["a", "b"]]}) is None
    assert target_text(ct, {}, {"options": [], "correct": 3}) is None  # malformed: no crash


def test_daily_index_is_stable_per_day_and_moves_on() -> None:
    d = date(2026, 11, 23)
    assert daily_index("sw", d, 11) == daily_index("sw", d, 11)
    picks = {daily_index("sw", date(2026, 11, day), 11) for day in range(1, 31)}
    assert len(picks) > 3  # it rotates
    assert all(0 <= p < 11 for p in picks)


# ───────────── demo item (landing) ─────────────


def test_demo_item_is_a_verified_choose_meaning_with_its_answer_key(
    client: TestClient, db: Session
) -> None:
    before = db.scalar(select(func.count()).select_from(Attempt))
    res = client.get("/v1/demo/item")
    assert res.status_code == 200, res.text
    body = res.json()
    item, lesson = body["item"], body["lesson"]
    assert item["type"] == "choose_meaning" and item["trust"] == "verified"
    row = db.get(Item, item["id"])
    assert row is not None and row.type is ExerciseType.choose_meaning
    # The key points at the authored correct option, after the shuffle.
    assert item["options"][item["correct"]] == row.answer["options"][row.answer["correct"]]
    assert sorted(item["options"]) == sorted(row.answer["options"])
    assert item["text"] == row.prompt["text"]
    assert lesson["id"] == row.lesson_id and lesson["lang_name"]
    # No clips anywhere: the first item in course order (ki is "core" in the fixture).
    assert item["id"] == "ki.u01.l01.i01"
    assert "audio_url" not in item
    # Nothing is written: no session, no attempt.
    assert "tamka_session" not in res.cookies
    assert db.scalar(select(func.count()).select_from(Attempt)) == before


def test_demo_item_prefers_one_with_a_clip_and_takes_a_language(
    client: TestClient, db: Session
) -> None:
    _clip(db, item_id="kln-nandi.u01.l01.i02", storage_key="audio/kln/i02.opus")
    try:
        item = client.get("/v1/demo/item").json()["item"]
        assert item["id"] == "kln-nandi.u01.l01.i02"
        assert item["audio_url"] == STORE.presigned_get_url("audio/kln/i02.opus")
        assert item["audio_source"] == "synthetic"
        sw = client.get("/v1/demo/item", params={"lang": "sw"}).json()
        assert sw["lesson"]["lang"] == "sw" and sw["item"]["id"] == "sw.u01.l01.i01"
    finally:
        _drop_clips(db)
    res = client.get("/v1/demo/item", params={"lang": "sheng"})  # coming soon: nothing
    assert (res.status_code, res.json()["error"]["code"]) == (404, "no_demo_item")


# ───────────── path: key phrases and word counts ─────────────


def test_path_lessons_have_key_phrases_and_units_word_counts(
    client: TestClient, db: Session
) -> None:
    units = client.get("/v1/courses/sw/path").json()["units"]
    first = units[0]
    assert first["word_count"] == 11  # sw.u01: 6 words in lesson 1, 5 in lesson 2
    phrases = [ls["key_phrase"] for ls in first["lessons"]]
    assert phrases[0] == {
        "id": "sw.habari_yako",
        "text": "Habari yako?",
        "gloss_en": "How are you? (lit. your news?)",
        "trust": "verified",
        "audio_url": None,
        "audio_source": None,
    }
    assert phrases[1]["id"] == "sw.unaitwa_nani"
    # A clip of an item that says exactly the phrase plays for it.
    _clip(db, item_id="sw.u01.l01.i01", storage_key="audio/sw/i01.opus")
    try:
        lesson = client.get("/v1/courses/sw/path").json()["units"][0]["lessons"][0]
        assert lesson["key_phrase"]["audio_url"] == STORE.presigned_get_url("audio/sw/i01.opus")
    finally:
        _drop_clips(db)


def test_word_count_leaves_out_unservable_words(client: TestClient, db: Session) -> None:
    lexeme = db.get(Lexeme, "sw.nataka")
    assert lexeme is not None
    lexeme.trust = TrustStatus.pending_review
    db.commit()
    try:
        units = {u["id"]: u for u in client.get("/v1/courses/sw/path").json()["units"]}
        # sw.u02 teaches moja, mbili, tatu, nne, tano and bei gani (nataka's item is pulled).
        assert units["sw.u02"]["word_count"] == 6
    finally:
        lexeme.trust = TrustStatus.verified
        db.commit()


# ───────────── phrase of the day ─────────────


def test_phrase_of_the_day_is_a_taught_verified_word(guest: TestClient, db: Session) -> None:
    guest.post(
        "/v1/enrolments",
        json={
            "lang": "kln-nandi",
            "goal": "family",
            "daily_min": 5,
            "level": "new",
            "timezone": "Pacific/Kiritimati",
        },
    )
    first = guest.get("/v1/courses/kln-nandi/phrase-of-the-day").json()
    again = guest.get("/v1/courses/kln-nandi/phrase-of-the-day").json()
    assert first == again  # deterministic within a day
    assert first["lang"] == "kln-nandi"
    lexeme = db.get(Lexeme, first["phrase"]["id"])
    assert lexeme is not None and lexeme.trust is TrustStatus.verified
    assert first["phrase"]["text"] == lexeme.text
    assert first["phrase"]["gloss_en"] == lexeme.gloss_en
    assert first["lesson_id"].startswith("kln-nandi.u01.")
    anon = TestClient(guest.app).get("/v1/courses/kln-nandi/phrase-of-the-day").json()
    assert anon["date"]  # UTC date without a session (may differ from Kiritimati's)


def test_phrase_of_the_day_errors(client: TestClient) -> None:
    res = client.get("/v1/courses/xx/phrase-of-the-day")
    assert (res.status_code, res.json()["error"]["code"]) == (404, "language_not_found")
    res = client.get("/v1/courses/sheng/phrase-of-the-day")
    assert (res.status_code, res.json()["error"]["code"]) == (404, "no_phrases")


# ───────────── lexicon: examples and the word page ─────────────


def test_lexicon_cards_carry_one_example_from_a_verified_item(client: TestClient) -> None:
    items = client.get("/v1/lexicon", params={"lang": "sw", "limit": 100}).json()["items"]
    by_id = {i["id"]: i for i in items}
    # "Asante sana" (sw.u01.l01.i07) uses the word Asante.
    assert by_id["sw.asante"]["example"] == {
        "item_id": "sw.u01.l01.i07",
        "lesson_id": "sw.u01.l01",
        "text": "Asante sana",
        "gloss_en": "Thank you very much",
    }
    # Habari isn't practised on its own; "Habari yako?" uses it.
    assert by_id["sw.habari"]["example"]["text"] == "Habari yako?"
    # Items that are just the word aren't examples of it.
    assert by_id["sw.habari_yako"]["example"] is None


def test_word_page(client: TestClient) -> None:
    res = client.get("/v1/lexicon/sw.asante")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["word"]["text"] == "Asante" and body["word"]["trust"] == "verified"
    assert [e["text"] for e in body["examples"]] == ["Asante sana"]
    [lesson] = body["lessons"]
    assert lesson == {
        "id": "sw.u01.l01",
        "title": "Saying hello",
        "unit_id": "sw.u01",
        "unit_title": "Greetings",
    }
    assert body["report_item_id"] == "sw.u01.l01.i03"  # the first item practising only Asante
    assert body["memory"] is None  # no session
    assert body["credits"] == []  # seed-kit: no published source to credit


def test_word_page_memory_after_a_lesson(guest: TestClient, db: Session) -> None:
    assert guest.get("/v1/lexicon/sw.asante").json()["memory"] is None  # no card yet
    run = play(guest, db, "sw.u01.l01")
    done = guest.post(
        "/v1/lessons/sw.u01.l01/complete",
        json={"duration_ms": 60_000, "lesson_session_id": run.token},
    )
    assert done.status_code == 200, done.text
    memory = guest.get("/v1/lexicon/sw.asante").json()["memory"]
    assert memory["strength"] in {"strong", "fading", "weak"}
    assert 0 <= memory["retrievability"] <= 1
    assert memory["state"] in {"learning", "review", "relearning"}


def test_word_page_hides_unverified_and_unknown_words(client: TestClient, db: Session) -> None:
    assert client.get("/v1/lexicon/sw.nope").json()["error"]["code"] == "lexeme_not_found"
    lexeme = db.get(Lexeme, "sw.sokoni")
    assert lexeme is not None
    lexeme.trust = TrustStatus.pending_review
    db.commit()
    try:
        res = client.get("/v1/lexicon/sw.sokoni")
        assert (res.status_code, res.json()["error"]["code"]) == (404, "lexeme_not_found")
    finally:
        lexeme.trust = TrustStatus.verified
        db.commit()
