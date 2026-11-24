"""Kakara draft clips for Nandi words and lesson items without native audio (P2, reviewer-gated).

    python -m tamka_ml.tts.kakara [--limit N] [--dry-run] [--model-dir DIR] [--threads 1]

Owner decision 2026-11-24, after the listening test (docs/12): Kakara's **male** voice passed 4 of
5 Nandi texts, so it voices verified Nandi words and items that have no native recording, as
**drafts**. A draft is never served: a Nandi reviewer listens to it in the reviewer desk and says
"Sounds right" (learners hear it, labelled "Synthetic voice") or "Doesn't sound right". Native
recordings always win.

What it voices: the Nandi entries of the reviewer desk's "Needs audio" queue
(`tamka.voice.needs`) that have no current synthetic clip yet (pending, approved or rejected).
Items that say exactly one of their words are covered by the word's clip and aren't voiced twice.
For each one: Kakara (onnxruntime, CPU, `--threads` intra-op threads) → 24 kHz WAV → Ogg Opus
24 kbps (ffmpeg, `tamka_ml.tts.encode`) → `audio/kln-nandi/<id>/synthetic-<sha>.opus` in object
storage → an `audio_assets` row: `source=synthetic`, `listen_status=pending`, speaker
"Kakara (KalenjinAI), synthetic", pinned to the word's or item's revision. Committed per clip, so
an interrupted run keeps what it made; a re-run continues where it stopped.

The model: `KalenjinAI/kakara` (Apache-2.0, docs/06 licence register) at the revision in
`kakara.lock.json` (the same pin as research/voices/models.lock). Every file is downloaded from
huggingface.co at that revision into `--model-dir` and its sha256 checked before anything is
imported from it (kakara.py is the model's own runtime code). Nothing else is downloaded.

Runs on the staging server from the `TTS Kakara` workflow (docs/11), inside a one-off container
with the API image plus onnxruntime (`ml/Dockerfile.kakara`), so storage credentials never leave
the server. Needs the `DATABASE_URL` and `S3_*` settings of the API.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
import wave
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import delete
from sqlalchemy.orm import Session

from tamka.models import AudioAsset, AudioSource
from tamka.storage import AUDIO_CONTENT_TYPE, IMMUTABLE_CACHE_CONTROL, ObjectStore, audio_key
from tamka.voice.clips import KAKARA_SPEAKER
from tamka.voice.needs import NeedsAudio, overview
from tamka.voice.service import Target, refresh
from tamka_ml.tts.encode import EncodedAudio, to_opus

LANG = "kln-nandi"
SAMPLE_RATE = 24_000  # Kakara's output (its card: float32 at 24 kHz)
PIN_PATH = Path(__file__).with_name("kakara.lock.json")
HF_URL = "https://huggingface.co/{repo}/resolve/{revision}/{path}"
DEFAULT_MODEL_DIR = Path(os.environ.get("KAKARA_DIR", "~/.cache/tamka/kakara")).expanduser()


# ───────────── the pinned model ─────────────


@dataclass(frozen=True)
class KakaraPin:
    repo_id: str
    revision: str
    licence: str
    attribution: str
    voice: str
    files: dict[str, str]  # path in the repo → sha256

    @property
    def label(self) -> str:
        return f"{self.repo_id}@{self.revision}"


def load_pin(path: Path = PIN_PATH) -> KakaraPin:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return KakaraPin(
        repo_id=raw["repo_id"],
        revision=raw["revision"],
        licence=raw["licence"],
        attribution=raw["attribution"],
        voice=raw["voice"],
        files=dict(raw["files"]),
    )


class PinError(RuntimeError):
    """A downloaded file doesn't match its pinned sha256."""


Download = Callable[[str, Path], None]


