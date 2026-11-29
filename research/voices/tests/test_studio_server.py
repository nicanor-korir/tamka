"""The studio server, called as a function (no socket): safety, consent, takes, report."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tamka_voices import REPO_ROOT
from tamka_voices.studio import STATIC_DIR, StudioPaths, server
from tamka_voices.studio.__main__ import delete_speaker
from tamka_voices.studio.__main__ import main as cli
from tamka_voices.studio.report import render, totals
from tamka_voices.studio.server import CSP, STATIC_FILES, StudioApp
from tamka_voices.studio.store import CONSENT_TEXT, Store, StoreError
from tests.studio_helpers import (
    HOST_HEADERS,
    PORT,
    consent,
    get,
    make_paths,
    post_json,
    post_take,
    take_wav,
    write_clean_eval,
)


@pytest.fixture
def paths(tmp_path: Path) -> StudioPaths:
    return make_paths(tmp_path)


@pytest.fixture
def app(paths: StudioPaths) -> StudioApp:
    return StudioApp(paths, PORT)


def records(paths: StudioPaths, speaker: str = "owner", lang: str = "sw") -> list[dict[str, Any]]:
    path = paths.recordings / speaker / lang / "takes.jsonl"
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


# safety ------------------------------------------------------------------------------------


def test_binds_127_0_0_1_only_and_moves_to_a_free_port(
    paths: StudioPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, int]] = []

    class FakeServer:
        def __init__(self, address: tuple[str, int], handler: Any) -> None:
            calls.append(address)
            if address[1] == PORT:
                raise OSError("in use")
            self.handler = handler
            self.daemon_threads = False

    monkeypatch.setattr(server, "ThreadingHTTPServer", FakeServer)
    bound: Any = server.bind(paths, PORT)
    assert calls == [("127.0.0.1", PORT), ("127.0.0.1", PORT + 1)]
    assert bound.handler.app.port == PORT + 1
    assert server.HOST == "127.0.0.1"


def test_other_hosts_and_origins_are_refused(app: StudioApp) -> None:
    assert get(app, "/", {"host": "evil.example:8765"}).status == 403
    assert get(app, "/", {"host": "127.0.0.1:9999"}).status == 403
    assert get(app, "/", {"host": f"localhost:{PORT}"}).status == 200
    bad = post_json(app, "/api/consent", {}, {"origin": "https://evil.example"})
    assert bad.status == 403
    no_origin = {"host": HOST_HEADERS["host"], "content-type": "application/json"}
    assert app.handle("POST", "/api/consent", no_origin, b"{}").status == 403


def test_only_listed_static_files_are_served(app: StudioApp) -> None:
    for route in STATIC_FILES:
        assert get(app, route).status == 200, route
    for path in (
        "/static/../../pyproject.toml",
        "/static/%2e%2e/tamka_voices/__init__.py",
        "/index.html/../../README.md",
        "/recordings/owner/consent.json",
        "/static/other.js",
    ):
        assert get(app, path).status == 404, path


@pytest.mark.parametrize(
    "query",
    [
        "speaker=../x&lang=sw&id=sw-a",
        "speaker=owner&lang=../../x&id=sw-a",
        "speaker=owner&lang=sw&id=../../../etc/passwd",
        "speaker=owner&lang=sw&id=%2e%2e%2fconsent",
        "speaker=Owner&lang=sw&id=sw-a",
        "speaker=&lang=sw&id=sw-a",
    ],
)
def test_audio_paths_outside_the_folder_are_refused(app: StudioApp, query: str) -> None:
    assert get(app, f"/api/audio?{query}").status == 400


def test_symlink_out_of_the_recordings_folder_is_refused(
    paths: StudioPaths, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    paths.recordings.mkdir(parents=True)
    os.symlink(outside, paths.recordings / "owner")
    with pytest.raises(StoreError) as caught:
        Store(paths.recordings).wav_path("owner", "sw", "sw-a")
    assert caught.value.status == 403


def test_page_has_a_strict_csp_and_no_external_urls(app: StudioApp) -> None:
    assert "default-src 'none'" in CSP and "connect-src 'self'" in CSP
    for name in ("index.html", "studio.js", "studio.css", "qc.js", "recorder-worklet.js"):
        body = (STATIC_DIR / name).read_text("utf-8")
        assert "http://" not in body and "https://" not in body, name
        assert "//cdn" not in body, name


# consent -----------------------------------------------------------------------------------


def test_recording_is_blocked_until_required_consent(app: StudioApp, paths: StudioPaths) -> None:
    refused = post_take(app, "speaker=owner&lang=sw&id=sw-a", take_wav())
    assert refused.status == 403 and "consent_required" in refused.json()["error"]
    missing = post_json(
        app, "/api/consent", {"speaker": "owner", "answers": {"adult": True, "train_tts": False}}
    )
    assert missing.status == 400
    assert not (paths.recordings / "owner" / "consent.json").exists()
    assert consent(app).status == 200
    assert post_take(app, "speaker=owner&lang=sw&id=sw-a", take_wav()).status == 201


def test_consent_record_has_date_text_and_unticked_defaults(
    app: StudioApp, paths: StudioPaths
) -> None:
    consent(app)
    saved = json.loads((paths.recordings / "owner" / "consent.json").read_text("utf-8"))
    assert saved["agreed"] == {
        "adult": True,
        "train_tts": True,
        "product_voice": False,
        "credit": False,
        "share_recordings": False,
    }
    assert saved["date"] and saved["version"] == "studio-consent-v2"
    assert saved["credit_name"] is None
    assert saved["text"] == CONSENT_TEXT
    speakers = get(app, "/api/speakers").json()["speakers"]
    assert speakers == [{"name": "owner", "consent": True}]
    assert (
        post_json(app, "/api/consent", {"speaker": "x", "answers": {"other": True}}).status == 400
    )
    bad_name = {"speaker": "../evil", "answers": {"adult": True, "train_tts": True}}
    assert post_json(app, "/api/consent", bad_name).status == 400


# takes -------------------------------------------------------------------------------------


def test_take_accept_metadata_and_takes_log(app: StudioApp, paths: StudioPaths) -> None:
    consent(app)
    query = "speaker=owner&lang=sw&id=sw-b&device=USB%20Mic%0A(Front)"
    first = post_take(app, query, take_wav())
    second = post_take(app, query, take_wav(lead=1.5))
    assert first.status == second.status == 201
    assert second.json()["take"]["take"] == 2
    assert "long_lead_in" in second.json()["take"]["warnings"]
    wav_dir = paths.recordings / "owner" / "sw" / "wav"
    assert sorted(p.name for p in wav_dir.iterdir()) == ["sw-b.take1.wav", "sw-b.take2.wav"]
    log = records(paths)
    assert [r["take"] for r in log] == [1, 2] and not any(r["accepted"] for r in log)
    assert log[0]["device"] == "USB Mic (Front)"  # control characters out
    assert log[0]["sample_rate"] == 48_000 and log[0]["duration_s"] == pytest.approx(1.6)
    assert set(log[0]["qc"]) >= {"peak_dbfs", "noise_floor_dbfs", "leading_silence_s"}

    accepted = post_json(
        app, "/api/accept", {"speaker": "owner", "lang": "sw", "id": "sw-b", "take": 1}
    )
    assert accepted.status == 200
    assert sorted(p.name for p in wav_dir.iterdir()) == ["sw-b.wav"]
    log = records(paths)
    assert [(r["take"], r["accepted"], r["file"]) for r in log] == [
        (1, True, "wav/sw-b.wav"),
        (2, False, None),
    ]
    metadata = (paths.recordings / "owner" / "sw" / "metadata.csv").read_text("utf-8")
    assert metadata == "sw-b|Asante sana|Asante sana\n"
    audio = get(app, "/api/audio?speaker=owner&lang=sw&id=sw-b")
    assert audio.status == 200 and audio.content_type == "audio/wav"

    # Re-recording an accepted line and accepting the new take replaces it.
    post_take(app, query, take_wav())
    post_json(app, "/api/accept", {"speaker": "owner", "lang": "sw", "id": "sw-b", "take": 3})
    assert sorted(p.name for p in wav_dir.iterdir()) == ["sw-b.wav"]
    assert [r["accepted"] for r in records(paths)] == [False, False, True]
    assert metadata == (paths.recordings / "owner" / "sw" / "metadata.csv").read_text("utf-8")


def test_bad_uploads_are_refused(app: StudioApp, paths: StudioPaths) -> None:
    consent(app)
    q = "speaker=owner&lang=sw&id=sw-a"
    assert post_take(app, q, b"RIFF....WAVEjunk" * 4).status == 415
    assert post_take(app, q, take_wav(), ctype="audio/webm").status == 415
    big = app.handle(
        "POST", f"/api/take?{q}", {**HOST_HEADERS, "content-type": "audio/wav"}, b"0" * (11 << 20)
    )
    assert big.status == 413
    assert post_take(app, "speaker=owner&lang=sw&id=nope", take_wav()).status == 404
    assert post_take(app, "speaker=owner&lang=xx&id=sw-a", take_wav()).status == 400
    assert not (paths.recordings / "owner" / "sw" / "wav").exists()
    missing = {"speaker": "owner", "lang": "sw", "id": "sw-a", "take": 9}
    assert post_json(app, "/api/accept", missing).status == 404


def test_eval_set_lines_cannot_be_recorded(app: StudioApp, paths: StudioPaths) -> None:
    consent(app)
    write_clean_eval(paths, ["Chamgei"])
    refused = post_take(app, "speaker=owner&lang=sw&id=sw-c", take_wav())
    assert refused.status == 409 and "Nandi clean eval set" in refused.json()["error"]
    session = get(app, "/api/session?speaker=owner&lang=sw").json()
    assert session["progress"]["total"] == 2
    assert [row["excluded"] is not None for row in session["lines"]] == [False, False, True]


def test_session_progress_skip_and_report(app: StudioApp, paths: StudioPaths) -> None:
    consent(app)
    post_take(app, "speaker=owner&lang=sw&id=sw-a", take_wav(speech=1.0, tail=0.4))
    post_json(app, "/api/accept", {"speaker": "owner", "lang": "sw", "id": "sw-a", "take": 1})
    post_take(app, "speaker=owner&lang=sw&id=sw-b", take_wav(lead=0.0))
    skip = {"speaker": "owner", "lang": "sw", "id": "sw-c", "reason": "Not sure\u0000 how"}
    assert post_json(app, "/api/skip", skip).status == 200

    session = get(app, "/api/session?speaker=owner&lang=sw").json()
    assert session["consent_ok"] is True
    assert [row["status"] for row in session["lines"]] == ["accepted", "takes", "skipped"]
    assert session["lines"][2]["skip_reason"] == "Not sure how"
    assert session["progress"] == {
        "done": 2,
        "total": 3,
        "accepted": 1,
        "skipped": 1,
        "accepted_minutes": round(1.7 / 60, 2),
    }

    [row] = totals(paths)
    assert (row.lang, row.speaker, row.accepted_lines, row.skipped_lines) == ("sw", "owner", 1, 1)
    assert row.script_lines == 3 and row.takes == 2
    assert row.accepted_seconds == pytest.approx(1.7)
    assert row.sample_rates == {48_000} and row.lines_with_warnings == 0
    text = render(totals(paths))
    assert "accepted lines   1 / 3" in text and "speech minutes   0.0" in text
    assert "goal 20 min" in text and "goal 60 min" in text


def test_report_cli_json(paths: StudioPaths, capsys: pytest.CaptureFixture[str]) -> None:
    app = StudioApp(paths, PORT)
    consent(app)
    post_take(app, "speaker=owner&lang=sw&id=sw-a", take_wav(lead=0.0))
    post_json(app, "/api/accept", {"speaker": "owner", "lang": "sw", "id": "sw-a", "take": 1})
    assert cli(["report", "--json"], paths) == 0
    [row] = json.loads(capsys.readouterr().out)
    assert row["accepted_lines"] == 1 and row["warnings"] == {"no_lead_in": 1}
    assert cli(["report"], paths) == 0
    assert "Kiswahili (sw)" in capsys.readouterr().out


# withdraw ----------------------------------------------------------------------------------


def test_delete_speaker_needs_the_name_typed(app: StudioApp, paths: StudioPaths) -> None:
    consent(app)
    post_take(app, "speaker=owner&lang=sw&id=sw-a", take_wav())
    folder = paths.recordings / "owner"
    assert delete_speaker(paths, "owner", ask=lambda _: "no") == 1
    assert folder.is_dir()
    assert delete_speaker(paths, "owner", ask=lambda _: "owner") == 0
    assert not folder.exists()
    assert delete_speaker(paths, "owner", ask=lambda _: "owner") == 1  # nothing left
    assert delete_speaker(paths, "../x", ask=lambda _: "../x") == 1


# git ---------------------------------------------------------------------------------------


@pytest.mark.skipif(
    shutil.which("git") is None or not (REPO_ROOT / ".git").exists(), reason="needs the git repo"
)
def test_recordings_can_never_be_committed() -> None:
    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True)

    for path in (
        "research/voices/studio/recordings/owner/consent.json",
        "research/voices/studio/recordings/owner/sw/wav/sw-x.wav",
        "research/voices/studio/recordings/owner/sw/metadata.csv",
        "research/voices/studio/recordings/a/kln-nandi/takes.jsonl",
        "research/voices/studio/scripts/sw/10-owner-private.local.tsv",
    ):
        assert git("check-ignore", "-q", "--no-index", path).returncode == 0, path
    assert (
        git(
            "check-ignore", "-q", "--no-index", "research/voices/studio/scripts/sw/x.tsv"
        ).returncode
        == 1
    )
    tracked = git("ls-files", "research/voices/studio/recordings")
    assert tracked.returncode == 0 and tracked.stdout == ""
