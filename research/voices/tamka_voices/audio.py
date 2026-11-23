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
    if sys.byteorder == "big":
        pcm.byteswap()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())
    tmp.replace(path)
    return len(pcm) / sample_rate


def wav_info(path: Path) -> tuple[int, int, float]:
    """(sample rate, channels, seconds) of a WAV file."""
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        return rate, w.getnchannels(), w.getnframes() / rate
