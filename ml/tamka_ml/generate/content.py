"""Read the content tree (the source of truth) and retrieve grounding for a lesson spec.

Retrieval is lexical only (docs/06 §4 asks for exact + embedding kNN; the kNN needs an embedding
model, which needs the owner's approval first, so it is a TODO there). Only `verified` lexemes and
items are ever retrieved: a pending or rejected entry is never shown to the model as an example.

Modes (M8-06): `phrase` (M8-01: a word or a short phrase) and `sentence` (2 to 5 words built only
from whole verified entries; examples with two or more words are shown first).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tamka.text import nfc_deep
from tamka_ml.evals.systems.dictionary import tokens

SUPPORTED_TYPES = ("choose_meaning", "choose_target")
KNOWN_TYPES = ("choose_meaning", "choose_target", "listen_type", "match_pairs", "speak_compare")
MODES = ("phrase", "sentence")


class SpecError(ValueError):
    """The lesson spec can't be generated for (the CLI prints it and exits 2)."""


@dataclass(frozen=True)
class Lexeme:
    id: str
    lang: str
    text: str
    gloss_en: str
    trust: str


@dataclass(frozen=True)
class Spec:
    lang: str
    lesson_id: str
    type: str
    lexeme_ids: tuple[str, ...]
    n: int
    mode: str = "phrase"  # MODES


