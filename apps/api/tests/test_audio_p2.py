"""P2 audio: word recordings, the "Needs audio" queue, listen checks of synthetic drafts, Opus.

Owner direction 2026-11-23 (P2) and decisions 2026-11-24: reviewers record words as well as items
(a word's clip plays for items that say exactly the word); verified words and items without
native audio are listed Nandi first; a synthetic draft (Kakara, Nandi) is never served until a
Nandi reviewer says it sounds right; Kiswahili is native-only; uploads are stored as Ogg Opus.
The transcoder is faked here (tests/fakes.py); tests/test_transcode.py runs the real ffmpeg.
"""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tamka.admin.__main__ import transcode_clips
from tamka.models import (
    AudioAsset,
    AudioRating,
    AudioSource,
    Item,
    User,
    VoiceConsent,
    VoiceEvent,
)
from tamka.storage import InMemoryObjectStore
from tamka.voice.api import recording_limiter
from tamka.voice.transcode import OpusClip, TranscodeError, get_transcoder
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.fakes import fake_transcode
from tests.test_lessons_api import lesson_item, make_client
from tests.test_voice import (
    CONSENT,
    OPUS,
    PENDING_AUDIO,
    VERIFIED_AUDIO,
    WEBM,
    as_user,
    events,
    task_for,
    upload,
)

pytestmark = pytest.mark.usefixtures("require_db")

NANDI_WORD = "kln-nandi.chamgei"
NANDI_ITEM = "kln-nandi.u01.l01.i01"  # choose_meaning "Chamgei": says exactly the word
SAISERE_WORD, SAISERE_ITEM = "kln-nandi.saisere", "kln-nandi.u01.l01.i03"
KAKARA = "Kakara (KalenjinAI), synthetic"


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_audio_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_audio", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


@pytest.fixture
def store() -> InMemoryObjectStore:
    return InMemoryObjectStore()


@pytest.fixture(autouse=True)
def _limits() -> None:
    recording_limiter.reset()


def upload_word(c: TestClient, lexeme_id: str, data: bytes = WEBM) -> Any:
    return c.post(
        f"/v1/reviewer/lexemes/{lexeme_id}/recording",
        content=data,
        headers={"Content-Type": "audio/webm"},
    )


def add_draft(
    db: Session,
    *,
    lexeme_id: str | None = None,
    item_id: str | None = None,
    status: str = "pending",
    lang: str = "kln-nandi",
) -> AudioAsset:
    """A synthetic draft as `tamka_ml.tts.kakara` registers it (pinned to revision 1)."""
    target = lexeme_id or item_id
    sha = uuid.uuid4().hex + uuid.uuid4().hex
    asset = AudioAsset(
        lexeme_id=lexeme_id,
        item_id=item_id,
        source=AudioSource.synthetic,
        storage_key=f"audio/{lang}/{target}/synthetic-{sha[:12]}.opus",
        sha256=sha,
        speaker=KAKARA,
        listen_status=status,
        lexeme_revision=1 if lexeme_id else None,
        item_revision=1 if item_id else None,
    )
    db.add(asset)
    db.commit()
    return asset


def word_audio(c: TestClient, lexeme_id: str) -> tuple[str | None, str | None]:
    word = c.get(f"/v1/lexicon/{lexeme_id}").json()["word"]
    return word.get("audio_source"), word.get("audio_url")


def needs(c: TestClient, **params: str) -> Any:
    return c.get("/v1/reviewer/needs-audio", params=params).json()


def lang_counts(page: Any, lang: str) -> dict[str, Any]:
    found: dict[str, Any] = next(x for x in page["languages"] if x["lang"] == lang)
    return found


