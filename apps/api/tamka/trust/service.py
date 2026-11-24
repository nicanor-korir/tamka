"""The trust loop (M5): review tasks, reviewer decisions, reports (docs/05 → Trust loop).

Decision rules:
- approve: when approvals for the item's current revision reach the required count (2, or 1 for
  owner-seeded content) and there are no rejects, the item becomes verified; the task resolves.
  A generated draft marked `needs_lead` (no back-translation possible, e.g. Nandi) also needs one
  of those approvals to come from a lead reviewer for the language.
- edit: a new item revision with the correction, trust back to pending_review, a new `revision`
  task, and the editor's approval counts as one on it.
- reject: the item becomes rejected (out of lessons); the task resolves.
- skip: nothing changes; the task stays open for others (and leaves this reviewer's queue).
Lexeme tasks follow the same rules (tamka.trust.lexemes, M7-07).
When a task resolves, its reports are resolved too (kept / corrected / removed) so learners get
an in-app note. Three or more open reports from different learners on a verified item pull it
back to pending_review.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tamka.content.load import ITEM_CONTENT_FIELDS, content_hash, needs_audio
from tamka.models import (
    DecisionKind,
    Item,
    ItemLexeme,
    ItemRevision,
    Lesson,
    Lexeme,
    Report,
    ReviewDecision,
    ReviewerLanguage,
    ReviewTask,
    TaskKind,
    TrustStatus,
    Unit,
)
from tamka.text import nfc_deep
from tamka.voice.clips import refresh_audio_status

REPORT_PRIORITY = 10
PULL_AFTER_REPORTERS = 3
Resolution = Literal["kept", "corrected", "removed"]


class DecisionError(ValueError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ───────────── lookups ─────────────


def item_lang(db: Session, item_id: str) -> str:
    lang = db.scalar(
        select(Unit.lang)
        .join(Lesson, Lesson.unit_id == Unit.id)
        .join(Item, Item.lesson_id == Lesson.id)
        .where(Item.id == item_id)
    )
    if lang is None:
        raise DecisionError(404, "item_not_found", f"Item {item_id} does not exist")
    return lang


def is_owner_seeded(db: Session, item_id: str) -> bool:
    """Owner-seeded = every lexeme the item practises lists the owner as a source."""
    sources = db.scalars(
        select(Lexeme.sources)
        .join(ItemLexeme, ItemLexeme.lexeme_id == Lexeme.id)
        .where(ItemLexeme.item_id == item_id)
    ).all()
    return bool(sources) and all("owner" in s for s in sources)


def required_approvals(db: Session, item_id: str) -> int:
    return 1 if is_owner_seeded(db, item_id) else 2


def open_task(db: Session, item_id: str, *, lock: bool = False) -> ReviewTask | None:
    stmt = select(ReviewTask).where(ReviewTask.item_id == item_id, ReviewTask.status == "open")
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def ensure_task(db: Session, item: Item, kind: TaskKind, priority: int = 0) -> ReviewTask:
    """The item's open task, created if needed; a higher priority is kept."""
    task = open_task(db, item.id, lock=True)
    if task is None:
        task = ReviewTask(
            kind=kind, item_id=item.id, lang=item_lang(db, item.id), priority=priority
        )
        db.add(task)
        db.flush()
    elif priority > task.priority:
        task.priority = priority
    return task


def resolve_task(db: Session, task: ReviewTask, resolution: Resolution) -> None:
    now = datetime.now(UTC)
    task.status, task.resolved_at = "resolved", now
    for report in db.scalars(
        select(Report).where(Report.task_id == task.id, Report.resolved_at.is_(None))
    ):
        report.resolved_at, report.resolution = now, resolution


LEAD_WEIGHT = 2


def lead_reviewers(db: Session, lang: str) -> set[uuid.UUID]:
    return set(
        db.scalars(
            select(ReviewerLanguage.user_id).where(
                ReviewerLanguage.lang == lang, ReviewerLanguage.is_lead.is_(True)
            )
        )
    )


