"""Prompt, strict parsing, filters and lexicon lines for candidate words (P3).

Pure functions over the content tree: no network, no database. The CLI (`cli.py`) wires them to
the LLM client (`CachedLlm`: cost cap, cache, never on pull_request).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any

from tamka.trust.lexemes import POS, REGISTERS, lexeme_slug
from tamka_ml.evals.systems.dictionary import tokens
from tamka_ml.evals.systems.llm import LANG_NAMES
from tamka_ml.generate.checks import bad_characters
from tamka_ml.generate.content import ContentTree, Lexeme

SOURCE = "ai-candidate"  # lexeme `sources` entry and `provenance.source`
FIELDS = ("text", "gloss_en", "pos", "register", "confidence")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class CandidatesError(RuntimeError):
    """The model's reply can't be used at all (refusal, truncation, not the JSON asked for)."""


class CandidateTag(StrEnum):
    """Why a candidate was dropped before review: stable machine tags in the M8-06 style
    (docs/06 §4 → Rejection tags). Values shared with the generator's `RejectionTag` are spelled
    the same. Never rename one; add a new tag instead (run records keep the old ones)."""

    MALFORMED = "malformed_draft"  # the JSON row lacks a field, has a bad type or an extra key
    EMPTY = "empty"  # no text (or no word in it) after NFC and whitespace clean-up
    TOO_LONG = "too_long"  # more words or characters than a word or short phrase has
    BAD_CHARACTERS = "bad_characters"  # a character outside the language's set (checks.CHARSETS)
    SAME_AS_GLOSS = "same_as_gloss"  # the "word" is its English gloss (an English leak)
    DUPLICATE = "duplicate"  # already in the lexicon (any trust) or earlier in this batch
    OVER_LIMIT = "over_limit"  # beyond --max: the model proposed more than asked


@dataclass(frozen=True)
class Rejection:
    tag: CandidateTag
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"tag": self.tag.value, "message": self.message}


@dataclass
class Candidate:
    raw: Any  # the model's row, as it came
    text: str = ""
    gloss_en: str = ""
    pos: str | None = None
    register: str = "neutral"
    confidence: float | None = None
    rejections: list[Rejection] = field(default_factory=list)
    lexeme_id: str | None = None
    entry: dict[str, Any] | None = None  # the lexicon line, once accepted

    @property
    def accepted(self) -> bool:
        return not self.rejections

    @property
    def tags(self) -> list[str]:
        return list(dict.fromkeys(r.tag.value for r in self.rejections))

    def reject(self, tag: CandidateTag, message: str) -> None:
        self.rejections.append(Rejection(tag, message))


@dataclass(frozen=True)
class Filters:
    max_words: int = 4
    max_text_chars: int = 80
    max_gloss_chars: int = 200


def clean(text: str) -> str:
    """NFC (CLAUDE.md rule 3) and single spaces."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def word_key(text: str) -> str:
    """What makes two words the same: NFC, casefolded, punctuation dropped (diacritics kept)."""
    return " ".join(tokens(text))


# ───────────── prompt ─────────────


def lexemes_of(tree: ContentTree, lang: str) -> list[Lexeme]:
    return sorted((x for x in tree.lexemes.values() if x.lang == lang), key=lambda x: x.id)


def prompt(
    template: str,
    *,
    lang: str,
    topic: str,
    topic_hint: str,
    dialect_note: str,
    n: int,
    tree: ContentTree,
    filters: Filters,
    max_examples: int,
    max_excluded: int,
) -> tuple[str, dict[str, int]]:
    """(the prompt, counts of what it shows). Examples: verified words of the language only;
    the exclusion list: every word of the language, any trust (rejected ones too)."""
    every = lexemes_of(tree, lang)
    verified = [x for x in every if x.trust == "verified"][:max_examples]
    excluded = sorted({x.text for x in every}, key=str.casefold)[:max_excluded]
    text = template.format(
        lang_name=LANG_NAMES.get(lang, lang),
        topic=topic,
        topic_hint=topic_hint,
        dialect_note=dialect_note,
        n=n,
        max_words=filters.max_words,
        examples="\n".join(f"- “{x.text}” = “{x.gloss_en}”" for x in verified) or "(none yet)",
        excluded="\n".join(f"- {t}" for t in excluded) or "(none yet)",
        pos_values=", ".join(POS),
        register_values=", ".join(REGISTERS),
    )
    return text, {"examples": len(verified), "excluded": len(excluded)}


