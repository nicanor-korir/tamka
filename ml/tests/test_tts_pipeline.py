"""plan → (fake) synth → apply, and native uploads, against a migrated Postgres + in-memory S3."""

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.models import AudioAsset, AudioSource, Item, User
from tamka.storage import InMemoryObjectStore
from tamka_ml.tts.batch import apply_jobs, plan_from_db, report
from tamka_ml.tts.encode import AudioTooLargeError, EncodedAudio
from tamka_ml.tts.native import upload_native
from tamka_ml.tts.targets import SynthJob, tts_models_by_lang
from tests.conftest import fake_encoder

pytestmark = pytest.mark.usefixtures("migrated_url")

MODELS = tts_models_by_lang(
    [
        {"code": "sw", "tts": "facebook/mms-tts-swh"},
        {"code": "ki", "tts": "facebook/mms-tts-kik"},
        {"code": "kln-nandi", "tts": None},
    ]
)


def fake_synth(jobs: list[SynthJob], wav_dir: Path) -> None:
    """Stands in for tamka_ml.tts.synth: one 'WAV' per distinct synthesis."""
    wav_dir.mkdir(parents=True, exist_ok=True)
    for j in jobs:
        (wav_dir / f"{j.synth_key}.wav").write_bytes(f"{j.model}|{j.text}".encode())


def statuses(db: Session) -> dict[str, str]:
    return {i: s for i, s in db.execute(select(Item.id, Item.audio_status))}


def assets(db: Session) -> list[AudioAsset]:
    return list(db.scalars(select(AudioAsset).order_by(AudioAsset.storage_key)))


def run_batch(db: Session, store: InMemoryObjectStore, tmp_path: Path) -> list[SynthJob]:
    plan, errors = plan_from_db(db, store, MODELS, None)
    assert errors == [] and plan.errors == []
    fake_synth(plan.jobs, tmp_path)
    apply_jobs(db, store, plan.jobs, tmp_path, encoder=fake_encoder)
    return plan.jobs


def test_batch_gives_every_sw_and_ki_item_audio(db: Session, tmp_path: Path) -> None:
    store = InMemoryObjectStore()
    jobs = run_batch(db, store, tmp_path)

    targets = {(j.kind, j.target_id) for j in jobs}
    assert ("item", "ki.u01.l01.i01") in targets
    assert ("item", "ki.u01.l01.i03") in targets  # listen_type
    assert ("lexeme", "ki.ni_wega") in targets  # lexicon page clip
    assert not any(j.lang == "kln-nandi" for j in jobs)  # Nandi: native only
    assert ("item", "sw.u01.l01.i02") not in targets  # rejected
    assert ("item", "ki.u01.l01.i02") not in targets  # choose_target has no audio

    # Owner, 2026-11-24: Kiswahili is native-only and MMS-TTS is non-commercial, so the batch's
    # clips are stored `retired` and never served: the items stay `missing` (docs/12).
    s = statuses(db)
    assert s["ki.u01.l01.i01"] == s["ki.u01.l01.i03"] == s["sw.u01.l01.i01"] == "missing"
    assert s["ki.u01.l01.i02"] == "not_needed"
    assert s["kln-nandi.u01.l01.i01"] == "missing"

    rows = assets(db)
    assert {r.source for r in rows} == {AudioSource.synthetic}
    assert {r.listen_status for r in rows} == {"retired"}
    assert all(r.speaker and r.speaker.startswith("mms-tts-") for r in rows)
    assert all(r.duration_ms == 1000 for r in rows)
    for r in rows:
        assert r.storage_key.startswith("audio/")
        assert r.storage_key.endswith(f"/synthetic-{r.sha256[:12]}.opus")
        meta = store.objects[r.storage_key].metadata
        assert meta["model"].startswith("facebook/mms-tts-")
        assert meta["licence"] == "CC-BY-NC-4.0"

    rep = report(db)
    assert rep["verified_items_missing_audio"] == {"ki": 2, "sw": 1, "kln-nandi": 1}


def test_second_run_is_a_no_op(db: Session, tmp_path: Path) -> None:
    store = InMemoryObjectStore()
    run_batch(db, store, tmp_path)
    before = [(r.storage_key, r.id) for r in assets(db)]
    puts = store.puts
    plan, _ = plan_from_db(db, store, MODELS, None)
    assert plan.jobs == []
    assert plan.up_to_date == len(before)
    result = apply_jobs(db, store, plan.jobs, tmp_path, encoder=fake_encoder)
    assert result.status_changed == 0
    assert store.puts == puts
    assert [(r.storage_key, r.id) for r in assets(db)] == before


def test_text_change_replaces_the_synthetic_clip(db: Session, tmp_path: Path) -> None:
    store = InMemoryObjectStore()
    run_batch(db, store, tmp_path)
    item = db.get(Item, "ki.u01.l01.i01")
    assert item is not None
    old = [r.storage_key for r in assets(db) if r.item_id == item.id]
    item.prompt = {"text": "Nĩ wega", "audio": True}
    db.flush()
    jobs = run_batch(db, store, tmp_path)
    assert [(j.target_id, j.text) for j in jobs] == [("ki.u01.l01.i01", "Nĩ wega")]
    new = [r.storage_key for r in assets(db) if r.item_id == item.id]
    assert len(new) == 1 and new != old


