#!/usr/bin/env python3
"""Merge review decisions exported on staging into content/ on main (P1; docs/11 → Nightly export).

Usage:
    python scripts/merge_review_export.py --base BASE --exported EXPORTED CONTENT [--dry-run]

- BASE: the content/ the staging database was loaded from (the deployed image's /srv/content).
- EXPORTED: BASE after `python -m tamka.content.export` ran against the staging database.
- CONTENT: the working copy to update (content/ on main).

Staging may run an older commit than main, so writing EXPORTED over main would undo whatever was
committed since the deploy. Instead this is a three-way merge, one entry (item or lexeme) at a
time, of only what the export changed (EXPORTED vs BASE):

- An entry whose text (the content fields the loader hashes) was changed on main since the deploy
  is skipped: the reviewers decided on the old text. The next deploy loads the new text, the
  loader resets its trust, and a later export picks up the new decision.
- Otherwise each field is merged: if only the export changed it, the export wins; if only main
  changed it, main wins; if both changed it differently, the whole entry is skipped (conflict).
- Words suggested in the app (in EXPORTED, not in BASE) are appended to `lexicon/<lang>.jsonl`
  unless main already has that id.
- An entry is never written if a changed value looks like an email address (no PII in git).
- Entries that no longer exist on main are skipped.

Skipped entries are listed (and exit code stays 0): they are not lost, the database still has
them. Untouched files and untouched lexicon lines keep their exact bytes.
Exit 1 on bad arguments or unreadable JSON.

Stdlib only, so the workflow runner needs nothing but Python 3.12.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Keep in sync with apps/api/tamka/content/load.py (a test pins them).
ITEM_CONTENT_FIELDS = ("type", "prompt", "answer", "explanation", "lexemes")
LEXEME_CONTENT_FIELDS = (
    "text",
    "gloss_en",
    "gloss_sw",
    "pos",
    "dialect",
    "register",
    "first_seen",
    "last_seen",
)

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
MISSING: Any = object()


@dataclass
class Report:
    applied: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    files: list[str] = field(default_factory=list)

    def markdown(self) -> str:
        lines = [
            f"- entries updated: {len(self.applied)}",
            f"- suggested words added: {len(self.added)}",
            f"- skipped: {len(self.skipped)}",
            f"- files changed: {len(self.files)}",
        ]
        lines += [f"  - `{name}`" for name in self.files]
        if self.skipped:
            lines += ["", "Skipped (the staging database keeps these decisions):", ""]
            lines += [f"- `{entry_id}`: {why}" for entry_id, why in self.skipped]
        return "\n".join(lines)


# ───────────── reading ─────────────


@dataclass
class UnitFile:
    path: Path
    data: dict[str, Any]
    raw: str
    entries: dict[str, dict[str, Any]]


@dataclass
class LexiconFile:
    path: Path
    lines: list[str]  # raw lines, without the newline
    entries: dict[str, tuple[int, dict[str, Any]]]  # id -> (line index, entry)
    newline_at_end: bool


def read_units(root: Path) -> dict[str, UnitFile]:
    out: dict[str, UnitFile] = {}
    for path in sorted(root.glob("*/unit-*.json")):
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        entries = {
            item["id"]: item for lesson in data.get("lessons", []) for item in lesson["items"]
        }
        out[str(path.relative_to(root))] = UnitFile(path, data, raw, entries)
    return out


def read_lexicon(root: Path) -> dict[str, LexiconFile]:
    out: dict[str, LexiconFile] = {}
    for path in sorted((root / "lexicon").glob("*.jsonl")):
        raw = path.read_text(encoding="utf-8")
        lines = raw.splitlines()
        entries: dict[str, tuple[int, dict[str, Any]]] = {}
        for i, line in enumerate(lines):
            if line.strip():
                entry = json.loads(line)
                entries[entry["id"]] = (i, entry)
        out[str(path.relative_to(root))] = LexiconFile(path, lines, entries, raw.endswith("\n"))
    return out


def item_index(units: dict[str, UnitFile]) -> dict[str, dict[str, Any]]:
    return {i: e for unit in units.values() for i, e in unit.entries.items()}


def lexeme_index(lexicon: dict[str, LexiconFile]) -> dict[str, dict[str, Any]]:
    return {i: e for f in lexicon.values() for i, (_, e) in f.entries.items()}


# ───────────── merging ─────────────


def content_of(entry: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {f: entry.get(f) for f in fields}


def strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return []


def has_email(values: list[Any]) -> bool:
    return any(EMAIL.search(s) for v in values for s in strings(v))


def merge_entry(
    base: dict[str, Any],
    ours: dict[str, Any],
    exported: dict[str, Any],
    fields: tuple[str, ...],
) -> tuple[dict[str, Any] | None, str | None]:
    """The merged entry (None = no change needed) or a reason to skip it."""
    if content_of(ours, fields) not in (content_of(base, fields), content_of(exported, fields)):
        return None, "text changed on main since the deploy; reviewers decided on the old text"
    merged = dict(ours)
    changed: list[Any] = []
    for key in dict.fromkeys([*ours, *exported, *base]):
        b, o, e = base.get(key, MISSING), ours.get(key, MISSING), exported.get(key, MISSING)
        if e == b or o == e:
            continue
        if o != b:
            return None, f"`{key}` changed both on main and on staging"
        if e is MISSING:
            del merged[key]
        else:
            merged[key] = e
            changed.append(e)
    if merged == ours:
        return None, None
    if has_email(changed):
        return None, "a changed value looks like an email address (not written to git)"
    return merged, None


def merge(base_dir: Path, exported_dir: Path, content_dir: Path, *, write: bool) -> Report:
    report = Report()
    base_units, exp_units, our_units = (
        read_units(d) for d in (base_dir, exported_dir, content_dir)
    )
    base_lex, exp_lex, our_lex = (read_lexicon(d) for d in (base_dir, exported_dir, content_dir))

    # Items: the export only updates entries that exist; it never adds or removes items.
    base_items, our_items = item_index(base_units), item_index(our_units)
    touched_units: set[str] = set()
    for exp_entry in item_index(exp_units).values():
        entry_id = exp_entry["id"]
        base_entry = base_items.get(entry_id)
        if base_entry is None or base_entry == exp_entry:
            continue
        ours = our_items.get(entry_id)
        if ours is None:
            report.skipped.append((entry_id, "not on main any more"))
            continue
        merged, why = merge_entry(base_entry, ours, exp_entry, ITEM_CONTENT_FIELDS)
        if why:
            report.skipped.append((entry_id, why))
        elif merged is not None:
            ours.clear()
            ours.update(merged)
            report.applied.append(entry_id)
            touched_units |= {n for n, u in our_units.items() if entry_id in u.entries}

    # Lexemes: updates in place, plus words suggested in the app (appended).
    base_lexemes, our_lexemes = lexeme_index(base_lex), lexeme_index(our_lex)
    touched_lex: set[str] = set()
    appended: dict[str, list[dict[str, Any]]] = {}
    for name, exp_file in exp_lex.items():
        for entry_id, (_, exp_entry) in exp_file.entries.items():
            base_entry = base_lexemes.get(entry_id)
            ours = our_lexemes.get(entry_id)
            if base_entry is None:  # suggested in the app
                if ours is None:
                    if has_email(list(exp_entry.values())):
                        report.skipped.append(
                            (entry_id, "a value looks like an email address (not written to git)")
                        )
                        continue
                    appended.setdefault(name, []).append(exp_entry)
                    report.added.append(entry_id)
                elif ours != exp_entry:
                    report.skipped.append((entry_id, "suggested word's id is already on main"))
                continue
            if base_entry == exp_entry:
                continue
            if ours is None:
                report.skipped.append((entry_id, "not on main any more"))
                continue
            merged, why = merge_entry(base_entry, ours, exp_entry, LEXEME_CONTENT_FIELDS)
            if why:
                report.skipped.append((entry_id, why))
            elif merged is not None:
                for fname, f in our_lex.items():
                    if entry_id in f.entries:
                        i, _ = f.entries[entry_id]
                        f.entries[entry_id] = (i, merged)
                        f.lines[i] = json.dumps(merged, ensure_ascii=False)
                        touched_lex.add(fname)
                report.applied.append(entry_id)

    report.files = sorted(touched_units | touched_lex | set(appended))
    if not write:
        return report
    for name in sorted(touched_units):
        unit = our_units[name]
        end = "\n" if unit.raw.endswith("\n") else ""
        text = json.dumps(unit.data, ensure_ascii=False, indent=2) + end
        unit.path.write_text(text, encoding="utf-8")
    for name in sorted(touched_lex | set(appended)):
        f = our_lex.get(name)
        if f is None:
            f = LexiconFile(content_dir / name, [], {}, True)
        lines = f.lines + [json.dumps(e, ensure_ascii=False) for e in appended.get(name, [])]
        f.path.parent.mkdir(parents=True, exist_ok=True)
        end = "\n" if f.newline_at_end or not f.lines else ""
        f.path.write_text("\n".join(lines) + end, encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--exported", type=Path, required=True)
    parser.add_argument("content_dir", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="report, write nothing")
    parser.add_argument("--summary", type=Path, help="also write the report (Markdown) here")
    args = parser.parse_args(argv)
    for d in (args.base, args.exported, args.content_dir):
        if not (d / "languages.json").is_file():
            print(f"error: {d} is not a content directory", file=sys.stderr)
            return 1
    try:
        report = merge(args.base, args.exported, args.content_dir, write=not args.dry_run)
    except (json.JSONDecodeError, KeyError) as exc:
        print(f"error: unreadable content: {exc}", file=sys.stderr)
        return 1
    text = report.markdown() + ("\n\n(dry run: nothing written)" if args.dry_run else "")
    print(text)
    if args.summary:
        args.summary.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