# ───────────── parsing ─────────────


def parse_reply(text: str) -> list[Candidate]:
    """Strict: a JSON object {"candidates": [...]}; each row is checked field by field (a bad
    row becomes a malformed candidate, a bad reply raises CandidatesError)."""
    body = _FENCE.sub("", text.strip())
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end < start:
        raise CandidatesError("the model's reply has no JSON object")
    try:
        data = json.loads(body[start : end + 1])
    except json.JSONDecodeError as exc:
        raise CandidatesError(f"the model's reply is not valid JSON: {exc.msg}") from exc
    if not isinstance(data, dict) or set(data) != {"candidates"}:
        raise CandidatesError('the model\'s reply is not {"candidates": [...]}')
    rows = data["candidates"]
    if not isinstance(rows, list):
        raise CandidatesError('"candidates" is not a list')
    return [_parse_row(row) for row in rows]


def _parse_row(row: Any) -> Candidate:
    c = Candidate(raw=row)
    if not isinstance(row, dict):
        c.reject(CandidateTag.MALFORMED, "malformed candidate: not a JSON object")
        return c
    extra = sorted(set(row) - set(FIELDS))
    if extra:
        c.reject(CandidateTag.MALFORMED, f"malformed candidate: unexpected keys {extra}")
    text, gloss = row.get("text"), row.get("gloss_en")
    if isinstance(text, str):
        c.text = clean(text)
    else:
        c.reject(CandidateTag.MALFORMED, "malformed candidate: text is not a string")
    if isinstance(gloss, str) and clean(gloss):
        c.gloss_en = clean(gloss)
    else:
        c.reject(CandidateTag.MALFORMED, "malformed candidate: no English gloss")
    pos = row.get("pos")
    if pos in POS:
        c.pos = pos
    else:
        c.reject(CandidateTag.MALFORMED, f"malformed candidate: pos {pos!r} is not one of {POS}")
    register = row.get("register")
    if register in REGISTERS:
        c.register = register
    else:
        c.reject(
            CandidateTag.MALFORMED,
            f"malformed candidate: register {register!r} is not one of {REGISTERS}",
        )
    confidence = row.get("confidence")
    if (
        isinstance(confidence, int | float)
        and not isinstance(confidence, bool)
        and 0 <= confidence <= 1
    ):
        c.confidence = float(confidence)
    else:
        c.reject(CandidateTag.MALFORMED, "malformed candidate: confidence is not a number 0-1")
    return c


# ───────────── filters ─────────────


