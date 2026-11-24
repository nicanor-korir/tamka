"""Admin CLI (M5-02): grant and revoke roles and reviewer languages.

    uv run python -m tamka.admin grant <email> reviewer --lang ki --dialect standard [--lead]
    uv run python -m tamka.admin grant <email> admin
    uv run python -m tamka.admin revoke <email> reviewer [--lang ki [--dialect standard]] [--lead]
    uv run python -m tamka.admin list
    uv run python -m tamka.admin interest [--lang ki]
    uv run python -m tamka.admin interest-contacted <id>
    uv run python -m tamka.admin interest-delete <email>
    uv run python -m tamka.admin transcode-clips [--dry-run]
    uv run python -m tamka.admin delete-account <email>
    uv run python -m tamka.admin reapply-deletion <subject_sha256>
    uv run python -m tamka.admin purge-analytics [--older-than 400d] [--dry-run]

The user is created if the email has no account yet; they sign in with a magic link.
`--lead` makes the reviewer a lead for that language: one approval from a lead counts as two.
`revoke ... --lead --lang ki` removes only the lead flag.

`interest` lists reviewer sign-ups (POST /v1/reviewer-interest). They are personal data (docs/09 →
Reviewer interest). Usually a lead or the owner invites or declines them on /reviewer/applications
(P7), which grants the role, emails the person and deletes the row. By hand: mark one contacted once
someone wrote to them, and delete a person's rows when they decline, have been onboarded (`grant`),
or ask for it. Every grant and revoke is logged in `role_events` (no email address).

`transcode-clips` (P2, one-off): reviewer recordings stored before P2 as the browser made them
(WebM, Ogg or MP4) are transcoded to Ogg Opus 24 kbps in place. For each clip: the Opus object is
uploaded, the row is switched to it and committed, and only then is the old object deleted (unless
another row still uses it). One line per clip is printed; nothing else changes.

The admin console (`/admin`, A-01) does all of this in the browser and is the usual way in; this
CLI stays as the fallback (docs/11 → Admin console). `revoke … admin` refuses to remove the last
admin, as the console does.

`delete-account` (M8-03) deletes an account exactly as "Delete my account" in /settings does
(tamka.account.erase; docs/09 → User rights), for someone who asks by email; like /settings it
refuses the last admin's account. It prints the deletion's subject hash. `reapply-deletion` is for
after restoring a backup (docs/11 → B5): it deletes the restored account whose id hashes to a
subject from an `account deleted` log line or an `account_deletions` row made after the snapshot.

`purge-analytics` (M7-03) enforces retention (docs/09 → Product analytics): it deletes product
analytics events older than `--older-than` (default 400d, about 13 months) and caught errors
older than 30 days. The deploy's release step runs it on every deploy; `--dry-run` only counts.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from tamka.admin import audio
from tamka.auth.grants import (
    EventRole,
    RoleError,
    find_or_create_user,
    find_user,
    grant_reviewer,
    grant_role,
    log_role_event,
    revoke_language,
    revoke_lead,
    revoke_role,
)
from tamka.core.db import get_engine
from tamka.models import (
    Language,
    ReviewerInterest,
    ReviewerLanguage,
    User,
    UserRole,
    UserRoleGrant,
)
from tamka.storage import ObjectStore
from tamka.text import nfc
from tamka.voice.transcode import Transcoder, ffmpeg_transcode


def _user(db: Session, email: str, *, create: bool) -> User | None:
    return find_or_create_user(db, email) if create else find_user(db, email)


def grant(
    db: Session, email: str, role: str, lang: str | None, dialect: str, lead: bool = False
) -> str:
    role_enum = UserRole(role)
    if role_enum is UserRole.reviewer:
        if lang is None:
            raise SystemExit("reviewers need --lang (e.g. --lang ki)")
        if db.get(Language, lang) is None:
            raise SystemExit(f"unknown language {lang}")
    elif lead:
        raise SystemExit("--lead only applies to reviewers")
    user = find_or_create_user(db, email)
    if role_enum is UserRole.reviewer:
        assert lang is not None
        grant_reviewer(db, user, lang, dialect, lead=lead)
        log_role_event(
            db, "granted", "lead" if lead else "reviewer", lang=lang, user_id=user.id, actor_id=None
        )
    else:
        grant_role(db, user, role_enum)
        log_role_event(db, "granted", "admin", lang=None, user_id=user.id, actor_id=None)
    suffix = f" for {lang}/{dialect}" if lang else ""
    return f"granted {role}{' (lead)' if lead else ''} to {user.email}{suffix}"


def revoke(
    db: Session,
    email: str,
    role: str,
    lang: str | None,
    dialect: str | None,
    lead: bool = False,
) -> str:
    user = _user(db, email, create=False)
    if user is None:
        raise SystemExit(f"no account for {email}")
    if lead:
        if role != "reviewer" or lang is None:
            raise SystemExit("--lead needs: revoke <email> reviewer --lang <code> --lead")
        revoke_lead(db, user, lang, dialect)
        log_role_event(db, "revoked", "lead", lang=lang, user_id=user.id, actor_id=None)
        return f"{user.email} is no longer a lead for {lang}"
    if role == "reviewer" and lang is not None:
        revoke_language(db, user, lang, dialect)
        log_role_event(db, "revoked", "reviewer", lang=lang, user_id=user.id, actor_id=None)
        return f"removed {lang}{'/' + dialect if dialect else ''} from {user.email}"
    try:
        revoke_role(db, user, UserRole(role), actor_id=None)  # never the last admin (A-01)
    except RoleError as exc:
        raise SystemExit(exc.message) from exc
    revoked: EventRole = "admin" if role == "admin" else "reviewer"
    log_role_event(db, "revoked", revoked, lang=None, user_id=user.id, actor_id=None)
    return f"revoked {role} from {user.email}"


def listing(db: Session) -> list[str]:
    lines = []
    for user in db.scalars(
        select(User).join(UserRoleGrant, UserRoleGrant.user_id == User.id).distinct()
    ):
        roles = sorted(r.value for r in db.scalars(
            select(UserRoleGrant.role).where(UserRoleGrant.user_id == user.id)
        ))  # fmt: skip
        langs = sorted(
            f"{lang}/{dialect}" + (" (lead)" if is_lead else "")
            for lang, dialect, is_lead in db.execute(
                select(
                    ReviewerLanguage.lang, ReviewerLanguage.dialect, ReviewerLanguage.is_lead
                ).where(ReviewerLanguage.user_id == user.id)
            )
        )
        lines.append(
            f"{user.email}: {', '.join(roles)}" + (f" [{', '.join(langs)}]" if langs else "")
        )
    return lines


def interest(db: Session, lang: str | None) -> list[str]:
    stmt = select(ReviewerInterest).order_by(ReviewerInterest.created_at)
    if lang is not None:
        stmt = stmt.where(ReviewerInterest.lang == lang)
    lines = []
    for row in db.scalars(stmt):
        status = f"contacted {row.contacted_at:%Y-%m-%d}" if row.contacted_at else "new"
        about = [row.proficiency or "", row.dialect or "", "can record" if row.can_record else ""]
        details = f" [{', '.join(a for a in about if a)}]" if any(about) else ""
        note = f" · {row.note}" if row.note else ""
        lines.append(
            f"#{row.id} {row.created_at:%Y-%m-%d} {row.lang} {row.email} ({status}){details}{note}"
        )
    return lines


def interest_contacted(db: Session, row_id: int) -> str:
    row = db.get(ReviewerInterest, row_id)
    if row is None:
        raise SystemExit(f"no reviewer interest #{row_id}")
    row.contacted_at = datetime.now(UTC)
    return f"marked #{row_id} ({row.email}) as contacted"


def interest_delete(db: Session, email: str) -> str:
    email = nfc(email).strip().lower()
    ids = db.scalars(
        delete(ReviewerInterest)
        .where(ReviewerInterest.email == email)
        .returning(ReviewerInterest.id)
    ).all()
    n = len(ids)
    return f"deleted {n} reviewer interest row(s) for {email}"


def transcode_clips(
    db: Session,
    store: ObjectStore,
    transcode: Transcoder = ffmpeg_transcode,
    *,
    dry_run: bool = False,
) -> list[str]:
    """Every clip not stored as Opus → Opus, in place (module doc; `tamka.admin.audio`, shared
    with the admin console). Commits per clip. One line per clip."""
    return [r.line() for r in audio.transcode_clips(db, store, transcode, dry_run=dry_run)]


def delete_account_cmd(db: Session, store: ObjectStore, email: str) -> str:
    from tamka.account.erase import AccountError, delete_account

    user = find_user(db, nfc(email).strip().lower())
    if user is None or user.deleted_at is not None:
        return f"no account for {email}"
    try:
        erased = delete_account(db, store, user.id, by_self=False)
    except AccountError as exc:
        raise SystemExit(exc.message) from exc
    return (
        f"deleted the account of {email}: subject {erased.subject_sha256}, "
        f"{erased.recordings_deleted} recording(s) deleted"
    )


def reapply_deletion(db: Session, store: ObjectStore, subject: str) -> str:
    """After a restore the deletion happened already, so the last-admin rule doesn't stop it."""
    from tamka.account.erase import delete_account, find_by_subject

    uid = find_by_subject(db, subject.strip().lower())
    if uid is None:
        return f"no live account matches {subject} (already deleted, or never restored)"
    erased = delete_account(db, store, uid, by_self=False, allow_last_admin=True)
    return f"deleted again: subject {erased.subject_sha256}"


