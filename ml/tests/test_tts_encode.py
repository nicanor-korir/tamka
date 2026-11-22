"""Opus encoding (real ffmpeg when available) and the 40 KB budget."""

import math
import shutil
import struct
import wave
from pathlib import Path

import pytest

from tamka_ml.tts.encode import (
    MAX_AUDIO_BYTES,
    AudioTooLargeError,
    check_encoded,
    ogg_opus_duration_ms,
    to_opus,
)
from tests.conftest import fake_ogg

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def write_tone(path: Path, seconds: float, rate: int = 16_000) -> Path:
    frames = b"".join(
        struct.pack("<h", int(8000 * math.sin(2 * math.pi * 220 * n / rate)))
        for n in range(int(seconds * rate))
    )
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return path


@needs_ffmpeg
def test_short_clip_encodes_small_and_deterministic(tmp_path: Path) -> None:
    wav = write_tone(tmp_path / "a.wav", 1.5)
    first, second = to_opus(wav), to_opus(wav)
    assert first.data.startswith(b"OggS")
    assert b"OpusHead" in first.data
    assert len(first.data) <= MAX_AUDIO_BYTES
    assert first.sha256 == second.sha256  # bit-exact: re-encoding gives the same key
    assert abs(first.duration_ms - 1500) <= 30


@needs_ffmpeg
def test_oversize_clip_fails_loudly(tmp_path: Path) -> None:
    wav = write_tone(tmp_path / "long.wav", 3.0)
    with pytest.raises(AudioTooLargeError, match="bytes >"):
        to_opus(wav, max_bytes=2_000)


def test_size_check_without_ffmpeg() -> None:
    check_encoded(fake_ogg(b"x" * 100), label="ok")
    with pytest.raises(AudioTooLargeError):
        check_encoded(fake_ogg(b"x" * MAX_AUDIO_BYTES), label="big")
    with pytest.raises(ValueError, match="not an Ogg"):
        check_encoded(b"RIFF....", label="wav")


def test_duration_from_granule_minus_pre_skip() -> None:
    assert ogg_opus_duration_ms(fake_ogg(b"")) == 1000
