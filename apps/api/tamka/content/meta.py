"""Facts about words that live in content/ but not in the database (R-10, word review).

The reviewer's word review (`GET /v1/reviewer/queue?kind=lexeme&topic=…`, docs/05) shows and
filters by:

- **topic**: the unit topic of each word, from `content/topics/<lang>.yaml` (P4; owner-editable,
  docs/07 → Topics). A word without a line falls back to its AI candidate batch's
  `provenance.topic`, the same rule as the unit builder (`tamka_ml.units.outline.topic_of`).
- **source forms**: `form_short` and `variants`, the forms a published source gives (Hollis 1909
  for Nandi nouns). They are content only (docs/07 → Lexicon line): the loader doesn't store them.

Both are read from the content directory the API was deployed with (`CONTENT_DIR`; by default the
repository's `content/`, which is `/srv/content` in the API image: the tree the release step
loaded) and cached per file until the file changes. A missing directory or file means no topics or
forms: word review still works, with every word under "No topic".

The topics file is read with a small reader for the format the unit builder writes
(`  <word id>: <topic or null>  # note`, under `words:`), not a YAML library (the API has no YAML
dependency). A line it can't read is skipped; the unit builder, which parses the file as YAML,
fails CI on a broken file.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tamka.core.settings import Settings
from tamka.text import nfc

# The unit topics in unit order (ml/configs/units.v1.yaml → outline; a test keeps them in step).
TOPICS = (
    "greetings",
    "introductions",
    "numbers",
    "market",
    "food",
    "family",
    "directions",
    "time",
    "work",
    "feelings",
    "body",
    "animals",
    "nature",
    "home",
    "describing",
    "actions",
)
_LANG = re.compile(r"^[a-z]{2,3}(-[a-z]+)?$")
_KEY = re.compile(r"^(?P<key>[A-Za-z_][\w-]*)\s*:(?P<rest>.*)$")
_ENTRY = re.compile(
    r"""^\s+(?P<id>[^\s:#'"]+)\s*:\s*(?P<value>"[^"]*"|'[^']*'|[^\s#]*)\s*(?:\#.*)?$"""
)
_NULLS = frozenset({"", "null", "~", "none", "Null", "NULL"})
_TOPIC = re.compile(r"^[a-z][a-z_]{0,31}$")

# <repo>/content, or /srv/content in the API image (apps/api/Dockerfile copies it next to the code).
DEFAULT_CONTENT = Path(__file__).resolve().parents[4] / "content"


def content_root(settings: Settings) -> Path:
    """`CONTENT_DIR`, else the repository's (or the image's) `content/`."""
    return Path(settings.content_dir) if settings.content_dir else DEFAULT_CONTENT


@dataclass(frozen=True)
class SourceForms:
    """The forms a published source gives for a word (docs/07 → `form_short`, `variants`)."""

    form_short: str | None = None
    variants: tuple[str, ...] = ()


@dataclass
class _Entry:
    stamp: tuple[int, int]
    value: Any


@dataclass
class _Cache:
    entries: dict[Path, _Entry] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


_cache = _Cache()


def _cached[T](path: Path, parse: Callable[[str], T], empty: T) -> T:
    """`parse(path's text)`, cached until the file's mtime or size changes; `empty` if missing."""
    try:
        st = path.stat()
    except OSError:
        return empty
    stamp = (st.st_mtime_ns, st.st_size)
    with _cache.lock:
        hit = _cache.entries.get(path)
        if hit is not None and hit.stamp == stamp:
            return hit.value  # type: ignore[no-any-return]
    try:
        value = parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return empty
    with _cache.lock:
        _cache.entries[path] = _Entry(stamp, value)
    return value


def parse_topics(text: str) -> dict[str, str | None]:
    """word id → topic (None = deliberately unassigned) from a topics file's text."""
    out: dict[str, str | None] = {}
    in_words = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            key = _KEY.match(line)
            in_words = key is not None and key["key"] == "words" and not key["rest"].strip()
            continue
        if not in_words:
            continue
        m = _ENTRY.match(line)
        if m is None:
            continue
        value = m["value"]
        if value[:1] in ("'", '"'):
            value = value[1:-1]
        value = value.strip()
        if value in _NULLS:
            out[nfc(m["id"])] = None
        elif _TOPIC.match(value):
            out[nfc(m["id"])] = value
    return out


def parse_source_forms(text: str) -> dict[str, SourceForms]:
    """word id → its source forms, for lexicon lines that have `form_short` or `variants`."""
    out: dict[str, SourceForms] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        short = row.get("form_short")
        variants = row.get("variants")
        forms = SourceForms(
            form_short=nfc(short) if isinstance(short, str) and short.strip() else None,
            variants=tuple(nfc(v) for v in variants if isinstance(v, str) and v.strip())
            if isinstance(variants, list)
            else (),
        )
        if forms.form_short or forms.variants:
            out[row["id"]] = forms
    return out


def word_topics(root: Path, lang: str) -> Mapping[str, str | None]:
    """`content/topics/<lang>.yaml` as word id → topic (empty if there's no file)."""
    if not _LANG.match(lang):
        return {}
    return _cached(root / "topics" / f"{lang}.yaml", parse_topics, {})


def source_forms(root: Path, lang: str) -> Mapping[str, SourceForms]:
    """`form_short` / `variants` of `content/lexicon/<lang>.jsonl`, by word id."""
    if not _LANG.match(lang):
        return {}
    return _cached(root / "lexicon" / f"{lang}.jsonl", parse_source_forms, {})


def topic_of(
    lexeme_id: str, provenance: Mapping[str, Any] | None, topics: Mapping[str, str | None]
) -> str | None:
    """The word's line in the topics file (even `null`), else its candidate batch's topic."""
    if lexeme_id in topics:
        return topics[lexeme_id]
    topic = (provenance or {}).get("topic")
    return topic if isinstance(topic, str) and topic in TOPICS else None


def topic_rank(topic: str | None) -> tuple[int, int, str]:
    """Sort key: the unit order, then any other topic A to Z, then no topic."""
    if topic is None:
        return (2, 0, "")
    if topic in TOPICS:
        return (0, TOPICS.index(topic), topic)
    return (1, 0, topic)