def parse_days(value: str) -> timedelta:
    """`400d` → 400 days (at least 1)."""
    match = re.fullmatch(r"(\d{1,5})d", value.strip())
    if match is None or int(match.group(1)) < 1:
        raise argparse.ArgumentTypeError("use whole days, e.g. 400d")
    return timedelta(days=int(match.group(1)))


def purge_analytics(db: Session, older_than: timedelta, *, dry_run: bool = False) -> str:
    from tamka.analytics.usage import purge

    events, errors = purge(db, older_than=older_than, dry_run=dry_run)
    verb = "would delete" if dry_run else "deleted"
    return (
        f"{verb} {events} analytics event(s) older than {older_than.days} days "
        f"and {errors} caught error(s) older than 30 days"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka.admin", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grant")
    g.add_argument("email")
    g.add_argument("role", choices=["reviewer", "admin"])
    g.add_argument("--lang")
    g.add_argument("--dialect", default="standard")
    g.add_argument("--lead", action="store_true", help="one approval counts as two")
    r = sub.add_parser("revoke")
    r.add_argument("email")
    r.add_argument("role", choices=["reviewer", "admin"])
    r.add_argument("--lang")
    r.add_argument("--dialect")
    r.add_argument("--lead", action="store_true", help="remove only the lead flag")
    sub.add_parser("list")
    i = sub.add_parser("interest", help="list reviewer sign-ups")
    i.add_argument("--lang")
    c = sub.add_parser("interest-contacted", help="mark a sign-up as contacted")
    c.add_argument("id", type=int)
    d = sub.add_parser("interest-delete", help="delete every sign-up of an email")
    d.add_argument("email")
    t = sub.add_parser("transcode-clips", help="store old browser recordings as Opus (one-off)")
    t.add_argument("--dry-run", action="store_true", help="list what would change")
    da = sub.add_parser("delete-account", help="delete an account (as in /settings)")
    da.add_argument("email")
    ra = sub.add_parser("reapply-deletion", help="after a restore: delete an account again")
    ra.add_argument("subject", help="the subject hash from the log or account_deletions")
    pa = sub.add_parser("purge-analytics", help="delete analytics events past retention")
    pa.add_argument("--older-than", type=parse_days, default=timedelta(days=400))
    pa.add_argument("--dry-run", action="store_true", help="only count")
    args = parser.parse_args(argv)
    if args.cmd == "purge-analytics":
        with Session(get_engine()) as db:
            print(purge_analytics(db, args.older_than, dry_run=args.dry_run))
            db.commit()
        return 0
    if args.cmd in ("delete-account", "reapply-deletion"):
        from tamka.storage import get_object_store

        with Session(get_engine()) as db:
            store = get_object_store()
            if args.cmd == "delete-account":
                print(delete_account_cmd(db, store, args.email))
            else:
                print(reapply_deletion(db, store, args.subject))
            db.commit()
        return 0
    if args.cmd == "transcode-clips":
        from tamka.storage import get_object_store

        with Session(get_engine()) as db:
            lines = transcode_clips(db, get_object_store(), dry_run=args.dry_run)
            print("\n".join(lines) or "every clip is Opus already")
        return 0
    with Session(get_engine()) as db:
        if args.cmd == "grant":
            print(grant(db, args.email, args.role, args.lang, args.dialect, args.lead))
        elif args.cmd == "revoke":
            print(revoke(db, args.email, args.role, args.lang, args.dialect, args.lead))
        elif args.cmd == "interest":
            print("\n".join(interest(db, args.lang)) or "no reviewer sign-ups")
        elif args.cmd == "interest-contacted":
            print(interest_contacted(db, args.id))
        elif args.cmd == "interest-delete":
            print(interest_delete(db, args.email))
        else:
            print("\n".join(listing(db)) or "no roles granted yet")
        db.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
