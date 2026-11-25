"""WAV checks for imported studio takes (R-11): the studio's own rules, ported.

The same limits as `research/voices/tamka_voices/studio/wavcheck.py` (the studio only keeps takes
that pass them), so a zip exported from the studio passes here unless it was changed: 16-bit PCM,
mono, 16-96 kHz, 0.2-30 s, at most 10 MB. Only the header and the data length are checked; ffmpeg
reads the samples next (`tamka.voice.transcode`).
"""

from __future__ import annotations

import io
import struct
import wave
from dataclasses import dataclass

MAX_BYTES = 10 * 1024 * 1024
MAX_SECONDS = 30.0
MIN_SECONDS = 0.2
MIN_RATE = 16_000
MAX_RATE = 96_000


class WavError(ValueError):
    """Not a take the studio would have kept; the message says why."""


@dataclass(frozen=True)
class WavInfo:
    rate: int
    frames: int

    @property
    def seconds(self) -> float:
        return self.frames / self.rate


def check_wav(data: bytes) -> WavInfo:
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
                raise WavError(f"{channels} channels; expected mono")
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
        raise WavError(f"not a PCM WAV file ({type(exc).__name__})") from exc
    if len(raw) != frames * 2:
        raise WavError("the WAV data is truncated")
    info = WavInfo(rate=rate, frames=frames)
    if info.seconds < MIN_SECONDS:
        raise WavError(f"{info.seconds:.2f} s; too short to be a take")
    return info
