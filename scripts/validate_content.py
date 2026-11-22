#!/usr/bin/env python3
"""Validate Tamka course content (M0-05 starter).

Usage: python scripts/validate_content.py [content_dir]
Checks: JSON Schema, NFC normalisation of every string, unique ids,
lexeme references resolve, choose_* `correct` index in range,
match_pairs left side matches item lexemes, Nandi items carry no audio flag
unless a native recording exists (warning only).
Requires: pip install jsonschema
"""
from __future__ import annotations

import json
import sys
import unicodedata
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "content")
errors: list[str] = []
warnings: list[str] = []


def walk_strings(obj, path=""):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk_strings(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk_strings(v, f"{path}[{i}]")


def check_nfc(obj, where):
    for p, s in walk_strings(obj):
        if unicodedata.normalize("NFC", s) != s:
            errors.append(f"{where}: {p} is not NFC: {s!r}")


course_schema = Draft202012Validator(json.loads((ROOT / "schema/course.schema.json").read_text()))
lex_schema = Draft202012Validator(json.loads((ROOT / "schema/lexicon.schema.json").read_text()))

# Lexicons
lexemes: dict[str, dict] = {}
for f in sorted((ROOT / "lexicon").glob("*.jsonl")):
    for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        where = f"{f.name}:{n}"
        for e in lex_schema.iter_errors(row):
            errors.append(f"{where}: {e.message}")
        check_nfc(row, where)
        if row["id"] in lexemes:
            errors.append(f"{where}: duplicate lexeme id {row['id']}")
        if not row["id"].startswith(row["lang"] + "."):
            errors.append(f"{where}: id {row['id']} does not start with lang {row['lang']}")
        lexemes[row["id"]] = row

# Units
seen_ids: set[str] = set()
for f in sorted(ROOT.glob("*/unit-*.json")):
    unit = json.loads(f.read_text(encoding="utf-8"))
    where = str(f.relative_to(ROOT))
    for e in course_schema.iter_errors(unit):
        errors.append(f"{where}: {'/'.join(map(str, e.absolute_path))}: {e.message}")
    check_nfc(unit, where)
    for lesson in unit.get("lessons", []):
        if not lesson["id"].startswith(unit["id"] + "."):
            errors.append(f"{where}: lesson {lesson['id']} not under unit {unit['id']}")
        for item in lesson.get("items", []):
            iid = item["id"]
            if iid in seen_ids:
                errors.append(f"{where}: duplicate item id {iid}")
            seen_ids.add(iid)
            if not iid.startswith(lesson["id"] + "."):
                errors.append(f"{where}: item {iid} not under lesson {lesson['id']}")
            for lx in item["lexemes"]:
                if lx not in lexemes:
                    errors.append(f"{where}: {iid} references unknown lexeme {lx}")
                elif lexemes[lx]["lang"] != unit["lang"]:
                    errors.append(f"{where}: {iid} lexeme {lx} is not {unit['lang']}")
            ans = item["answer"]
            if item["type"] in ("choose_meaning", "choose_target"):
                if not 0 <= ans.get("correct", -1) < len(ans.get("options", [])):
                    errors.append(f"{where}: {iid} correct index out of range")
                if len(set(ans.get("options", []))) != len(ans.get("options", [])):
                    errors.append(f"{where}: {iid} duplicate options")
            if item["type"] == "match_pairs":
                left = {p[0] for p in ans["pairs"]}
                lex_text = {lexemes[x]["text"] for x in item["lexemes"] if x in lexemes}
                if left != lex_text:
                    errors.append(f"{where}: {iid} pair left side {left} != item lexemes {lex_text}")
            if item["trust"] == "verified" and not item.get("reviewed_by"):
                errors.append(f"{where}: {iid} is verified but has no reviewed_by")
            if unit["lang"] == "kln-nandi" and item["prompt"].get("audio"):
                warnings.append(f"{where}: {iid} expects audio; Nandi audio must be a native recording")

for w in warnings:
    print("WARN ", w)
for e in errors:
    print("ERROR", e)
print(f"\n{len(lexemes)} lexemes, {len(seen_ids)} items, {len(errors)} errors, {len(warnings)} warnings")
sys.exit(1 if errors else 0)
