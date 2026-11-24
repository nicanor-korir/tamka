"""Lexeme review in the reviewer desk (M7-07): decisions on words, and "Suggest a word".

docs/05-API.md → Trust loop → Lexeme tasks. The rules are the item rules (tamka.trust.service):

- approve: approvals for the lexeme's current revision reach the required count (2, or 1 when
  the lexeme lists `owner` among its sources) with no rejects → `verified`; a lead reviewer for
  the language counts as two. An AI candidate word whose `provenance` says `needs_lead` (P3:
  Nandi candidates) also needs one of those approvals to come from a lead for the language, as a
  generated item does.
- edit: a correction to text / gloss_en / pos / dialect / register / notes becomes a new
  revision (snapshotted in `lexeme_revisions`), trust back to `pending_review`, and a new
  `lexeme` task on which the editor's approval counts as one.
- reject: `rejected` (never shown to learners); the task resolves.
- skip: nothing changes.

A word suggested in the app (`new_lexeme` task) is not decided by the reviewer who suggested it:
their approval would be a self-review, so someone else must check it (`403 own_suggestion`). The
exception is a lead reviewer for the word's language (owner decision 2026-11-23): a lead may decide
their own suggestion, and their approval counts like any lead approval (it verifies the word).
A correction that changes a word's spelling sends the verified items that use it back to review
(`resend_items_for_word`, owner decision 2026-11-23).
Items practising a word that isn't verified are not served (tamka.lessons.service.servable_item).
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.content.load import LEXEME_CONTENT_FIELDS, content_hash, lexeme_entry, snapshot_lexeme
from tamka.models import (
    DecisionKind,
    Item,
    ItemLexeme,
    Lexeme,
    Report,
    ReviewDecision,
    ReviewTask,
    TaskKind,
    TrustStatus,
)
from tamka.text import fold, nfc
from tamka.trust.service import (
    DecisionError,
    DecisionResult,
    approvals,
    item_lang,
    lead_reviewers,
    open_task,
    resolve_task,
)
from tamka.voice.clips import refresh_word_items

# content/schema/lexicon.schema.json
POS = ("phrase", "noun", "verb", "adjective", "number", "pronoun", "interjection", "other")
REGISTERS = ("neutral", "informal", "vulgar")
CORRECTABLE = ("text", "gloss_en", "pos", "dialect", "register", "notes")
SUGGESTION_SOURCE = "contributor"  # a person wrote it (tamka.trust.provenance → person)
DIALECT_REQUIRED = frozenset({"kln-nandi"})  # schema: every Kalenjin entry names its dialect
TEXT_MAX, GLOSS_MAX, NOTES_MAX, DIALECT_MAX, SLUG_MAX = 80, 200, 500, 32, 40


class DuplicateLexeme(DecisionError):
    def __init__(self, existing_id: str) -> None:
        super().__init__(
            409, "duplicate_lexeme", f"That word is already in the lexicon as {existing_id}."
        )
        self.existing_id = existing_id


# ───────────── lookups ─────────────


def required_lexeme_approvals(lexeme: Lexeme) -> int:
    """Owner-seeded words (sources include `owner`) need one approval, others two."""
    return 1 if "owner" in lexeme.sources else 2


def open_lexeme_task(db: Session, lexeme_id: str, *, lock: bool = False) -> ReviewTask | None:
    stmt = select(ReviewTask).where(ReviewTask.lexeme_id == lexeme_id, ReviewTask.status == "open")
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def ensure_lexeme_task(
    db: Session, lexeme: Lexeme, kind: TaskKind = TaskKind.lexeme, priority: int = 0
) -> ReviewTask:
    """The lexeme's open task, created if needed."""
    task = open_lexeme_task(db, lexeme.id, lock=True)
    if task is None:
        task = ReviewTask(kind=kind, lexeme_id=lexeme.id, lang=lexeme.lang, priority=priority)
        db.add(task)
        db.flush()
    elif priority > task.priority:
        task.priority = priority
    return task


def _same_word(a: str, b: str) -> bool:
    """Same word: NFC, case- and space-insensitive. Diacritics count (ĩ ≠ i: rule 3), so
    `Nĩ wega` and `Ni wega` are different suggestions."""
    return " ".join(nfc(a).casefold().split()) == " ".join(nfc(b).casefold().split())


