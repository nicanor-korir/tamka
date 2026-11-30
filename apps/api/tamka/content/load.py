"""Content loader (M1-02): upsert languages, units, lessons, lexemes and items from `content/`.

    uv run python -m tamka.content.load ../../content [--only-verified] [--dry-run]

Rules (see docs/07-CONTENT-GUIDE.md → Loading):

- Idempotent: rows are only written when something differs, so a second run reports 0 changes.
- Every string is NFC-normalised before comparison and storage; `text_folded` = fold(text).
- Change detection uses `content_hash` over the authored fields. A content change bumps
  `revision` (snapshotted in `item_revisions` / `lexeme_revisions`) and resets trust to
  `pending_review` unless the JSON entry is *signed* for the new revision: non-empty
  `reviewed_by` and `reviewed_revision` (default 1) equal to that revision (or, as a list,
  containing it: the same signed text at revision 1 in a fresh database, 2 where the old text was).
- When content is unchanged, the database's trust (set by reviewers in the app) is kept. A signed
  `verified` or a `rejected` in JSON is applied; an unsigned JSON status never downgrades it.
- Nothing is deleted. Rows missing from JSON are reported as stale.
- JSON equal to an *older* revision (a reviewer corrected the item or lexeme in the app since) is
  reported as `behind` and the database version is kept; export to update the JSON.
- A word decision from the owner verification file (`verification.via` = `content/verify/…`,
  written by `tamka_ml.units verify`) never overturns a decision made in /reviewer (R-10): if the
  database has the word verified by reviewers in the app (`user:` signatures) or rejected by a
  reviewer's reject, the database's trust and signatures are kept (reported as `kept_in_app` when
  the file says otherwise). docs/07 → Owner verification file → Precedence.
- Every pending item and lexeme has an open review task (lexemes: kind `lexeme`, M7-07);
  a signed `verified` or a `rejected` in JSON resolves it.
- `--only-verified` (production, docs/13): items that don't resolve to `verified` are skipped, so
  production never stores unreviewed items. An item it already serves that the JSON now marks
  `rejected` is set to `rejected` (no longer served; reported as "withdrawn"). An edit still waiting
  for review leaves the last verified text in place until the edit is signed. Words load at every
  trust level (items need them; learners still see verified words only), but no review task is
  opened for them: production has no review queue.
- An item's `provenance` (where it came from, e.g. `{source: "gen", …}` from the generation CLI)
  is stored in `items.provenance` but is not part of the content hash: changing it never bumps
  the revision or resets trust (it describes the text; it isn't the text). The same holds for a
  lexeme's `provenance` (P3: AI candidate words, `{source: "ai-candidate", …}`) in
  `lexemes.provenance`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from tamka.core.db import get_engine
from tamka.models import (
    DecisionKind,
    ExerciseType,
    Item,
    ItemLexeme,
    ItemRevision,
    Language,
    Lesson,
    Lexeme,
    LexemeRevision,
    ReviewDecision,
    ReviewTask,
    TrustStatus,
    Unit,
)
from tamka.text import fold, nfc_deep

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
ITEM_CONTENT_FIELDS = ("type", "prompt", "answer", "explanation", "lexemes")


class ContentError(Exception):
    """The content tree can't be loaded (e.g. an item references an unknown lexeme)."""


@dataclass
class Counts:
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0

    @property
    def changed(self) -> int:
        return self.inserted + self.updated


