"""Encode audio to Ogg Opus (24 kbps, mono, 24 kHz) with ffmpeg, and enforce the 40 KB budget."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

# The API transcodes reviewer uploads with the same settings (P2): one definition for both.
from tamka.voice.transcode import OPUS_ARGS as OPUS_ARGS
from tamka.voice.transcode import ogg_opus_duration_ms as ogg_opus_duration_ms

MAX_AUDIO_BYTES = 40 * 1024  # docs/03 → Quality targets: audio ≤ 40 KB per item


class AudioTooLargeError(ValueError):
    pass


@dataclass(frozen=True)
class EncodedAudio:
    data: bytes
    sha256: str
    duration_ms: int


def ffmpeg_path() -> str:
    found = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if not found:
        raise RuntimeError("ffmpeg not found: install it or set FFMPEG=/path/to/ffmpeg")
    return found


def to_opus(source: Path, *, max_bytes: int = MAX_AUDIO_BYTES) -> EncodedAudio:
    """Encode any audio file ffmpeg can read. Metadata is stripped so the bytes (and the hash)
    depend only on the audio."""
    cmd = [
        ffmpeg_path(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-i",
        str(source),
        "-vn",
        "-map_metadata",
        "-1",
        *OPUS_ARGS,
        "-fflags",
        "+bitexact",
        "-flags:a",
        "+bitexact",
        "-f",
        "ogg",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed on {source}: {proc.stderr.decode(errors='replace')}")
    return check_encoded(proc.stdout, label=str(source), max_bytes=max_bytes)


def check_encoded(data: bytes, *, label: str, max_bytes: int = MAX_AUDIO_BYTES) -> EncodedAudio:
    if not data.startswith(b"OggS"):
        raise ValueError(f"{label}: not an Ogg stream")
    if len(data) > max_bytes:
        raise AudioTooLargeError(
            f"{label}: {len(data)} bytes > {max_bytes} (≈{max_bytes * 8 // 24_000} s at 24 kbps). "
            "Shorten the clip or split the item."
        )
    return EncodedAudio(data, hashlib.sha256(data).hexdigest(), ogg_opus_duration_ms(data))
