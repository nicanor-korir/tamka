#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["jsonschema>=4.23"]
# ///
"""Validate Tamka course content (M0-05).

Usage:
    uv run scripts/validate_content.py [content_dir]

Checks:
- JSON Schema (content/schema/course.schema.json, lexicon.schema.json)
- every string is NFC-normalised
- ids are unique: lexemes (across all lexicon files), units, lessons, items
- every item has at least one lexeme; every lexeme has a non-empty gloss_en
- lexeme references resolve and match the unit language
- lexeme ids are prefixed with their language
- choose_* `correct` index is in range, options are unique
- match_pairs left side equals the item's lexeme texts
- `trust: verified` requires a non-empty `reviewed_by`
- generated items (`<lesson>.g<run-short>.NN`, M8-01) carry `provenance.source: "gen"` whose
  `run_id` ends in that run-short, and an item with `provenance.source: "gen"` has such an id
- template items (P4, `provenance.source: "template"`) list exactly their lexemes in
  `provenance.lexeme_ids`
- Nandi items that expect audio get a warning (native recordings only)
- AI candidate words (P3, `sources` include `ai-candidate`) carry `provenance.source:
  "ai-candidate"` with a `run_id`, and the other way round; a Nandi candidate carries
  `provenance.needs_lead: true` (only a lead reviewer can verify it)

Invalid JSON/JSONL is reported as an error with its location. Exits 1 if
there are errors, 0 otherwise (warnings do not fail the run).
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

SCHEMA_FILES = ("course.schema.json", "lexicon.schema.json")
GENERATED_ID = re.compile(r"\.g([0-9a-f]{6})\.[0-9]{2}$")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    lexemes: int = 0
    units: int = 0
    lessons: int = 0
    items: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors

    def error(self, where: str, msg: str) -> None:
        self.errors.append(f"{where}: {msg}")

    def warn(self, where: str, msg: str) -> None:
        self.warnings.append(f"{where}: {msg}")

    def summary(self) -> str:
        return (
            f"{self.lexemes} lexemes, {self.units} units, {self.lessons} lessons, "
            f"{self.items} items, {len(self.errors)} errors, {len(self.warnings)} warnings"
        )


def walk_strings(obj: Any, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            key_path = f"{path}.{k}" if path else str(k)
            if isinstance(k, str) and unicodedata.normalize("NFC", k) != k:
                yield f"{key_path} (key)", k
            yield from walk_strings(v, key_path)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk_strings(v, f"{path}[{i}]")


def check_nfc(obj: Any, where: str, report: Report) -> None:
    for p, s in walk_strings(obj):
        if unicodedata.normalize("NFC", s) != s:
            report.error(where, f"{p or '<root>'} is not NFC: {s!r}")


def json_path(parts: Iterator[Any] | Any) -> str:
    out = ""
    for part in parts:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out or "<root>"


def schema_errors(validator: Draft202012Validator, obj: Any, where: str, report: Report) -> None:
    for e in sorted(validator.iter_errors(obj), key=lambda e: list(map(str, e.absolute_path))):
        report.error(where, f"schema: {json_path(e.absolute_path)}: {e.message}")


def load_schemas(root: Path, report: Report) -> dict[str, Draft202012Validator] | None:
    schema_dir = root / "schema"
    if not schema_dir.is_dir():
        report.error(str(schema_dir), "schema directory not found (expected content/schema/*.json)")
        return None
    validators: dict[str, Draft202012Validator] = {}
    for name in SCHEMA_FILES:
        f = schema_dir / name
        try:
            schema = json.loads(f.read_text(encoding="utf-8"))
        except FileNotFoundError:
            report.error(f"schema/{name}", "schema file not found")
            continue
        except json.JSONDecodeError as e:
            report.error(f"schema/{name}:{e.lineno}:{e.colno}", f"invalid JSON: {e.msg}")
            continue
        Draft202012Validator.check_schema(schema)
        validators[name] = Draft202012Validator(schema)
    return validators if len(validators) == len(SCHEMA_FILES) else None


def load_lexicon(
    root: Path, validator: Draft202012Validator, report: Report
) -> dict[str, dict[str, Any]]:
    lexemes: dict[str, dict[str, Any]] = {}
    first_seen: dict[str, str] = {}
    for f in sorted((root / "lexicon").glob("*.jsonl")):
        rel = f.relative_to(root).as_posix()
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            where = f"{rel}:{n}"
            try:
                row = json.loads(line)
            except json.JSONDecodeError as e:
                report.error(f"{where}:{e.colno}", f"invalid JSON: {e.msg}")
                continue
            if not isinstance(row, dict):
                report.error(where, "lexicon line must be a JSON object")
                continue
            lid = row.get("id")
            label = f"{where}: {lid}" if isinstance(lid, str) else where
            schema_errors(validator, row, label, report)
            check_nfc(row, label, report)
            gloss = row.get("gloss_en")
            if not isinstance(gloss, str) or not gloss.strip():
                report.error(label, "gloss_en is empty")
            if row.get("trust") == "verified" and not row.get("reviewed_by"):
                report.error(label, "trust is 'verified' but reviewed_by is missing or empty")
            check_candidate(row, label, report)
            if not isinstance(lid, str):
                continue
            lang = row.get("lang")
            if isinstance(lang, str) and not lid.startswith(lang + "."):
                report.error(label, f"id does not start with lang '{lang}.'")
            if lid in lexemes:
                report.error(label, f"duplicate lexeme id (first defined at {first_seen[lid]})")
                continue
            lexemes[lid] = row
            first_seen[lid] = where
    report.lexemes = len(lexemes)
    return lexemes


CANDIDATE_SOURCE = "ai-candidate"
NEEDS_LEAD_CANDIDATES = frozenset({"kln-nandi"})


def check_candidate(row: dict[str, Any], label: str, report: Report) -> None:
    """P3: an AI candidate word says so in `sources` and in `provenance`, consistently."""
    sources = row.get("sources") if isinstance(row.get("sources"), list) else []
    prov = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
    listed = CANDIDATE_SOURCE in sources
    marked = prov.get("source") == CANDIDATE_SOURCE
    if listed and not marked:
        report.error(label, "an 'ai-candidate' word needs provenance.source 'ai-candidate'")
    if marked and not listed:
        report.error(label, "provenance.source 'ai-candidate' needs 'ai-candidate' in sources")
    if not (listed and marked):
        return
    if not isinstance(prov.get("run_id"), str) or not prov["run_id"]:
        report.error(label, "an 'ai-candidate' word needs provenance.run_id")
    if row.get("lang") in NEEDS_LEAD_CANDIDATES and prov.get("needs_lead") is not True:
        report.error(label, "a Nandi candidate word needs provenance.needs_lead: true")


def check_item(
    item: dict[str, Any],
    unit_lang: Any,
    lexemes: dict[str, dict[str, Any]],
    where: str,
    report: Report,
) -> None:
    iid = item.get("id", "<no id>")
    label = f"{where}: {iid}"
    lex_ids = item.get("lexemes")
    if not isinstance(lex_ids, list) or not lex_ids:
        report.error(label, "item has no lexemes (needs at least one)")
        lex_ids = []
    for lx in lex_ids:
        if lx not in lexemes:
            report.error(label, f"references unknown lexeme {lx}")
        elif lexemes[lx].get("lang") != unit_lang:
            report.error(label, f"lexeme {lx} is not {unit_lang}")

    itype = item.get("type")
    ans = item.get("answer") if isinstance(item.get("answer"), dict) else {}
    assert isinstance(ans, dict)
    if itype in ("choose_meaning", "choose_target"):
        options = ans.get("options", [])
        options = options if isinstance(options, list) else []
        correct = ans.get("correct", -1)
        if not isinstance(correct, int) or not 0 <= correct < len(options):
            report.error(label, f"correct index {correct!r} out of range for {len(options)} options")
        hashable = [json.dumps(o, sort_keys=True, ensure_ascii=False) for o in options]
        if len(set(hashable)) != len(hashable):
            report.error(label, "duplicate options")
    if itype == "match_pairs":
        pairs = ans.get("pairs", [])
        left = {p[0] for p in pairs if isinstance(p, list) and p and isinstance(p[0], str)}
        lex_text = {lexemes[x]["text"] for x in lex_ids if x in lexemes and "text" in lexemes[x]}
        if left != lex_text:
            report.error(
                label, f"match_pairs left side {sorted(left)} != item lexemes {sorted(lex_text)}"
            )
    if item.get("trust") == "verified" and not item.get("reviewed_by"):
        report.error(label, "trust is 'verified' but reviewed_by is missing or empty")
    check_provenance(item, label, report)
    prompt = item.get("prompt")
    if unit_lang == "kln-nandi" and isinstance(prompt, dict) and prompt.get("audio"):
        report.warn(label, "expects audio; Nandi audio must be a native recording")


def check_provenance(item: dict[str, Any], label: str, report: Report) -> None:
    iid = item.get("id") if isinstance(item.get("id"), str) else ""
    prov = item.get("provenance") if isinstance(item.get("provenance"), dict) else {}
    assert isinstance(prov, dict)
    generated = GENERATED_ID.search(iid)
    if generated and prov.get("source") != "gen":
        report.error(label, "generated item id needs provenance.source 'gen'")
    elif generated and not str(prov.get("run_id", "")).endswith("-" + generated.group(1)):
        report.error(label, f"provenance.run_id does not end in -{generated.group(1)}")
    elif prov.get("source") == "gen" and not generated:
        report.error(label, "provenance.source 'gen' needs a generated id (<lesson>.g<run>.NN)")
    if prov.get("source") == "template" and prov.get("lexeme_ids") != item.get("lexemes"):
        report.error(label, "a template item's provenance.lexeme_ids must equal its lexemes")


def check_units(
    root: Path,
    validator: Draft202012Validator,
    lexemes: dict[str, dict[str, Any]],
    report: Report,
) -> None:
    seen: dict[str, str] = {}

    def claim(kind: str, oid: str, where: str) -> None:
        if oid in seen:
            report.error(f"{where}: {oid}", f"duplicate {kind} id (first seen in {seen[oid]})")
        else:
            seen[oid] = where

    for f in sorted(root.glob("*/unit-*.json")):
        where = f.relative_to(root).as_posix()
        try:
            unit = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            report.error(f"{where}:{e.lineno}:{e.colno}", f"invalid JSON: {e.msg}")
            continue
        if not isinstance(unit, dict):
            report.error(where, "unit file must be a JSON object")
            continue
        report.units += 1
        schema_errors(validator, unit, where, report)
        check_nfc(unit, where, report)
        uid = unit.get("id")
        unit_lang = unit.get("lang")
        if isinstance(uid, str):
            claim("unit", uid, where)
        if isinstance(unit_lang, str) and f.parent.name != unit_lang:
            report.error(where, f"unit lang '{unit_lang}' does not match folder '{f.parent.name}'")
        lessons = unit.get("lessons")
        for lesson in lessons if isinstance(lessons, list) else []:
            if not isinstance(lesson, dict):
                continue
            report.lessons += 1
            lid = lesson.get("id")
            if isinstance(lid, str):
                claim("lesson", lid, where)
                if isinstance(uid, str) and not lid.startswith(uid + "."):
                    report.error(f"{where}: {lid}", f"lesson not under unit {uid}")
            items = lesson.get("items")
            for item in items if isinstance(items, list) else []:
                if not isinstance(item, dict):
                    continue
                report.items += 1
                iid = item.get("id")
                if isinstance(iid, str):
                    claim("item", iid, where)
                    if isinstance(lid, str) and not iid.startswith(lid + "."):
                        report.error(f"{where}: {iid}", f"item not under lesson {lid}")
                check_item(item, unit_lang, lexemes, where, report)


def validate(root: Path) -> Report:
    report = Report()
    if not root.is_dir():
        report.error(str(root), "content directory not found")
        return report
    validators = load_schemas(root, report)
    if validators is None:
        return report
    lexemes = load_lexicon(root, validators["lexicon.schema.json"], report)
    check_units(root, validators["course.schema.json"], lexemes, report)
    return report


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]) if args else Path(__file__).resolve().parents[1] / "content"
    report = validate(root)
    for w in report.warnings:
        print("WARN ", w)
    for e in report.errors:
        print("ERROR", e)
    print(f"\n{report.summary()}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
