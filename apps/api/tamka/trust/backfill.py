"""A review trail for words the owner verified by editing content/ (owner, 2026-11-25).

    uv run python -m tamka.admin backfill-content-approvals --email <owner email> --lang kln-nandi
        [--at 2026-11-25T06:09:39Z] [--commit 513d546] [--dry-run]

The owner (the Nandi lead) verified Nandi words by writing `trust: verified` and
`reviewed_by: ["owner"]` straight into `content/lexicon/<lang>.jsonl`. The loader accepts that
signature, but no reviewer decision records it, so the desk's history, the reviewer figures and
/admin show nothing for those words. This command adds the missing trail, through the same
append-only tables the reviewer desk writes:

1. The account becomes a **lead** for the language (`reviewer_languages`, a `role_events` row),
   unless it is one already.
2. For every word of the language that is verified, signed `owner` (`lexemes.reviewed_by`) and has
   no approval at its current revision, one `approve` decision by that account on the word's task
   (its latest one the account hasn't decided, else a new, resolved `lexeme` task), dated `--at`
   (the content commit) and marked in `correction` as
   `{"note": "backfilled from content signature (owner edit)", "content_commit": …}`.

It never changes a word: trust, `reviewed_by`, the revision and the text stay as they are, so the
export writes nothing new and the loader sees the same signature. Running it again changes nothing.
The deploy's release step runs it when `OWNER_EMAIL` is set (docs/07 → Verifying in bulk).
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import any_, select
from sqlalchemy.orm import Session

from tamka.auth.grants import find_or_create_user, find_user, grant_reviewer, log_role_event
from tamka.models import (
    DecisionKind,
    Language,
    Lexeme,
    ReviewDecision,
    ReviewerLanguage,
    ReviewTask,
    TaskKind,
    TrustStatus,
)
from tamka.trust.service import resolve_task

OWNER_TAG = "owner"  # reviewed_by tag of the owner's content signature
NOTE = "backfilled from content signature (owner edit)"


class BackfillError(Exception):
    """A refused run (unknown language); the CLI prints it."""


@dataclass
class BackfillReport:
    lead_granted: bool = False
    account_created: bool = False
    backfilled: list[str] = field(default_factory=list)
    already: list[str] = field(default_factory=list)  # had an approval at their revision

    def lines(self, *, email: str, lang: str, dry_run: bool) -> list[str]:
        verb = "would " if dry_run else ""
        out = []
        if self.account_created:
            out.append(f"{verb}create an account for {email}")
        out.append(
            f"{verb}grant lead for {lang} to {email}"
            if self.lead_granted
            else f"{email} is a lead for {lang} already"
        )
        out += [f"  {verb}record the approval of {wid}" for wid in self.backfilled]
        out.append(
            f"backfill {lang}: {len(self.backfilled)} {verb}recorded, {len(self.already)} "
            f"already had an approval" + ("; dry run, nothing written" if dry_run else "")
        )
        return out


def _dialect(db: Session, lang: str) -> str:
    """The language's usual word dialect (Nandi words are `nandi`), else `standard`."""
    dialects = Counter(
        d for d in db.scalars(select(Lexeme.dialect).where(Lexeme.lang == lang)) if d
    )
    return dialects.most_common(1)[0][0] if dialects else "standard"


def _ensure_lead(db: Session, email: str, lang: str, report: BackfillReport) -> uuid.UUID:
    user = find_user(db, email)
    if user is None:
        user = find_or_create_user(db, email)
        report.account_created = True
    rows = db.scalars(
        select(ReviewerLanguage).where(
            ReviewerLanguage.user_id == user.id, ReviewerLanguage.lang == lang
        )
    ).all()
    if not any(r.is_lead for r in rows):
        dialect = rows[0].dialect if rows else _dialect(db, lang)
        grant_reviewer(db, user, lang, dialect, lead=True)
        log_role_event(db, "granted", "lead", lang=lang, user_id=user.id, actor_id=None)
        report.lead_granted = True
    return user.id


def _has_approval(db: Session, lexeme: Lexeme) -> bool:
    return (
        db.scalar(
            select(ReviewDecision.id)
            .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
            .where(
                ReviewTask.lexeme_id == lexeme.id,
                ReviewDecision.decision == DecisionKind.approve,
                ReviewDecision.item_revision == lexeme.revision,
            )
            .limit(1)
        )
        is not None
    )


def _task_for(db: Session, lexeme: Lexeme, reviewer_id: uuid.UUID, at: datetime) -> ReviewTask:
    """The word's latest task this reviewer hasn't decided (resolved if it was still open), else a
    new resolved `lexeme` task dated `at`."""
    decided = select(ReviewDecision.task_id).where(ReviewDecision.reviewer_id == reviewer_id)
    task = db.scalar(
        select(ReviewTask)
        .where(ReviewTask.lexeme_id == lexeme.id, ReviewTask.id.not_in(decided))
        .order_by(ReviewTask.created_at.desc())
        .limit(1)
    )
    if task is None:
        task = ReviewTask(
            kind=TaskKind.lexeme,
            lexeme_id=lexeme.id,
            lang=lexeme.lang,
            status="resolved",
            created_at=at,
            resolved_at=at,
        )
        db.add(task)
        db.flush()
    elif task.status == "open":
        resolve_task(db, task, "kept")
    return task


def backfill_content_approvals(
    db: Session, email: str, lang: str, *, at: datetime, commit: str | None = None
) -> BackfillReport:
    """Grant lead and record the missing approvals (the caller commits, or rolls back for a dry
    run). Never changes a lexeme."""
    if db.get(Language, lang) is None:
        raise BackfillError(f"unknown language {lang}")
    report = BackfillReport()
    reviewer_id = _ensure_lead(db, email, lang, report)
    words = db.scalars(
        select(Lexeme)
        .where(
            Lexeme.lang == lang,
            Lexeme.trust == TrustStatus.verified,
            any_(Lexeme.reviewed_by) == OWNER_TAG,
        )
        .order_by(Lexeme.id)
    ).all()
    mark: dict[str, str] = {"note": NOTE}
    if commit:
        mark["content_commit"] = commit
    for lexeme in words:
        if _has_approval(db, lexeme):
            report.already.append(lexeme.id)
            continue
        task = _task_for(db, lexeme, reviewer_id, at)
        db.add(
            ReviewDecision(
                task_id=task.id,
                reviewer_id=reviewer_id,
                decision=DecisionKind.approve,
                dialect=lexeme.dialect,
                correction=dict(mark),
                reasons=[],
                item_revision=lexeme.revision,
                created_at=at,
            )
        )
        db.flush()
        report.backfilled.append(lexeme.id)
    return report
