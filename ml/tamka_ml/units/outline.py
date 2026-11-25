"""The unit outline, the topic mapping file and the topic heuristic (P4).

- **Config** (`configs/units.v1.yaml`): the 16 topics in order with English titles, and per
  language the unit number of each topic.
- **Topic file** (`content/topics/<lang>.yaml`, owner-editable): `words: {<lexeme id>: <topic> |
  null}`. It is the first source of a word's topic; a P3 candidate's `provenance.topic` is the
  second. `null` (or a word missing from both) means unassigned: the word goes in no unit.
- **Suggestions** (`suggest_topic`): a deterministic heuristic on the English gloss (part of
  speech `pos_topics` first, then keyword hits, then `pos_fallback`), used only to pre-fill the
  topic file for the owner to review. No LLM, and no Kenyan-language text: keywords are English.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from tamka.text import nfc_deep
from tamka_ml.evals.systems.dictionary import tokens


class OutlineError(ValueError):
    """The config or a topic file is wrong; the CLI prints it and exits 2."""


@dataclass(frozen=True)
class Topic:
    name: str
    title: str
    subtitle: str


@dataclass(frozen=True)
class UnitSlot:
    """One unit of the outline in one language."""

    topic: Topic
    number: int
    lang: str

    @property
    def unit_id(self) -> str:
        return f"{self.lang}.u{self.number:02d}"

    @property
    def filename(self) -> str:
        return f"unit-{self.number:02d}-{self.topic.name}.json"


@dataclass
class Config:
    path: Path
    raw: dict[str, Any]
    topics: dict[str, Topic]  # outline order
    slots: dict[str, list[UnitSlot]]  # lang → slots in unit-number order
    keywords: dict[str, list[tuple[str, ...]]] = field(default_factory=dict)
    pos_topics: dict[str, str] = field(default_factory=dict)
    pos_fallback: dict[str, str] = field(default_factory=dict)  # after the keywords

    @property
    def base(self) -> Path:
        return self.path.parent

    def path_of(self, key: str) -> Path:
        return (self.base / str(self.raw[key])).resolve()

    def slot(self, lang: str, topic: str) -> UnitSlot:
        return next(s for s in self.slots[lang] if s.topic.name == topic)

    def templates(self) -> dict[str, Any]:
        return dict(self.raw.get("templates") or {})

    def sentences(self) -> dict[str, Any]:
        return dict(self.raw.get("sentences") or {})


def load_config(path: Path) -> Config:
    path = path.resolve()
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise OutlineError(f"{path}: expected a units config with version: 1")
    for key in ("content_dir", "records_dir", "topics_dir", "outline", "languages", "templates"):
        if key not in raw:
            raise OutlineError(f"{path}: missing {key}")
    topics = {
        name: Topic(name, str(spec["title"]), str(spec.get("subtitle", "")))
        for name, spec in raw["outline"].items()
    }
    slots: dict[str, list[UnitSlot]] = {}
    for lang, spec in raw["languages"].items():
        units = dict(spec.get("units") or {})
        if set(units) != set(topics):
            raise OutlineError(f"{path}: {lang} must map every outline topic to a unit number")
        numbers = list(units.values())
        if len(set(numbers)) != len(numbers) or not all(isinstance(n, int) for n in numbers):
            raise OutlineError(f"{path}: {lang} unit numbers must be distinct integers")
        slots[lang] = sorted(
            (UnitSlot(topics[t], int(n), lang) for t, n in units.items()), key=lambda s: s.number
        )
    keywords = {
        topic: [tuple(tokens(str(k))) for k in words if tokens(str(k))]
        for topic, words in (raw.get("topic_keywords") or {}).items()
    }
    pos_maps = [*(raw.get("pos_topics") or {}).values(), *(raw.get("pos_fallback") or {}).values()]
    unknown = (set(keywords) | set(pos_maps)) - set(topics)
    if unknown:
        raise OutlineError(f"{path}: topics not in the outline: {sorted(unknown)}")
    return Config(
        path=path,
        raw=raw,
        topics=topics,
        slots=slots,
        keywords=keywords,
        pos_topics={str(k): str(v) for k, v in (raw.get("pos_topics") or {}).items()},
        pos_fallback={str(k): str(v) for k, v in (raw.get("pos_fallback") or {}).items()},
    )


# ───────────── lexicon rows (with the fields the builder needs, in file order) ─────────────


def lexicon_rows(content: Path, lang: str) -> list[dict[str, Any]]:
    """Every lexeme line of the language, NFC, in file order."""
    path = content / "lexicon" / f"{lang}.jsonl"
    if not path.is_file():
        raise OutlineError(f"{path} does not exist")
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(nfc_deep(json.loads(line)))
    return rows


# ───────────── topic file ─────────────


def topics_path(config: Config, content: Path, lang: str) -> Path:
    """`<content>/<topics_dir>/<lang>.yaml` (topics_dir is relative to the content dir)."""
    return content / str(config.raw["topics_dir"]) / f"{lang}.yaml"


def read_topics(config: Config, content: Path, lang: str) -> dict[str, str | None]:
    """word id → topic (None: deliberately unassigned). A missing file is an empty mapping."""
    path = topics_path(config, content, lang)
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict) or not isinstance(data.get("words") or {}, dict):
        raise OutlineError(f"{path}: expected `words: {{<word id>: <topic or null>}}`")
    if data.get("lang") not in (None, lang):
        raise OutlineError(f"{path}: lang is {data.get('lang')!r}, not {lang!r}")
    out: dict[str, str | None] = {}
    bad: list[str] = []
    for wid, topic in (data.get("words") or {}).items():
        value = None if topic in (None, "", "none") else str(topic)
        if value is not None and value not in config.topics:
            bad.append(f"{wid}: {topic}")
        out[str(wid)] = value
    if bad:
        raise OutlineError(
            f"{path}: unknown topics ({', '.join(bad)}); use one of {list(config.topics)} or null"
        )
    return out


def topic_of(
    row: dict[str, Any], mapping: dict[str, str | None], config: Config
) -> tuple[str | None, str]:
    """(topic or None, where it came from: "file", "candidate" or "none")."""
    wid = row["id"]
    if wid in mapping:
        return mapping[wid], "file"
    prov = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
    topic = prov.get("topic") if prov else None
    if isinstance(topic, str) and topic in config.topics:
        return topic, "candidate"
    return None, "none"


def suggest_topic(row: dict[str, Any], config: Config) -> tuple[str | None, str]:
    """(suggested topic or None, why). Deterministic: part of speech (`pos_topics`) first, then
    the topic whose keywords (English) cover the most gloss words (ties go to the earlier topic of
    the outline), then `pos_fallback` (adjective → describing, verb → actions)."""
    prov = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
    if prov and isinstance(prov.get("topic"), str) and prov["topic"] in config.topics:
        return str(prov["topic"]), "topic of the candidate batch"
    pos = row.get("pos")
    if isinstance(pos, str) and pos in config.pos_topics:
        return config.pos_topics[pos], f"part of speech {pos}"
    gloss = tokens(str(row.get("gloss_en", "")))
    best: tuple[int, int, str, str] | None = None  # (-score, outline index, topic, keyword)
    for index, topic in enumerate(config.topics):
        score, first = 0, ""
        for keyword in config.keywords.get(topic, []):
            if _occurs(keyword, gloss):
                score += len(keyword)
                first = first or " ".join(keyword)
        if score and (best is None or (-score, index) < best[:2]):
            best = (-score, index, topic, first)
    if best is None:
        if isinstance(pos, str) and pos in config.pos_fallback:
            return config.pos_fallback[pos], f"part of speech {pos}"
        return None, "no keyword matched"
    return best[2], f'gloss keyword "{best[3]}"'


def _occurs(keyword: tuple[str, ...], words: list[str]) -> bool:
    n = len(keyword)
    return any(tuple(words[i : i + n]) == keyword for i in range(len(words) - n + 1))


_SAFE_COMMENT = re.compile(r"[\r\n]+")


def topic_file_lines(
    rows: list[dict[str, Any]],
    existing: dict[str, str | None],
    config: Config,
    taught: dict[str, str],
    lang: str,
) -> list[str]:
    """New `words:` lines for every non-rejected word of the language missing from the file:
    `  <id>: <topic or null>  # "<gloss>" · <trust> · <why>`. Existing entries are never touched
    (the owner's edits win). `taught`: word id → topic of the existing unit that teaches it."""
    lines: list[str] = []
    for row in rows:
        wid = row["id"]
        if wid in existing or row.get("trust") == "rejected" or row.get("lang") != lang:
            continue
        topic: str | None
        if wid in taught:
            topic, why = taught[wid], "taught in an existing unit"
        else:
            topic, why = suggest_topic(row, config)
        gloss = _SAFE_COMMENT.sub(" ", str(row.get("gloss_en", "")))
        value = topic if topic else "null"
        lines.append(f"  {wid}: {value}  # {json.dumps(gloss, ensure_ascii=False)} · "
                     f"{row.get('trust')} · {why}")  # fmt: skip
    return lines


TOPIC_FILE_HEADER = """\
# Unit topic of each {lang} word (P4; docs/07 → Topics). Owner-editable: change a topic, or set
# it to null to keep a word out of every unit. The unit builder (`python -m tamka_ml.units`) puts
# each VERIFIED word in the unit of its topic; pending words wait here until they are verified.
#
# Topics: {topics}
#
# New words are added at the end by `python -m tamka_ml.units topics --lang {lang}` with a
# suggestion (an English-gloss keyword heuristic, no AI; the comment says why). Entries already
# here are never changed by the tool. A word missing from this file uses the topic of its
# candidate batch (P3), if any; otherwise it is unassigned. A word an existing lesson already
# teaches stays in that lesson's unit ("taught in an existing unit"): its topic here is a note.
lang: {lang}
words:
"""


def write_topic_file(path: Path, lang: str, config: Config, new_lines: list[str]) -> int:
    """Append `new_lines` to the topic file (creating it with its header); returns how many."""
    if not new_lines:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        if not text.endswith("\n"):
            text += "\n"
        data = yaml.safe_load(text) or {}
        if "words" not in data:
            raise OutlineError(f"{path}: no `words:` mapping to add to")
        if data.get("words") is None:  # `words:` with nothing under it yet
            text = re.sub(r"^words:.*$", "words:", text, flags=re.MULTILINE)
    else:
        text = TOPIC_FILE_HEADER.format(lang=lang, topics=", ".join(config.topics))
    text += "\n".join(new_lines) + "\n"
    parsed = yaml.safe_load(text)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("words"), dict):
        raise OutlineError(f"{path}: the updated file doesn't parse; nothing written")
    path.write_text(text, encoding="utf-8")
    return len(new_lines)