def find_duplicate(db: Session, lang: str, text: str) -> str | None:
    """A non-rejected lexeme in `lang` with the same text (see `_same_word`)."""
    candidates = db.execute(
        select(Lexeme.id, Lexeme.text)
        .where(
            Lexeme.lang == lang,
            Lexeme.text_folded == fold(text),
            Lexeme.trust != TrustStatus.rejected,
        )
        .order_by(Lexeme.id)
    ).all()
    return next((lid for lid, existing in candidates if _same_word(existing, text)), None)


def lexeme_slug(text: str) -> str:
    """ASCII snake_case of the text (docs/04 → ids): `Nĩ wega` → `ni_wega`."""
    slug = re.sub(r"[^a-z0-9]+", "_", fold(text)).strip("_")[:SLUG_MAX].strip("_")
    return slug or "word"


def new_lexeme_id(db: Session, lang: str, text: str) -> str:
    """`{lang}.{slug}`; a taken id gets `_2`, `_3`, …"""
    base = f"{lang}.{lexeme_slug(text)}"
    candidate, n = base, 1
    while db.get(Lexeme, candidate) is not None:
        n += 1
        candidate = f"{base}_{n}"
    return candidate


# ───────────── validation ─────────────


def _clean(value: Any, field: str, limit: int, *, required: bool) -> str | None:
    if value is None:
        if required:
            raise DecisionError(400, "invalid_correction", f"{field} can't be empty.")
        return None
    if not isinstance(value, str):
        raise DecisionError(400, "invalid_correction", f"{field} must be text.")
    cleaned = " ".join(nfc(value).split())
    if not cleaned:
        if required:
            raise DecisionError(400, "invalid_correction", f"{field} can't be empty.")
        return None
    if len(cleaned) > limit:
        raise DecisionError(
            400, "invalid_correction", f"{field} is too long (max {limit} characters)."
        )
    return cleaned


def clean_fields(raw: dict[str, Any], lang: str, *, partial: bool) -> dict[str, Any]:
    """NFC-normalise and validate lexeme fields. `partial`: only the keys given (a correction)."""
    out: dict[str, Any] = {}
    if not partial or "text" in raw:
        out["text"] = _clean(raw.get("text"), "text", TEXT_MAX, required=True)
    if not partial or "gloss_en" in raw:
        out["gloss_en"] = _clean(raw.get("gloss_en"), "gloss_en", GLOSS_MAX, required=True)
    if not partial or "pos" in raw:
        pos = _clean(raw.get("pos"), "pos", 32, required=False)
        if pos is not None and pos not in POS:
            raise DecisionError(400, "invalid_correction", f"pos must be one of {list(POS)}.")
        out["pos"] = pos
    if not partial or "dialect" in raw:
        dialect = _clean(raw.get("dialect"), "dialect", DIALECT_MAX, required=False)
        if dialect is None and lang in DIALECT_REQUIRED:
            raise DecisionError(400, "invalid_correction", f"A {lang} word needs a dialect.")
        out["dialect"] = dialect
    if not partial or "register" in raw:
        register = _clean(raw.get("register"), "register", 16, required=False) or "neutral"
        if register not in REGISTERS:
            raise DecisionError(
                400, "invalid_correction", f"register must be one of {list(REGISTERS)}."
            )
        out["register"] = register
    if not partial or "notes" in raw:
        out["notes"] = _clean(raw.get("notes"), "notes", NOTES_MAX, required=False)
    return out


# ───────────── decisions ─────────────


def _tag(reviewer_id: uuid.UUID) -> str:
    return f"user:{reviewer_id}"


