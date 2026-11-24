"""P2: Kakara draft clips for Nandi (reviewer-gated). The model is never loaded here: synthesis is
a fake tone, downloads are fakes, and the encoder is the conftest stand-in for ffmpeg."""

import hashlib
import json
import math
import wave
from collections.abc import Sequence
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.models import AudioAsset, AudioSource, Item, Lexeme
from tamka.storage import InMemoryObjectStore
from tamka_ml.tts.kakara import (
    PIN_PATH,
    KakaraPin,
    PinError,
    fetch,
    kakara_speed,
    load_pin,
    plan,
    run,
    write_wav,
)
from tests.conftest import fake_encoder

RESEARCH_LOCK = Path(__file__).resolve().parents[2] / "research" / "voices" / "models.lock"
WORD, ITEM = "kln-nandi.chamgei", "kln-nandi.u01.l01.i01"


def tone(text: str) -> Sequence[float]:
    """0.2 s of a tone whose pitch depends on the text (so each text gets its own clip)."""
    f = 200 + len(text) * 10
    return [0.3 * math.sin(2 * math.pi * f * n / 24_000) for n in range(4_800)]


def test_the_pin_matches_the_research_lock() -> None:
    if not RESEARCH_LOCK.is_file():
        pytest.skip("research/voices is not in this checkout")
    research = next(
        m for m in json.loads(RESEARCH_LOCK.read_text())["models"] if m["name"] == "kakara"
    )
    pin = load_pin()
    assert (pin.repo_id, pin.revision, pin.licence) == (
        research["repo_id"], research["revision"], research["licence"],
    )  # fmt: skip
    assert research["status"] == "approved"
    assert pin.attribution == research["attribution"]
    for path, sha in pin.files.items():
        assert research["files"][path] == sha, path
    # The model, its runtime code and the male voice (owner, 2026-11-24); nothing unpinned.
    assert {"kakara.onnx", "kakara.py", "kln_g2p.py", "config.json", "voices/male.npy"} <= set(
        pin.files
    )
    assert pin.voice == "male"
    assert json.loads(PIN_PATH.read_text())["voice"] == "male"


def small_pin(files: dict[str, bytes]) -> KakaraPin:
    return KakaraPin(
        repo_id="KalenjinAI/kakara",
        revision="0" * 40,
        licence="Apache-2.0",
        attribution="",
        voice="male",
        files={p: hashlib.sha256(b).hexdigest() for p, b in files.items()},
    )


def test_fetch_downloads_each_pinned_file_once_and_checks_it(tmp_path: Path) -> None:
    files = {"kakara.py": b"code", "voices/male.npy": b"voice"}
    pin = small_pin(files)
    urls: list[str] = []

    def download(url: str, dest: Path) -> None:
        urls.append(url)
        dest.write_bytes(files[url.split(f"/resolve/{pin.revision}/", 1)[1]])

    fetch(pin, tmp_path / "m", download)
    assert sorted(urls) == [
        f"https://huggingface.co/KalenjinAI/kakara/resolve/{pin.revision}/kakara.py",
        f"https://huggingface.co/KalenjinAI/kakara/resolve/{pin.revision}/voices/male.npy",
    ]
    assert (tmp_path / "m" / "voices" / "male.npy").read_bytes() == b"voice"
    fetch(pin, tmp_path / "m", download)
    assert len(urls) == 2  # already there and correct: nothing downloaded


def test_a_file_that_doesnt_match_its_pin_is_refused(tmp_path: Path) -> None:
    pin = small_pin({"kakara.py": b"code"})

    def tampered(url: str, dest: Path) -> None:
        dest.write_bytes(b"import os  # not the pinned file")

    with pytest.raises(PinError, match=r"kakara\.py"):
        fetch(pin, tmp_path, tampered)
    assert list(tmp_path.iterdir()) == []  # nothing left behind to import


def test_speed_and_wav() -> None:
    assert kakara_speed("Chamgei") == 1.2
    assert kakara_speed("one two three four") == 1.0


def test_write_wav_is_16_bit_mono_24k(tmp_path: Path) -> None:
    path = tmp_path / "x.wav"
    write_wav([0.0, 0.5, -2.0], path)
    with wave.open(str(path)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (
            1, 2, 24_000, 3,
        )  # fmt: skip


@pytest.mark.usefixtures("migrated_url")
def test_drafts_for_nandi_words_without_native_audio(db: Session, tmp_path: Path) -> None:
    pin = load_pin()
    # The Nandi item says exactly its word, so only the word is voiced.
    assert [(t.kind, t.id, t.text) for t in plan(db)] == [("lexeme", WORD, "Chamgei")]
    store = InMemoryObjectStore()
    result = run(db, store, tone, pin, encoder=fake_encoder, log=lambda _: None)
    assert (result.planned, result.made, result.failed) == (1, [WORD], [])

    (draft,) = db.scalars(select(AudioAsset).where(AudioAsset.lexeme_id == WORD)).all()
    assert (draft.source, draft.listen_status, draft.speaker, draft.lexeme_revision) == (
        AudioSource.synthetic, "pending", "Kakara (KalenjinAI), synthetic", 1,
    )  # fmt: skip
    assert draft.storage_key.startswith(f"audio/kln-nandi/{WORD}/synthetic-")
    meta = store.objects[draft.storage_key].metadata
    assert (meta["model"], meta["model-revision"], meta["voice"], meta["licence"]) == (
        "KalenjinAI/kakara", pin.revision, "male", "Apache-2.0",
    )  # fmt: skip
    item = db.get(Item, ITEM)
    assert item is not None and item.audio_status == "missing"  # a draft is never served

    # A draft waiting for its listen check, approved or rejected: nothing to do.
    for status in ("pending", "approved", "rejected"):
        draft.listen_status = status
        db.flush()
        assert plan(db) == []

    # The word's text changed (a new revision): its draft is stale, so it's voiced again.
    draft.listen_status = "pending"
    word = db.get(Lexeme, WORD)
    assert word is not None
    word.revision += 1
    db.flush()
    assert [t.id for t in plan(db)] == [WORD]
    run(db, store, tone, pin, encoder=fake_encoder, log=lambda _: None)
    rows = db.scalars(select(AudioAsset).where(AudioAsset.lexeme_id == WORD)).all()
    assert [(r.listen_status, r.lexeme_revision) for r in rows] == [("pending", 2)]


@pytest.mark.usefixtures("migrated_url")
def test_a_failed_text_is_reported_and_the_run_goes_on(db: Session) -> None:
    def broken(text: str) -> Sequence[float]:
        raise ValueError("no phonemes")

    result = run(db, InMemoryObjectStore(), broken, load_pin(), encoder=fake_encoder, log=print)
    assert (result.made, result.failed) == ([], [WORD])
    assert db.scalars(select(AudioAsset)).all() == []
