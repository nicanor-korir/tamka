"""models.lock statuses and fetch_models: pinned revisions, licence re-check, file hashes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tamka_voices.fetch_models import FetchError, RepoInfo, run
from tamka_voices.lock import Lock, LockError, load_lock


class FakeHub:
    def __init__(self, licences: dict[str, str], wrong_sha: bool = False) -> None:
        self.licences = licences
        self.wrong_sha = wrong_sha
        self.downloads: list[tuple[str, str, list[str]]] = []

    def model_info(self, repo_id: str, revision: str) -> RepoInfo:
        sha = "f" * 40 if self.wrong_sha else revision
        return RepoInfo(sha=sha, tags=("text-to-speech", f"license:{self.licences[repo_id]}"))

    def snapshot_download(
        self, repo_id: str, revision: str, local_dir: Path, allow_patterns: list[str]
    ) -> Path:
        self.downloads.append((repo_id, revision, allow_patterns))
        for pattern in allow_patterns:
            name = pattern.replace("*", "x.bin")
            path = local_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"{repo_id}:{name}".encode())
        (local_dir / ".cache" / "huggingface").mkdir(parents=True, exist_ok=True)
        (local_dir / ".cache" / "huggingface" / "meta").write_text("cache")
        return local_dir


REAL_LICENCES = {
    "KalenjinAI/kakara": "apache-2.0",
    "msingiai/dia": "cc-by-4.0",
    "openai/whisper-large-v3": "apache-2.0",
    "msingiai/sauti-asr": "other",
}


def test_real_lock_pins_full_revisions_and_blocks_sauti_asr(lock: Lock) -> None:
    assert set(lock.models) == {"kakara", "sauti-tts", "whisper-large-v3", "sauti-asr"}
    for pin in lock.models.values():
        assert len(pin.revision) == 40
    assert lock.model("kakara").licence == "Apache-2.0"
    with pytest.raises(LockError, match="blocked"):
        lock.model("sauti-asr")
    assert lock.component("dac-44khz").approved  # owner approved 2026-11-23
    with pytest.raises(LockError, match="not in"):
        lock.model("facebook/mms-tts-swh")


def test_lock_rejects_short_revisions(tmp_path: Path) -> None:
    raw = {
        "models": [
            {
                "name": "x",
                "repo_id": "a/b",
                "revision": "main",
                "role": "tts",
                "langs": ["sw"],
                "licence": "MIT",
                "card_licence": "mit",
                "status": "approved",
            }
        ]
    }
    path = tmp_path / "models.lock"
    path.write_text(json.dumps(raw))
    with pytest.raises(LockError, match="40-character"):
        load_lock(path)


def test_fetch_downloads_approved_models_at_pinned_revisions(lock: Lock, tmp_path: Path) -> None:
    hub = FakeHub(REAL_LICENCES)
    logs: list[str] = []
    lock = _without_codec_hash(lock)
    weights = tmp_path / "weights.pth"
    weights.write_bytes(b"codec")
    assert run(lock, tmp_path / "out", hub, dac_fetch=lambda _: weights, log=logs.append) == 0
    fetched = {repo for repo, _, _ in hub.downloads}
    assert fetched == {"KalenjinAI/kakara", "msingiai/dia", "openai/whisper-large-v3"}
    assert all(
        rev == lock.models[n].revision
        for n in lock.models
        for r, rev, _ in hub.downloads
        if r == lock.models[n].repo_id
    )
    assert any("skip sauti-asr" in line and "blocked" in line for line in logs)
    assert any("fetch component dac-44khz" in line for line in logs)  # approved 2026-11-23
    saved = json.loads(lock.path.read_text())
    kakara = next(m for m in saved["models"] if m["name"] == "kakara")
    expected = hashlib.sha256(b"KalenjinAI/kakara:kakara.onnx").hexdigest()
    assert kakara["files"]["kakara.onnx"] == expected
    assert not any(name.startswith(".cache/") for name in kakara["files"])
    assert kakara["fetched_at"]
    sauti_asr = next(m for m in saved["models"] if m["name"] == "sauti-asr")
    assert sauti_asr["files"] == {}


def test_a_changed_card_licence_stops_before_download(lock: Lock, tmp_path: Path) -> None:
    hub = FakeHub({**REAL_LICENCES, "KalenjinAI/kakara": "cc-by-nc-4.0"})
    with pytest.raises(FetchError, match="Licence changed"):
        run(lock, tmp_path / "out", hub, names=["kakara"], log=lambda _: None)
    assert hub.downloads == []


def test_a_missing_revision_stops(lock: Lock, tmp_path: Path) -> None:
    with pytest.raises(FetchError, match="Hub returned"):
        run(
            lock,
            tmp_path / "out",
            FakeHub(REAL_LICENCES, wrong_sha=True),
            names=["kakara"],
            log=lambda _: None,
        )


def test_asking_for_a_blocked_model_by_name_is_an_error(lock: Lock, tmp_path: Path) -> None:
    hub = FakeHub(REAL_LICENCES)
    with pytest.raises(LockError, match="licence"):
        run(lock, tmp_path / "out", hub, names=["sauti-asr"], log=lambda _: None)
    assert hub.downloads == []


def _without_codec_hash(lock: Lock) -> Lock:
    """The real lock pins the codec's sha256 from the GPU run; fake weights need a blank pin."""
    lock.raw["components"][0]["sha256"] = None
    lock.save()
    return load_lock(lock.path)


def test_codec_hash_mismatch_is_refused(lock: Lock, tmp_path: Path) -> None:
    weights = tmp_path / "weights.pth"
    weights.write_bytes(b"not the pinned codec")
    with pytest.raises(FetchError, match="differs from the lock"):
        run(
            lock,
            tmp_path / "out",
            FakeHub(REAL_LICENCES),
            names=["sauti-tts"],
            dac_fetch=lambda _: weights,
            log=lambda _: None,
        )


def test_approved_component_is_hashed(lock: Lock, tmp_path: Path) -> None:
    lock = _without_codec_hash(lock)
    weights = tmp_path / "weights.pth"
    weights.write_bytes(b"codec")
    seen: list[dict[str, str]] = []

    def fake_dac(args: dict[str, str]) -> Path:
        seen.append(args)
        return weights

    run(
        lock,
        tmp_path / "out",
        FakeHub(REAL_LICENCES),
        names=["sauti-tts"],
        dac_fetch=fake_dac,
        log=lambda _: None,
    )
    assert seen == [{"model_type": "44khz", "model_bitrate": "8kbps", "tag": "0.0.1"}]
    saved = json.loads(lock.path.read_text())
    assert saved["components"][0]["sha256"] == hashlib.sha256(b"codec").hexdigest()