def decide_lexeme(
    db: Session,
    task: ReviewTask,
    reviewer_id: uuid.UUID,
    decision: DecisionKind,
    dialect: str | None,
    reasons: list[str],
    correction: dict[str, Any] | None,
) -> DecisionResult:
    """One reviewer decision on a lexeme task (the caller checks role and language, commits)."""
    assert task.lexeme_id is not None
    lexeme = db.get(Lexeme, task.lexeme_id, with_for_update=True)
    if lexeme is None:
        raise DecisionError(404, "lexeme_not_found", "The task's word no longer exists.")
    if lexeme.suggested_by == reviewer_id and reviewer_id not in lead_reviewers(db, task.lang):
        raise DecisionError(
            403, "own_suggestion", "You suggested this word, so another reviewer checks it."
        )
    mine = db.scalar(
        select(ReviewDecision.id).where(
            ReviewDecision.task_id == task.id, ReviewDecision.reviewer_id == reviewer_id
        )
    )
    if mine is not None:
        raise DecisionError(409, "already_decided", "You've already decided this task.")

    needed = required_lexeme_approvals(lexeme)
    db.add(
        ReviewDecision(
            task_id=task.id,
            reviewer_id=reviewer_id,
            decision=decision,
            dialect=dialect,
            correction=correction,
            reasons=reasons,
            item_revision=lexeme.revision,
        )
    )
    db.flush()

    if decision is DecisionKind.skip:
        got, _ = approvals(db, task, lexeme.revision)
        return DecisionResult(task.status, lexeme.trust, lexeme.revision, got, needed)

    if decision is DecisionKind.reject:
        lexeme.trust = TrustStatus.rejected
        lexeme.reviewed_by = []
        resolve_task(db, task, "removed")
        return DecisionResult(task.status, lexeme.trust, lexeme.revision, 0, needed)

    if decision is DecisionKind.edit:
        if not correction:
            raise DecisionError(400, "invalid_correction", "An edit needs a correction.")
        old_text = lexeme.text
        revise_lexeme(db, lexeme, correction)
        if lexeme.text != old_text:
            resend_items_for_word(db, lexeme, old_text, reviewer_id)
        resolve_task(db, task, "corrected")
        new_task = ReviewTask(
            kind=TaskKind.lexeme, lexeme_id=lexeme.id, lang=task.lang, priority=task.priority
        )
        db.add(new_task)
        db.flush()
        db.add(
            ReviewDecision(
                task_id=new_task.id,
                reviewer_id=reviewer_id,
                decision=DecisionKind.approve,
                dialect=dialect,
                reasons=[],
                item_revision=lexeme.revision,
            )
        )
        db.flush()
        _verify_if_enough(db, new_task, lexeme, needed)
        got, _ = approvals(db, new_task, lexeme.revision)
        return DecisionResult(
            new_task.status, lexeme.trust, lexeme.revision, got, needed, new_task_id=new_task.id
        )

    _verify_if_enough(db, task, lexeme, needed)
    got, _ = approvals(db, task, lexeme.revision)
    return DecisionResult(task.status, lexeme.trust, lexeme.revision, got, needed)


def lexeme_needs_lead(lexeme: Lexeme) -> bool:
    """An AI candidate word only a lead reviewer can verify (P3: Nandi candidates)."""
    return bool((lexeme.provenance or {}).get("needs_lead"))


def _verify_if_enough(db: Session, task: ReviewTask, lexeme: Lexeme, needed: int) -> bool:
    got, rejects = approvals(db, task, lexeme.revision)
    if got < needed or rejects:
        return False
    reviewers = db.scalars(
        select(ReviewDecision.reviewer_id).where(
            ReviewDecision.task_id == task.id,
            ReviewDecision.item_revision == lexeme.revision,
            ReviewDecision.decision == DecisionKind.approve,
        )
    ).all()
    if lexeme_needs_lead(lexeme) and not set(reviewers) & lead_reviewers(db, task.lang):
        return False
    lexeme.trust = TrustStatus.verified
    lexeme.reviewed_by = [_tag(r) for r in reviewers]
    lexeme.updated_at = datetime.now(UTC)
    resolve_task(db, task, "kept")
    return True


def revise_lexeme(db: Session, lexeme: Lexeme, correction: dict[str, Any]) -> None:
    """A reviewer correction becomes a new revision (snapshotted; trust back to pending)."""
    unknown = set(correction) - set(CORRECTABLE)
    if unknown:
        raise DecisionError(400, "invalid_correction", f"Can't correct {sorted(unknown)}")
    fixed = clean_fields(correction, lexeme.lang, partial=True)
    content = {k: v for k, v in fixed.items() if k in LEXEME_CONTENT_FIELDS}
    if all(getattr(lexeme, k) == v for k, v in content.items()):
        raise DecisionError(
            400, "invalid_correction", "The correction doesn't change the word or its meaning."
        )
    for key, value in fixed.items():
        setattr(lexeme, key, value)
    lexeme.text_folded = fold(lexeme.text)
    lexeme.revision += 1
    lexeme.content_hash = content_hash(lexeme_entry(lexeme), LEXEME_CONTENT_FIELDS)
    lexeme.trust = TrustStatus.pending_review
    lexeme.reviewed_by = []
    lexeme.updated_at = datetime.now(UTC)
    db.flush()
    snapshot_lexeme(db, lexeme)
    # Word clips pinned to the old revision are stale now (P2): the items using them too.
    refresh_word_items(db, lexeme.id)


def spelling_reason(old_text: str, new_text: str) -> str:
    return f"word spelling changed: {old_text} → {new_text}"


