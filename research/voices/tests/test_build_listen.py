"""listen.html: one row per clip, embedded audio, no external requests, no Nandi score."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from tamka_voices import DEFAULT_LOCK
from tamka_voices.build_listen import build, main
from tamka_voices.check_asr import NANDI_NOTE
from tamka_voices.check_asr import run as check
from tamka_voices.lock import Lock
from tamka_voices.synth_stock import read_jsonl
from tamka_voices.synth_stock import run as synth
from tests.conftest import FakeAsr, FakeTts


def make_out(content_dir: Path, lock: Lock, out: Path) -> None:
    backends = {"kakara": FakeTts(["female", "male"]), "sauti-tts": FakeTts(["default"])}
    synth(content_dir, out, lock, lambda pin, _d: backends[pin.name], log=lambda _: None)
    heard = {Path(c["file"]).stem: c["text"] for c in read_jsonl(out / "manifest.jsonl")}
    check(out, lock, lambda _pin, _d: FakeAsr(heard), log=lambda _: None)


def test_one_row_per_clip_with_player_and_inputs(
    content_dir: Path, lock: Lock, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    make_out(content_dir, lock, out)
    clips = read_jsonl(out / "manifest.jsonl")
    page = build(clips, read_jsonl(out / "asr.jsonl"), out, ["Credit line"])
    assert page.count("<tr data-clip=") == len(clips)
    assert page.count("<audio controls") == len(clips)
    assert page.count("data:audio/wav;base64,") == len(clips)
    assert page.count("<select") == len(clips) and page.count('type="text"') == len(clips)
    assert page.count("<label") == 2 * len(clips)  # every input is labelled
    assert 'id="save"' in page and "Save as CSV" in page and "text/csv" in page
    assert 'aria-live="polite"' in page
    assert "Credit line" in page
    assert "0.0% </strong>" not in page and "<strong>0.0%</strong> CER" in page  # sw scored


def test_no_external_requests(content_dir: Path, lock: Lock, tmp_path: Path) -> None:
    out = tmp_path / "out"
    make_out(content_dir, lock, out)
    page = build(read_jsonl(out / "manifest.jsonl"), read_jsonl(out / "asr.jsonl"), out)
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", page)
    assert "@import" not in page and "url(" not in page
    assert "default-src 'none'" in page  # the CSP forbids anything we missed


def test_nandi_never_shows_a_number(content_dir: Path, lock: Lock, tmp_path: Path) -> None:
    out = tmp_path / "out"
    make_out(content_dir, lock, out)
    clips = read_jsonl(out / "manifest.jsonl")
    asr = read_jsonl(out / "asr.jsonl")
    for row in asr:  # even if a number sneaked into the data, the page must not show it
        if row["language"] == "kln-nandi":
            row["cer"] = 0.1234
    page = build(clips, asr, out)
    for row in re.findall(r'<tr data-clip="kln-nandi-.*?</tr>', page, flags=re.S):
        assert NANDI_NOTE in row
        assert "CER" not in row and "12.3%" not in row
        assert 'data-cer=""' in row
    assert "sauti-asr: blocked, not run" in page


def test_text_is_escaped(content_dir: Path, lock: Lock, tmp_path: Path) -> None:
    out = tmp_path / "out"
    make_out(content_dir, lock, out)
    clips = read_jsonl(out / "manifest.jsonl")
    clips[0]["text"] = '<script>alert("x")</script>'
    page = build(clips, [], out)
    assert '<script>alert("x")' not in page
    assert "&lt;script&gt;" in page


def test_main_writes_listen_html(content_dir: Path, lock: Lock, tmp_path: Path) -> None:
    out = tmp_path / "out"
    make_out(content_dir, lock, out)
    lock_copy = tmp_path / "lock"
    shutil.copy(DEFAULT_LOCK, lock_copy)
    assert main(["--out", str(out), "--lock", str(lock_copy)]) == 0
    page = (out / "listen.html").read_text("utf-8")
    assert "Kakara by KalenjinAI" in page and "Sauti TTS (msingiai/dia)" in page
    assert "Whisper large-v3 by OpenAI" in page
    assert main(["--out", str(tmp_path / "empty"), "--lock", str(lock_copy)]) == 2
