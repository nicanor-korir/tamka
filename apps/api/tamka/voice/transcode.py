"""Reviewer uploads → Ogg Opus, 24 kbps mono at 24 kHz (P2, owner 2026-11-23).

Browsers record WebM/Opus (Chrome, Firefox), Ogg/Opus (Firefox) or MP4/AAC (Safari). Every upload
is transcoded with ffmpeg to the same Opus settings as the offline pipeline
(`tamka_ml.tts.encode` imports `OPUS_ARGS` from here), stored as `.opus` with
`audio/ogg; codecs=opus`, so learners get one small format whatever the reviewer's browser.

Bounds, because the staging server is small (2 CPUs) and the input is untrusted:
- input ≤ 512 KB (a studio WAV take, R-11: ≤ 10 MB; checked before this runs), written to a
  private temp file (an MP4 needs a seekable input), read with the demuxer its magic bytes
  named and the `file` protocol only;
- ffmpeg runs single-threaded, at most `MAX_CONCURRENT` at a time per API process (a wait longer
  than `QUEUE_WAIT_S` answers 503 `transcoder_busy`), killed after `TIMEOUT_S`;
- output is cut at 16 s and anything longer than `MAX_SECONDS` (15 s) is refused.

Output is bit-exact for the same input (metadata stripped, `+bitexact`), so the same recording
uploaded twice gets the same key.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from typing import Protocol

# The offline pipeline's settings (docs/03 → Audio): Opus 24 kbps, mono, 24 kHz, speech tuning.
OPUS_ARGS = ("-c:a", "libopus", "-b:a", "24k", "-ac", "1", "-ar", "24000", "-application", "voip")
OPUS_CONTENT_TYPE = "audio/ogg; codecs=opus"
OPUS_EXT = "opus"

MAX_SECONDS = 15
CUT_SECONDS = 16  # ffmpeg stops writing here; anything that reaches it is over MAX_SECONDS
TIMEOUT_S = 20
MAX_CONCURRENT = 1
QUEUE_WAIT_S = 15
_OGG_RATE = 48_000  # Opus granule positions always count 48 kHz samples

# The sniffed container (voice.service.sniff) → the only ffmpeg demuxer allowed to read it.
# `audio/wav`: a studio take imported from a zip (R-11), checked by `tamka.voice.wav` first.
DEMUXERS = {"audio/webm": "matroska", "audio/ogg": "ogg", "audio/mp4": "mov", "audio/wav": "wav"}

_slots = threading.BoundedSemaphore(MAX_CONCURRENT)


class TranscodeError(Exception):
    """`code`: invalid_audio (ffmpeg couldn't read it), recording_too_long, transcoder_busy,
    transcoder_unavailable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class OpusClip:
    data: bytes
    sha256: str
    duration_ms: int


class Transcoder(Protocol):
    def __call__(self, data: bytes, container: str) -> OpusClip: ...


def ffmpeg_path() -> str | None:
    return os.environ.get("FFMPEG") or shutil.which("ffmpeg")


def ogg_opus_duration_ms(data: bytes) -> int:
    """Duration from the last page's granule position minus the OpusHead pre-skip."""
    last = data.rfind(b"OggS")
    if last < 0 or len(data) < last + 14:
        raise ValueError("not an Ogg stream")
    granule: int = struct.unpack_from("<q", data, last + 6)[0]
    head = data.find(b"OpusHead")
    pre_skip: int = struct.unpack_from("<H", data, head + 10)[0] if head >= 0 else 0
    return max(0, round((granule - pre_skip) * 1000 / _OGG_RATE))


def opus_clip(data: bytes) -> OpusClip:
    """Check ffmpeg's output and measure it."""
    if not data.startswith(b"OggS") or b"OpusHead" not in data[:200]:
        raise TranscodeError("invalid_audio", "That recording couldn't be converted.")
    duration = ogg_opus_duration_ms(data)
    if duration > MAX_SECONDS * 1000:
        raise TranscodeError(
            "recording_too_long", f"That recording is too long. Keep it under {MAX_SECONDS} s."
        )
    if duration == 0:
        raise TranscodeError("invalid_audio", "That recording has no sound in it.")
    return OpusClip(data, hashlib.sha256(data).hexdigest(), duration)


def command(ffmpeg: str, source: str, demuxer: str) -> list[str]:
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-threads",
        "1",
        "-protocol_whitelist",
        "file",
        "-f",
        demuxer,
        "-i",
        source,
        "-vn",
        "-sn",
        "-dn",
        "-map",
        "0:a:0",
        "-map_metadata",
        "-1",
        *OPUS_ARGS,
        "-t",
        str(CUT_SECONDS),
        "-fflags",
        "+bitexact",
        "-flags:a",
        "+bitexact",
        "-f",
        "ogg",
        "pipe:1",
    ]


def ffmpeg_transcode(data: bytes, container: str) -> OpusClip:
    """The real transcoder (the API's default; tests replace it, see `get_transcoder`)."""
    ffmpeg = ffmpeg_path()
    if ffmpeg is None:
        raise TranscodeError("transcoder_unavailable", "Recording is unavailable right now.")
    demuxer = DEMUXERS.get(container)
    if demuxer is None:
        raise TranscodeError("invalid_audio", "Send WebM, Ogg, MP4 or WAV audio.")
    if not _slots.acquire(timeout=QUEUE_WAIT_S):
        raise TranscodeError("transcoder_busy", "Tamka is busy. Try uploading again in a minute.")
    try:
        with tempfile.TemporaryDirectory(prefix="tamka-rec-") as tmp:
            source = os.path.join(tmp, "in")
            with open(source, "wb") as f:
                f.write(data)
            try:
                proc = subprocess.run(
                    command(ffmpeg, source, demuxer),
                    capture_output=True,
                    timeout=TIMEOUT_S,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise TranscodeError(
                    "invalid_audio", "That recording took too long to read."
                ) from exc
    finally:
        _slots.release()
    if proc.returncode != 0 or not proc.stdout:
        raise TranscodeError("invalid_audio", "That recording couldn't be read. Record it again.")
    return opus_clip(proc.stdout)


def get_transcoder() -> Transcoder:
    """FastAPI dependency (tests override it with a fake that needs no ffmpeg)."""
    return ffmpeg_transcode
