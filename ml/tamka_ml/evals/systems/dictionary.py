"""`dict-baseline`: word-by-word lookup in the verified lexicon (a floor, docs/06 → Systems).

From English: greedy longest match of source n-grams against each lexeme's English gloss variants
("news; hello (greeting)" → "news", "hello"). From another language: match the source against that
language's lexeme texts, then pivot through their English glosses to the target language. Unknown
words are copied through unchanged. Reads content/lexicon (the source of truth), not the database.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tamka_ml.evals.sets import EvalLine

_PAREN = re.compile(r"\([^)]*\)")
_PUNCT = re.compile(r"[^\w\s']", re.UNICODE)


def tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text).casefold().replace("…", " ")
    return _PUNCT.sub(" ", text).split()


def gloss_variants(gloss: str) -> list[tuple[str, ...]]:
    """ "bye bye, goodbye" → [("bye", "bye"), ("goodbye",)]; parenthesised notes are dropped."""
    parts = re.split(r"[;,]", _PAREN.sub(" ", gloss))
    return [t for t in (tuple(tokens(p)) for p in parts) if t]


@dataclass(frozen=True)
class Entry:
    id: str
    lang: str
    text: str
    gloss_en: str


def load_lexicon(root: Path, *, verified_only: bool = True) -> list[Entry]:
    entries: list[Entry] = []
    for path in sorted(root.glob("*.jsonl")):
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            if not raw_line.strip():
                continue
            row: dict[str, Any] = json.loads(raw_line)
            if verified_only and row.get("trust") != "verified":
                continue
            entries.append(Entry(row["id"], row["lang"], row["text"], row.get("gloss_en", "")))
    return entries


def ref_in_lexicon(
    lexicon: Sequence[Entry],
    lines: Sequence[EvalLine],
    lang_fallbacks: dict[str, str] | None = None,
) -> float:
    """Share (0 to 1) of lines with a reference that is itself a lexicon entry of the target
    language (or of the lexicon language it falls back to). A system that reads the lexicon can
    look those answers up (contamination)."""
    fallbacks = lang_fallbacks or {}
    texts: dict[str, set[tuple[str, ...]]] = {}
    for e in lexicon:
        texts.setdefault(e.lang, set()).add(tuple(tokens(e.text)))
    hits = sum(
        any(
            tuple(tokens(r)) in texts.get(fallbacks.get(line.tgt_lang, line.tgt_lang), set())
            for r in line.refs
        )
        for line in lines
    )
    return hits / len(lines) if lines else 0.0


class DictBaseline:
    """`lang_fallbacks` maps a language with no lexicon of its own to the one it reads instead:
    `kln` (Kalenjin, dialect not recorded, the public-heldout set) → `kln-nandi` (P6; Nandi is a
    Kalenjin dialect). Documented in docs/06 → Systems."""

    system_id = "dict-baseline"

    def __init__(
        self, lexicon: Sequence[Entry], *, lang_fallbacks: dict[str, str] | None = None
    ) -> None:
        self.lexicon = list(lexicon)
        self.fallbacks = dict(lang_fallbacks or {})
        # target language → English gloss variant → target text (first by lexeme id wins)
        self._by_gloss: dict[str, dict[tuple[str, ...], str]] = {}
        # source language → text tokens → English gloss variants
        self._by_text: dict[str, dict[tuple[str, ...], list[tuple[str, ...]]]] = {}
        for e in sorted(self.lexicon, key=lambda e: e.id):
            variants = gloss_variants(e.gloss_en)
            for v in variants:
                self._by_gloss.setdefault(e.lang, {}).setdefault(v, e.text.rstrip(" …"))
            key = tuple(tokens(e.text))
            if key:
                self._by_text.setdefault(e.lang, {}).setdefault(key, variants)

    @property
    def langs(self) -> set[str]:
        return {e.lang for e in self.lexicon}

    def _lang(self, code: str) -> str:
        return self.fallbacks.get(code, code)

    def supports(self, src_lang: str, tgt_lang: str) -> bool:
        if self._lang(tgt_lang) not in self._by_gloss:
            return False
        return src_lang == "en" or self._lang(src_lang) in self._by_text

    def describe(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for e in self.lexicon:
            counts[e.lang] = counts.get(e.lang, 0) + 1
        out: dict[str, Any] = {"lexicon_entries": dict(sorted(counts.items()))}
        if self.fallbacks:
            out["lang_fallbacks"] = dict(sorted(self.fallbacks.items()))
        return out

    def _longest(
        self, toks: list[str], i: int, table: dict[tuple[str, ...], Any]
    ) -> tuple[int, Any] | None:
        for j in range(len(toks), i, -1):
            hit = table.get(tuple(toks[i:j]))
            if hit is not None:
                return j, hit
        return None

    def _from_english(self, toks: list[str], tgt: str) -> list[str]:
        table = self._by_gloss[tgt]
        out: list[str] = []
        i = 0
        while i < len(toks):
            found = self._longest(toks, i, table)
            if found is None:
                out.append(toks[i])
                i += 1
            else:
                i, text = found
                out.append(text)
        return out

    def _pivot(self, toks: list[str], src: str, tgt: str) -> list[str]:
        texts, glosses = self._by_text[src], self._by_gloss[tgt]
        out: list[str] = []
        i = 0
        while i < len(toks):
            found = self._longest(toks, i, texts)
            if found is None:
                out.append(toks[i])
                i += 1
                continue
            j, variants = found
            target = next((glosses[v] for v in variants if v in glosses), None)
            out.append(target if target is not None else " ".join(toks[i:j]))
            i = j
        return out

    def ref_in_lexicon(self, lines: Sequence[EvalLine]) -> float:
        return ref_in_lexicon(self.lexicon, lines, self.fallbacks)

    def translate(self, lines: Iterable[EvalLine]) -> list[str]:
        hyps: list[str] = []
        for line in lines:
            toks = tokens(line.src)
            tgt = self._lang(line.tgt_lang)
            if line.src_lang == "en":
                words = self._from_english(toks, tgt)
            else:
                words = self._pivot(toks, self._lang(line.src_lang), tgt)
            hyps.append(" ".join(words))
        return hyps