@dataclass
class LoadReport:
    counts: dict[str, Counts] = field(
        default_factory=lambda: {
            k: Counts() for k in ("languages", "units", "lessons", "lexemes", "items")
        }
    )
    revisions_bumped: list[str] = field(default_factory=list)
    reset_to_pending: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)
    # The owner verification file says otherwise, but reviewers decided the word in the app (R-10).
    kept_in_app: list[str] = field(default_factory=list)
    behind: list[str] = field(default_factory=list)  # JSON older than a reviewer correction
    tasks_opened: list[str] = field(default_factory=list)
    tasks_resolved: list[str] = field(default_factory=list)
    # --only-verified: items it served before that the JSON now rejects (no longer served).
    withdrawn: list[str] = field(default_factory=list)

    @property
    def changed(self) -> int:
        return sum(c.changed for c in self.counts.values())

    def summary(self) -> str:
        parts = [
            f"{name}: +{c.inserted} ~{c.updated} ={c.unchanged}"
            + (f" skipped {c.skipped}" if c.skipped else "")
            for name, c in self.counts.items()
        ]
        lines = ["; ".join(parts)]
        if self.revisions_bumped:
            lines.append(f"new revisions: {', '.join(self.revisions_bumped)}")
        if self.reset_to_pending:
            lines.append(f"reset to pending_review: {', '.join(self.reset_to_pending)}")
        if self.stale:
            lines.append(f"stale (in DB, not in content/): {', '.join(self.stale)}")
        if self.kept_in_app:
            lines.append(
                "kept the decision made in /reviewer (the verification file says otherwise): "
                + ", ".join(self.kept_in_app)
            )
        if self.behind:
            lines.append(
                "kept the database version (a reviewer corrected it; export to update JSON): "
                + ", ".join(self.behind)
            )
        if self.tasks_opened:
            lines.append(f"review tasks opened: {len(self.tasks_opened)}")
        if self.tasks_resolved:
            lines.append(f"review tasks resolved: {', '.join(self.tasks_resolved)}")
        if self.withdrawn:
            lines.append(f"rejected, no longer served: {', '.join(self.withdrawn)}")
        return "\n".join(lines)


# ───────────── helpers ─────────────


def content_hash(entry: dict[str, Any], fields: Sequence[str]) -> str:
    payload = {f: entry.get(f) for f in fields}
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def signed_revisions(entry: dict[str, Any]) -> set[int]:
    """The revisions `reviewed_revision` signs: one number (default 1) or a list of numbers. A list
    signs the same text at whichever revision it lands in a database: e.g. `[1, 2]` for an owner's
    edit of verified text, which is revision 2 where the old text was loaded (staging) and revision
    1 in a database loaded from scratch (CI, a new production). docs/07 → Signatures."""
    value = entry.get("reviewed_revision", 1)
    return {int(v) for v in value} if isinstance(value, list) else {int(value)}


def is_signed(entry: dict[str, Any], revision: int) -> bool:
    return bool(entry.get("reviewed_by")) and revision in signed_revisions(entry)


def needs_audio(item: dict[str, Any]) -> bool:
    prompt = item.get("prompt") or {}
    return bool(prompt.get("audio")) or item.get("type") == ExerciseType.listen_type.value


def resolve_trust(
    entry: dict[str, Any],
    *,
    revision: int,
    content_changed: bool,
    current: TrustStatus | None,
) -> TrustStatus:
    """Apply the trust rules in the module docstring."""
    wanted = TrustStatus(entry.get("trust", TrustStatus.pending_review.value))
    signed = is_signed(entry, revision)
    if current is None or content_changed:
        if wanted is TrustStatus.verified and not signed:
            return TrustStatus.pending_review
        return wanted
    if (wanted is TrustStatus.verified and signed) or wanted is TrustStatus.rejected:
        return wanted
    return current


def _set_if_different(row: Any, values: dict[str, Any]) -> bool:
    changed = False
    for key, value in values.items():
        if getattr(row, key) != value:
            setattr(row, key, value)
            changed = True
    if changed and hasattr(row, "updated_at"):
        row.updated_at = func.now()
    return changed


def _date(value: Any) -> date | None:
    return date.fromisoformat(value) if isinstance(value, str) else value


def read_json(path: Path) -> Any:
    return nfc_deep(json.loads(path.read_text(encoding="utf-8")))


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            yield nfc_deep(json.loads(line))


# ───────────── loaders per entity ─────────────


