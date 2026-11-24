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

`delete-account` (M8-03) deletes an account exactly as "Delete my account" in /settings does
(tamka.account.erase; docs/09 → User rights), for someone who asks by email. It prints the
deletion's subject hash. `reapply-deletion` is for after restoring a backup (docs/11 → B5): it
deletes the restored account whose id hashes to a subject from an `account deleted` log line or
an `account_deletions` row made after the snapshot.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from tamka.auth.grants import (
    EventRole,
    find_or_create_user,
    find_user,
    grant_reviewer,
    grant_role,
    log_role_event,
)
from tamka.core.db import get_engine
from tamka.models import (
    AudioAsset,
    Language,
    ReviewerInterest,
    ReviewerLanguage,
    User,
    UserRole,
    UserRoleGrant,
)
from tamka.storage import IMMUTABLE_CACHE_CONTROL, ObjectStore, audio_key
from tamka.text import nfc
from tamka.voice.service import sniff, target_of
from tamka.voice.transcode import (
    OPUS_CONTENT_TYPE,
    OPUS_EXT,
    TranscodeError,
    Transcoder,
    ffmpeg_transcode,
)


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
        unlead = update(ReviewerLanguage).where(
            ReviewerLanguage.user_id == user.id, ReviewerLanguage.lang == lang
        )
        if dialect is not None:
            unlead = unlead.where(ReviewerLanguage.dialect == dialect)
        db.execute(unlead.values(is_lead=False))
        log_role_event(db, "revoked", "lead", lang=lang, user_id=user.id, actor_id=None)
        return f"{user.email} is no longer a lead for {lang}"
    if role == "reviewer" and lang is not None:
        stmt = delete(ReviewerLanguage).where(
            ReviewerLanguage.user_id == user.id, ReviewerLanguage.lang == lang
        )
        if dialect is not None:
            stmt = stmt.where(ReviewerLanguage.dialect == dialect)
        db.execute(stmt)
        log_role_event(db, "revoked", "reviewer", lang=lang, user_id=user.id, actor_id=None)
        return f"removed {lang}{'/' + dialect if dialect else ''} from {user.email}"
    db.execute(
        delete(UserRoleGrant).where(
            UserRoleGrant.user_id == user.id, UserRoleGrant.role == UserRole(role)
        )
    )
    if role == "reviewer":
        db.execute(delete(ReviewerLanguage).where(ReviewerLanguage.user_id == user.id))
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
    """Every clip not stored as Opus → Opus, in place (module doc). Commits per clip."""
    out: list[str] = []
    rows = db.scalars(
        select(AudioAsset)
        .where(AudioAsset.storage_key.not_like(f"%.{OPUS_EXT}"))
        .order_by(AudioAsset.created_at, AudioAsset.id)
    ).all()
    for asset in rows:
        old = asset.storage_key
        target = target_of(db, asset)
        data = store.get(old)
        container = sniff(data) if data else None
        if target is None or data is None or container is None:
            why = "no item or word" if target is None else "object missing or unreadable"
            out.append(f"skip {asset.id} {old}: {why}")
            continue
        try:
            clip = transcode(data, container)
        except TranscodeError as exc:
            out.append(f"skip {asset.id} {old}: {exc.code}")
            continue
        new = audio_key(target.lang, target.id, asset.source.value, clip.sha256, OPUS_EXT)
        line = f"{asset.id} {old} ({len(data)} B) -> {new} ({len(clip.data)} B)"
        if dry_run:
            out.append(f"would transcode {line}")
            continue
        if store.head_metadata(new) is None:
            store.put(
                new,
                clip.data,
                content_type=OPUS_CONTENT_TYPE,
                cache_control=IMMUTABLE_CACHE_CONTROL,
                metadata={"source": asset.source.value},
            )
        asset.storage_key, asset.sha256, asset.duration_ms = new, clip.sha256, clip.duration_ms
        db.commit()  # the row points at the Opus object before the old one goes
        still_used = db.scalar(select(AudioAsset.id).where(AudioAsset.storage_key == old).limit(1))
        if still_used is None:
            store.delete(old)
        out.append(f"transcoded {line}")
    return out


def delete_account_cmd(db: Session, store: ObjectStore, email: str) -> str:
    from tamka.account.erase import delete_account

    user = find_user(db, nfc(email).strip().lower())
    if user is None or user.deleted_at is not None:
        return f"no account for {email}"
    erased = delete_account(db, store, user.id)
    return (
        f"deleted the account of {email}: subject {erased.subject_sha256}, "
        f"{erased.recordings_deleted} recording(s) deleted"
    )


def reapply_deletion(db: Session, store: ObjectStore, subject: str) -> str:
    from tamka.account.erase import delete_account, find_by_subject

    uid = find_by_subject(db, subject.strip().lower())
    if uid is None:
        return f"no live account matches {subject} (already deleted, or never restored)"
    erased = delete_account(db, store, uid)
    return f"deleted again: subject {erased.subject_sha256}"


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
    args = parser.parse_args(argv)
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