def resend_items_for_word(
    db: Session, lexeme: Lexeme, old_text: str, editor_id: uuid.UUID
) -> list[str]:
    """A correction changed the word's spelling: every verified item that uses it goes back to
    `pending_review`, so a reviewer checks the item's text against the new spelling (owner
    decision 2026-11-23). Returns the item ids.

    Per item, through the usual task and decision records (nothing in the item's JSON changes):
    - a `revoke` decision by the editor, reason "word spelling changed: <old> → <new>", logged on
      a resolved task of the item: the item's open task if it had one the editor hasn't decided
      (approvals given there were for the old spelling, so that task is closed), else a new
      `revision` task that is resolved at once and only carries this record;
    - then one new open `revision` task (same priority; the closed task's unresolved learner
      reports move to it), so the item still has exactly one open task, nobody has decided it
      yet, and the editor may review the item too.
    """
    reason = spelling_reason(old_text, lexeme.text)
    items = db.scalars(
        select(Item)
        .join(ItemLexeme, ItemLexeme.item_id == Item.id)
        .where(ItemLexeme.lexeme_id == lexeme.id, Item.trust == TrustStatus.verified)
        .order_by(Item.id)
        .with_for_update(of=Item)
    ).all()
    now = datetime.now(UTC)
    for item in items:
        lang = item_lang(db, item.id)
        old = open_task(db, item.id, lock=True)
        priority = old.priority if old is not None else 0
        record = old
        if old is not None and db.scalar(
            select(ReviewDecision.id).where(
                ReviewDecision.task_id == old.id, ReviewDecision.reviewer_id == editor_id
            )
        ):
            record = None  # one decision per reviewer and task: log on a task of its own
        if record is None:
            record = ReviewTask(
                kind=TaskKind.revision,
                item_id=item.id,
                lang=lang,
                priority=priority,
                status="resolved",
                resolved_at=now,
            )
            db.add(record)
            db.flush()
        db.add(
            ReviewDecision(
                task_id=record.id,
                reviewer_id=editor_id,
                decision=DecisionKind.revoke,
                reasons=[reason],
                item_revision=item.revision,
            )
        )
        reports: list[Report] = []
        if old is not None:
            reports = list(
                db.scalars(
                    select(Report).where(Report.task_id == old.id, Report.resolved_at.is_(None))
                )
            )
            old.status, old.resolved_at = "resolved", now
        db.flush()  # the old task is closed before the new one opens (one open task per item)
        fresh = ReviewTask(kind=TaskKind.revision, item_id=item.id, lang=lang, priority=priority)
        db.add(fresh)
        db.flush()
        for report in reports:
            report.task_id = fresh.id
        item.trust = TrustStatus.pending_review
        item.reviewed_by = []
        item.updated_at = now
    db.flush()
    return [item.id for item in items]


# ───────────── suggest a word ─────────────


def suggest_lexeme(
    db: Session,
    reviewer_id: uuid.UUID,
    lang: str,
    fields: dict[str, Any],
    example: str | None = None,
) -> tuple[Lexeme, ReviewTask]:
    """A `pending_review` word with sources ["contributor"] and an open `new_lexeme` task.
    `fields`: text, gloss_en, pos?, dialect?, register?, notes?. 409 on a duplicate."""
    clean = clean_fields(fields, lang, partial=False)
    duplicate = find_duplicate(db, lang, clean["text"])
    if duplicate is not None:
        raise DuplicateLexeme(duplicate)
    example = _clean(example, "example", GLOSS_MAX, required=False)
    notes = "\n".join(
        part for part in (clean["notes"], f"Example: {example}" if example else None) if part
    )
    lexeme = Lexeme(
        id=new_lexeme_id(db, lang, clean["text"]),
        lang=lang,
        text=clean["text"],
        text_folded=fold(clean["text"]),
        gloss_en=clean["gloss_en"],
        pos=clean["pos"],
        dialect=clean["dialect"],
        register=clean["register"],
        notes=notes or None,
        trust=TrustStatus.pending_review,
        revision=1,
        sources=[SUGGESTION_SOURCE],
        reviewed_by=[],
        suggested_by=reviewer_id,
    )
    lexeme.content_hash = content_hash(lexeme_entry(lexeme), LEXEME_CONTENT_FIELDS)
    db.add(lexeme)
    db.flush()
    snapshot_lexeme(db, lexeme)
    task = ensure_lexeme_task(db, lexeme, TaskKind.new_lexeme)
    return lexeme, task
