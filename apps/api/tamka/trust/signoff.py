"""Lead lesson sign-off (R-14, owner decision 2026-11-30): a lead reviewer sees every item of one
lesson on one screen and signs the lesson off in one request.

- `GET /v1/reviewer/lessons?lang=`: the lessons of a language you lead, unit by unit, with how
  many items are pending, verified and rejected, and how many lessons are signed (none pending).
- `GET /v1/reviewer/lessons/{lesson_id}`: every item of the lesson (prompt, answer key, words with
  their trust, the clip, the open task) and the lesson's `etag`.
- `POST /v1/reviewer/lessons/{lesson_id}/signoff`: `{etag, approve: [item ids], reject: [{item_id,
  reasons, note?}], dialect?}`.

This is not an "approve all". Only a lead for the lesson's language may call it; the request names
every item it decides, and it must cover every item still waiting for the lead (the page shows
them all). Each item is still its own `ReviewDecision` by the lead, made by `service.decide`, the
same code as one approval on the desk: the lead's approval counts as two, `needs_lead` drafts need
it, the decision is pinned to the item's current revision, rejects resolve reports. Nothing about
words changes here: an approved item whose words aren't verified yet stays out of lessons (the
word gate, `tamka.lessons.service`) and the response says which word blocks it.

Stale pages: the `etag` hashes every item's id, revision and content hash and every word's id and
revision, never trust, so a retry of the same sign-off (the network dropped the answer) sees the
same etag and changes nothing (each item reports `already_verified` / `already_rejected` /
`already_decided`), while a correction made since the page loaded refuses the whole request with
`409 stale_lesson`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tamka.models import (
    DecisionKind,
    Item,
    ItemLexeme,
    Lesson,
    Lexeme,
    ReviewDecision,
    ReviewTask,
    TrustStatus,
    Unit,
)
from tamka.trust import service
from tamka.trust.service import DecisionError

log = logging.getLogger("tamka.trust")

MAX_ITEMS = 50  # a lesson has at most about 20 items; anything bigger isn't one lesson
NOTE_MAX = 500

Outcome = Literal[
    "verified",  # approved; the item is verified now
    "approved",  # approved; it still needs another approval
    "rejected",
    "already_verified",  # nothing to do (a retry, or someone else got there first)
    "already_rejected",
    "already_decided",  # you decided its open task before (e.g. skipped it on the desk)
]


# ───────────── the lesson list ─────────────


@dataclass(frozen=True)
class LessonRow:
    id: str
    position: int
    title: str
    items: int
    pending: int
    verified: int
    rejected: int

    @property
    def signed(self) -> bool:
        return self.items > 0 and self.pending == 0


@dataclass(frozen=True)
class UnitRow:
    id: str
    position: int
    title: str
    lessons: list[LessonRow] = field(default_factory=list)


def lesson_rows(db: Session, lang: str) -> list[UnitRow]:
    """Every unit and lesson of `lang`, in course order, with item counts by trust (one query)."""
    verified = func.count(Item.id).filter(Item.trust == TrustStatus.verified)
    rejected = func.count(Item.id).filter(Item.trust == TrustStatus.rejected)
    rows = db.execute(
        select(
            Unit.id,
            Unit.position,
            Unit.title,
            Lesson.id,
            Lesson.position,
            Lesson.title,
            func.count(Item.id),
            verified,
            rejected,
        )
        .join(Lesson, Lesson.unit_id == Unit.id)
        .outerjoin(Item, Item.lesson_id == Lesson.id)
        .where(Unit.lang == lang)
        .group_by(Unit.id, Lesson.id)
        .order_by(Unit.position, Lesson.position)
    ).all()
    units: dict[str, UnitRow] = {}
    for uid, upos, utitle, lid, lpos, ltitle, n, v, r in rows:
        unit = units.setdefault(uid, UnitRow(uid, upos, utitle))
        n, v, r = int(n), int(v), int(r)
        unit.lessons.append(LessonRow(lid, lpos, ltitle, n, n - v - r, v, r))
    return list(units.values())


# ───────────── one lesson ─────────────


def lesson_lang(db: Session, lesson_id: str) -> tuple[Lesson, Unit]:
    found = db.execute(
        select(Lesson, Unit).join(Unit, Unit.id == Lesson.unit_id).where(Lesson.id == lesson_id)
    ).first()
    if found is None:
        raise DecisionError(404, "lesson_not_found", f"Lesson {lesson_id} does not exist")
    return found[0], found[1]


def lesson_items(db: Session, lesson_id: str) -> list[Item]:
    return list(db.scalars(select(Item).where(Item.lesson_id == lesson_id).order_by(Item.position)))


def item_words(db: Session, item_ids: Sequence[str]) -> dict[str, list[Lexeme]]:
    """The words each item practises, by id."""
    out: dict[str, list[Lexeme]] = defaultdict(list)
    if not item_ids:
        return out
    for item_id, lexeme in db.execute(
        select(ItemLexeme.item_id, Lexeme)
        .join(Lexeme, Lexeme.id == ItemLexeme.lexeme_id)
        .where(ItemLexeme.item_id.in_(list(item_ids)))
        .order_by(ItemLexeme.item_id, Lexeme.id)
    ):
        out[item_id].append(lexeme)
    return out


def lesson_etag(items: Sequence[Item], words: dict[str, list[Lexeme]]) -> str:
    """What the page showed: items and words by id and revision (never trust, so a retry of the
    same sign-off still matches)."""
    shape = [
        [i.id, i.revision, i.content_hash, [[w.id, w.revision] for w in words.get(i.id, [])]]
        for i in sorted(items, key=lambda i: i.id)
    ]
    raw = json.dumps(shape, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()[:32]


def open_tasks(
    db: Session, item_ids: Sequence[str], *, lock: bool = False
) -> dict[str, ReviewTask]:
    """The open review task of each item (at most one per item)."""
    if not item_ids:
        return {}
    stmt = select(ReviewTask).where(
        ReviewTask.item_id.in_(list(item_ids)), ReviewTask.status == "open"
    )
    if lock:
        stmt = stmt.with_for_update()
    return {t.item_id: t for t in db.scalars(stmt) if t.item_id}


def decided_by(
    db: Session, reviewer_id: uuid.UUID, task_ids: Sequence[uuid.UUID]
) -> set[uuid.UUID]:
    """The tasks among `task_ids` that `reviewer_id` already decided."""
    if not task_ids:
        return set()
    return set(
        db.scalars(
            select(ReviewDecision.task_id).where(
                ReviewDecision.task_id.in_(list(task_ids)),
                ReviewDecision.reviewer_id == reviewer_id,
            )
        )
    )


def open_word_tasks(db: Session, lexeme_ids: Sequence[str]) -> dict[str, uuid.UUID]:
    """The open review task of each word (for "verify this word first" links)."""
    if not lexeme_ids:
        return {}
    return {
        lexeme_id: task_id
        for lexeme_id, task_id in db.execute(
            select(ReviewTask.lexeme_id, ReviewTask.id).where(
                ReviewTask.lexeme_id.in_(list(lexeme_ids)), ReviewTask.status == "open"
            )
        )
        if lexeme_id
    }


# ───────────── the sign-off ─────────────


@dataclass(frozen=True)
class Reject:
    item_id: str
    reasons: list[str]
    note: str | None = None


@dataclass(frozen=True)
class Blocker:
    lexeme_id: str
    text: str
    trust: str


@dataclass(frozen=True)
class ItemResult:
    item_id: str
    outcome: Outcome
    trust: str
    approvals: int
    approvals_needed: int
    blocked_by: list[Blocker]


@dataclass(frozen=True)
class SignoffResult:
    etag: str
    results: list[ItemResult]

    def count(self, *outcomes: Outcome) -> int:
        return sum(1 for r in self.results if r.outcome in outcomes)


def _blockers(words: Sequence[Lexeme]) -> list[Blocker]:
    return [
        Blocker(w.id, w.text, w.trust.value) for w in words if w.trust is not TrustStatus.verified
    ]


def sign_off(
    db: Session,
    lesson_id: str,
    reviewer_id: uuid.UUID,
    *,
    etag: str,
    approve: Sequence[str],
    reject: Sequence[Reject],
    dialect: str | None,
) -> SignoffResult:
    """Apply a lead's sign-off of one lesson (the caller checks the lead role, then commits)."""
    items = lesson_items(db, lesson_id)
    by_id = {i.id: i for i in items}
    chosen = [*approve, *(r.item_id for r in reject)]
    if len(chosen) != len(set(chosen)):
        raise DecisionError(400, "validation_error", "Each item can be approved or rejected once.")
    unknown = sorted(set(chosen) - set(by_id))
    if unknown:
        raise DecisionError(400, "validation_error", f"Not items of this lesson: {unknown}")

    # Lock the lesson's items and their open tasks first, so the etag and the decisions see the
    # same state as a concurrent desk decision or correction.
    db.scalars(select(Item.id).where(Item.lesson_id == lesson_id).with_for_update()).all()
    words = item_words(db, list(by_id))
    current = lesson_etag(items, words)
    if etag != current:
        raise DecisionError(
            409,
            "stale_lesson",
            "This lesson changed since you opened it (an item or a word was corrected). "
            "Reload it and check it again; nothing was saved.",
        )
    tasks = open_tasks(db, list(by_id), lock=True)
    mine = decided_by(db, reviewer_id, [t.id for t in tasks.values()])
    waiting = sorted(i for i, t in tasks.items() if t.id not in mine)
    missing = [i for i in waiting if i not in set(chosen)]
    if missing:
        raise DecisionError(
            400,
            "incomplete_signoff",
            f"Approve or reject every item waiting in the lesson; not decided: {missing}",
        )

    rejects = {r.item_id: r for r in reject}
    results: list[ItemResult] = []
    for item in items:
        if item.id not in rejects and item.id not in approve:
            continue
        task = tasks.get(item.id)
        needed = service.required_approvals(db, item.id)
        if task is None or task.id in mine:
            outcome: Outcome = "already_decided"
            if task is None and item.trust is TrustStatus.verified:
                outcome = "already_verified"
            elif task is None and item.trust is TrustStatus.rejected:
                outcome = "already_rejected"
            got = service.approvals(db, task, item.revision)[0] if task is not None else 0
            rejected = item.trust is TrustStatus.rejected
            blocked = [] if rejected else _blockers(words.get(item.id, []))
            results.append(ItemResult(item.id, outcome, item.trust.value, got, needed, blocked))
            continue
        r = rejects.get(item.id)
        decision = DecisionKind.reject if r is not None else DecisionKind.approve
        # The same path as one decision on the desk (audit row, weights, revision pin, reports).
        result = service.decide(
            db,
            task,
            reviewer_id,
            decision,
            dialect,
            list(r.reasons) if r is not None else [],
            # A reject's note rides in the decision's JSONB, as the backfill's does (A68).
            {"note": r.note} if r is not None and r.note else None,
        )
        if decision is DecisionKind.reject:
            outcome = "rejected"
            blocked = []
        else:
            outcome = "verified" if result.item_trust is TrustStatus.verified else "approved"
            blocked = _blockers(words.get(item.id, []))
        results.append(
            ItemResult(
                item.id,
                outcome,
                result.item_trust.value,
                result.approvals,
                result.approvals_needed,
                blocked,
            )
        )
    out = SignoffResult(current, results)
    # Counts only: who decided what is in review_decisions (no PII in logs).
    log.info(
        "lesson sign-off",
        extra={
            "lesson_id": lesson_id,
            "verified": out.count("verified"),
            "approved": out.count("approved"),
            "rejected": out.count("rejected"),
            "unchanged": out.count("already_verified", "already_rejected", "already_decided"),
            "blocked_by_words": sum(1 for x in results if x.blocked_by),
        },
    )
    return out
