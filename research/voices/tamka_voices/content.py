"""The verified words and sentences in content/ that get a stock clip. Reads JSON only.

"Verified" means `trust: verified` **and** signed (`reviewed_by` non-empty), the same bar the
loader uses for signed entries (docs/07 → Loading). Pending, rejected and unsigned entries are
never read, so nothing here can voice text a reviewer hasn't approved.

What is spoken follows the production audio rules (docs/07 → Audio, `ml/tamka_ml/tts/targets.py`):
- every verified lexeme: its `text` (a word or phrase);
- every verified item that needs audio (`prompt.audio` or `listen_type`): the prompt text, or for
  `listen_type` the first accepted answer.
Identical texts in one language become one target, which lists every content id that uses it.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class TextTarget:
    """One distinct verified text in one language."""

    lang: str
    text: str  # NFC, stripped; exactly as written in content/
    sources: list[str] = field(default_factory=list)  # lexeme and item ids that use it

    @property
    def id(self) -> str:
        digest = hashlib.sha256(f"{self.lang}\n{self.text}".encode()).hexdigest()
        return f"{self.lang}-{digest[:10]}"


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def is_verified(entry: Mapping[str, Any]) -> bool:
    return entry.get("trust") == "verified" and bool(entry.get("reviewed_by"))


def item_audio_text(item: Mapping[str, Any]) -> str | None:
    prompt = item.get("prompt") or {}
    if item.get("type") == "listen_type":
        accepted = (item.get("answer") or {}).get("accepted") or []
        text = accepted[0] if accepted else None
    elif prompt.get("audio"):
        text = prompt.get("text")
    else:
        return None
    if not isinstance(text, str) or not nfc(text).strip():
        return None
    return nfc(text).strip()


def _lexemes(content_dir: Path, lang: str) -> Iterable[tuple[str, str]]:
    path = content_dir / "lexicon" / f"{lang}.jsonl"
    if not path.exists():
        return
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        entry = json.loads(line)
        if entry.get("lang") != lang:
            raise ValueError(f"{path}:{n}: lang {entry.get('lang')!r} in the {lang} lexicon")
        if is_verified(entry) and isinstance(entry.get("text"), str) and entry["text"].strip():
            yield entry["id"], nfc(entry["text"]).strip()


def _items(content_dir: Path, lang: str) -> Iterable[tuple[str, str]]:
    for path in sorted((content_dir / lang).glob("*.json")):
        unit = json.loads(path.read_text(encoding="utf-8"))
        if unit.get("lang") != lang:
            raise ValueError(f"{path}: unit lang {unit.get('lang')!r}, expected {lang}")
        for lesson in unit.get("lessons", []):
            for item in lesson.get("items", []):
                if not is_verified(item):
                    continue
                text = item_audio_text(item)
                if text is not None:
                    yield item["id"], text


def verified_targets(content_dir: Path, langs: Iterable[str]) -> list[TextTarget]:
    """Distinct verified texts per language, in content order (lexicon first, then units)."""
    out: list[TextTarget] = []
    for lang in langs:
        by_text: dict[str, TextTarget] = {}
        for source_id, text in [*_lexemes(content_dir, lang), *_items(content_dir, lang)]:
            target = by_text.setdefault(text, TextTarget(lang=lang, text=text))
            target.sources.append(source_id)
        out.extend(by_text.values())
    return out
