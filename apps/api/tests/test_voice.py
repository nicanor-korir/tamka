"""M7-08: reviewer audio recording.

No upload without a recorded consent; a reviewer can upload, replace and delete their recording;
learners hear the native clip instead of TTS while it exists; consent, uploads and deletions are
logged. The "audio" bytes are just container headers plus padding (the API never decodes them).
"""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tamka.admin.__main__ import grant
from tamka.auth.session import Learner, encode_session
from tamka.core.settings import Settings
from tamka.models import (
    AudioAsset,
    AudioSource,
    Item,
    TaskKind,
    User,
    VoiceConsent,
    VoiceEvent,
)
from tamka.storage import InMemoryObjectStore
from tamka.trust.service import ensure_task, open_task, revise_item
from tamka.voice.api import recording_limiter
from tamka.voice.service import MAX_RECORDING_BYTES, VoiceError, check_audio, sniff
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.fakes import fake_transcode
from tests.test_lessons_api import SECRET, lesson_item, make_client

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 200
OGG = b"OggS" + b"\x00" * 200
MP4 = b"\x00\x00\x00\x20ftypM4A " + b"\x00" * 200

PENDING_AUDIO = "sw.u02.l01.i01"  # pending choose_meaning with audio: the loader opened a task
PENDING_SILENT = "sw.u02.l02.i03"  # pending choose_target: no audio
VERIFIED_AUDIO = "sw.u01.l01.i01"  # verified choose_meaning with audio, in lessons

CONSENT = {"adult": True, "training": True}
OPUS = "audio/ogg; codecs=opus"


# ───────────── pure checks (no database) ─────────────


def test_sniff_knows_browser_containers() -> None:
    assert sniff(WEBM) == "audio/webm"
    assert sniff(OGG) == "audio/ogg"
    assert sniff(MP4) == "audio/mp4"
    assert sniff(b"RIFF....WAVE") is None
    assert sniff(b"") is None


def test_check_audio_matches_type_and_bytes() -> None:
    assert check_audio("audio/webm;codecs=opus", WEBM).ext == "webm"
    assert check_audio("audio/ogg; codecs=opus", OGG).ext == "ogg"
    assert check_audio("audio/mp4", MP4).ext == "m4a"
    cases = [
        ("audio/wav", WEBM, "unsupported_media_type"),
        (None, WEBM, "unsupported_media_type"),
        ("audio/webm", b"", "invalid_audio"),
        ("audio/webm", OGG, "invalid_audio"),  # says webm, is ogg
        ("audio/mp4", b"<html>" + b"\x00" * 20, "invalid_audio"),
        ("audio/webm", WEBM + b"\x00" * MAX_RECORDING_BYTES, "recording_too_large"),
    ]
    for content_type, data, code in cases:
        with pytest.raises(VoiceError) as err:
            check_audio(content_type, data)
        assert err.value.code == code, (content_type, code)


# ───────────── database fixtures ─────────────

db_only = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_voice_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_voice", template=template) as url:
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


def as_user(
    engine: Engine, db: Session, store: InMemoryObjectStore, email: str, *langs: str, **kw: Any
) -> TestClient:
    for lang in langs:
        grant(db, email, "reviewer", lang, "standard", lead=bool(kw.get("lead")))
    if kw.get("admin"):
        grant(db, email, "admin", None, "standard")
    if not langs and not kw.get("admin"):
        db.add(User(email=email))
    db.commit()
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    c = make_client(engine, store, pending=False)
    c.cookies.set(
        "tamka_session", encode_session(Learner("user", user.id), Settings(session_secret=SECRET))
    )
    c.cookies.set("tamka_csrf", "csrf-token")
    c.headers["X-CSRF-Token"] = "csrf-token"
    return c


def task_for(db: Session, item_id: str) -> str:
    task = open_task(db, item_id)
    if task is None:
        item = db.get(Item, item_id)
        assert item is not None
        task = ensure_task(db, item, TaskKind.learner_report)
        db.commit()
    return str(task.id)


def upload(c: TestClient, task_id: str, data: bytes = WEBM, ctype: str = "audio/webm") -> Any:
    return c.post(
        f"/v1/reviewer/tasks/{task_id}/recording", content=data, headers={"Content-Type": ctype}
    )