def _load_languages(session: Session, root: Path, report: LoadReport) -> None:
    counts = report.counts["languages"]
    for entry in read_json(root / "languages.json"):
        values = {
            "name": entry["name"],
            "status": entry.get("status", "core"),
            "color_token": entry["color_token"],
        }
        row = session.get(Language, entry["code"])
        if row is None:
            session.add(Language(code=entry["code"], **values))
            counts.inserted += 1
        elif _set_if_different(row, values):
            counts.updated += 1
        else:
            counts.unchanged += 1


def lexeme_entry(row: Lexeme) -> dict[str, Any]:
    """The authored fields of a lexeme row as a content/ entry (dates as ISO strings), so
    `content_hash(lexeme_entry(row), LEXEME_CONTENT_FIELDS)` matches the exported JSON line."""
    return {
        "text": row.text,
        "gloss_en": row.gloss_en,
        "gloss_sw": row.gloss_sw,
        "pos": row.pos,
        "dialect": row.dialect,
        "register": row.register,
        "first_seen": row.first_seen.isoformat() if row.first_seen else None,
        "last_seen": row.last_seen.isoformat() if row.last_seen else None,
    }


def snapshot_lexeme(session: Session, row: Lexeme) -> None:
    """Record the lexeme's current revision in `lexeme_revisions` (once per revision)."""
    if session.get(LexemeRevision, (row.id, row.revision)) is not None:
        return
    session.add(
        LexemeRevision(
            lexeme_id=row.id,
            revision=row.revision,
            text=row.text,
            gloss_en=row.gloss_en,
            gloss_sw=row.gloss_sw,
            pos=row.pos,
            dialect=row.dialect,
            register=row.register,
            notes=row.notes,
            content_hash=row.content_hash,
        )
    )


def _lexeme_matches_older_revision(
    session: Session, lexeme_id: str, current: int, digest: str
) -> bool:
    return (
        session.scalar(
            select(LexemeRevision.revision).where(
                LexemeRevision.lexeme_id == lexeme_id,
                LexemeRevision.revision < current,
                LexemeRevision.content_hash == digest,
            )
        )
        is not None
    )


def _load_lexemes(
    session: Session, root: Path, report: LoadReport, *, review_tasks: bool = True
) -> set[str]:
    counts = report.counts["lexemes"]
    seen: set[str] = set()
    for path in sorted((root / "lexicon").glob("*.jsonl")):
        for entry in read_jsonl(path):
            lid = entry["id"]
            seen.add(lid)
            digest = content_hash(entry, LEXEME_CONTENT_FIELDS)
            row = session.get(Lexeme, lid)
            changed = row is not None and row.content_hash != digest
            if (
                row is not None
                and changed
                and _lexeme_matches_older_revision(session, lid, row.revision, digest)
            ):
                # A reviewer corrected the word in the app (M7-07); this JSON is the older text.
                report.behind.append(lid)
                counts.unchanged += 1
                _sync_lexeme_task(session, row, report, open_new=review_tasks)
                continue
            revision = 1 if row is None else row.revision + (1 if changed else 0)
            trust = resolve_trust(
                entry,
                revision=revision,
                content_changed=changed,
                current=None if row is None else row.trust,
            )
            reviewers = _reviewers(entry, revision, row.reviewed_by if row else None, changed)
            if row is not None and not changed and _decided_in_app_over_file(session, entry, row):
                if trust is not row.trust:
                    report.kept_in_app.append(lid)
                trust, reviewers = row.trust, list(row.reviewed_by)
            values: dict[str, Any] = {
                "lang": entry["lang"],
                "text": entry["text"],
                "text_folded": fold(entry["text"]),
                "gloss_en": entry["gloss_en"],
                "gloss_sw": entry.get("gloss_sw"),
                "pos": entry.get("pos"),
                "dialect": entry.get("dialect"),
                "register": entry.get("register", "neutral"),
                "notes": entry.get("notes"),
                "first_seen": _date(entry.get("first_seen")),
                "last_seen": _date(entry.get("last_seen")),
                "sources": list(entry.get("sources", [])),
                "provenance": dict(entry.get("provenance") or {}),
                "content_hash": digest,
                "revision": revision,
                "trust": trust,
                "reviewed_by": reviewers,
            }
            if row is None:
                row = Lexeme(id=lid, **values)
                session.add(row)
                counts.inserted += 1
            else:
                if changed:
                    report.revisions_bumped.append(f"{lid}@{revision}")
                    if trust is TrustStatus.pending_review and row.trust is not trust:
                        report.reset_to_pending.append(lid)
                if _set_if_different(row, values):
                    counts.updated += 1
                else:
                    counts.unchanged += 1
            session.flush()
            snapshot_lexeme(session, row)
            _sync_lexeme_task(session, row, report, open_new=review_tasks)
    return seen


