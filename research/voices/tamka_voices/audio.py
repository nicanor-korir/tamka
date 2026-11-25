"""16-bit mono WAV in and out with the standard library (no numpy on the Mac)."""

from __future__ import annotations

import array
import sys
import wave
from collections.abc import Iterable
from pathlib import Path


def write_wav(path: Path, samples: Iterable[float], sample_rate: int) -> float:
    """Write float samples in [-1, 1] as 16-bit mono PCM; returns the duration in seconds.

    Writes to a `.part` file first, so an interrupted run never leaves a half clip behind.
    """
    pcm = array.array("h", (round(max(-1.0, min(1.0, float(s))) * 32767) for s in samples))
    return write_pcm16(path, pcm, sample_rate)


def write_pcm16(path: Path, pcm: array.array[int], sample_rate: int) -> float:
    """Write int16 samples as 16-bit mono PCM (atomically); returns the duration in seconds."""
    data = array.array("h", pcm)
    if sys.byteorder == "big":
        data.byteswap()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(data.tobytes())
    tmp.replace(path)
    return len(data) / sample_rate


def read_pcm16(path: Path) -> tuple[int, array.array[int]]:
    """(sample rate, int16 samples) of a 16-bit mono PCM WAV. Anything else is a ValueError."""
    with wave.open(str(path), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2 or w.getcomptype() != "NONE":
            raise ValueError(f"{path.name}: not 16-bit mono PCM")
        rate = w.getframerate()
        raw = w.readframes(w.getnframes())
    samples = array.array("h")
    samples.frombytes(raw)
    if sys.byteorder == "big":
        samples.byteswap()
    return rate, samples


def wav_info(path: Path) -> tuple[int, int, float]:
    """(sample rate, channels, seconds) of a WAV file."""
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        return rate, w.getnchannels(), w.getnframes() / rate
