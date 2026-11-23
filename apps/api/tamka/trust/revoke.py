"""Withdraw approvals that a reviewer shouldn't have given (owner trust audit, 2026-11-23).

    uv run python -m tamka.trust.revoke --lang ki --by REVIEWER_EMAIL \\
        --reason "approver is not a native Gĩkũyũ speaker" [--signed-by owner] [--dry-run]

For every verified item and lexeme of `--lang` whose `reviewed_by` includes `--signed-by`, this
records a `revoke` ReviewDecision by `--by` (with the reason) and sets the entry back to
`pending_review` with no reviewers. Items get an open review task, so native reviewers see them
in the queue; lexemes can't be decided in the app yet, so their task is stored already resolved
as the audit record (lexemes are re-verified through content/ as before).

The database change alone would be undone by the next content load (a signed `verified` in
content/ is re-applied), so follow it with `python -m tamka.content.export ../../content`, which
writes the decisions back to the JSON. Nothing in content/ is edited by hand.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.core.db import get_engine
from tamka.models import (
    DecisionKind,
    Item,
    Lesson,
    Lexeme,
    ReviewDecision,
    ReviewTask,
    TaskKind,
    TrustStatus,
    Unit,
    User,
)
from tamka.trust.service import ensure_task


class RevokeError(ValueError):
    pass


@dataclass
class RevokeReport:
    items: list[str] = field(default_factory=list)
    lexemes: list[str] = field(default_factory=list)


def revoke(
    db: Session,
    *,
    lang: str,
    reviewer_email: str,
    reason: str,
    signed_by: str = "owner",
) -> RevokeReport:
    if not reason.strip():
        raise RevokeError("a reason is required: it is the record of why")
    reviewer = db.scalar(select(User).where(User.email == reviewer_email))
    if reviewer is None:
        raise RevokeError(f"no user {reviewer_email}")
    report = RevokeReport()
    now = datetime.now(UTC)

    items = db.scalars(
        select(Item)
        .join(Lesson, Lesson.id == Item.lesson_id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Unit.lang == lang, Item.trust == TrustStatus.verified)
        .order_by(Item.id)
        .with_for_update(of=Item)
    ).all()
    for item in items:
        if signed_by not in item.reviewed_by:
            continue
        task = ensure_task(db, item, TaskKind.new_content)
        db.add(
            ReviewDecision(
                task_id=task.id,
                reviewer_id=reviewer.id,
                decision=DecisionKind.revoke,
                reasons=[reason],
                item_revision=item.revision,
            )
        )
        item.trust = TrustStatus.pending_review
        item.reviewed_by = []
        report.items.append(item.id)

    lexemes = db.scalars(
        select(Lexeme)
        .where(Lexeme.lang == lang, Lexeme.trust == TrustStatus.verified)
        .order_by(Lexeme.id)
        .with_for_update()
    ).all()
    for lexeme in lexemes:
        if signed_by not in lexeme.reviewed_by:
            continue
        task = ReviewTask(
            kind=TaskKind.new_content,
            lexeme_id=lexeme.id,
            lang=lang,
            status="resolved",
            resolved_at=now,
        )
        db.add(task)
        db.flush()
        db.add(
            ReviewDecision(
                task_id=task.id,
                reviewer_id=reviewer.id,
                decision=DecisionKind.revoke,
                reasons=[reason],
            )
        )
        lexeme.trust = TrustStatus.pending_review
        lexeme.reviewed_by = []
        report.lexemes.append(lexeme.id)
    db.flush()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka.trust.revoke", description=__doc__)
    parser.add_argument("--lang", required=True)
    parser.add_argument(
        "--by", required=True, help="email of the reviewer recording the revocation"
    )
    parser.add_argument("--reason", required=True)
    parser.add_argument("--signed-by", default="owner", help="the reviewed_by tag to withdraw")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    with Session(get_engine()) as db:
        try:
            report = revoke(
                db,
                lang=args.lang,
                reviewer_email=args.by,
                reason=args.reason,
                signed_by=args.signed_by,
            )
        except RevokeError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.dry_run:
            db.rollback()
        else:
            db.commit()
    suffix = " (dry run, nothing saved)" if args.dry_run else ""
    print(f"revoked {len(report.items)} item(s), {len(report.lexemes)} lexeme(s){suffix}")
    for entry in report.items + report.lexemes:
        print(f"  {entry}")
    if not args.dry_run:
        print("next: python -m tamka.content.export ../../content (writes this to content/)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