VERIFY_FILE_VIA = "content/verify/"  # `verification.via` of the owner verification file


def _decided_in_app_over_file(session: Session, entry: dict[str, Any], row: Lexeme) -> bool:
    """The JSON entry carries a decision from the owner verification file, and reviewers already
    decided the word in /reviewer: verified it (a `user:` signature) or rejected it (a reject
    decision on the current revision). The app's decision wins (docs/07 → Precedence)."""
    stamp = entry.get("verification")
    if not isinstance(stamp, dict) or not str(stamp.get("via", "")).startswith(VERIFY_FILE_VIA):
        return False
    if row.trust is TrustStatus.verified:
        return any(tag.startswith("user:") for tag in row.reviewed_by)
    if row.trust is TrustStatus.rejected:
        rejected = session.scalar(
            select(ReviewDecision.id)
            .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
            .where(
                ReviewTask.lexeme_id == row.id,
                ReviewDecision.decision == DecisionKind.reject,
                ReviewDecision.item_revision == row.revision,
            )
            .limit(1)
        )
        return rejected is not None
    return False


def _sync_lexeme_task(
    session: Session, row: Lexeme, report: LoadReport, *, open_new: bool = True
) -> None:
    """Unreviewed lexemes get an open `lexeme` review task (M7-07); verified or rejected ones
    close it. `open_new=False` (--only-verified, production): no new tasks, since production has
    no review queue (reviewers work on staging; their decisions reach it through git)."""
    from tamka.trust.lexemes import ensure_lexeme_task, open_lexeme_task
    from tamka.trust.service import resolve_task

    task = open_lexeme_task(session, row.id)
    if row.trust in (TrustStatus.pending_review, TrustStatus.ai_generated):
        if task is None and open_new:
            ensure_lexeme_task(session, row)
            report.tasks_opened.append(row.id)
    elif task is not None:
        resolve_task(session, task, "removed" if row.trust is TrustStatus.rejected else "kept")
        report.tasks_resolved.append(row.id)


def _reviewers(
    entry: dict[str, Any], revision: int, current: list[str] | None, content_changed: bool
) -> list[str]:
    """Signed entries carry their reviewers. Unsigned: keep the DB's reviewers while the content is
    unchanged; clear them on a content change (they signed the previous revision)."""
    if is_signed(entry, revision):
        return list(entry["reviewed_by"])
    if current is None or content_changed:
        return []
    return list(current)


def _load_units(
    session: Session, root: Path, report: LoadReport, only_verified: bool
) -> tuple[set[str], set[str], set[str]]:
    units_seen: set[str] = set()
    lessons_seen: set[str] = set()
    items_seen: set[str] = set()
    for path in sorted(root.glob("*/unit-*.json")):
        unit = read_json(path)
        units_seen.add(unit["id"])
        _upsert(
            session,
            Unit,
            unit["id"],
            {
                "lang": unit["lang"],
                "position": unit["position"],
                "title": unit["title"],
                "subtitle": unit.get("subtitle"),
                "guidebook_md": unit.get("guidebook_md"),
            },
            report.counts["units"],
        )
        for lesson in unit["lessons"]:
            lessons_seen.add(lesson["id"])
            _upsert(
                session,
                Lesson,
                lesson["id"],
                {
                    "unit_id": unit["id"],
                    "position": lesson["position"],
                    "title": lesson["title"],
                    "est_minutes": lesson.get("est_minutes", 5),
                },
                report.counts["lessons"],
            )
            session.flush()
            items = lesson["items"]
            _park_positions(session, lesson["id"], items)
            for position, entry in enumerate(items, start=1):
                items_seen.add(entry["id"])
                _load_item(session, lesson["id"], position, entry, report, only_verified)
    return units_seen, lessons_seen, items_seen