def http_download(url: str, dest: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as res, dest.open("wb") as out:
        shutil.copyfileobj(res, out, length=1 << 20)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(pin: KakaraPin, model_dir: Path, download: Download = http_download) -> Path:
    """Every pinned file in `model_dir`, downloaded at the pinned revision if missing or wrong,
    each checked against its sha256. A mismatch removes the file and raises `PinError`."""
    model_dir.mkdir(parents=True, exist_ok=True)
    for rel, want in sorted(pin.files.items()):
        dest = model_dir / rel
        if dest.is_file() and sha256_file(dest) == want:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        url = HF_URL.format(repo=pin.repo_id, revision=pin.revision, path=rel)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
            part = Path(tmp.name)
        try:
            download(url, part)
            got = sha256_file(part)
            if got != want:
                raise PinError(f"{rel}: sha256 {got} != pinned {want} ({pin.label})")
            part.replace(dest)
        finally:
            part.unlink(missing_ok=True)
    verify(pin, model_dir)
    return model_dir


def verify(pin: KakaraPin, model_dir: Path) -> None:
    for rel, want in pin.files.items():
        path = model_dir / rel
        if not path.is_file() or sha256_file(path) != want:
            raise PinError(f"{rel} in {model_dir} doesn't match the pinned sha256 ({pin.label})")


# ───────────── synthesis ─────────────


def kakara_speed(text: str) -> float:
    """The Kakara card: "Use speed=1.1-1.3 for short phrases; 1.0 suits longer sentences." The
    same rule as the listening test (research/voices), so learners get what the owner heard."""
    return 1.2 if len(text.split()) <= 3 else 1.0


class Synthesizer(Protocol):
    def __call__(self, text: str) -> Sequence[float]:
        """Samples in [-1, 1] at 24 kHz."""
        ...


class KakaraVoice:
    """The card's documented use: `Kakara(path)(text, voice=..., speed=...)`, onnxruntime on CPU."""

    def __init__(self, pin: KakaraPin, model_dir: Path, threads: int = 1) -> None:
        verify(pin, model_dir)  # never import code that isn't the pinned file
        sys.path.insert(0, str(model_dir))
        from kakara import Kakara  # type: ignore[import-not-found]

        self.voice = pin.voice
        self._tts: Any = Kakara(model_dir, threads=threads)

    def __call__(self, text: str) -> Sequence[float]:
        audio: Sequence[float] = self._tts(text, voice=self.voice, speed=kakara_speed(text))
        return audio


def write_wav(samples: Sequence[float], path: Path, rate: int = SAMPLE_RATE) -> None:
    """16-bit PCM mono WAV (the standard library is enough; ffmpeg encodes it next)."""
    frames = bytearray()
    for x in samples:
        v = max(-1.0, min(1.0, float(x)))
        frames += round(v * 32767).to_bytes(2, "little", signed=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


# ───────────── plan and run ─────────────


def plan(db: Session) -> list[NeedsAudio]:
    """Nandi words and items without native audio and without a current synthetic clip."""
    return [t for t in overview(db, [LANG]).targets if t.lang == LANG and t.listen is None]


@dataclass
class RunResult:
    planned: int = 0
    made: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def register_draft(db: Session, t: NeedsAudio, key: str, audio: EncodedAudio) -> AudioAsset:
    """A pending draft pinned to the target's revision. Older drafts of the target that nobody
    approved or rejected (pinned to an earlier revision) are removed; listen checks stay."""
    col = AudioAsset.item_id if t.kind == "item" else AudioAsset.lexeme_id
    db.execute(
        delete(AudioAsset).where(
            col == t.id,
            AudioAsset.source == AudioSource.synthetic,
            AudioAsset.listen_status == "pending",
        )
    )
    asset = AudioAsset(
        item_id=t.id if t.kind == "item" else None,
        lexeme_id=t.id if t.kind == "lexeme" else None,
        source=AudioSource.synthetic,
        storage_key=key,
        sha256=audio.sha256,
        duration_ms=audio.duration_ms,
        speaker=KAKARA_SPEAKER,
        listen_status="pending",
        item_revision=t.revision if t.kind == "item" else None,
        lexeme_revision=t.revision if t.kind == "lexeme" else None,
    )
    db.add(asset)
    db.flush()
    refresh(db, Target(t.kind, t.id, t.lang, t.revision, t.text, True))
    return asset


def run(
    db: Session,
    store: ObjectStore,
    synth: Synthesizer,
    pin: KakaraPin,
    *,
    encoder: Callable[[Path], EncodedAudio] = to_opus,
    limit: int | None = None,
    work_dir: Path | None = None,
    log: Callable[[str], None] = print,
) -> RunResult:
    targets = plan(db)[:limit] if limit else plan(db)
    result = RunResult(planned=len(targets))
    with tempfile.TemporaryDirectory(dir=work_dir) as tmp:
        for t in targets:
            wav = Path(tmp) / f"{hashlib.sha256(t.id.encode()).hexdigest()[:16]}.wav"
            try:
                write_wav(synth(t.text), wav)
                audio = encoder(wav)
            except Exception as exc:  # one bad text mustn't stop the run; it's reported
                result.failed.append(t.id)
                log(f"failed {t.kind} {t.id}: {exc}")
                continue
            key = audio_key(t.lang, t.id, "synthetic", audio.sha256)
            if store.head_metadata(key) is None:
                store.put(
                    key,
                    audio.data,
                    content_type=AUDIO_CONTENT_TYPE,
                    cache_control=IMMUTABLE_CACHE_CONTROL,
                    metadata={
                        "source": "synthetic",
                        "model": pin.repo_id,
                        "model-revision": pin.revision,
                        "voice": pin.voice,
                        "licence": pin.licence,
                        "text-sha256": hashlib.sha256(t.text.encode()).hexdigest(),
                    },
                )
            register_draft(db, t, key, audio)
            db.commit()
            result.made.append(t.id)
            log(f"draft {t.kind} {t.id} ({audio.duration_ms} ms, {len(audio.data)} B): {t.text}")
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--limit", type=int, default=None, help="voice at most this many")
    ap.add_argument("--dry-run", action="store_true", help="list what would be voiced")
    ap.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    ap.add_argument("--threads", type=int, default=1, help="onnxruntime intra-op threads")
    args = ap.parse_args(argv)

    from sqlalchemy.orm import sessionmaker

    from tamka.core.db import get_engine
    from tamka.storage import get_object_store

    pin = load_pin()
    with sessionmaker(bind=get_engine())() as db:
        todo = plan(db)
        print(f"{len(todo)} Nandi words/items need a Kakara draft ({pin.label}, {pin.voice} voice)")
        if args.dry_run:
            for t in todo[: args.limit] if args.limit else todo:
                print(f"  {t.kind} {t.id}: {t.text}")
            return 0
        if not todo:
            return 0
        fetch(pin, args.model_dir)
        voice = KakaraVoice(pin, args.model_dir, threads=args.threads)
        result = run(db, get_object_store(), voice, pin, limit=args.limit)
    print(f"made {len(result.made)} drafts, {len(result.failed)} failed, of {result.planned}")
    print("Nandi reviewers can now listen to them in /reviewer/audio.")
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main())
