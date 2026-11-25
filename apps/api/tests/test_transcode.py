"""P2: every reviewer upload is transcoded to Ogg Opus 24 kbps mono 24 kHz with the real ffmpeg.

The inputs are made by ffmpeg itself (a sine tone) in the containers browsers record: WebM/Opus
(Chrome, Firefox), Ogg/Opus (Firefox) and MP4/AAC (Safari, not fast-start). CI installs ffmpeg
for the API job; locally the tests skip without it.
"""

import os
import subprocess
from pathlib import Path

import pytest

from tamka.voice import transcode
from tamka.voice.transcode import (
    MAX_SECONDS,
    OPUS_ARGS,
    TranscodeError,
    ffmpeg_path,
    ffmpeg_transcode,
    ogg_opus_duration_ms,
)

FFMPEG = ffmpeg_path()
if FFMPEG is None and os.environ.get("CI"):
    raise RuntimeError("CI needs ffmpeg for the transcoder tests (apt-get install ffmpeg)")
needs_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")

CODECS = {"webm": "libopus", "ogg": "libopus", "m4a": "aac"}


def tone(tmp_path: Path, ext: str, seconds: float) -> bytes:
    assert FFMPEG is not None
    out = tmp_path / f"tone-{seconds}.{ext}"
    subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         f"sine=frequency=330:duration={seconds}", "-c:a", CODECS[ext], str(out)],
        check=True,
    )  # fmt: skip
    return out.read_bytes()


def test_the_settings_match_the_offline_pipeline() -> None:
    assert OPUS_ARGS == (
        "-c:a", "libopus", "-b:a", "24k", "-ac", "1", "-ar", "24000", "-application", "voip",
    )  # fmt: skip


@needs_ffmpeg
@pytest.mark.parametrize(
    ("ext", "container"), [("webm", "audio/webm"), ("ogg", "audio/ogg"), ("m4a", "audio/mp4")]
)
def test_browser_recordings_become_opus(tmp_path: Path, ext: str, container: str) -> None:
    data = tone(tmp_path, ext, 1.5)
    clip = ffmpeg_transcode(data, container)
    assert clip.data.startswith(b"OggS") and b"OpusHead" in clip.data[:200]
    assert 1400 <= clip.duration_ms <= 1600
    assert clip.duration_ms == ogg_opus_duration_ms(clip.data)
    assert len(clip.data) < 10_000  # 24 kbps: about 3 KB per second
    assert ffmpeg_transcode(data, container).sha256 == clip.sha256  # bit-exact


@needs_ffmpeg
def test_too_long_wrong_or_broken_input_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TranscodeError) as err:
        ffmpeg_transcode(tone(tmp_path, "webm", MAX_SECONDS + 3), "audio/webm")
    assert err.value.code == "recording_too_long"
    for data, container in (
        (b"\x1a\x45\xdf\xa3" + b"\x00" * 200, "audio/webm"),  # a header and nothing else
        (tone(tmp_path, "m4a", 1), "audio/webm"),  # an MP4 claiming to be WebM
        (b"OggS" + b"\x00" * 50, "audio/wav"),
    ):
        with pytest.raises(TranscodeError) as err:
            ffmpeg_transcode(data, container)
        assert err.value.code == "invalid_audio"


def test_no_ffmpeg_means_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcode, "ffmpeg_path", lambda: None)
    with pytest.raises(TranscodeError) as err:
        ffmpeg_transcode(b"OggS", "audio/ogg")
    assert err.value.code == "transcoder_unavailable"


def test_a_busy_transcoder_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcode, "ffmpeg_path", lambda: "/bin/false")
    monkeypatch.setattr(transcode, "QUEUE_WAIT_S", 0.01)
    assert transcode._slots.acquire(timeout=1)
    try:
        with pytest.raises(TranscodeError) as err:
            ffmpeg_transcode(b"OggS", "audio/ogg")
        assert err.value.code == "transcoder_busy"
    finally:
        transcode._slots.release()


@needs_ffmpeg
def test_a_studio_wav_take_becomes_opus() -> None:
    """R-11: studio takes (16-bit mono PCM WAV, 48 kHz) are imported through the same settings."""
    from tests.test_studio_import import tone

    wav = tone(1.2)
    clip = ffmpeg_transcode(wav, "audio/wav")
    assert clip.data.startswith(b"OggS") and b"OpusHead" in clip.data[:200]
    assert 1100 <= clip.duration_ms <= 1300
    assert ffmpeg_transcode(wav, "audio/wav").sha256 == clip.sha256  # the same take, the same key
    with pytest.raises(TranscodeError) as err:
        ffmpeg_transcode(b"RIFF" + b"\x00" * 60, "audio/wav")
    assert err.value.code == "invalid_audio"


def test_ffmpeg_reads_only_the_named_demuxer_from_a_file() -> None:
    cmd = transcode.command("ffmpeg", "/tmp/x/in", "mov")
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert cmd[cmd.index("-f") + 1] == "mov"
    assert cmd[cmd.index("-threads") + 1] == "1"
    assert cmd[-1] == "pipe:1" and "-t" in cmd