def _upsert(session: Session, model: Any, pk: str, values: dict[str, Any], counts: Counts) -> None:
    row = session.get(model, pk)
    if row is None:
        session.add(model(id=pk, **values))
        counts.inserted += 1
    elif _set_if_different(row, values):
        counts.updated += 1
    else:
        counts.unchanged += 1


def _park_positions(session: Session, lesson_id: str, items: list[dict[str, Any]]) -> None:
    """If items were reordered, move existing positions out of the way first, so the
    UNIQUE (lesson_id, position) constraint can't trip half-way through the update."""
    wanted = {entry["id"]: pos for pos, entry in enumerate(items, start=1)}
    current = {
        row.id: row.position
        for row in session.execute(
            select(Item.id, Item.position).where(Item.lesson_id == lesson_id)
        )
    }
    if any(wanted.get(iid) not in (None, pos) for iid, pos in current.items()):
        session.execute(
            update(Item)
            .where(Item.lesson_id == lesson_id, Item.id.in_(list(wanted)))
            .values(position=-Item.position)
            .execution_options(synchronize_session="fetch")
        )
        session.flush()


def _load_item(
    session: Session,
    lesson_id: str,
    position: int,
    entry: dict[str, Any],
    report: LoadReport,
    only_verified: bool,
) -> None:
    counts = report.counts["items"]
    iid = entry["id"]
    row = session.get(Item, iid)
    digest = content_hash(entry, ITEM_CONTENT_FIELDS)
    changed = row is not None and row.content_hash != digest
    if row is not None and changed and _matches_older_revision(session, iid, row.revision, digest):
        # A reviewer corrected the item in the app; this JSON is the pre-correction text.
        # Keep the database version instead of reverting the correction (export the DB).
        report.behind.append(iid)
        counts.unchanged += 1
        return
    revision = 1 if row is None else row.revision + (1 if changed else 0)
    trust = resolve_trust(
        entry,
        revision=revision,
        content_changed=changed,
        current=None if row is None else row.trust,
    )
    if only_verified and trust is not TrustStatus.verified:
        counts.skipped += 1
        if row is not None and row.trust is TrustStatus.verified and trust is TrustStatus.rejected:
            # Production: reviewers rejected an item it already serves. Stop serving it. (An edit
            # that still waits for review keeps the last verified text served until it's signed.)
            _set_if_different(row, {"trust": trust})
            report.withdrawn.append(iid)
        return
    lexeme_ids = list(entry["lexemes"])
    missing = [lx for lx in lexeme_ids if session.get(Lexeme, lx) is None]
    if missing:
        raise ContentError(f"{iid} references unknown lexeme(s): {', '.join(missing)}")

    if not needs_audio(entry):
        audio_status = "not_needed"
    elif row is not None and not changed and row.audio_status == "ready":
        audio_status = "ready"
    else:
        audio_status = "missing"

    values: dict[str, Any] = {
        "lesson_id": lesson_id,
        "position": position,
        "type": ExerciseType(entry["type"]),
        "prompt": entry["prompt"],
        "answer": entry["answer"],
        "explanation": entry.get("explanation"),
        "notes": entry.get("notes"),
        "content_hash": digest,
        "revision": revision,
        "trust": trust,
        "reviewed_by": _reviewers(entry, revision, row.reviewed_by if row else None, changed),
        "audio_status": audio_status,
        "provenance": dict(entry.get("provenance") or {}),
    }
    if row is None:
        session.add(Item(id=iid, **values))
        counts.inserted += 1
    else:
        if changed:
            report.revisions_bumped.append(f"{iid}@{revision}")
            if trust is TrustStatus.pending_review and row.trust is not trust:
                report.reset_to_pending.append(iid)
        if _set_if_different(row, values):
            counts.updated += 1
        else:
            counts.unchanged += 1
    session.flush()
    if row is None or changed:
        session.add(
            ItemRevision(
                item_id=iid,
                revision=revision,
                type=values["type"],
                prompt=entry["prompt"],
                answer=entry["answer"],
                explanation=entry.get("explanation"),
                lexeme_ids=lexeme_ids,
                content_hash=digest,
            )
        )
    _sync_item_lexemes(session, iid, lexeme_ids)
    _sync_review_task(session, iid, report)