def events(db: Session) -> list[str]:
    db.expire_all()
    return list(db.scalars(select(VoiceEvent.kind).order_by(VoiceEvent.id)))


# ───────────── consent ─────────────


@db_only
def test_consent_needs_both_required_boxes(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r = as_user(engine, db, store, "r@example.com", "sw")
    assert r.get("/v1/reviewer/voice-consent").json() == {"consent": None, "recordings": 0}
    for body in ({}, {"adult": True}, {"training": True}, {"adult": False, "training": True}):
        res = r.post("/v1/reviewer/voice-consent", json=body)
        assert res.status_code == 400
        assert res.json()["error"]["code"] == "consent_required"
    bad = r.post("/v1/reviewer/voice-consent", json={**CONSENT, "age_range": "30"})
    assert bad.status_code == 400
    no_name = r.post("/v1/reviewer/voice-consent", json={**CONSENT, "credit": True})
    assert no_name.json()["error"]["code"] == "validation_error"
    assert events(db) == []

    res = r.post(
        "/v1/reviewer/voice-consent",
        json={**CONSENT, "open_dataset": True, "dialect": "standard", "age_range": "25-34"},
    )
    assert res.status_code == 201
    consent = res.json()["consent"]
    assert (consent["open_dataset"], consent["credit"], consent["credit_name"]) == (
        True, False, None,
    )  # fmt: skip
    assert consent["consent_version"] == "voice-v1"
    assert events(db) == ["consent_given"]


@db_only
def test_learners_cant_consent_or_upload(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    learner = as_user(engine, db, store, "l@example.com")
    assert learner.post("/v1/reviewer/voice-consent", json=CONSENT).status_code == 403
    assert upload(learner, task_for(db, PENDING_AUDIO)).status_code == 403
    r = as_user(engine, db, store, "r@example.com", "sw")
    del r.headers["X-CSRF-Token"]
    assert r.post("/v1/reviewer/voice-consent", json=CONSENT).status_code == 403


# ───────────── uploads ─────────────


@db_only
def test_no_upload_without_consent(engine: Engine, db: Session, store: InMemoryObjectStore) -> None:
    r = as_user(engine, db, store, "r@example.com", "sw")
    res = upload(r, task_for(db, PENDING_AUDIO))
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "consent_required"
    assert store.objects == {}
    detail = r.get(f"/v1/reviewer/tasks/{task_for(db, PENDING_AUDIO)}").json()
    assert detail["voice"]["consent"] is False and detail["voice"]["needs_audio"] is True
    assert detail["voice"]["text"]  # the item's prompt text, to read aloud


@db_only
def test_upload_checks_type_size_and_target(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r = as_user(engine, db, store, "r@example.com", "sw")
    assert r.post("/v1/reviewer/voice-consent", json=CONSENT).status_code == 201
    task = task_for(db, PENDING_AUDIO)
    assert upload(r, task, ctype="audio/wav").json()["error"]["code"] == "unsupported_media_type"
    assert upload(r, task, data=OGG).json()["error"]["code"] == "invalid_audio"
    big = upload(r, task, data=WEBM + b"\x00" * MAX_RECORDING_BYTES)
    assert (big.status_code, big.json()["error"]["code"]) == (413, "recording_too_large")
    silent = upload(r, task_for(db, PENDING_SILENT))
    assert silent.json()["error"]["code"] == "audio_not_needed"
    ki = as_user(engine, db, store, "k@example.com", "ki")
    ki.post("/v1/reviewer/voice-consent", json=CONSENT)
    assert upload(ki, task).json()["error"]["code"] == "language_not_assigned"
    assert store.objects == {}


@db_only
def test_upload_replay_rerecord_and_delete(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r = as_user(engine, db, store, "r@example.com", "sw")
    r.post(
        "/v1/reviewer/voice-consent",
        json={**CONSENT, "credit": True, "credit_name": "  A.   Reviewer "},
    )
    task = task_for(db, PENDING_AUDIO)
    first = upload(r, task, ctype="audio/webm;codecs=opus")
    assert first.status_code == 201, first.text
    rec = first.json()
    # Stored as Ogg Opus whatever the browser sent (P2).
    assert (rec["item_id"], rec["content_type"], rec["speaker"]) == (
        PENDING_AUDIO, OPUS, "A. Reviewer",
    )  # fmt: skip
    (key,) = store.objects
    assert key.startswith(f"audio/sw/{PENDING_AUDIO}/native-") and key.endswith(".opus")
    assert store.objects[key].content_type == OPUS
    assert store.objects[key].data == fake_transcode(WEBM, "audio/webm").data
    item = db.get(Item, PENDING_AUDIO)
    assert item is not None and item.audio_status == "ready"

    detail = r.get(f"/v1/reviewer/tasks/{task}").json()
    assert detail["voice"]["recording"]["id"] == rec["id"]
    assert detail["item"]["audio_source"] == "native"

    # Recording again replaces the previous one (object and row).
    second = upload(r, task, data=MP4, ctype="audio/mp4").json()  # Safari
    assert second["id"] != rec["id"] and second["content_type"] == OPUS
    assert [k.rsplit(".", 1)[1] for k in store.objects] == ["opus"]
    assert next(iter(store.objects.values())).data == fake_transcode(MP4, "audio/mp4").data
    rows = db.scalars(select(AudioAsset).where(AudioAsset.item_id == PENDING_AUDIO)).all()
    assert len(rows) == 1

    res = r.delete(f"/v1/reviewer/recordings/{second['id']}")
    assert res.status_code == 204
    assert store.objects == {}
    db.expire_all()
    item = db.get(Item, PENDING_AUDIO)
    assert item is not None and item.audio_status == "missing"
    assert r.get(f"/v1/reviewer/tasks/{task}").json()["voice"]["recording"] is None
    assert r.delete(f"/v1/reviewer/recordings/{second['id']}").status_code == 404
    assert events(db) == [
        "consent_given",
        "recording_uploaded",
        "recording_deleted",
        "recording_uploaded",
        "recording_deleted",
    ]


@db_only
def test_only_the_recorder_or_an_admin_deletes(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r1 = as_user(engine, db, store, "r1@example.com", "sw")
    r2 = as_user(engine, db, store, "r2@example.com", "sw")
    r1.post("/v1/reviewer/voice-consent", json=CONSENT)
    rec = upload(r1, task_for(db, PENDING_AUDIO)).json()
    res = r2.delete(f"/v1/reviewer/recordings/{rec['id']}")
    assert (res.status_code, res.json()["error"]["code"]) == (403, "not_your_recording")
    synthetic = AudioAsset(
        item_id=PENDING_AUDIO,
        source=AudioSource.synthetic,
        storage_key="s.opus",
        sha256="s",
        listen_status="approved",
    )
    db.add(synthetic)
    db.commit()
    # Only reviewer recordings can be deleted here, never TTS or the offline uploader's clips.
    assert r1.delete(f"/v1/reviewer/recordings/{synthetic.id}").status_code == 404
    admin = as_user(engine, db, store, "admin@example.com", admin=True)
    assert admin.delete(f"/v1/reviewer/recordings/{rec['id']}").status_code == 204


@db_only
def test_withdrawing_deletes_everything_and_logs_it(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r = as_user(engine, db, store, "r@example.com", "sw")
    r.post(
        "/v1/reviewer/voice-consent", json={**CONSENT, "credit": True, "credit_name": "A. Reviewer"}
    )
    upload(r, task_for(db, PENDING_AUDIO))
    upload(r, task_for(db, VERIFIED_AUDIO), data=OGG, ctype="audio/ogg")
    assert r.get("/v1/reviewer/voice-consent").json()["recordings"] == 2
    assert len(store.objects) == 2

    res = r.delete("/v1/reviewer/voice-consent")
    assert res.json() == {"deleted_recordings": 2}
    assert store.objects == {}
    assert r.get("/v1/reviewer/voice-consent").json() == {"consent": None, "recordings": 0}
    db.expire_all()
    consent = db.scalars(select(VoiceConsent)).one()
    assert consent.withdrawn_at is not None and consent.credit_name is None
    assert events(db)[-3:] == ["recording_deleted", "recording_deleted", "consent_withdrawn"]
    # No consent any more: no uploads until they agree again.
    assert upload(r, task_for(db, PENDING_AUDIO)).json()["error"]["code"] == "consent_required"
    assert r.delete("/v1/reviewer/voice-consent").json() == {"deleted_recordings": 0}


@db_only
def test_consent_rows_and_events_are_append_only(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r = as_user(engine, db, store, "r@example.com", "sw")
    r.post("/v1/reviewer/voice-consent", json=CONSENT)
    for stmt in (
        "UPDATE voice_consents SET open_dataset = true",
        "DELETE FROM voice_consents",
        "UPDATE voice_events SET kind = 'consent_withdrawn'",
        "DELETE FROM voice_events",
    ):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
            conn.execute(text(stmt))


# ───────────── learners ─────────────


@db_only
def test_learners_hear_the_native_clip_then_synthetic_after_delete(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    synthetic_key = f"audio/sw/{VERIFIED_AUDIO}/synthetic-aaaaaaaaaaaa.opus"
    db.add(
        AudioAsset(
            item_id=VERIFIED_AUDIO,
            source=AudioSource.synthetic,
            storage_key=synthetic_key,
            sha256="a" * 64,
            speaker="mms-tts-swh@x",
            listen_status="approved",
        )
    )
    db.commit()
    learner = make_client(engine, store, pending=False)
    before = lesson_item(learner, VERIFIED_AUDIO)
    assert before["audio_source"] == "synthetic"

    r = as_user(engine, db, store, "r@example.com", "sw")
    r.post("/v1/reviewer/voice-consent", json=CONSENT)
    rec = upload(r, task_for(db, VERIFIED_AUDIO)).json()
    native = lesson_item(learner, VERIFIED_AUDIO)
    assert native["audio_source"] == "native"
    assert native["audio_url"] == rec["url"]

    assert r.delete(f"/v1/reviewer/recordings/{rec['id']}").status_code == 204
    after = lesson_item(learner, VERIFIED_AUDIO)
    assert after["audio_source"] == "synthetic"
    assert after["audio_url"] == store.presigned_get_url(synthetic_key)


# ───────────── a clip after its item's text changes (owner decision 2026-11-23) ─────────────


def add_synthetic(db: Session, item_id: str) -> str:
    key = f"audio/sw/{item_id}/synthetic-bbbbbbbbbbbb.opus"
    db.add(
        AudioAsset(
            item_id=item_id,
            source=AudioSource.synthetic,
            storage_key=key,
            sha256="b" * 64,
            speaker="mms-tts-swh@x",
            listen_status="approved",
        )
    )
    db.commit()
    return key


def new_revision(db: Session, item_id: str) -> None:
    """A reviewer correction (new revision). A verified item is re-verified straight away, so it
    stays in lessons for the test."""
    item = db.get(Item, item_id)
    assert item is not None
    was = item.trust
    revise_item(db, item, {"explanation": "[placeholder explanation]"})
    item.trust = was
    db.commit()


@db_only
def test_a_clip_after_a_text_change_stays_hidden_until_confirmed(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    synthetic_key = add_synthetic(db, VERIFIED_AUDIO)
    learner = make_client(engine, store, pending=False)
    r = as_user(engine, db, store, "r@example.com", "sw")
    other = as_user(engine, db, store, "o@example.com", "sw")
    r.post("/v1/reviewer/voice-consent", json=CONSENT)
    task = task_for(db, VERIFIED_AUDIO)
    rec = upload(r, task).json()
    assert (rec["item_revision"], rec["stale"]) == (1, False)
    assert lesson_item(learner, VERIFIED_AUDIO)["audio_source"] == "native"

    new_revision(db, VERIFIED_AUDIO)
    # Learners fall back to the synthetic clip; the reviewer card says why.
    served = lesson_item(learner, VERIFIED_AUDIO)
    assert (served["audio_source"], served["audio_url"]) == (
        "synthetic", store.presigned_get_url(synthetic_key),
    )  # fmt: skip
    detail = r.get(f"/v1/reviewer/tasks/{task}").json()
    assert detail["item"]["audio_source"] == "synthetic"
    mine = detail["voice"]["recording"]
    assert (mine["id"], mine["stale"], mine["item_revision"]) == (rec["id"], True, 1)
    assert other.get(f"/v1/reviewer/tasks/{task}").json()["voice"]["earlier_version"] == []

    # Only the recorder (or a lead) confirms; a confirmation re-pins it and is logged.
    res = other.post(f"/v1/reviewer/recordings/{rec['id']}/confirm")
    assert (res.status_code, res.json()["error"]["code"]) == (403, "not_your_recording")
    res = r.post(f"/v1/reviewer/recordings/{rec['id']}/confirm")
    assert res.status_code == 200, res.text
    assert (res.json()["stale"], res.json()["item_revision"]) == (False, 2)
    assert events(db)[-1] == "recording_confirmed"
    assert lesson_item(learner, VERIFIED_AUDIO)["audio_source"] == "native"
    assert r.post(f"/v1/reviewer/recordings/{rec['id']}/confirm").status_code == 200
    assert events(db).count("recording_confirmed") == 1  # already current: nothing to log
    assert r.post(f"/v1/reviewer/recordings/{uuid.uuid4()}/confirm").status_code == 404


@db_only
def test_rerecording_replaces_a_stale_clip_and_a_lead_can_confirm_others(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    r = as_user(engine, db, store, "r@example.com", "sw")
    lead = as_user(engine, db, store, "lead@example.com", "sw", lead=True)
    r.post("/v1/reviewer/voice-consent", json=CONSENT)
    lead.post("/v1/reviewer/voice-consent", json=CONSENT)
    task = task_for(db, PENDING_AUDIO)
    rec = upload(r, task).json()
    own = upload(lead, task, data=OGG, ctype="audio/ogg").json()
    new_revision(db, PENDING_AUDIO)

    # No clip is current: the item has no audio until one is confirmed or recorded again.
    db.expire_all()
    item = db.get(Item, PENDING_AUDIO)
    assert item is not None and item.audio_status == "missing"
    detail = lead.get(f"/v1/reviewer/tasks/{task}").json()
    assert detail["item"]["audio_url"] is None

    # The lead sees the other reviewer's earlier-version clip (their own is `recording`).
    voice = lead.get(f"/v1/reviewer/tasks/{task}").json()["voice"]
    assert [x["id"] for x in voice["earlier_version"]] == [rec["id"]]
    assert voice["recording"]["id"] == own["id"] and voice["recording"]["stale"] is True
    res = lead.post(f"/v1/reviewer/recordings/{rec['id']}/confirm")
    assert res.status_code == 200 and res.json()["stale"] is False
    db.expire_all()
    item = db.get(Item, PENDING_AUDIO)
    assert item is not None and item.audio_status == "ready"
    confirmed = db.scalars(select(VoiceEvent).where(VoiceEvent.kind == "recording_confirmed")).one()
    lead_user = db.scalar(select(User).where(User.email == "lead@example.com"))
    assert lead_user is not None and confirmed.user_id == lead_user.id  # who confirmed it

    # Recording again replaces the lead's own stale clip with one for the current revision.
    again = upload(lead, task, data=MP4, ctype="audio/mp4").json()
    assert again["id"] != own["id"] and (again["item_revision"], again["stale"]) == (2, False)


@db_only
def test_a_pin_needs_an_item_and_unpinned_clips_never_go_stale(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    """A pin needs an item (check constraint), and an unpinned clip is never stale."""
    with pytest.raises(DBAPIError, match="audio_assets_pin_check"), engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audio_assets (lexeme_id, source, storage_key, sha256, item_revision,"
                " listen_status) VALUES ('sw.asante', 'synthetic', 'k', 's', 1, 'approved')"
            )
        )
    add_synthetic(db, VERIFIED_AUDIO)
    new_revision(db, VERIFIED_AUDIO)
    learner = make_client(engine, store, pending=False)
    assert lesson_item(learner, VERIFIED_AUDIO)["audio_source"] == "synthetic"
