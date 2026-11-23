"""check_asr with fake ASR: CER for Kiswahili, no number for Nandi, blocked checkers never run."""

from __future__ import annotations

from pathlib import Path

import pytest

from tamka_voices.backends import AsrBackend
from tamka_voices.check_asr import NANDI_NOTE, AsrFactory, run, summary
from tamka_voices.lock import Lock, ModelPin, load_lock
from tamka_voices.synth_stock import read_jsonl
from tamka_voices.synth_stock import run as synth
from tests.conftest import FakeAsr, FakeTts


@pytest.fixture
def out(content_dir: Path, lock: Lock, tmp_path: Path) -> Path:
    out = tmp_path / "out"
    backends = {"kakara": FakeTts(["female"]), "sauti-tts": FakeTts(["default"])}
    synth(content_dir, out, lock, lambda pin, _dir: backends[pin.name], log=lambda _: None)
    return out


def heard_by_stem(out: Path) -> dict[str, str]:
    """The fake ASR hears each Kiswahili clip with one wrong letter, each Nandi clip as 'chamge'."""
    heard = {}
    for clip in read_jsonl(out / "manifest.jsonl"):
        stem = Path(clip["file"]).stem
        heard[stem] = clip["text"][:-1] + "x" if clip["language"] == "sw" else "chamge"
    return heard


def factory(asr: FakeAsr, built: list[str]) -> AsrFactory:
    def make(pin: ModelPin, model_dir: Path) -> AsrBackend:
        built.append(pin.name)
        return asr

    return make


def test_kiswahili_gets_a_cer_and_nandi_only_a_transcript(out: Path, lock: Lock) -> None:
    asr = FakeAsr(heard_by_stem(out))
    built: list[str] = []
    rows = run(out, lock, factory(asr, built), log=lambda _: None)
    whisper = [r for r in rows if r["checker"] == "whisper-large-v3"]
    sw = [r for r in whisper if r["language"] == "sw"]
    nandi = [r for r in whisper if r["language"] == "kln-nandi"]
    assert sw and nandi
    for r in sw:
        assert r["status"] == "scored"
        assert r["cer"] == pytest.approx(1 / len(r["text"].rstrip("?")), abs=0.2)
        assert r["revision"] == lock.models["whisper-large-v3"].revision
    for r in nandi:
        assert r["cer"] is None  # never a number for Nandi
        assert r["status"] == "not_reliable"
        assert r["note"] == NANDI_NOTE
        assert r["transcript"] == "chamge"
    # Whisper has no Kalenjin token: Swahili is the stand-in for both languages.
    assert {lang for _, lang in asr.calls} == {"swahili"}
    assert built == ["whisper-large-v3"]


def test_blocked_sauti_asr_is_recorded_and_never_built(out: Path, lock: Lock) -> None:
    built: list[str] = []
    rows = run(out, lock, factory(FakeAsr({}), built), log=lambda _: None)
    sauti = [r for r in rows if r["checker"] == "sauti-asr"]
    assert sauti and all(r["status"] == "blocked" for r in sauti)
    assert all(r["transcript"] is None and r["cer"] is None for r in sauti)
    assert all(r["language"] == "sw" for r in sauti)  # Kiswahili only
    assert "sauti-asr" not in built


def test_an_approved_sauti_asr_runs_on_kiswahili_only(out: Path, lock: Lock) -> None:
    lock.raw["models"][3]["status"] = "approved"
    lock.save()
    asr = FakeAsr(heard_by_stem(out))
    built: list[str] = []
    rows = run(out, load_lock(lock.path), factory(asr, built), log=lambda _: None)
    sauti = [r for r in rows if r["checker"] == "sauti-asr"]
    assert sauti and all(r["status"] == "scored" for r in sauti)
    assert sorted(built) == ["sauti-asr", "whisper-large-v3"]


def test_rerun_skips_done_rows(out: Path, lock: Lock) -> None:
    run(out, lock, factory(FakeAsr(heard_by_stem(out)), []), log=lambda _: None)
    again = FakeAsr({})
    run(out, lock, factory(again, []), log=lambda _: None)
    assert again.calls == []


def test_summary_has_no_nandi_number(out: Path, lock: Lock) -> None:
    rows = run(out, lock, factory(FakeAsr(heard_by_stem(out)), []), log=lambda _: None)
    text = summary(rows, read_jsonl(out / "manifest.jsonl"))
    assert "sauti-tts/default by whisper-large-v3" in text
    assert "kakara" not in text
    assert NANDI_NOTE in text


def test_no_clips_is_an_error(lock: Lock, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        run(tmp_path, lock, factory(FakeAsr({}), []), log=lambda _: None)