def _matches_older_revision(session: Session, item_id: str, current: int, digest: str) -> bool:
    return (
        session.scalar(
            select(ItemRevision.revision).where(
                ItemRevision.item_id == item_id,
                ItemRevision.revision < current,
                ItemRevision.content_hash == digest,
            )
        )
        is not None
    )


def _sync_review_task(session: Session, item_id: str, report: LoadReport) -> None:
    """Unreviewed items get an open review task (M5-03); verified or rejected ones close it."""
    from tamka.models import TaskKind
    from tamka.trust.service import ensure_task, open_task, resolve_task

    item = session.get(Item, item_id)
    if item is None:
        return
    task = open_task(session, item_id)
    if item.trust in (TrustStatus.pending_review, TrustStatus.ai_generated):
        if task is None:
            kind = TaskKind.revision if item.revision > 1 else TaskKind.new_content
            ensure_task(session, item, kind)
            report.tasks_opened.append(item_id)
    elif task is not None:
        resolve_task(session, task, "removed" if item.trust is TrustStatus.rejected else "kept")
        report.tasks_resolved.append(item_id)


def _sync_item_lexemes(session: Session, item_id: str, lexeme_ids: list[str]) -> None:
    current = set(
        session.scalars(select(ItemLexeme.lexeme_id).where(ItemLexeme.item_id == item_id))
    )
    wanted = set(lexeme_ids)
    for lx in wanted - current:
        session.add(ItemLexeme(item_id=item_id, lexeme_id=lx))
    for lx in current - wanted:
        obj = session.get(ItemLexeme, (item_id, lx))
        if obj is not None:
            session.delete(obj)


def _stale(session: Session, pk: Any, seen: set[str], kind: str) -> list[str]:
    return [f"{kind} {x}" for x in session.scalars(select(pk)) if x not in seen]


# ───────────── entrypoint ─────────────


def load_content(session: Session, root: Path, *, only_verified: bool = False) -> LoadReport:
    """Load the content tree at `root` into the database. The caller commits (or rolls back)."""
    root = root.resolve()
    if not (root / "languages.json").is_file():
        raise ContentError(f"{root} is not a content directory (no languages.json)")
    report = LoadReport()
    _load_languages(session, root, report)
    session.flush()
    lexemes_seen = _load_lexemes(session, root, report, review_tasks=not only_verified)
    session.flush()
    units_seen, lessons_seen, items_seen = _load_units(session, root, report, only_verified)
    session.flush()
    if not only_verified:
        report.stale += _stale(session, Unit.id, units_seen, "unit")
        report.stale += _stale(session, Lesson.id, lessons_seen, "lesson")
        report.stale += _stale(session, Item.id, items_seen, "item")
    report.stale += _stale(session, Lexeme.id, lexemes_seen, "lexeme")
    # Audio status from the clips that are really servable (P2: native or approved synthetic,
    # current, an item's own or its word's).
    from tamka.voice.clips import refresh_all

    refresh_all(session)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka.content.load", description=__doc__)
    parser.add_argument("content_dir", type=Path)
    parser.add_argument(
        "--only-verified", action="store_true", help="production: skip non-verified items"
    )
    parser.add_argument("--dry-run", action="store_true", help="report changes, then roll back")
    args = parser.parse_args(argv)
    with Session(get_engine()) as session:
        try:
            report = load_content(session, args.content_dir, only_verified=args.only_verified)
        except ContentError as exc:
            session.rollback()
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.dry_run:
            session.rollback()
        else:
            session.commit()
    print(report.summary())
    print(f"{report.changed} rows changed" + (" (dry run, rolled back)" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
