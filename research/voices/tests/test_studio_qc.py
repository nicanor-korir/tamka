"""QC metrics on synthetic signals, and WAV validation."""

from __future__ import annotations

import array
import io
import math
import struct
import wave

import pytest

from tamka_voices.studio.qc import DBFS_FLOOR, analyse
from tamka_voices.studio.wavcheck import MAX_BYTES, WavError, encode_wav, parse_wav
from tests.studio_helpers import RATE, noise, sine, take_wav, to_int16

TEXT = "Asante sana"  # 10 letters


def test_silence_is_no_speech() -> None:
    qc = analyse(array.array("h", [0] * RATE), RATE, TEXT)
    assert qc.warnings == ["no_speech"]
    assert qc.peak_dbfs == DBFS_FLOOR and qc.speech_s == 0


def test_clean_take_has_no_warnings_and_right_numbers() -> None:
    pcm = parse_wav(take_wav(lead=0.3, speech=1.0, tail=0.3, amp=0.3))
    qc = analyse(pcm.samples, pcm.rate, TEXT)
    assert qc.warnings == []
    assert qc.duration_s == pytest.approx(1.6, abs=0.001)
    assert qc.leading_silence_s == pytest.approx(0.3, abs=0.03)
    assert qc.trailing_silence_s == pytest.approx(0.3, abs=0.03)
    assert qc.speech_s == pytest.approx(1.0, abs=0.05)
    assert qc.peak_dbfs == pytest.approx(20 * math.log10(0.3), abs=0.1)
    # A sine's RMS is 3 dB under its peak.
    assert qc.speech_dbfs == pytest.approx(qc.peak_dbfs - 3.01, abs=0.2)
    assert qc.noise_floor_dbfs < -70
    assert qc.snr_db > 50
    assert qc.clipped_samples == 0
    assert qc.letters == 10 and qc.letters_per_s == pytest.approx(10, rel=0.1)


def test_clipped_sine_warns_clipping() -> None:
    samples = to_int16(noise(0.3, 0.0002) + sine(1.0, 1.5) + noise(0.3, 0.0002))
    qc = analyse(samples, RATE, TEXT)
    assert "clipping" in qc.warnings
    assert qc.clipped_samples > 1000
    assert qc.peak_dbfs == pytest.approx(0.0, abs=0.01)


def test_quiet_sine_warns_too_quiet() -> None:
    samples = to_int16(noise(0.3, 0.00001) + sine(1.0, 0.004) + noise(0.3, 0.00001))
    qc = analyse(samples, RATE, TEXT)
    assert "too_quiet" in qc.warnings
    assert qc.peak_dbfs < -40


def test_silence_lengths() -> None:
    late = parse_wav(take_wav(lead=1.5, tail=1.4))
    assert {"long_lead_in", "long_tail"} <= set(analyse(late.samples, RATE, TEXT).warnings)
    cut = parse_wav(take_wav(lead=0.0, tail=0.0))
    assert {"no_lead_in", "no_tail"} <= set(analyse(cut.samples, RATE, TEXT).warnings)


def test_noise_floor_from_the_silence() -> None:
    samples = to_int16(noise(0.5, 0.03) + sine(1.0, 0.5) + noise(0.5, 0.03, seed=3))
    qc = analyse(samples, RATE, TEXT)
    assert "noisy" in qc.warnings
    # Uniform noise of amplitude a has RMS a/sqrt(3): 0.03 → about -35 dBFS.
    assert qc.noise_floor_dbfs == pytest.approx(-35.2, abs=1.5)


def test_duration_sanity_against_text_length() -> None:
    pcm = parse_wav(take_wav(speech=0.5))
    assert "too_fast" in analyse(pcm.samples, RATE, "x" * 30).warnings
    slow = parse_wav(take_wav(speech=4.0))
    assert "too_slow" in analyse(slow.samples, RATE, "Habari").warnings


# WAV validation ------------------------------------------------------------------------------


def _wav(channels: int = 1, width: int = 2, rate: int = RATE, seconds: float = 1.0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x00" * int(seconds * rate) * channels * width)
    return buf.getvalue()


def test_valid_wav_round_trip() -> None:
    samples = to_int16(sine(0.5, 0.5))
    pcm = parse_wav(encode_wav(samples, RATE))
    assert pcm.rate == RATE and list(pcm.samples) == list(samples)
    assert pcm.seconds == pytest.approx(0.5)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"not a wav at all" * 10, "not a WAV"),
        (_wav(channels=2), "2 channels"),
        (_wav(width=1), "8-bit"),
        (_wav(width=3), "24-bit"),
        (_wav(rate=8_000), "sample rate"),
        (_wav(rate=16_000, seconds=31), "the limit is 30 s"),
        (_wav(seconds=0.05), "too short"),
        (_wav()[:-1000], "truncated"),
    ],
)
def test_bad_wavs_are_refused(data: bytes, message: str) -> None:
    with pytest.raises(WavError, match=message):
        parse_wav(data)


def test_float_wav_is_refused() -> None:
    data = bytearray(_wav())
    struct.pack_into("<H", data, 20, 3)  # fmt chunk audio format: 3 = IEEE float
    with pytest.raises(WavError):
        parse_wav(bytes(data))


def test_too_big_is_refused() -> None:
    with pytest.raises(WavError, match="larger than 10 MB"):
        parse_wav(b"RIFF" + b"\x00" * MAX_BYTES)
