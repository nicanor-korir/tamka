"""R-11: studio takes imported as native word clips (/admin/audio → Import studio recordings).

The zips here are built in the test: sine-tone WAVs and manifests naming fixture words that are
already in tests/fixtures/content (no new Nandi or Kiswahili text). The transcoder is faked
(tests/fakes.py); tests/test_transcode.py runs the real ffmpeg on a WAV.
"""

import hashlib
import io
import json
import math
import struct
import wave
import zipfile
from collections.abc import Iterator, Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from tamka.admin import studio
from tamka.admin.__main__ import import_clips_cmd
from tamka.models import (
    AudioAsset,
    AudioSource,
    Lexeme,
    ReviewTask,
    TaskKind,
    TrustStatus,
    VoiceEvent,
)
from tamka.storage import InMemoryObjectStore
from tamka.trust.provenance import lexeme_origin, source_credits
from tamka.voice import service
from tamka.voice.api import recording_limiter
from tamka.voice.service import VoiceError
from tamka.voice.wav import WavError, check_wav
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.fakes import fake_transcode
from tests.test_lessons_api import lesson_item, make_client
from tests.test_voice import CONSENT, WEBM, as_user, events

IMPORT = "/v1/admin/audio/studio-import"
CHAMGEI, CHAMGEI_ITEM = "kln-nandi.chamgei", "kln-nandi.u01.l01.i01"
SAISERE = "kln-nandi.saisere"
CREDITED = {**CONSENT, "credit": True, "credit_name": "Studio Speaker"}
STUDIO_CONSENT = {
    "speaker": "owner_001",
    "version": "studio-consent-v1",
    "agreed": {"adult": True, "train_tts": True, "product_voice": True, "share_recordings": True},
}


def tone(seconds: float = 0.8, freq: float = 330.0, rate: int = 48_000, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", round(8000 * math.sin(2 * math.pi * freq * i / rate))) * channels
            for i in range(int(seconds * rate))
        )
        w.writeframes(frames)
    return buf.getvalue()


def clip(lexeme_id: str, text: str, line_id: str, wav: bytes, **over: Any) -> dict[str, Any]:
    return {
        "lexeme_id": lexeme_id,
        "text": text,
        "line_id": line_id,
        "take": 1,
        "file": f"clips/{line_id}.wav",
        "sha256": hashlib.sha256(wav).hexdigest(),
        "duration_s": 0.8,
        **over,
    }