def test_a_word_recording_plays_for_items_that_say_the_word(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r = as_user(engine, db, store, "nandi@example.com", "kln-nandi")
    sw = as_user(engine, db, store, "sw@example.com", "sw")
    learner = make_client(engine, store, pending=False)
    assert "audio_url" not in lesson_item(learner, NANDI_ITEM)
    r.post("/v1/reviewer/voice-consent", json=CONSENT)
    sw.post("/v1/reviewer/voice-consent", json=CONSENT)
    assert upload_word(sw, NANDI_WORD).json()["error"]["code"] == "language_not_assigned"

    res = upload_word(r, NANDI_WORD)
    assert res.status_code == 201, res.text
    rec = res.json()
    assert (rec["lexeme_id"], rec["item_id"], rec["lexeme_revision"], rec["content_type"]) == (
        NANDI_WORD, None, 1, OPUS,
    )  # fmt: skip
    (key,) = store.objects
    assert key.startswith(f"audio/kln-nandi/{NANDI_WORD}/native-") and key.endswith(".opus")

    # Learners hear it on the word page and in the item that says exactly the word.
    assert word_audio(learner, NANDI_WORD) == ("native", rec["url"])
    served = lesson_item(learner, NANDI_ITEM)
    assert (served["audio_source"], served["audio_url"]) == ("native", rec["url"])
    db.expire_all()
    item = db.get(Item, NANDI_ITEM)
    assert item is not None and item.audio_status == "ready"
    voice = r.get(f"/v1/reviewer/lexemes/{NANDI_WORD}/voice").json()
    assert voice["recording"]["id"] == rec["id"] and voice["covers"] >= 1
    assert voice["served"]["source"] == "native"
    logged = db.scalars(select(VoiceEvent).where(VoiceEvent.kind == "recording_uploaded")).one()
    assert (logged.lexeme_id, logged.item_id) == (NANDI_WORD, None)

    assert r.delete(f"/v1/reviewer/recordings/{rec['id']}").status_code == 204
    assert "audio_url" not in lesson_item(learner, NANDI_ITEM)
    db.expire_all()
    item = db.get(Item, NANDI_ITEM)
    assert item is not None and item.audio_status == "missing"
    assert events(db)[-1] == "recording_deleted"


def test_a_word_clip_after_a_word_correction_waits_for_a_confirmation(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r1 = as_user(engine, db, store, "r1@example.com", "sw")
    r2 = as_user(engine, db, store, "r2@example.com", "sw")
    r1.post("/v1/reviewer/voice-consent", json=CONSENT)
    made = r1.post(
        "/v1/reviewer/lexemes", json={"lang": "sw", "text": "[placeholder]", "gloss_en": "a test"}
    ).json()
    task = made["task_id"]
    # A word task's recorder records the word (P2).
    rec = upload(r1, task).json()
    assert (rec["lexeme_id"], rec["lexeme_revision"], rec["stale"]) == (made["lexeme_id"], 1, False)
    detail = r1.get(f"/v1/reviewer/tasks/{task}").json()
    assert detail["voice"]["target"] == "lexeme"
    assert detail["voice"]["recording"]["id"] == rec["id"]

    edit = {"decision": "edit", "correction": {"gloss_en": "a test, corrected"}}
    res = r2.post(f"/v1/reviewer/tasks/{task}/decision", json=edit)
    assert res.status_code == 200, res.text
    mine = r1.get(f"/v1/reviewer/tasks/{task}").json()["voice"]["recording"]
    assert (mine["stale"], mine["lexeme_revision"]) == (True, 1)
    res = r1.post(f"/v1/reviewer/recordings/{rec['id']}/confirm")
    assert res.status_code == 200, res.text
    assert (res.json()["stale"], res.json()["lexeme_revision"]) == (False, 2)
    assert events(db)[-1] == "recording_confirmed"


def test_needs_audio_lists_nandi_first_with_counts(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r = as_user(engine, db, store, "both@example.com", "sw", "kln-nandi")
    page = needs(r)
    assert [x["lang"] for x in page["languages"]] == ["kln-nandi", "sw"]
    nandi = lang_counts(page, "kln-nandi")
    assert nandi["words"] == 5 and nandi["words_native"] == 0
    assert nandi["items"] >= 5 and nandi["items_native"] == 0
    nandi_targets = [t for t in page["targets"] if t["lang"] == "kln-nandi"]
    assert page["targets"][: len(nandi_targets)] == nandi_targets  # Nandi first
    # Every Nandi item says exactly one of its words, so recording the words covers them.
    assert {t["kind"] for t in nandi_targets} == {"lexeme"}
    first = nandi_targets[0]
    assert (first["id"], first["text"], first["gloss_en"]) == (NANDI_WORD, "Chamgei", "hello")
    assert first["covers"] >= 1 and first["served"] is None and first["listen"] is None
    assert needs(r, kind="item", lang="kln-nandi")["targets"] == []

    r.post("/v1/reviewer/voice-consent", json=CONSENT)
    upload_word(r, NANDI_WORD)
    after = needs(r, lang="kln-nandi")
    nandi = lang_counts(after, "kln-nandi")
    assert nandi["words_native"] == 1 and nandi["items_native"] >= 1
    assert NANDI_WORD not in {t["id"] for t in after["targets"]}
    ki_only = as_user(engine, db, store, "ki@example.com", "ki")
    assert ki_only.get("/v1/reviewer/needs-audio?lang=kln-nandi").status_code == 403


def test_a_synthetic_draft_needs_a_listen_check_before_learners_hear_it(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    draft = add_draft(db, lexeme_id=SAISERE_WORD)
    learner = make_client(engine, store, pending=False)
    assert word_audio(learner, SAISERE_WORD) == (None, None)
    assert "audio_url" not in lesson_item(learner, SAISERE_ITEM)

    r1 = as_user(engine, db, store, "n1@example.com", "kln-nandi")
    r2 = as_user(engine, db, store, "n2@example.com", "kln-nandi")
    sw = as_user(engine, db, store, "sw@example.com", "sw")
    page = needs(r1, lang="kln-nandi")
    entry = next(t for t in page["targets"] if t["id"] == SAISERE_WORD)
    assert (entry["listen"], entry["served"]) == ("pending", None)
    assert lang_counts(page, "kln-nandi")["drafts_to_check"] == 1
    listen = r1.get(f"/v1/reviewer/lexemes/{SAISERE_WORD}/voice").json()["listen"]
    assert (listen["id"], listen["status"], listen["speaker"]) == (str(draft.id), "pending", KAKARA)

    url = f"/v1/reviewer/clips/{draft.id}/listen"
    res = sw.post(url, json={"verdict": "sounds_right"})
    assert (res.status_code, res.json()["error"]["code"]) == (403, "language_not_assigned")
    assert r1.post(url, json={"verdict": "maybe"}).status_code in (400, 422)
    res = r1.post(url, json={"verdict": "sounds_right"})
    assert res.status_code == 200, res.text
    assert (res.json()["status"], res.json()["sounds_right"]) == ("approved", 1)

    # Approved: learners hear it (labelled synthetic), on the word page and in its item.
    assert word_audio(learner, SAISERE_WORD)[0] == "synthetic"
    assert lesson_item(learner, SAISERE_ITEM)["audio_source"] == "synthetic"
    entry = next(t for t in needs(r1)["targets"] if t["id"] == SAISERE_WORD)
    assert (entry["listen"], entry["served"]) == ("approved", "synthetic")  # still no native

    res = r2.post(url, json={"verdict": "doesnt_sound_right", "note": "  too   fast "})
    assert (res.json()["status"], res.json()["doesnt_sound_right"]) == ("rejected", 1)
    assert word_audio(learner, SAISERE_WORD) == (None, None)
    assert "audio_url" not in lesson_item(learner, SAISERE_ITEM)
    res = r1.post(url, json={"verdict": "sounds_right"})
    assert (res.status_code, res.json()["error"]["code"]) == (409, "clip_rejected")

    db.expire_all()
    ratings = db.scalars(select(AudioRating).order_by(AudioRating.id)).all()
    assert [(x.verdict, x.note, x.lang, x.lexeme_id, x.speaker, x.text) for x in ratings] == [
        ("sounds_right", None, "kln-nandi", SAISERE_WORD, KAKARA, "Saisere"),
        ("doesnt_sound_right", "too fast", "kln-nandi", SAISERE_WORD, KAKARA, "Saisere"),
    ]
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
        conn.execute(text("UPDATE audio_ratings SET verdict = 'sounds_right'"))

    # Kiswahili is native-only (owner, 2026-11-24): no listen checks there.
    sw_draft = add_draft(db, item_id=VERIFIED_AUDIO, lang="sw")
    res = sw.post(f"/v1/reviewer/clips/{sw_draft.id}/listen", json={"verdict": "sounds_right"})
    assert (res.status_code, res.json()["error"]["code"]) == (400, "listen_check_unavailable")
    assert "audio_url" not in lesson_item(learner, VERIFIED_AUDIO)


def test_the_landing_sample_plays_only_clips_learners_may_hear(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    """The landing hero (design pass) prefers a sample with a clip: an approved synthetic or a
    native one, never a draft nobody has listened to."""
    visitor = make_client(engine, store, pending=False)

    def sample() -> dict[str, Any]:
        res = visitor.get("/v1/demo/item", params={"lang": "kln-nandi"})
        found: dict[str, Any] = res.json()["item"]
        return found

    assert "audio_url" not in sample()
    draft = add_draft(db, lexeme_id=SAISERE_WORD)
    assert "audio_url" not in sample()  # pending: never played

    r = as_user(engine, db, store, "nandi@example.com", "kln-nandi")
    r.post(f"/v1/reviewer/clips/{draft.id}/listen", json={"verdict": "sounds_right"})
    item = sample()
    assert (item["id"], item["audio_source"]) == (SAISERE_ITEM, "synthetic")
    assert item["audio_url"] == store.presigned_get_url(draft.storage_key)

    r.post("/v1/reviewer/voice-consent", json=CONSENT)
    rec = upload_word(r, NANDI_WORD).json()
    item = sample()  # a native clip now: the first item in course order with a clip
    assert (item["id"], item["audio_source"], item["audio_url"]) == (
        NANDI_ITEM,
        "native",
        rec["url"],
    )


def test_native_beats_an_approved_synthetic_clip(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    synthetic = add_draft(db, lexeme_id=NANDI_WORD, status="approved")
    learner = make_client(engine, store, pending=False)
    assert lesson_item(learner, NANDI_ITEM)["audio_source"] == "synthetic"
    r = as_user(engine, db, store, "nandi@example.com", "kln-nandi")
    r.post("/v1/reviewer/voice-consent", json=CONSENT)
    rec = upload_word(r, NANDI_WORD).json()
    assert word_audio(learner, NANDI_WORD) == ("native", rec["url"])
    assert lesson_item(learner, NANDI_ITEM)["audio_source"] == "native"
    r.delete(f"/v1/reviewer/recordings/{rec['id']}")
    assert word_audio(learner, NANDI_WORD) == (
        "synthetic", store.presigned_get_url(synthetic.storage_key),
    )  # fmt: skip


@pytest.mark.parametrize(
    ("code", "status"),
    [("recording_too_long", 413), ("invalid_audio", 400), ("transcoder_busy", 503)],
)
def test_transcoder_errors_store_nothing(
    engine: Engine, db: Session, store: InMemoryObjectStore, code: str, status: int
) -> None:
    r = as_user(engine, db, store, "r@example.com", "sw")
    r.post("/v1/reviewer/voice-consent", json=CONSENT)

    def failing(data: bytes, container: str) -> OpusClip:
        raise TranscodeError(code, "no")

    app: Any = r.app
    app.dependency_overrides[get_transcoder] = lambda: failing
    res = upload(r, task_for(db, PENDING_AUDIO))
    assert (res.status_code, res.json()["error"]["code"]) == (status, code)
    assert store.objects == {}
    assert events(db) == ["consent_given"]


def test_admin_transcodes_old_browser_recordings_in_place(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r = as_user(engine, db, store, "r@example.com", "sw")
    r.post("/v1/reviewer/voice-consent", json=CONSENT)
    user = db.scalar(select(User).where(User.email == "r@example.com"))
    consent = db.scalars(select(VoiceConsent)).one()
    assert user is not None
    old = f"audio/sw/{VERIFIED_AUDIO}/native-{'a' * 12}.webm"
    store.put(old, WEBM, content_type="audio/webm")
    asset = AudioAsset(
        item_id=VERIFIED_AUDIO,
        source=AudioSource.native,
        storage_key=old,
        sha256="a" * 64,
        recorded_by=user.id,
        consent_id=consent.id,
        item_revision=1,
    )
    db.add(asset)
    db.commit()
    asset_id = asset.id

    assert transcode_clips(db, store, fake_transcode, dry_run=True)[0].startswith("would ")
    assert list(store.objects) == [old]
    lines = transcode_clips(db, store, fake_transcode)
    assert len(lines) == 1 and lines[0].startswith("transcoded "), lines
    db.expire_all()
    fresh = db.get(AudioAsset, asset_id)
    assert fresh is not None and fresh.storage_key.endswith(".opus")
    assert list(store.objects) == [fresh.storage_key]  # the old object is gone
    assert store.objects[fresh.storage_key].content_type == OPUS
    assert fresh.sha256 == fake_transcode(WEBM, "audio/webm").sha256
    learner = make_client(engine, store, pending=False)
    assert lesson_item(learner, VERIFIED_AUDIO)["audio_url"] == store.presigned_get_url(
        fresh.storage_key
    )
    assert transcode_clips(db, store, fake_transcode) == []
