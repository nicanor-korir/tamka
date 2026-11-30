"""Write reviewer decisions back to content/ (docs/07 → Review workflow, step 4).

    uv run python -m tamka.content.export ../../content [--dry-run]

content/ is the source of truth, but reviewers decide in the app. This updates, per item and
lexeme already in the JSON:
- `trust`, `reviewed_by` and `reviewed_revision` (so the loader sees a *signed* entry), and
- for items a reviewer corrected (database revision ahead of the JSON), `prompt`, `answer` and
  `explanation`; for corrected lexemes (M7-07), `text`, `gloss_en`, `gloss_sw`, `pos`,
  `dialect`, `register`, the dates and `notes`.
- Words suggested in the reviewer desk (M7-07) that aren't in content/ yet are appended to
  `lexicon/<lang>.jsonl` (the file is created if needed), unless a reviewer rejected them.
Afterwards loading the same directory changes nothing. Formatting is kept: unit files are
written with 2-space indent, lexicon files one JSON object per line. Nothing else is added and
nothing is removed; every other field (an item's `provenance`, `sources`, …) is written back as
it was in the JSON.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.content.load import (
    ITEM_CONTENT_FIELDS,
    LEXEME_CONTENT_FIELDS,
    content_hash,
    lexeme_entry,
    read_json,
    read_jsonl,
    signed_revisions,
)
from tamka.core.db import get_engine
from tamka.models import Item, Lexeme, TrustStatus


@dataclass
class ExportReport:
    items: list[str] = field(default_factory=list)
    corrected: list[str] = field(default_factory=list)
    lexemes: list[str] = field(default_factory=list)
    lexemes_corrected: list[str] = field(default_factory=list)
    lexemes_added: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"items updated: {len(self.items)} (corrected text: {len(self.corrected)}); "
            f"lexemes updated: {len(self.lexemes)} (corrected text: "
            f"{len(self.lexemes_corrected)}, suggested words added: {len(self.lexemes_added)}); "
            f"files written: {len(self.files)}"
        )


def _lexeme_text(lexeme: Lexeme) -> dict[str, Any]:
    """The lexeme's authored fields as JSON values (None = leave the key out)."""
    return {**lexeme_entry(lexeme), "notes": lexeme.notes}


def _apply_lexeme_text(entry: dict[str, Any], lexeme: Lexeme) -> None:
    for key, value in _lexeme_text(lexeme).items():
        if value is None:
            entry.pop(key, None)
        else:
            entry[key] = value


def _new_entry(lexeme: Lexeme) -> dict[str, Any]:
    """A content/ line for a word suggested in the app (schema key order)."""
    entry: dict[str, Any] = {"id": lexeme.id, "lang": lexeme.lang}
    _apply_lexeme_text(entry, lexeme)
    entry["sources"] = list(lexeme.sources)
    entry |= _trust_fields(lexeme.trust, lexeme.reviewed_by, lexeme.revision)
    if lexeme.provenance:
        entry["provenance"] = dict(lexeme.provenance)
    return entry


def _trust_fields(trust: TrustStatus, reviewed_by: list[str], revision: int) -> dict[str, Any]:
    out: dict[str, Any] = {"trust": trust.value}
    if trust is TrustStatus.verified and reviewed_by:
        out["reviewed_by"] = list(reviewed_by)
        if revision != 1:  # 1 is the loader's default; don't add noise to every entry
            out["reviewed_revision"] = revision
    return out


def _apply(entry: dict[str, Any], updates: dict[str, Any]) -> bool:
    kept = entry.get("reviewed_revision")
    if (
        isinstance(kept, list)
        and updates.get("trust") == TrustStatus.verified.value
        and updates.get("reviewed_by") == entry.get("reviewed_by")
        and int(updates.get("reviewed_revision", 1)) in signed_revisions(entry)
    ):
        # A list signature (e.g. [1, 2]) already signs the database's revision with the same
        # reviewers: keep it, so a fresh database still sees the text as signed.
        updates = {**updates, "reviewed_revision": kept}
    changed = False
    for key, value in updates.items():
        if entry.get(key) != value:
            entry[key] = value
            changed = True
    if updates.get("trust") != TrustStatus.verified.value:
        # Unverified entries carry no signature; leftover reviewers would be misleading.
        for key in ("reviewed_by", "reviewed_revision"):
            if key in entry:
                del entry[key]
                changed = True
    elif "reviewed_revision" not in updates and entry.get("reviewed_revision", 1) != 1:
        del entry["reviewed_revision"]
        changed = True
    return changed


