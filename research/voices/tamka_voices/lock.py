"""models.lock: which model revisions this research may use, with their licences and file hashes.

A model is usable only when its status is `approved`. `blocked` (a licence problem) and
`pending_owner` (not approved yet) are refused with the reason, never skipped silently.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APPROVED = "approved"


class LockError(ValueError):
    """The lock file is malformed, or a model isn't usable (blocked, pending or unknown)."""


@dataclass(frozen=True)
class ModelPin:
    name: str
    repo_id: str
    revision: str
    role: str  # "tts" | "asr"
    langs: tuple[str, ...]
    licence: str
    card_licence: str  # the `license:` tag the HF card must still carry at download time
    status: str
    reason: str
    allow_patterns: tuple[str, ...]

    @property
    def approved(self) -> bool:
        return self.status == APPROVED


@dataclass(frozen=True)
class ComponentPin:
    name: str
    licence: str
    status: str
    reason: str
    used_by: str
    dac_args: dict[str, str]
    sha256: str | None

    @property
    def approved(self) -> bool:
        return self.status == APPROVED


@dataclass(frozen=True)
class TextToolPin:
    """A text model used on the Mac, not on the GPU pod (`text_tools` in models.lock; R-13:
    GlotLID for dialect ranking). One file, pinned by revision and sha256."""

    name: str
    repo_id: str
    revision: str
    file: str
    sha256: str
    licence: str
    status: str
    reason: str

    @property
    def approved(self) -> bool:
        return self.status == APPROVED


_TOOL_KEYS = ("name", "repo_id", "revision", "file", "sha256", "licence", "status")
_MODEL_KEYS = ("name", "repo_id", "revision", "role", "langs", "licence", "card_licence", "status")


class Lock:
    """The parsed lock file. Keeps the raw JSON so fetch results can be written back in place."""

    def __init__(self, path: Path, raw: dict[str, Any]) -> None:
        self.path = path
        self.raw = raw
        self.models: dict[str, ModelPin] = {}
        for entry in raw.get("models", []):
            missing = [k for k in _MODEL_KEYS if k not in entry]
            if missing:
                raise LockError(f"{path}: model entry is missing {missing}")
            if len(entry["revision"]) != 40:
                raise LockError(f"{entry['name']}: revision must be a full 40-character commit")
            self.models[entry["name"]] = ModelPin(
                name=entry["name"],
                repo_id=entry["repo_id"],
                revision=entry["revision"],
                role=entry["role"],
                langs=tuple(entry["langs"]),
                licence=entry["licence"],
                card_licence=entry["card_licence"],
                status=entry["status"],
                reason=entry.get("reason", ""),
                allow_patterns=tuple(entry.get("allow_patterns", [])),
            )
        self.components: dict[str, ComponentPin] = {}
        for entry in raw.get("components", []):
            self.components[entry["name"]] = ComponentPin(
                name=entry["name"],
                licence=entry["licence"],
                status=entry["status"],
                reason=entry.get("reason", ""),
                used_by=entry.get("used_by", ""),
                dac_args=dict(entry.get("dac_args", {})),
                sha256=entry.get("sha256"),
            )

    def text_tool(self, name: str) -> TextToolPin:
        """A text tool that may be used (approved, full revision, a sha256 pin)."""
        entry = next((e for e in self.raw.get("text_tools", []) if e.get("name") == name), None)
        if entry is None:
            raise LockError(f"text tool {name!r} is not in {self.path.name}")
        missing = [k for k in _TOOL_KEYS if k not in entry]
        if missing:
            raise LockError(f"text tool {name}: missing {missing}")
        if len(entry["revision"]) != 40 or len(entry["sha256"]) != 64:
            raise LockError(f"text tool {name}: needs a full revision and a sha256")
        pin = TextToolPin(
            name=entry["name"],
            repo_id=entry["repo_id"],
            revision=entry["revision"],
            file=entry["file"],
            sha256=entry["sha256"],
            licence=entry["licence"],
            status=entry["status"],
            reason=entry.get("reason", ""),
        )
        if not pin.approved:
            raise LockError(f"text tool {name} is {pin.status}: {pin.reason}")
        return pin

    def model(self, name: str) -> ModelPin:
        """A model that may be used. Raises with the lock's reason if it is blocked or pending."""
        pin = self.models.get(name)
        if pin is None:
            raise LockError(f"{name!r} is not in {self.path.name}: add it (licence row first)")
        if not pin.approved:
            raise LockError(f"{name} ({pin.repo_id}) is {pin.status}: {pin.reason}")
        return pin

    def component(self, name: str) -> ComponentPin:
        comp = self.components.get(name)
        if comp is None:
            raise LockError(f"component {name!r} is not in {self.path.name}")
        if not comp.approved:
            raise LockError(f"component {name} is {comp.status}: {comp.reason}")
        return comp

    def record_model_files(self, name: str, files: dict[str, str], fetched_at: str) -> None:
        for entry in self.raw["models"]:
            if entry["name"] == name:
                entry["files"] = dict(sorted(files.items()))
                entry["fetched_at"] = fetched_at
                return
        raise LockError(f"{name!r} is not in the lock")

    def record_component(self, name: str, sha256: str, fetched_at: str) -> None:
        for entry in self.raw.get("components", []):
            if entry["name"] == name:
                entry["sha256"] = sha256
                entry["fetched_at"] = fetched_at
                return
        raise LockError(f"component {name!r} is not in the lock")

    def save(self) -> None:
        text = json.dumps(self.raw, ensure_ascii=False, indent=2) + "\n"
        tmp = self.path.with_suffix(".lock.part")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.path)


def load_lock(path: Path) -> Lock:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LockError(f"{path}: not valid JSON ({exc})") from exc
    if not isinstance(raw, dict):
        raise LockError(f"{path}: expected a JSON object")
    return Lock(path, raw)
