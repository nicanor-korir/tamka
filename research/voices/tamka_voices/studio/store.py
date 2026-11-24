"""The recordings folder: consent, takes, accepted clips, metadata. Git-ignored, never uploaded.

    recordings/<speaker>/consent.json
    recordings/<speaker>/<lang>/wav/<id>.wav            the accepted take
    recordings/<speaker>/<lang>/wav/<id>.take<N>.wav    takes not (yet) accepted
    recordings/<speaker>/<lang>/metadata.csv            LJSpeech style: id|text|normalized_text
    recordings/<speaker>/<lang>/takes.jsonl             one record per take or skip

Every path is built from a checked speaker name, a known language and a checked line id, and
is then verified to resolve inside the recordings folder; anything else is refused.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tamka_voices.studio import LANGS
from tamka_voices.studio.qc import Qc
from tamka_voices.studio.scripts import ID_RE, ScriptLine, clean_text

SPEAKER_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
DEVICE_MAX = 200
REASON_MAX = 300

CONSENT_VERSION = "studio-consent-v1"
CONSENT_TEXT: dict[str, Any] = {
    "version": CONSENT_VERSION,
    "intro": (
        "These recordings are for training text-to-speech (TTS) voices for Tamka. They stay on "
        "this computer, in research/voices/studio/recordings/<speaker>/, and this studio never "
        "uploads them. Nothing below is pre-ticked; the first two boxes are required to record."
    ),
    "boxes": [
        {"key": "adult", "required": True, "label": "I am 18 or over."},
        {
            "key": "train_tts",
            "required": True,
            "label": "I agree that Tamka may use these recordings to train text-to-speech voices.",
        },
        {
            "key": "product_voice",
            "required": False,
            "label": (
                "A voice trained on these recordings may be used in the Tamka product, so "
                "learners may hear it."
            ),
        },
        {
            "key": "share_recordings",
            "required": False,
            "label": (
                "The recordings themselves may be shared outside Tamka (for example in an open "
                "dataset). Leave this unticked to keep them private."
            ),
        },
    ],
    "withdraw": (
        "To withdraw, run `uv run python -m tamka_voices.studio --delete-speaker <speaker>` in "
        "research/voices: it deletes this speaker's folder (every recording, the metadata and "
        "this consent record). A voice already trained on the recordings is not changed by "
        "that; it has to be deleted or retrained separately."
    ),
}
REQUIRED_CONSENT = tuple(b["key"] for b in CONSENT_TEXT["boxes"] if b["required"])


class StoreError(ValueError):
    """A request the store refuses; `status` is the HTTP status the server answers with."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def printable(text: str, limit: int) -> str:
    """Control characters out, whitespace collapsed, at most `limit` characters."""
    return clean_text("".join(ch if ch.isprintable() else " " for ch in text))[:limit]


def normalized_text(text: str) -> str:
    """metadata.csv's third column. NFC, whitespace collapsed; no number or abbreviation
    expansion (that needs language rules a native reviewer signs off; TODO before training)."""
    return clean_text(text)


def check_speaker(speaker: str) -> str:
    if not isinstance(speaker, str) or not SPEAKER_RE.match(speaker):
        raise StoreError("speaker: 1-32 lower-case letters, digits, '-' or '_'")
    return speaker


def check_lang(lang: str) -> str:
    if lang not in LANGS:
        raise StoreError(f"language must be one of {', '.join(LANGS)}")
    return lang