def _newline(path: Path) -> str:
    return "\n" if path.read_text(encoding="utf-8").endswith("\n") else ""


def export_content(db: Session, root: Path, *, write: bool = True) -> ExportReport:
    report = ExportReport()
    for path in sorted(root.glob("*/unit-*.json")):
        unit = read_json(path)
        changed_file = False
        for lesson in unit["lessons"]:
            for entry in lesson["items"]:
                row = db.get(Item, entry["id"])
                if row is None:
                    continue
                updates = _trust_fields(row.trust, row.reviewed_by, row.revision)
                if content_hash(entry, ITEM_CONTENT_FIELDS) != row.content_hash:
                    updates |= {"prompt": row.prompt, "answer": row.answer}
                    if row.explanation is not None:
                        updates["explanation"] = row.explanation
                    report.corrected.append(row.id)
                if _apply(entry, updates):
                    report.items.append(row.id)
                    changed_file = True
        if changed_file:
            report.files.append(str(path.relative_to(root)))
            if write:
                end = _newline(path)
                path.write_text(
                    json.dumps(unit, ensure_ascii=False, indent=2) + end, encoding="utf-8"
                )

    lexicon = root / "lexicon"
    paths = {p.stem: p for p in sorted(lexicon.glob("*.jsonl"))}
    in_json = {entry["id"] for path in paths.values() for entry in read_jsonl(path)}
    suggested: dict[str, list[Lexeme]] = {}
    for new in db.scalars(
        select(Lexeme)
        .where(Lexeme.suggested_by.is_not(None), Lexeme.trust != TrustStatus.rejected)
        .order_by(Lexeme.created_at, Lexeme.id)
    ):
        if new.id not in in_json:
            suggested.setdefault(new.lang, []).append(new)
    for lang in sorted(set(paths) | set(suggested)):
        path = paths.get(lang, lexicon / f"{lang}.jsonl")
        rows = list(read_jsonl(path)) if path.exists() else []
        changed_file = False
        for entry in rows:
            lexeme = db.get(Lexeme, entry["id"])
            if lexeme is None:
                continue
            updated = False
            if content_hash(entry, LEXEME_CONTENT_FIELDS) != lexeme.content_hash and any(
                entry.get(k) != v for k, v in _lexeme_text(lexeme).items()
            ):
                # A reviewer corrected the word in the app (database revision ahead of JSON).
                _apply_lexeme_text(entry, lexeme)
                report.lexemes_corrected.append(lexeme.id)
                updated = True
            if _apply(entry, _trust_fields(lexeme.trust, lexeme.reviewed_by, lexeme.revision)):
                updated = True
            if updated:
                report.lexemes.append(lexeme.id)
                changed_file = True
        for word in suggested.get(lang, []):
            rows.append(_new_entry(word))
            report.lexemes_added.append(word.id)
            changed_file = True
        if changed_file:
            report.files.append(str(path.relative_to(root)))
            if write:
                end = _newline(path) if path.exists() else "\n"
                path.parent.mkdir(parents=True, exist_ok=True)
                text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + end
                path.write_text(text, encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka.content.export", description=__doc__)
    parser.add_argument("content_dir", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="report what would change")
    args = parser.parse_args(argv)
    if not (args.content_dir / "languages.json").is_file():
        print(f"error: {args.content_dir} is not a content directory", file=sys.stderr)
        return 1
    with Session(get_engine()) as db:
        report = export_content(db, args.content_dir, write=not args.dry_run)
    print(report.summary() + (" (dry run)" if args.dry_run else ""))
    for name in report.files:
        print(f"  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
