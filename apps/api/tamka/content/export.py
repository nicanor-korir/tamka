"""Write reviewer decisions back to content/ (docs/07 → Review workflow, step 4).

    uv run python -m tamka.content.export ../../content [--dry-run]

content/ is the source of truth, but reviewers decide in the app. This updates, per item and
lexeme already in the JSON:
- `trust`, `reviewed_by` and `reviewed_revision` (so the loader sees a *signed* entry), and
- for items a reviewer corrected (database revision ahead of the JSON), `prompt`, `answer` and
  `explanation`.
Afterwards loading the same directory changes nothing. Formatting is kept: unit files are
written with 2-space indent, lexicon files one JSON object per line. Nothing is added or removed,
and every other field (an item's `provenance`, `notes`, …) is written back as it was in the JSON.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from tamka.content.load import ITEM_CONTENT_FIELDS, content_hash, read_json, read_jsonl
from tamka.core.db import get_engine
from tamka.models import Item, Lexeme, TrustStatus


@dataclass
class ExportReport:
    items: list[str] = field(default_factory=list)
    corrected: list[str] = field(default_factory=list)
    lexemes: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"items updated: {len(self.items)} (corrected text: {len(self.corrected)}); "
            f"lexemes updated: {len(self.lexemes)}; files written: {len(self.files)}"
        )


def _trust_fields(trust: TrustStatus, reviewed_by: list[str], revision: int) -> dict[str, Any]:
    out: dict[str, Any] = {"trust": trust.value}
    if trust is TrustStatus.verified and reviewed_by:
        out["reviewed_by"] = list(reviewed_by)
        if revision != 1:  # 1 is the loader's default; don't add noise to every entry
            out["reviewed_revision"] = revision
    return out


def _apply(entry: dict[str, Any], updates: dict[str, Any]) -> bool:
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

    for path in sorted((root / "lexicon").glob("*.jsonl")):
        rows = list(read_jsonl(path))
        changed_file = False
        for entry in rows:
            lexeme = db.get(Lexeme, entry["id"])
            if lexeme is None:
                continue
            if _apply(entry, _trust_fields(lexeme.trust, lexeme.reviewed_by, lexeme.revision)):
                report.lexemes.append(lexeme.id)
                changed_file = True
        if changed_file:
            report.files.append(str(path.relative_to(root)))
            if write:
                end = _newline(path)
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