def approvals(db: Session, task: ReviewTask, revision: int) -> tuple[int, int]:
    """(weighted approvals, rejects) for the target's revision (the item's, or the lexeme's for a
    lexeme task). A lead reviewer's approval for the task's language counts as two (owner
    decision 2026-11-22)."""
    rows = db.execute(
        select(ReviewDecision.decision, ReviewDecision.reviewer_id).where(
            ReviewDecision.task_id == task.id, ReviewDecision.item_revision == revision
        )
    ).all()
    leads = lead_reviewers(db, task.lang)
    approved = sum(
        LEAD_WEIGHT if reviewer in leads else 1
        for decision, reviewer in rows
        if decision is DecisionKind.approve
    )
    rejects = sum(1 for decision, _ in rows if decision is DecisionKind.reject)
    return approved, rejects


# ───────────── decisions ─────────────


@dataclass(frozen=True)
class DecisionResult:
    task_status: str
    item_trust: TrustStatus
    item_revision: int
    approvals: int
    approvals_needed: int
    new_task_id: uuid.UUID | None = None


def _reviewer_tag(reviewer_id: uuid.UUID) -> str:
    return f"user:{reviewer_id}"


def decide(
    db: Session,
    task: ReviewTask,
    reviewer_id: uuid.UUID,
    decision: DecisionKind,
    dialect: str | None,
    reasons: list[str],
    correction: dict[str, Any] | None,
) -> DecisionResult:
    """Apply one reviewer decision (the caller checks role and language, then commits)."""
    if decision is DecisionKind.revoke:
        raise DecisionError(
            400, "unsupported_decision", "Revocations go through tamka.trust.revoke."
        )
    if task.status != "open":
        raise DecisionError(409, "already_decided", "This task is already resolved.")
    if task.item_id is None and task.lexeme_id is not None:
        from tamka.trust.lexemes import decide_lexeme  # lexeme tasks (M7-07)

        return decide_lexeme(db, task, reviewer_id, decision, dialect, reasons, correction)
    if task.item_id is None:
        raise DecisionError(400, "unsupported_task", "This task has nothing to decide.")
    item = db.get(Item, task.item_id, with_for_update=True)
    if item is None:
        raise DecisionError(404, "item_not_found", "The task's item no longer exists.")
    mine = db.scalar(
        select(ReviewDecision.id).where(
            ReviewDecision.task_id == task.id, ReviewDecision.reviewer_id == reviewer_id
        )
    )
    if mine is not None:
        raise DecisionError(409, "already_decided", "You've already decided this task.")

    needed = required_approvals(db, item.id)
    db.add(
        ReviewDecision(
            task_id=task.id,
            reviewer_id=reviewer_id,
            decision=decision,
            dialect=dialect,
            correction=correction,
            reasons=reasons,
            item_revision=item.revision,
        )
    )
    db.flush()

    if decision is DecisionKind.skip:
        got, _ = approvals(db, task, item.revision)
        return DecisionResult(task.status, item.trust, item.revision, got, needed)

    if decision is DecisionKind.reject:
        item.trust = TrustStatus.rejected
        item.reviewed_by = []
        resolve_task(db, task, "removed")
        return DecisionResult(task.status, item.trust, item.revision, 0, needed)

    if decision is DecisionKind.edit:
        if not correction:
            raise DecisionError(400, "invalid_correction", "An edit needs a correction.")
        revise_item(db, item, correction)
        resolve_task(db, task, "corrected")
        new_task = ReviewTask(
            kind=TaskKind.revision, item_id=item.id, lang=task.lang, priority=task.priority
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
                item_revision=item.revision,
            )
        )
        db.flush()
        _verify_if_enough(db, new_task, item, needed)
        got, _ = approvals(db, new_task, item.revision)
        return DecisionResult(
            new_task.status, item.trust, item.revision, got, needed, new_task_id=new_task.id
        )

    # approve
    _verify_if_enough(db, task, item, needed)
    got, _ = approvals(db, task, item.revision)
    return DecisionResult(task.status, item.trust, item.revision, got, needed)


def needs_lead(item: Item) -> bool:
    """A generated draft with no back-translation check (Nandi: no second system). Only a lead
    reviewer's approval can verify it (owner decision 2026-11-23)."""
    return bool((item.provenance or {}).get("needs_lead"))


def _verify_if_enough(db: Session, task: ReviewTask, item: Item, needed: int) -> bool:
    got, rejects = approvals(db, task, item.revision)
    if got < needed or rejects:
        return False
    reviewers = db.scalars(
        select(ReviewDecision.reviewer_id).where(
            ReviewDecision.task_id == task.id,
            ReviewDecision.item_revision == item.revision,
            ReviewDecision.decision == DecisionKind.approve,
        )
    ).all()
    if needs_lead(item) and not set(reviewers) & lead_reviewers(db, task.lang):
        return False
    item.trust = TrustStatus.verified
    item.reviewed_by = [_reviewer_tag(r) for r in reviewers]
    resolve_task(db, task, "kept")
    return True