def test_oversize_clip_aborts_before_any_upload(db: Session, tmp_path: Path) -> None:
    store = InMemoryObjectStore()
    plan, _ = plan_from_db(db, store, MODELS, None)
    fake_synth(plan.jobs, tmp_path)

    def too_big(path: Path) -> EncodedAudio:
        raise AudioTooLargeError(f"{path.name}: 50000 bytes > 40960")

    with pytest.raises(AudioTooLargeError):
        apply_jobs(db, store, plan.jobs, tmp_path, encoder=too_big)
    assert store.puts == 0
    assert assets(db) == []


def test_native_beats_synthetic(db: Session, tmp_path: Path) -> None:
    store = InMemoryObjectStore()
    run_batch(db, store, tmp_path / "wav")
    rec = tmp_path / "rec"
    rec.mkdir()
    (rec / "ki.u01.l01.i01.wav").write_bytes(b"a native recording")

    result = upload_native(
        db, store, [rec / "ki.u01.l01.i01.wav"], speaker="Test Speaker", encoder=fake_encoder
    )
    assert (result.uploaded, result.registered) == (1, 1)

    rows = [r for r in assets(db) if r.item_id == "ki.u01.l01.i01"]
    assert [(r.source, r.speaker) for r in rows] == [(AudioSource.native, "Test Speaker")]
    assert rows[0].storage_key.startswith("audio/ki/ki.u01.l01.i01/native-")

    plan, _ = plan_from_db(db, store, MODELS, None)
    assert ("item", "ki.u01.l01.i01") not in {(j.kind, j.target_id) for j in plan.jobs}
    again = upload_native(
        db, store, [rec / "ki.u01.l01.i01.wav"], speaker="Test Speaker", encoder=fake_encoder
    )
    assert (again.uploaded, again.registered) == (0, 0)


def test_a_stale_reviewer_clip_doesnt_block_synthetic_audio(db: Session, tmp_path: Path) -> None:
    """A reviewer recording made for an earlier revision of its item isn't served (owner decision
    2026-11-23), so the TTS batch treats the item as having no native clip."""
    store = InMemoryObjectStore()
    item = db.get(Item, "ki.u01.l01.i01")
    assert item is not None
    reviewer = User(email="reviewer@example.com")
    db.add(reviewer)
    db.flush()
    clip = AudioAsset(
        item_id=item.id,
        source=AudioSource.native,
        storage_key="audio/ki/ki.u01.l01.i01/native-aaaaaaaaaaaa.webm",
        sha256="a" * 64,
        recorded_by=reviewer.id,
        item_revision=item.revision,
    )
    db.add(clip)
    db.flush()
    plan, _ = plan_from_db(db, store, MODELS, None)
    assert ("item", item.id) not in {(j.kind, j.target_id) for j in plan.jobs}  # current: wins

    item.revision += 1  # the item's text changed after the recording
    db.flush()
    jobs = run_batch(db, store, tmp_path)
    assert ("item", item.id) in {(j.kind, j.target_id) for j in jobs}
    rows = [r for r in assets(db) if r.item_id == item.id]
    assert {r.source for r in rows} == {AudioSource.native, AudioSource.synthetic}
    # Neither is served: the reviewer clip is stale and the MMS clip is retired (P2).
    assert statuses(db)[item.id] == "missing"


def test_nandi_lexeme_recording_covers_its_items(db: Session, tmp_path: Path) -> None:
    store = InMemoryObjectStore()
    assert statuses(db)["kln-nandi.u01.l01.i01"] == "missing"
    (tmp_path / "kln-nandi.chamgei.m4a").write_bytes(b"chamgei recording")

    result = upload_native(
        db,
        store,
        [tmp_path / "kln-nandi.chamgei.m4a"],
        speaker="Test Speaker",
        encoder=fake_encoder,
    )
    assert (result.registered, result.fanned_out) == (1, 1)
    assert statuses(db)["kln-nandi.u01.l01.i01"] == "ready"
    keys = {r.storage_key for r in assets(db)}
    assert len(keys) == 1 and next(iter(keys)).startswith("audio/kln-nandi/kln-nandi.chamgei/")


def test_unknown_recording_id_aborts(db: Session, tmp_path: Path) -> None:
    store = InMemoryObjectStore()
    (tmp_path / "ki.u01.l01.i01.wav").write_bytes(b"ok")
    (tmp_path / "ki.nope.wav").write_bytes(b"typo")
    with pytest.raises(LookupError, match=r"ki\.nope\.wav"):
        upload_native(
            db,
            store,
            [tmp_path / "ki.u01.l01.i01.wav", tmp_path / "ki.nope.wav"],
            speaker="Test Speaker",
            encoder=fake_encoder,
        )
    assert store.puts == 0


def test_native_upload_needs_a_speaker_credit(db: Session, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="speaker"):
        upload_native(db, InMemoryObjectStore(), [], speaker=" ")