def run_filters(
    candidates: Sequence[Candidate],
    *,
    lang: str,
    existing: Sequence[Lexeme],
    limit: int,
    filters: Filters,
) -> None:
    """Tag every candidate's problems (in place). Every filter runs, so a dropped candidate
    carries all its reasons. `existing`: every lexeme of the language, any trust."""
    known = {word_key(x.text): x.id for x in existing}
    seen: dict[str, int] = {}
    for i, c in enumerate(candidates):
        key = word_key(c.text)
        if not key:
            c.reject(CandidateTag.EMPTY, "no text")
        words = len(c.text.split())
        if words > filters.max_words or len(c.text) > filters.max_text_chars:
            c.reject(
                CandidateTag.TOO_LONG,
                f"{words} words, {len(c.text)} characters (a candidate is at most "
                f"{filters.max_words} words, {filters.max_text_chars} characters)",
            )
        if len(c.gloss_en) > filters.max_gloss_chars:
            c.reject(CandidateTag.TOO_LONG, f"gloss over {filters.max_gloss_chars} characters")
        bad = bad_characters(c.text, lang)
        if bad:
            c.reject(
                CandidateTag.BAD_CHARACTERS, f"characters not allowed in {lang}: {' '.join(bad)}"
            )
        if c.gloss_en and not c.gloss_en.isprintable():
            c.reject(CandidateTag.BAD_CHARACTERS, "the gloss has non-printable characters")
        if key and key == word_key(c.gloss_en):
            c.reject(CandidateTag.SAME_AS_GLOSS, "the word is the same as its English gloss")
        if key in known:
            c.reject(CandidateTag.DUPLICATE, f"duplicates {known[key]}")
        elif key in seen:
            c.reject(CandidateTag.DUPLICATE, f"duplicates candidate {seen[key]} of this batch")
        elif key:
            seen[key] = i
        if i >= limit:
            c.reject(CandidateTag.OVER_LIMIT, f"over the batch limit of {limit}")


# ───────────── lexicon lines ─────────────

NOTE = (
    "AI candidate word (tamka_ml.candidates, topic {topic}, run {run_id}). TODO(native "
    "reviewer): is it a real {lang_name} word, is the meaning right, the spelling, the dialect?"
)


def finalize(
    candidates: Sequence[Candidate],
    *,
    lang: str,
    dialect: str,
    topic: str,
    run_id: str,
    taken: set[str],
    provenance_base: dict[str, Any],
    needs_lead: bool,
    today: date,
) -> list[dict[str, Any]]:
    """Give each accepted candidate its id and lexicon line (in place); return the lines."""
    lines: list[dict[str, Any]] = []
    taken = set(taken)
    for c in candidates:
        if not c.accepted:
            continue
        base = f"{lang}.{lexeme_slug(c.text)}"
        lid, n = base, 1
        while lid in taken:
            n += 1
            lid = f"{base}_{n}"
        taken.add(lid)
        entry: dict[str, Any] = {
            "id": lid,
            "lang": lang,
            "text": c.text,
            "gloss_en": c.gloss_en,
            "pos": c.pos,
            "dialect": dialect,
            "register": c.register,
            "trust": "pending_review",
            "sources": [SOURCE],
            "notes": NOTE.format(topic=topic, run_id=run_id, lang_name=LANG_NAMES.get(lang, lang)),
            "provenance": {
                "source": SOURCE,
                **provenance_base,
                "topic": topic,
                "run_id": run_id,
                "confidence": c.confidence,
                "created": today.isoformat(),
                **({"needs_lead": True} if needs_lead else {}),
            },
        }
        c.lexeme_id, c.entry = lid, entry
        lines.append(entry)
    return lines


def append_lexicon(path: Path, lines: Sequence[dict[str, Any]]) -> None:
    """Append one JSON object per line; existing lines keep their exact bytes."""
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    sep = "\n" if old and not old.endswith("\n") else ""
    new = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(old + sep + new, encoding="utf-8")


def write_record(path: Path, run: dict[str, Any], candidates: Sequence[Candidate]) -> None:
    lines: list[dict[str, Any]] = [{"kind": "run", **run}]
    for i, c in enumerate(candidates):
        lines.append(
            {
                "kind": "candidate",
                "run_id": run["run_id"],
                "index": i,
                "status": "accepted" if c.accepted else "rejected",
                "lexeme_id": c.lexeme_id,
                "raw": c.raw,
                "text": c.text,
                "gloss_en": c.gloss_en,
                "pos": c.pos,
                "register": c.register,
                "confidence": c.confidence,
                "rejections": [r.as_dict() for r in c.rejections],
                "reason_tags": c.tags,
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8"
    )