def revise_item(db: Session, item: Item, correction: dict[str, Any]) -> None:
    """A reviewer correction becomes a new revision (snapshotted; trust back to pending)."""
    allowed = {"prompt", "answer", "explanation"}
    unknown = set(correction) - allowed
    if unknown:
        raise DecisionError(400, "invalid_correction", f"Can't correct {sorted(unknown)}")
    fixed = nfc_deep(correction)
    if "answer" in fixed:
        _check_answer_shape(item, fixed["answer"])
    entry: dict[str, Any] = {
        "type": item.type.value,
        "prompt": fixed.get("prompt", item.prompt),
        "answer": fixed.get("answer", item.answer),
        "explanation": fixed.get("explanation", item.explanation),
        "lexemes": db.scalars(
            select(ItemLexeme.lexeme_id).where(ItemLexeme.item_id == item.id)
        ).all(),
    }
    entry["lexemes"] = list(entry["lexemes"])
    digest = content_hash(entry, ITEM_CONTENT_FIELDS)
    if digest == item.content_hash:
        raise DecisionError(400, "invalid_correction", "The correction doesn't change anything.")
    item.revision += 1
    item.prompt, item.answer, item.explanation = (
        entry["prompt"],
        entry["answer"],
        entry["explanation"],
    )
    item.content_hash = digest
    item.trust = TrustStatus.pending_review
    item.reviewed_by = []
    item.audio_status = "missing" if needs_audio(entry) else "not_needed"
    item.updated_at = datetime.now(UTC)
    db.add(
        ItemRevision(
            item_id=item.id,
            revision=item.revision,
            type=item.type,
            prompt=item.prompt,
            answer=item.answer,
            explanation=item.explanation,
            lexeme_ids=entry["lexemes"],
            content_hash=digest,
        )
    )
    # Clips pinned to the old revision are stale now; a word's or an unpinned clip may still fit.
    refresh_audio_status(db, [item])


def _check_answer_shape(item: Item, answer: Any) -> None:
    ok = isinstance(answer, dict)
    if ok and item.type.value in ("choose_meaning", "choose_target"):
        opts = answer.get("options")
        ok = (
            isinstance(opts, list)
            and 2 <= len(opts) <= 4
            and isinstance(answer.get("correct"), int)
            and 0 <= answer["correct"] < len(opts)
        )
    elif ok and item.type.value == "listen_type":
        acc = answer.get("accepted")
        ok = isinstance(acc, list) and bool(acc) and all(isinstance(a, str) and a for a in acc)
    elif ok and item.type.value == "match_pairs":
        pairs = answer.get("pairs")
        ok = (
            isinstance(pairs, list)
            and 2 <= len(pairs) <= 6
            and all(isinstance(p, list) and len(p) == 2 for p in pairs)
        )
    if not ok:
        raise DecisionError(
            400, "invalid_correction", f"Answer doesn't fit a {item.type.value} item"
        )


# ───────────── reports ─────────────


def file_report(
    db: Session,
    item: Item,
    learner_column: str,
    learner_id: uuid.UUID,
    reason: str,
    details: str | None,
) -> tuple[Report, ReviewTask, bool]:
    """Create a report on the item's open task (made if needed, priority 10). Returns the report,
    the task, and whether the item was pulled from lessons by this report."""
    task = ensure_task(db, item, TaskKind.learner_report, priority=REPORT_PRIORITY)
    report = Report(
        item_id=item.id,
        **{learner_column: learner_id},
        reason=reason,
        details=details,
        task_id=task.id,
    )
    db.add(report)
    db.flush()
    pulled = False
    if item.trust is TrustStatus.verified:
        reporters = db.scalar(
            select(func.count(func.distinct(func.coalesce(Report.user_id, Report.guest_id)))).where(
                Report.item_id == item.id, Report.resolved_at.is_(None)
            )
        )
        if (reporters or 0) >= PULL_AFTER_REPORTERS:
            item.trust = TrustStatus.pending_review
            pulled = True
    return report, task, pulled
