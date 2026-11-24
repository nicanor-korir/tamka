"""Test doubles shared by the API tests."""

import hashlib

from tamka.voice.transcode import OpusClip


def fake_transcode(data: bytes, container: str) -> OpusClip:
    """Stands in for ffmpeg (P2): a deterministic 'Opus' file per input, so the same upload gets
    the same key and a different one a different key. Real transcoding: tests/test_transcode.py."""
    out = b"OggS" + b"OpusHead" + hashlib.sha256(container.encode() + data).digest()
    return OpusClip(out, hashlib.sha256(out).hexdigest(), 1000)
