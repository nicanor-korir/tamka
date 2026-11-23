"""Download the approved models at their pinned revisions and record file hashes in models.lock.

Runs on the GPU machine (needs the `gpu` extra; HF_TOKEN from the environment if set):

    uv run --extra gpu python -m tamka_voices.fetch_models            # every approved model
    uv run --extra gpu python -m tamka_voices.fetch_models --models kakara

For each model: ask the Hub for the pinned revision, refuse if it no longer exists or if the
card's `license:` tag differs from the lock (a licence change is a stop, not a warning), then
download only the files in `allow_patterns` into `out/models/<name>/` and write each file's
sha256 into models.lock. Blocked and pending models are skipped with their reason; asking for one
by name is an error. Approved components (the Dia audio codec) are downloaded and hashed too.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from tamka_voices import DEFAULT_LOCK, DEFAULT_OUT
from tamka_voices.lock import Lock, LockError, ModelPin, load_lock


class FetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class RepoInfo:
    sha: str
    tags: tuple[str, ...]

    @property
    def card_licence(self) -> str | None:
        for tag in self.tags:
            if tag.startswith("license:"):
                return tag.removeprefix("license:")
        return None


class Hub(Protocol):
    def model_info(self, repo_id: str, revision: str) -> RepoInfo: ...

    def snapshot_download(
        self, repo_id: str, revision: str, local_dir: Path, allow_patterns: list[str]
    ) -> Path: ...


class HfHub:
    """The real Hub (huggingface_hub). It reads HF_TOKEN from the environment; we never log it."""

    def model_info(self, repo_id: str, revision: str) -> RepoInfo:
        from huggingface_hub import HfApi

        info: Any = HfApi().model_info(repo_id, revision=revision)
        return RepoInfo(sha=str(info.sha), tags=tuple(info.tags or ()))

    def snapshot_download(
        self, repo_id: str, revision: str, local_dir: Path, allow_patterns: list[str]
    ) -> Path:
        from huggingface_hub import snapshot_download

        return Path(
            snapshot_download(
                repo_id=repo_id,
                revision=revision,
                local_dir=str(local_dir),
                allow_patterns=allow_patterns,
            )
        )


def dac_download(args: dict[str, str]) -> Path:
    """The codec weights, as documented in descript-audio-codec's README (`dac.utils.download`)."""
    import dac

    return Path(dac.utils.download(**args))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def hash_tree(root: Path) -> dict[str, str]:
    """sha256 of every downloaded file by path relative to `root` (skips the HF cache dir)."""
    out: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_file() and not rel.startswith(".cache/"):
            out[rel] = sha256_file(path)
    return out


def fetch_model(pin: ModelPin, hub: Hub, models_dir: Path) -> dict[str, str]:
    info = hub.model_info(pin.repo_id, pin.revision)
    if info.sha != pin.revision:
        raise FetchError(f"{pin.repo_id}: asked for {pin.revision}, the Hub returned {info.sha}")
    if info.card_licence != pin.card_licence:
        raise FetchError(
            f"{pin.repo_id}@{pin.revision[:8]}: card licence is {info.card_licence!r}, the lock "
            f"says {pin.card_licence!r}. Licence changed: stop and re-check before downloading."
        )
    target = models_dir / pin.name
    path = hub.snapshot_download(pin.repo_id, pin.revision, target, list(pin.allow_patterns))
    files = hash_tree(path)
    for pattern in pin.allow_patterns:
        if not any(fnmatch.fnmatch(name, pattern) for name in files):
            raise FetchError(f"{pin.repo_id}: nothing downloaded for {pattern!r}")
    return files


def run(
    lock: Lock,
    out_dir: Path,
    hub: Hub,
    names: Sequence[str] | None = None,
    dac_fetch: Callable[[dict[str, str]], Path] = dac_download,
    log: Callable[[str], None] = print,
) -> int:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    if names:
        pins = [lock.model(name) for name in names]  # raises for blocked, pending or unknown
    else:
        pins = []
        for pin in lock.models.values():
            if pin.approved:
                pins.append(pin)
            else:
                log(f"skip {pin.name} ({pin.repo_id}): {pin.status}: {pin.reason}")
    fetched = 0
    for pin in pins:
        log(f"fetch {pin.name}: {pin.repo_id}@{pin.revision}")
        files = fetch_model(pin, hub, out_dir / "models")
        lock.record_model_files(pin.name, files, now)
        lock.save()
        fetched += 1
        log(f"  {len(files)} files, hashes written to {lock.path.name}")
    wanted = {pin.name for pin in pins}
    for comp in lock.components.values():
        if comp.used_by not in wanted:
            continue
        if not comp.approved:
            log(f"skip component {comp.name} ({comp.used_by}): {comp.status}: {comp.reason}")
            continue
        path = dac_fetch(comp.dac_args)
        digest = sha256_file(path)
        if comp.sha256 and comp.sha256 != digest:
            raise FetchError(f"{comp.name}: sha256 {digest} differs from the lock's {comp.sha256}")
        lock.record_component(comp.name, digest, now)
        lock.save()
        log(f"fetch component {comp.name}: sha256 {digest[:12]}")
    log(f"done: {fetched} model(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--models", nargs="*", help="names from models.lock (default: all approved)")
    args = ap.parse_args(argv)
    try:
        return run(load_lock(args.lock), args.out, HfHub(), args.models)
    except (LockError, FetchError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