def check_line_id(line_id: str) -> str:
    if not isinstance(line_id, str) or not ID_RE.match(line_id):
        raise StoreError("bad line id")
    return line_id


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.lock = threading.RLock()

    # paths -------------------------------------------------------------------------------
    def _inside(self, path: Path) -> Path:
        root = self.root.resolve()
        resolved = path.resolve()
        if resolved != root and not resolved.is_relative_to(root):
            raise StoreError("path outside the recordings folder", status=403)
        return path

    def speaker_dir(self, speaker: str) -> Path:
        return self._inside(self.root / check_speaker(speaker))

    def lang_dir(self, speaker: str, lang: str) -> Path:
        return self._inside(self.speaker_dir(speaker) / check_lang(lang))

    def wav_path(self, speaker: str, lang: str, line_id: str, take: int | None = None) -> Path:
        name = check_line_id(line_id) + (f".take{int(take)}" if take is not None else "") + ".wav"
        return self._inside(self.lang_dir(speaker, lang) / "wav" / name)

    def speakers(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(
            p.name for p in self.root.iterdir() if p.is_dir() and SPEAKER_RE.match(p.name)
        )

    # consent -----------------------------------------------------------------------------
    def consent(self, speaker: str) -> dict[str, Any] | None:
        path = self.speaker_dir(speaker) / "consent.json"
        if not path.exists():
            return None
        data: dict[str, Any] = json.loads(path.read_text("utf-8"))
        return data

    def has_consent(self, speaker: str) -> bool:
        record = self.consent(speaker)
        if record is None or record.get("withdrawn"):
            return False
        agreed = record.get("agreed") or {}
        return all(agreed.get(key) is True for key in REQUIRED_CONSENT)

    def save_consent(self, speaker: str, answers: Mapping[str, Any]) -> dict[str, Any]:
        keys = [b["key"] for b in CONSENT_TEXT["boxes"]]
        unknown = set(answers) - set(keys)
        if unknown:
            raise StoreError(f"unknown consent answers: {', '.join(sorted(unknown))}")
        agreed = {key: answers.get(key) is True for key in keys}
        missing = [key for key in REQUIRED_CONSENT if not agreed[key]]
        if missing:
            raise StoreError(f"required consent not given: {', '.join(missing)}")
        record = {
            "speaker": speaker,
            "version": CONSENT_VERSION,
            "date": now(),
            "agreed": agreed,
            "text": CONSENT_TEXT,
        }
        with self.lock:
            path = self.speaker_dir(speaker) / "consent.json"
            write_atomic(path, (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode())
        return record

    # takes -------------------------------------------------------------------------------
    def _takes_path(self, speaker: str, lang: str) -> Path:
        return self.lang_dir(speaker, lang) / "takes.jsonl"

    def records(self, speaker: str, lang: str) -> list[dict[str, Any]]:
        path = self._takes_path(speaker, lang)
        if not path.exists():
            return []
        lines = path.read_text("utf-8").splitlines()
        return [json.loads(raw) for raw in lines if raw.strip()]

    def _write_records(self, speaker: str, lang: str, records: list[dict[str, Any]]) -> None:
        body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
        write_atomic(self._takes_path(speaker, lang), body.encode())

    def _append(self, speaker: str, lang: str, record: dict[str, Any]) -> None:
        path = self._takes_path(speaker, lang)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _require_recordable(self, speaker: str, line: ScriptLine) -> None:
        if not self.has_consent(speaker):
            raise StoreError("consent_required: confirm the consent form first", status=403)
        if line.excluded:
            raise StoreError(f"this line can't be recorded: {line.excluded}", status=409)

    def add_take(
        self,
        speaker: str,
        line: ScriptLine,
        wav: bytes,
        rate: int,
        qc: Qc,
        device: str,
    ) -> dict[str, Any]:
        """Store a new take as `<id>.take<N>.wav` and log it (not accepted yet)."""
        self._require_recordable(speaker, line)
        with self.lock:
            records = self.records(speaker, line.lang)
            used = [int(r["take"]) for r in records if r.get("id") == line.id and "take" in r]
            take = max(used, default=0) + 1
            path = self.wav_path(speaker, line.lang, line.id, take)
            write_atomic(path, wav)
            record: dict[str, Any] = {
                "event": "take",
                "id": line.id,
                "take": take,
                "text": line.text,
                "file": path.relative_to(self.lang_dir(speaker, line.lang)).as_posix(),
                "duration_s": round(qc.duration_s, 3),
                "sample_rate": rate,
                "qc": qc.to_json(),
                "warnings": list(qc.warnings),
                "accepted": False,
                "timestamp": now(),
                "device": printable(device, DEVICE_MAX),
            }
            self._append(speaker, line.lang, record)
        return record

    def accept(self, speaker: str, line: ScriptLine, take: int) -> dict[str, Any]:
        """The take becomes `<id>.wav`; the line's other takes are deleted (their records stay,
        with `file: null`). metadata.csv is rewritten from the accepted takes."""
        self._require_recordable(speaker, line)
        lang = line.lang
        with self.lock:
            records = self.records(speaker, lang)
            chosen = next(
                (
                    r
                    for r in records
                    if r.get("event") == "take" and r["id"] == line.id and r["take"] == take
                ),
                None,
            )
            source = self.wav_path(speaker, lang, line.id, take)
            if chosen is None or not source.exists():
                raise StoreError("no such take", status=404)
            target = self.wav_path(speaker, lang, line.id)
            source.replace(target)
            for record in records:
                if record.get("event") != "take" or record["id"] != line.id:
                    continue
                if record is chosen:
                    record["accepted"] = True
                    record["accepted_at"] = now()
                    record["file"] = target.relative_to(self.lang_dir(speaker, lang)).as_posix()
                    continue
                record["accepted"] = False
                if record.get("file"):
                    old = self._inside(self.lang_dir(speaker, lang) / record["file"])
                    if old.resolve() != target.resolve() and old.exists():
                        old.unlink()
                record["file"] = None
            self._write_records(speaker, lang, records)
            self._write_metadata(speaker, lang, records)
        return chosen

    def skip(self, speaker: str, line: ScriptLine, reason: str) -> dict[str, Any]:
        if not self.has_consent(speaker):
            raise StoreError("consent_required: confirm the consent form first", status=403)
        record = {
            "event": "skip",
            "id": line.id,
            "text": line.text,
            "reason": printable(reason, REASON_MAX) or "no reason given",
            "timestamp": now(),
        }
        with self.lock:
            self._append(speaker, line.lang, record)
        return record

    def _write_metadata(self, speaker: str, lang: str, records: list[dict[str, Any]]) -> None:
        rows = [
            f"{r['id']}|{r['text']}|{normalized_text(r['text'])}\n"
            for r in records
            if r.get("event") == "take" and r.get("accepted")
        ]
        write_atomic(self.lang_dir(speaker, lang) / "metadata.csv", "".join(rows).encode())

    # status ------------------------------------------------------------------------------
    def line_status(self, speaker: str, lang: str) -> dict[str, dict[str, Any]]:
        """Per line id: status (accepted | skipped | takes), takes, the accepted take."""
        out: dict[str, dict[str, Any]] = {}
        for r in self.records(speaker, lang):
            entry = out.setdefault(
                r["id"], {"status": "new", "takes": [], "accepted": None, "skip": None}
            )
            if r.get("event") == "take":
                entry["takes"].append(r)
                entry["skip"] = None  # a take after a skip un-skips the line
                if r.get("accepted"):
                    entry["accepted"] = r
            elif r.get("event") == "skip":
                entry["skip"] = r
        for entry in out.values():
            if entry["accepted"] is not None:
                entry["status"] = "accepted"
            elif entry["skip"] is not None:
                entry["status"] = "skipped"
            elif entry["takes"]:
                entry["status"] = "takes"
        return out

    # withdraw ----------------------------------------------------------------------------
    def delete_speaker(self, speaker: str, confirm: Callable[[str], bool]) -> bool:
        """Delete the speaker's whole folder if `confirm(summary)` says yes."""
        folder = self.speaker_dir(speaker)
        if not folder.is_dir():
            raise StoreError(f"no speaker {speaker!r} in {self.root}", status=404)
        files = [p for p in folder.rglob("*") if p.is_file()]
        size = sum(p.stat().st_size for p in files)
        summary = f"{speaker}: {len(files)} files, {size / 1_000_000:.1f} MB in {folder}"
        if not confirm(summary):
            return False
        with self.lock:
            shutil.rmtree(folder)
        return True