@dataclass
class ContentTree:
    root: Path
    lexemes: dict[str, Lexeme]
    units: dict[Path, dict[str, Any]]

    def verified(self, lang: str) -> list[Lexeme]:
        return sorted(
            (x for x in self.lexemes.values() if x.lang == lang and x.trust == "verified"),
            key=lambda x: x.id,
        )

    def lesson(self, lesson_id: str) -> tuple[Path, dict[str, Any], dict[str, Any]]:
        for path, unit in self.units.items():
            for lesson in unit["lessons"]:
                if lesson["id"] == lesson_id:
                    return path, unit, lesson
        raise SpecError(f"lesson {lesson_id} not found under {self.root}/*/unit-*.json")

    def items(self, lang: str) -> Iterator[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
        for unit in self.units.values():
            if unit["lang"] != lang:
                continue
            for lesson in unit["lessons"]:
                for item in lesson["items"]:
                    yield unit, lesson, item

    def item_ids(self) -> set[str]:
        return {
            item["id"]
            for unit in self.units.values()
            for lesson in unit["lessons"]
            for item in lesson["items"]
        }


def load_tree(root: Path) -> ContentTree:
    if not (root / "languages.json").is_file():
        raise SpecError(f"{root} is not a content directory (no languages.json)")
    lexemes: dict[str, Lexeme] = {}
    for path in sorted((root / "lexicon").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = nfc_deep(json.loads(line))
                lexemes[row["id"]] = Lexeme(
                    row["id"], row["lang"], row["text"], row.get("gloss_en", ""), row["trust"]
                )
    units = {
        path: nfc_deep(json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(root.glob("*/unit-*.json"))
    }
    return ContentTree(root, lexemes, units)


@dataclass
class Retrieval:
    targets: list[Lexeme]
    glossary: list[Lexeme]  # verified entries of the language, targets first
    examples: list[dict[str, Any]]  # verified items of the same type
    verified: list[Lexeme]  # every verified entry of the language (what coverage checks against)
    existing: dict[str, str]  # exercise_key → item id, every item of this type (any trust)
    unit_title: str
    lesson_title: str
    path: Path = field(repr=False, default=Path())

    @property
    def retrieved_ids(self) -> list[str]:
        seen: list[str] = []
        for x in [*(t.id for t in self.targets), *(g.id for g in self.glossary)]:
            if x not in seen:
                seen.append(x)
        return seen + [e["id"] for e in self.examples]


def check_spec(spec: Spec, tree: ContentTree, refused: dict[str, str], max_n: int) -> None:
    """Refuse anything the pipeline can't ground. Raises SpecError with a message for people."""
    if spec.lang in refused:
        raise SpecError(f"--lang {spec.lang} is refused: {refused[spec.lang]}")
    if spec.type not in KNOWN_TYPES:
        raise SpecError(f"unknown exercise type {spec.type!r}")
    if spec.type not in SUPPORTED_TYPES:
        raise SpecError(
            f"{spec.type} is not supported yet (M8-01 generates {', '.join(SUPPORTED_TYPES)})"
        )
    if spec.mode not in MODES:
        raise SpecError(f"unknown mode {spec.mode!r} (use {' or '.join(MODES)})")
    if not 1 <= spec.n <= max_n:
        raise SpecError(f"--n must be between 1 and {max_n}")
    if not spec.lesson_id.startswith(spec.lang + ".u"):
        raise SpecError(f"lesson {spec.lesson_id} is not a {spec.lang} lesson")
    _, unit, _ = tree.lesson(spec.lesson_id)
    if unit["lang"] != spec.lang:
        raise SpecError(f"lesson {spec.lesson_id} is in a {unit['lang']} unit")
    if not tree.verified(spec.lang):
        raise SpecError(f"{spec.lang} has no verified lexicon entries to ground drafts in")
    if not spec.lexeme_ids:
        raise SpecError("--lexemes needs at least one lexeme id")
    problems: list[str] = []
    for lid in spec.lexeme_ids:
        lexeme = tree.lexemes.get(lid)
        if lexeme is None:
            problems.append(f"{lid} is not in the lexicon")
        elif lexeme.lang != spec.lang:
            problems.append(f"{lid} is {lexeme.lang}, not {spec.lang}")
        elif lexeme.trust != "verified":
            problems.append(f"{lid} is {lexeme.trust}, not verified")
    if problems:
        raise SpecError(
            "target lexemes must be verified entries of the language: " + "; ".join(problems)
        )


def _example_rank(
    spec: Spec, unit: dict[str, Any], lesson: dict[str, Any], item: dict[str, Any]
) -> tuple[int, int, int, str]:
    targets = set(spec.lexeme_ids)
    # Sentence mode shows multi-word examples first (the style it asks for).
    short = 1 if spec.mode == "sentence" and len(tokens(exercise_key(item))) < 2 else 0
    same_lesson = 0 if lesson["id"] == spec.lesson_id else 1
    shares = 0 if targets & set(item["lexemes"]) else 1
    return (short, same_lesson, shares, item["id"])


def retrieve(
    spec: Spec, tree: ContentTree, *, examples: int = 5, max_glossary: int = 200
) -> Retrieval:
    path, unit, lesson = tree.lesson(spec.lesson_id)
    targets = [tree.lexemes[x] for x in spec.lexeme_ids]
    rest = [x for x in tree.verified(spec.lang) if x.id not in spec.lexeme_ids]
    glossary = (targets + rest)[: max(max_glossary, len(targets))]
    candidates = [
        (u, les, it)
        for u, les, it in tree.items(spec.lang)
        if it["type"] == spec.type and it.get("trust") == "verified"
    ]
    candidates.sort(key=lambda c: _example_rank(spec, *c))
    return Retrieval(
        targets=targets,
        glossary=glossary,
        examples=[it for _, _, it in candidates[:examples]],
        verified=tree.verified(spec.lang),
        existing={
            exercise_key(it): it["id"]
            for _, _, it in tree.items(spec.lang)
            if it["type"] == spec.type and exercise_key(it)
        },
        unit_title=unit["title"],
        lesson_title=lesson["title"],
        path=path,
    )


def exercise_key(item: dict[str, Any]) -> str:
    """What makes two choose_* exercises the same: the target-language text being tested
    (choose_meaning: the prompt; choose_target: the correct option), token-normalised."""
    prompt, answer = item.get("prompt") or {}, item.get("answer") or {}
    if item.get("type") == "choose_meaning":
        text = prompt.get("text", "")
    elif item.get("type") == "choose_target":
        options, correct = answer.get("options") or [], answer.get("correct", -1)
        text = options[correct] if isinstance(correct, int) and 0 <= correct < len(options) else ""
    else:
        return ""
    return " ".join(tokens(text)) if isinstance(text, str) else ""


def example_summary(item: dict[str, Any]) -> dict[str, Any]:
    """What the prompt shows of a verified example: the exercise, no review metadata."""
    return {k: item[k] for k in ("type", "lexemes", "prompt", "answer") if k in item}


def lexeme_lines(lexemes: Sequence[Lexeme]) -> str:
    return "\n".join(f"- {x.id}: “{x.text}” = “{x.gloss_en}”" for x in lexemes) or "(none)"
