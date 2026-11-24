"""Uploaded takes: 16-bit PCM mono WAV only, with sane limits. Anything else is refused."""

from __future__ import annotations

import array
import io
import struct
import sys
import wave
from dataclasses import dataclass

MAX_BYTES = 10 * 1024 * 1024  # 10 MB; 30 s at 48 kHz 16-bit mono is ~2.9 MB
MAX_SECONDS = 30.0
MIN_SECONDS = 0.2
MIN_RATE = 16_000
MAX_RATE = 96_000


class WavError(ValueError):
    """The upload is not a take the studio keeps; the message says why."""


@dataclass(frozen=True)
class Pcm:
    rate: int
    samples: array.array[int]  # int16

    @property
    def seconds(self) -> float:
        return len(self.samples) / self.rate


def parse_wav(data: bytes) -> Pcm:
    if len(data) > MAX_BYTES:
        raise WavError(f"larger than {MAX_BYTES // (1024 * 1024)} MB")
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise WavError("not a WAV file")
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            channels, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            comptype, frames = w.getcomptype(), w.getnframes()
            if comptype != "NONE":
                raise WavError("not PCM")
            if channels != 1:
                raise WavError(f"{channels} channels; record mono")
            if width != 2:
                raise WavError(f"{8 * width}-bit samples; expected 16-bit PCM")
            if not MIN_RATE <= rate <= MAX_RATE:
                raise WavError(f"sample rate {rate} Hz outside {MIN_RATE}-{MAX_RATE} Hz")
            if frames / rate > MAX_SECONDS:
                raise WavError(f"{frames / rate:.1f} s; the limit is {MAX_SECONDS:.0f} s")
            raw = w.readframes(frames)
    except WavError:
        raise
    except (wave.Error, EOFError, RuntimeError, ValueError, struct.error) as exc:
        # The wave module raises all of these on malformed chunks.
        raise WavError(f"not a PCM WAV file ({type(exc).__name__}: {exc})") from exc
    if len(raw) != frames * 2:
        raise WavError("the WAV data is truncated")
    samples = array.array("h")
    samples.frombytes(raw)
    if sys.byteorder == "big":
        samples.byteswap()
    pcm = Pcm(rate=rate, samples=samples)
    if pcm.seconds < MIN_SECONDS:
        raise WavError(f"{pcm.seconds:.2f} s; too short to be a take")
    return pcm


def encode_wav(samples: array.array[int], rate: int) -> bytes:
    """16-bit mono PCM WAV bytes (used by the tests and to normalise what is stored)."""
    pcm = array.array("h", samples)
    if sys.byteorder == "big":
        pcm.byteswap()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()