def make_zip(
    clips: Sequence[tuple[dict[str, Any], bytes | None]],
    lang: str = "kln-nandi",
    **manifest: Any,
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        body = {
            "format": studio.FORMAT,
            "speaker": "owner_001",
            "lang": lang,
            "consent": STUDIO_CONSENT,
            "clips": [entry for entry, _ in clips],
            "skipped": [],
            **manifest,
        }
        zf.writestr("manifest.json", json.dumps(body))
        for entry, wav in clips:
            if wav is not None:
                zf.writestr(entry["file"], wav)
    return buf.getvalue()


WAV_A, WAV_B = tone(freq=330.0), tone(freq=440.0)


def chamgei_zip(wav: bytes = WAV_A) -> bytes:
    return make_zip([(clip(CHAMGEI, "Chamgei", "kln-nandi-86fbab03f0", wav), wav)])


# ───────────── pure checks (no database) ─────────────


def test_studio_wav_rules() -> None:
    info = check_wav(tone(1.0, rate=24_000))
    assert (info.rate, round(info.seconds, 2)) == (24_000, 1.0)
    for bad, says in (
        (b"not a wav at all" * 4, "not a WAV file"),
        (tone(channels=2), "2 channels"),
        (tone(0.1), "too short"),
        (tone(rate=8_000), "sample rate"),
        (tone()[:-100], "truncated"),
    ):
        with pytest.raises(WavError, match=says):
            check_wav(bad)


def test_the_zip_and_manifest_are_checked() -> None:
    def refused(data: bytes) -> str:
        with pytest.raises(VoiceError) as err:
            studio.read_manifest(studio.open_zip(data))
        return err.value.code

    assert refused(b"not a zip") == "invalid_zip"
    assert refused(b"PK\x03\x04" + b"\x00" * 100) == "invalid_zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("clips/a.wav", WAV_A)
    assert refused(buf.getvalue()) == "invalid_manifest"
    assert refused(make_zip([], format="something-else")) == "invalid_manifest"
    no_consent = {**STUDIO_CONSENT, "agreed": {"adult": True, "train_tts": False}}
    assert refused(make_zip([], consent=no_consent)) == "studio_consent_missing"
    assert refused(make_zip([], consent=None)) == "studio_consent_missing"
    too_many = [(clip(CHAMGEI, "Chamgei", f"l{n}", WAV_A), None) for n in range(401)]
    assert refused(make_zip(too_many)) == "invalid_manifest"
    manifest = studio.read_manifest(studio.open_zip(chamgei_zip()))
    assert manifest["lang"] == "kln-nandi" and len(manifest["clips"]) == 1


def test_zip_size_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(studio, "MAX_ZIP_BYTES", 1000)
    with pytest.raises(VoiceError) as err:
        studio.open_zip(chamgei_zip())
    assert (err.value.status, err.value.code) == (413, "zip_too_large")
    monkeypatch.setattr(studio, "MAX_ZIP_BYTES", 10**9)
    monkeypatch.setattr(studio, "MAX_UNZIPPED_BYTES", 1000)
    with pytest.raises(VoiceError) as err:
        studio.open_zip(chamgei_zip())
    assert err.value.code == "zip_too_large"
    monkeypatch.setattr(studio, "MAX_UNZIPPED_BYTES", 10**9)
    # An entry is never read past its limit.
    zf = studio.open_zip(make_zip([(clip(CHAMGEI, "Chamgei", "a", WAV_A), WAV_A)]))
    assert studio.read_entry(zf, "clips/a.wav", 100) is None
    assert studio.read_entry(zf, "clips/missing.wav", 10**6) is None
    assert studio.read_entry(zf, "clips/a.wav", 10**6) == WAV_A


def test_results_read_like_the_cli() -> None:
    done = studio.ClipResult("line-1", CHAMGEI, "Chamgei", "imported")
    assert done.line() == f"imported line-1 → {CHAMGEI}"
    skip = studio.ClipResult("line-2", SAISERE, None, "skipped", "invalid_wav", "not PCM")
    assert skip.line() == f"skip line-2 → {SAISERE}: the WAV failed the studio's checks (not PCM)"


# ───────────── database ─────────────

db_only = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_studio_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_studio", template=template) as url:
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


def upload(c: TestClient, data: bytes, **params: str) -> Any:
    return c.post(IMPORT, content=data, params=params, headers={"Content-Type": "application/zip"})


def studio_clips(db: Session) -> list[AudioAsset]:
    db.expire_all()
    return list(
        db.scalars(
            select(AudioAsset)
            .where(AudioAsset.studio_sha256.is_not(None))
            .order_by(AudioAsset.created_at)
        )
    )


def owner(engine: Engine, db: Session, store: InMemoryObjectStore) -> TestClient:
    """The owner: an admin and a Nandi reviewer (the consent flow is the reviewer desk's)."""
    return as_user(engine, db, store, "owner@example.com", "kln-nandi", admin=True)


@db_only
def test_import_needs_an_admin_with_a_credited_consent(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    reviewer = as_user(engine, db, store, "lead@example.com", "kln-nandi", lead=True)
    reviewer.post("/v1/reviewer/voice-consent", json=CREDITED)
    res = upload(reviewer, chamgei_zip())
    assert (res.status_code, res.json()["error"]["code"]) == (403, "forbidden_role")

    admin = owner(engine, db, store)
    assert admin.get("/v1/admin/audio").json()["studio"] == {
        "consent": False,
        "credit_name": None,
        "imported": 0,
        "max_mb": 64,
        "max_clips": 400,
    }
    res = upload(admin, chamgei_zip())
    assert (res.status_code, res.json()["error"]["code"]) == (403, "consent_required")
    admin.post("/v1/reviewer/voice-consent", json=CONSENT)  # no credit
    res = upload(admin, chamgei_zip())
    assert (res.status_code, res.json()["error"]["code"]) == (403, "credit_required")
    assert studio_clips(db) == [] and store.objects == {}

    admin.post("/v1/reviewer/voice-consent", json=CREDITED)
    info = admin.get("/v1/admin/audio").json()["studio"]
    assert (info["consent"], info["credit_name"]) == (True, "Studio Speaker")
    # CSRF, as every admin write.
    admin.headers.pop("X-CSRF-Token")
    assert upload(admin, chamgei_zip()).json()["error"]["code"] == "csrf_failed"


@db_only
def test_imported_clips_play_for_learners_and_import_again_changes_nothing(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    admin = owner(engine, db, store)
    admin.post("/v1/reviewer/voice-consent", json=CREDITED)
    learner = make_client(engine, store, pending=False)
    assert "audio_url" not in lesson_item(learner, CHAMGEI_ITEM)

    res = upload(admin, chamgei_zip())
    assert res.status_code == 200, res.text
    out = res.json()
    assert (out["imported"], out["replaced"], out["skipped"], out["lang"]) == (
        1, 0, 0, "kln-nandi",
    )  # fmt: skip
    assert out["results"][0]["lexeme_id"] == CHAMGEI
    (row,) = studio_clips(db)
    assert (row.source, row.lexeme_id, row.speaker, row.lexeme_revision) == (
        AudioSource.native, CHAMGEI, "Studio Speaker", 1,
    )  # fmt: skip
    assert row.studio_sha256 == hashlib.sha256(WAV_A).hexdigest()
    assert row.studio_line == "kln-nandi-86fbab03f0"
    assert row.storage_key.startswith(f"audio/kln-nandi/{CHAMGEI}/native-")
    assert row.storage_key.endswith(".opus") and row.storage_key in store.objects
    consent = service.current_consent(db, row.recorded_by)  # type: ignore[arg-type]
    assert consent is not None and row.consent_id == consent.id

    word = learner.get(f"/v1/lexicon/{CHAMGEI}").json()["word"]
    assert word["audio_source"] == "native" and word["audio_url"]
    served = lesson_item(learner, CHAMGEI_ITEM)
    assert served["audio_source"] == "native"  # the item says exactly the word
    assert events(db)[-1] == "recording_uploaded"
    logged = db.scalars(select(VoiceEvent).order_by(VoiceEvent.id.desc()).limit(1)).one()
    assert (logged.lexeme_id, logged.asset_id) == (CHAMGEI, row.id)

    # The same zip again: nothing new.
    again = upload(admin, chamgei_zip()).json()
    assert (again["imported"], again["replaced"], again["skipped"]) == (0, 0, 1)
    assert again["results"][0]["reason"] == "already_imported"
    assert [c.id for c in studio_clips(db)] == [row.id] and len(store.objects) == 1
    assert admin.get("/v1/admin/audio").json()["studio"]["imported"] == 1

    # A newer take of the word replaces the older import (deleted and logged).
    old_id, old_key = row.id, row.storage_key
    newer = upload(admin, chamgei_zip(WAV_B)).json()
    assert (newer["imported"], newer["replaced"]) == (0, 1)
    (new_row,) = studio_clips(db)
    assert new_row.id != old_id and new_row.studio_sha256 == hashlib.sha256(WAV_B).hexdigest()
    assert old_key not in store.objects and new_row.storage_key in store.objects
    assert events(db)[-2:] == ["recording_deleted", "recording_uploaded"]

    # Withdrawing the consent deletes imported clips like any other recording.
    assert admin.delete("/v1/reviewer/voice-consent").json() == {"deleted_recordings": 1}
    assert studio_clips(db) == [] and store.objects == {}


@db_only
def test_every_clip_is_checked_and_a_bad_one_doesnt_stop_the_rest(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    admin = owner(engine, db, store)
    admin.post("/v1/reviewer/voice-consent", json=CREDITED)
    wavs = [tone(freq=200.0 + 20 * n) for n in range(8)]
    stereo = tone(channels=2)
    data = make_zip(
        [
            (clip(CHAMGEI, "Chamgei", "ok", wavs[0]), wavs[0]),
            (clip(CHAMGEI, "Chamgei", "twice", wavs[1]), wavs[1]),
            (clip("kln-nandi.no_such_word", "Chamgei", "unknown", wavs[2]), wavs[2]),
            (clip("sw.habari", "Habari", "other-lang", wavs[3]), wavs[3]),
            (clip(SAISERE, "Saisere!", "changed", wavs[4]), wavs[4]),
            (clip("kln-nandi.kongoi", "Kongoi", "no-file", wavs[5]), None),
            (clip("kln-nandi.kongoi", "Kongoi", "bad-sha", wavs[6], sha256="0" * 64), wavs[6]),
            (clip("kln-nandi.iamunee", "Iamunee?", "stereo", stereo), stereo),
            ({"lexeme_id": "kln-nandi.kongoi_missing", "file": "../../etc/passwd"}, None),
        ]
    )
    out = upload(admin, data).json()
    reasons = {r["line_id"]: r["reason"] for r in out["results"]}
    assert reasons == {
        "ok": None,
        "twice": "duplicate",
        "unknown": "unknown_word",
        "other-lang": "wrong_language",
        "changed": "text_changed",
        "no-file": "missing_file",
        "bad-sha": "duplicate",  # the second kongoi entry
        "stereo": "invalid_wav",
        "?": "bad_entry",
    }
    assert (out["imported"], out["skipped"]) == (1, 8)
    stereo_result = next(r for r in out["results"] if r["line_id"] == "stereo")
    assert stereo_result["detail"] == "2 channels; expected mono"
    sha = upload(
        admin,
        make_zip(
            [(clip("kln-nandi.kongoi", "Kongoi", "bad-sha", wavs[6], sha256="0" * 64), wavs[6])]
        ),
    ).json()
    assert sha["results"][0]["reason"] == "sha256_mismatch"
    assert [c.lexeme_id for c in studio_clips(db)] == [CHAMGEI]

    unknown_lang = upload(admin, make_zip([], lang="xx")).json()
    assert unknown_lang["error"]["code"] == "unknown_language"


@db_only
def test_reviewer_clips_are_kept_unless_replace_is_ticked(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    admin = owner(engine, db, store)
    admin.post("/v1/reviewer/voice-consent", json=CREDITED)
    reviewer = as_user(engine, db, store, "nandi@example.com", "kln-nandi")
    reviewer.post("/v1/reviewer/voice-consent", json=CONSENT)
    own_desk = admin.post(
        f"/v1/reviewer/lexemes/{CHAMGEI}/recording",
        content=WEBM,
        headers={"Content-Type": "audio/webm"},
    ).json()
    theirs = reviewer.post(
        f"/v1/reviewer/lexemes/{SAISERE}/recording",
        content=WEBM + b"x",
        headers={"Content-Type": "audio/webm"},
    ).json()
    data = make_zip(
        [
            (clip(CHAMGEI, "Chamgei", "a", WAV_A), WAV_A),
            (clip(SAISERE, "Saisere", "b", WAV_B), WAV_B),
        ]
    )
    out = upload(admin, data).json()
    assert [r["reason"] for r in out["results"]] == ["has_native_clip", "has_native_clip"]
    assert studio_clips(db) == []

    out = upload(admin, data, replace_existing="true").json()
    assert (out["imported"], out["replaced"]) == (0, 2)
    db.expire_all()
    assert db.get(AudioAsset, own_desk["id"]) is None
    assert db.get(AudioAsset, theirs["id"]) is None
    assert sorted(c.lexeme_id or "" for c in studio_clips(db)) == [CHAMGEI, SAISERE]
    assert events(db).count("recording_deleted") == 2


@db_only
def test_the_cli_fallback(
    engine: Engine, db: Session, store: InMemoryObjectStore, tmp_path: Any
) -> None:
    admin = owner(engine, db, store)
    path = tmp_path / "clips.zip"
    path.write_bytes(chamgei_zip())
    lines = import_clips_cmd(db, store, str(path), "owner@example.com", transcode=fake_transcode)
    assert lines == ["not imported: Give your voice consent first (with credit), then import. "
                     "(consent_required)"]  # fmt: skip
    admin.post("/v1/reviewer/voice-consent", json=CREDITED)
    assert import_clips_cmd(db, store, str(path), "nobody@example.com") == [
        "no account for nobody@example.com"
    ]
    as_user(engine, db, store, "plain@example.com", "kln-nandi")
    assert import_clips_cmd(db, store, str(path), "plain@example.com") == [
        "plain@example.com isn't an admin"
    ]
    lines = import_clips_cmd(db, store, str(path), "owner@example.com", transcode=fake_transcode)
    assert lines == [
        f"imported kln-nandi-86fbab03f0 → {CHAMGEI}",
        "kln-nandi (owner_001): 1 imported, 0 replaced, 0 skipped",
    ]
    assert len(studio_clips(db)) == 1


# ───────────── R-13: corpus sentences → pending phrases ─────────────
# Placeholder sentences only ("alpha beta gamma delta"); no Nandi or Kiswahili text.

LINE = "kln-nandi-usiu-0123456789"


def sentence(text: str, wav: bytes, line_id: str = LINE, **over: Any) -> dict[str, Any]:
    return {
        "line_id": line_id,
        "text": text,
        "corpus_text": over.pop("corpus_text", text),
        "edited": over.pop("edited", False),
        "gloss_sw": "maana ya mfano",
        "source": "usiu-kalenjin-kiswahili-v1.0.0 (CC BY 4.0)",
        "glotlid_niq": 0.91,
        "take": 1,
        "file": f"clips/{line_id}.wav",
        "sha256": hashlib.sha256(wav).hexdigest(),
        "duration_s": 0.8,
        **over,
    }


def sentence_zip(*entries: tuple[dict[str, Any], bytes | None]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "manifest.json",
            json.dumps(
                {
                    "format": studio.FORMAT,
                    "speaker": "owner_001",
                    "lang": "kln-nandi",
                    "consent": STUDIO_CONSENT,
                    "clips": [],
                    "sentences": [e for e, _ in entries],
                    "skipped": [],
                }
            ),
        )
        for entry, wav in entries:
            if wav is not None:
                zf.writestr(entry["file"], wav)
    return buf.getvalue()


def test_format_1_still_reads_and_sentences_are_capped() -> None:
    old = make_zip([], format="tamka-studio-clips/1")
    assert studio.read_manifest(studio.open_zip(old))["sentences"] == []
    many = sentence_zip(*[(sentence("a b c d", WAV_A, line_id=f"l{n}"), None) for n in range(401)])
    try:
        studio.read_manifest(studio.open_zip(many))
    except VoiceError as exc:
        assert exc.code == "invalid_manifest"
    else:
        raise AssertionError("401 sentences accepted")


def test_the_corpus_is_a_credited_person_source() -> None:
    assert lexeme_origin([studio.CORPUS_SOURCE]) == "person"
    assert "CC BY 4.0" in source_credits([studio.CORPUS_SOURCE])[0]


@db_only
def test_a_sentence_becomes_a_pending_phrase_with_the_clip(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    admin = owner(engine, db, store)
    admin.post("/v1/reviewer/voice-consent", json=CREDITED)
    data = sentence_zip(
        (
            sentence(
                "alpha beta gamma delta", WAV_A, edited=True, corpus_text="alpha beta gamma delta x"
            ),
            WAV_A,
        )
    )
    res = upload(admin, data)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["phrases_created"] == 1 and body["imported"] == 1
    [result] = body["results"]
    assert (result["kind"], result["created"], result["outcome"]) == ("sentence", True, "imported")

    db.expire_all()
    phrase = db.get(Lexeme, result["lexeme_id"])
    assert phrase is not None
    assert phrase.trust is TrustStatus.pending_review and phrase.reviewed_by == []
    assert (phrase.pos, phrase.text, phrase.gloss_sw) == (
        "phrase",
        "alpha beta gamma delta",
        "maana ya mfano",
    )
    assert phrase.gloss_en == studio.GLOSS_EN_TODO and phrase.dialect == "nandi"
    assert phrase.sources == [studio.CORPUS_SOURCE] and "owner" not in phrase.sources
    assert phrase.provenance["corpus_line"] == LINE
    assert phrase.provenance["edited_by_owner"] is True
    assert phrase.provenance["corpus_text"] == "alpha beta gamma delta x"
    task = db.scalar(select(ReviewTask).where(ReviewTask.lexeme_id == phrase.id))
    assert task is not None and task.kind is TaskKind.new_lexeme and task.status == "open"
    [asset] = db.scalars(select(AudioAsset).where(AudioAsset.lexeme_id == phrase.id))
    assert asset.studio_line == LINE and asset.recorded_by is not None

    # The same take again: nothing new. A new take replaces the clip, same phrase.
    again = upload(admin, data).json()
    assert again["phrases_created"] == 0 and again["results"][0]["reason"] == "already_imported"
    newer = sentence_zip((sentence("alpha beta gamma delta", WAV_B), WAV_B))
    out = upload(admin, newer).json()["results"][0]
    assert (out["outcome"], out["lexeme_id"]) == ("replaced", phrase.id)
    assert db.scalar(select(Lexeme).where(Lexeme.id.like("kln-nandi.alpha%_2"))) is None
    # The line imported again with other text: skipped, the phrase is corrected in the desk.
    other = sentence_zip((sentence("alpha beta", tone(freq=550.0)), tone(freq=550.0)))
    assert upload(admin, other).json()["results"][0]["reason"] == "sentence_text_changed"


@db_only
def test_sentences_already_in_the_lexicon_or_broken_are_skipped(
    engine: Engine, db: Session, store: InMemoryObjectStore
) -> None:
    admin = owner(engine, db, store)
    admin.post("/v1/reviewer/voice-consent", json=CREDITED)
    word = db.get(Lexeme, CHAMGEI)
    assert word is not None
    data = sentence_zip(
        (sentence(word.text, WAV_A, line_id="l-word"), WAV_A),
        (sentence("one two three four", WAV_A, line_id="l-missing"), None),
        (sentence("a | b c d", WAV_A, line_id="l-pipe"), WAV_A),
    )
    results = {r["line_id"]: r for r in upload(admin, data).json()["results"]}
    assert results["l-word"]["reason"] == "text_in_lexicon"
    assert results["l-missing"]["reason"] == "missing_file"
    assert results["l-pipe"]["reason"] == "bad_entry"
    db.expire_all()
    made = db.scalars(select(Lexeme).where(Lexeme.provenance["source"].astext == "studio-corpus"))
    assert list(made) == []
