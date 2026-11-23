"""synth_stock with fake TTS backends: right model per language, 24 kHz WAVs, manifest, resume."""

from __future__ import annotations

from pathlib import Path

import pytest

from tamka_voices.audio import wav_info
from tamka_voices.backends import TtsBackend, kakara_speed
from tamka_voices.lock import Lock, LockError, ModelPin, load_lock
from tamka_voices.synth_stock import Gate, TtsFactory, read_jsonl, run
from tests.conftest import FakeTts


def fakes() -> dict[str, FakeTts]:
    return {"kakara": FakeTts(["female", "male", "blend"]), "sauti-tts": FakeTts(["default"])}


def factory(backends: dict[str, FakeTts]) -> TtsFactory:
    def make(pin: ModelPin, model_dir: Path) -> TtsBackend:
        assert model_dir.name == pin.name
        return backends[pin.name]

    return make


def test_each_language_uses_its_stock_model_in_every_voice(
    content_dir: Path, lock: Lock, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    backends = fakes()
    rows = run(content_dir, out, lock, factory(backends), log=lambda _: None)
    sw = [r for r in rows if r["language"] == "sw"]
    nandi = [r for r in rows if r["language"] == "kln-nandi"]
    assert {r["model"] for r in sw} == {"sauti-tts"}
    assert {r["model"] for r in nandi} == {"kakara"}
    assert len(sw) == 2  # Habari, Habari yako? x one voice
    assert len(nandi) == 2 * 3  # Chamgei, the NFC fixture x three voices
    assert {t for t, _, _ in backends["sauti-tts"].calls} == {"Habari", "Habari yako?"}


def test_manifest_rows_have_the_required_fields_and_24khz_files(
    content_dir: Path, lock: Lock, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    run(content_dir, out, lock, factory(fakes()), log=lambda _: None)
    manifest = read_jsonl(out / "manifest.jsonl")
    for row in manifest:
        for field in ("id", "text", "language", "model", "revision", "seconds"):
            assert row[field] not in (None, ""), field
        assert row["revision"] == lock.models[row["model"]].revision
        rate, channels, seconds = wav_info(out / row["file"])
        assert (rate, channels) == (24_000, 1)
        assert row["seconds"] == pytest.approx(seconds, abs=1e-3)
        assert row["sources"]


def test_rerun_keeps_existing_clips_and_force_redoes_them(
    content_dir: Path, lock: Lock, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    run(content_dir, out, lock, factory(fakes()), log=lambda _: None)
    again = fakes()
    run(content_dir, out, lock, factory(again), log=lambda _: None)
    assert again["kakara"].calls == [] and again["sauti-tts"].calls == []
    run(content_dir, out, lock, factory(again), force=True, log=lambda _: None)
    assert len(again["sauti-tts"].calls) == 2


def test_wrong_sample_rate_is_an_error(content_dir: Path, lock: Lock, tmp_path: Path) -> None:
    backends = {"kakara": FakeTts(["female"]), "sauti-tts": FakeTts(["default"], rate=44_100)}
    with pytest.raises(ValueError, match="24000 Hz"):
        run(content_dir, tmp_path / "out", lock, factory(backends), log=lambda _: None)


def test_a_blocked_stock_model_is_refused(content_dir: Path, lock: Lock, tmp_path: Path) -> None:
    lock.raw["models"][0]["status"] = "blocked"
    lock.raw["models"][0]["reason"] = "test"
    lock.save()
    with pytest.raises(LockError, match="kakara"):
        run(
            content_dir,
            tmp_path / "out",
            load_lock(lock.path),
            factory(fakes()),
            log=lambda _: None,
        )


def test_unknown_language_is_refused(content_dir: Path, lock: Lock, tmp_path: Path) -> None:
    with pytest.raises(LockError, match="no stock TTS"):
        run(content_dir, tmp_path / "out", lock, factory(fakes()), langs=["ki"], log=lambda _: None)


def test_kakara_speed_follows_the_card() -> None:
    assert kakara_speed("Chamgei") == 1.2
    assert kakara_speed("one two three four") == 1.0


def test_asr_gate_rerolls_kiswahili_until_a_take_passes(
    content_dir: Path, lock: Lock, tmp_path: Path
) -> None:
    heard = iter(["babble babble", "Habari", "kwa hivyo", "Habari yako"])
    calls: list[Path] = []

    def transcribe(wav: Path) -> str:
        calls.append(wav)
        return next(heard)

    backends = fakes()
    gate = Gate(transcribe=transcribe, checker="whisper-large-v3", max_attempts=2, accept_cer=0.1)
    rows = run(
        content_dir, tmp_path / "out", lock, factory(backends), log=lambda _: None, gate=gate
    )
    sw = {r["text"]: r for r in rows if r["language"] == "sw"}
    first = sw["Habari"]["params"]["gate"]
    assert first["cers"][1] == 0.0 and len(first["cers"]) == 2 and first["kept_cer"] == 0.0
    second = sw["Habari yako?"]["params"]["gate"]
    assert len(second["cers"]) == 2 and second["kept_cer"] == min(second["cers"])
    seeds = [s for t, _, s in backends["sauti-tts"].calls if t == "Habari"]
    assert len(set(seeds)) == 2  # a new seed per attempt
    assert len(calls) == 4  # Nandi is never gated
    assert all("gate" not in r["params"] for r in rows if r["language"] == "kln-nandi")
