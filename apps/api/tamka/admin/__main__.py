"""Admin CLI (M5-02): grant and revoke roles and reviewer languages.

    uv run python -m tamka.admin grant <email> reviewer --lang ki --dialect standard [--lead]
    uv run python -m tamka.admin grant <email> admin
    uv run python -m tamka.admin revoke <email> reviewer [--lang ki [--dialect standard]] [--lead]
    uv run python -m tamka.admin list
    uv run python -m tamka.admin interest [--lang ki]
    uv run python -m tamka.admin interest-contacted <id>
    uv run python -m tamka.admin interest-delete <email>
    uv run python -m tamka.admin transcode-clips [--dry-run]
    uv run python -m tamka.admin import-clips <zip> --speaker <admin email> [--replace-existing]
    uv run python -m tamka.admin delete-account <email> [--now]
    uv run python -m tamka.admin restore-account <email | subject_sha256>
    uv run python -m tamka.admin finalise-deletions [--dry-run]
    uv run python -m tamka.admin reapply-deletion <subject_sha256> [--due YYYY-MM-DD]
        [--action retain|anonymise]
    uv run python -m tamka.admin withdraw-voice <email>
    uv run python -m tamka.admin purge-analytics [--older-than 400d] [--dry-run]
    uv run python -m tamka.admin heartbeat backup|export ok|failed ["<detail>"]
    uv run python -m tamka.admin backfill-content-approvals --email <email> --lang kln-nandi
        [--at <ISO time>] [--commit <sha>] [--dry-run]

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

`import-clips` (R-11): the fallback for "Import studio recordings" on /admin/audio. The zip comes
from `python -m tamka_voices.studio export-clips` on the owner's Mac; its takes become native word
clips recorded by the admin `--speaker` names (an admin with a current voice consent that credits
them). The same checks and rules as the page (tamka.admin.studio): the same take twice is a no-op,
words with another native clip are skipped unless `--replace-existing`. One line per clip.

The admin console (`/admin`, A-01) does all of this in the browser and is the usual way in; this
CLI stays as the fallback (docs/11 → Admin console). `revoke … admin` refuses to remove the last
admin, as the console does.

Account deletion (M8-03; tamka.account.deletion, docs/09 → User rights; owner 2026-11-24: a
30-day grace period, and no user is ever permanently deleted):

- `delete-account` schedules a deletion exactly as "Delete account" in /settings does, for someone
  who asks by email: the account is deactivated now and final in 30 days (refuses the last admin).
  `--now` also finalises it at once, for a request that asks for that. Prints the subject hash.
- `restore-account` restores an account scheduled for deletion (as the person can by signing in,
  or an admin on /admin/people).
- `finalise-deletions` is the daily job (the nightly `backup.sh` run on the server, docs/11):
  finalises every account whose 30 days are over with ACCOUNT_DELETION_FINAL_ACTION (`retain` or
  `anonymise`), one commit per account. Safe to run more than once.
- `reapply-deletion` is for after restoring a backup (docs/11 → B5), per log line made after the
  snapshot: `account deletion scheduled` → `--due <its date>` (finalised at once if that date has
  passed); `account deletion finalised` (or a pre-0021 `account deleted`) → no `--due`, with the
  logged `--action`. The last-admin rule doesn't stop it (it happened already). For an `account
  deletion restored` line, run `restore-account <subject>`.
- `withdraw-voice` withdraws a person's voice consent and deletes their recordings, as "Withdraw
  voice consent" does, for someone who asks by email; it also works for an account whose deletion
  is final under `retain` (which keeps the recordings, unused, under the consent given).

`heartbeat` (A8, C-01) records one run of a nightly job for `/admin` (`ops_heartbeats`):
`backup.sh nightly` reports `backup` when it ends, and the review export reports `export` through
`export-reviews.sh heartbeat` (docs/11 → Ops heartbeats). The detail is a short summary without
personal data; it is scrubbed and cut to 200 characters anyway.

Removing a reviewer's last language (`revoke <email> reviewer --lang <code>`) also removes the
reviewer role (A7, C-01), as the console does, and logs both.

`purge-analytics` (M7-03) enforces retention (docs/09 → Product analytics): it deletes product
analytics events older than `--older-than` (default 400d, about 13 months) and caught errors
older than 30 days. The deploy's release step runs it on every deploy; `--dry-run` only counts.

`backfill-content-approvals` (owner, 2026-11-25; tamka.trust.backfill): makes the account a lead
for the language and records one `approve` decision by it for every word verified in content/ with
the `owner` signature that has no approval yet, dated `--at` (the content commit) and marked
"backfilled from content signature (owner edit)". It never changes a word's trust or text, and a
second run changes nothing. The release step runs it when OWNER_EMAIL is set (docs/07).
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING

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

if TYPE_CHECKING:
    from tamka.account.deletion import FinalAction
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
        revoked_lang = revoke_language(db, user, lang, dialect)
        log_role_event(db, "revoked", "reviewer", lang=lang, user_id=user.id, actor_id=None)
        line = f"removed {lang}{'/' + dialect if dialect else ''} from {user.email}"
        if revoked_lang.role:  # A7: that was their last language
            log_role_event(db, "revoked", "reviewer", lang=None, user_id=user.id, actor_id=None)
            line += " (their last language, so the reviewer role went too)"
        return line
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


def _final_action(action: str | None) -> FinalAction:
    from tamka.account.deletion import FINAL_ACTIONS
    from tamka.core.settings import get_settings

    chosen = action or get_settings().account_deletion_final_action
    for known in FINAL_ACTIONS:
        if chosen == known:
            return known
    raise SystemExit(f"--action must be one of {', '.join(FINAL_ACTIONS)}")


def _day(at: datetime) -> str:
    return f"{at:%Y-%m-%d}"


def delete_account_cmd(
    db: Session,
    store: ObjectStore,
    email: str,
    *,
    now: bool = False,
    action: FinalAction | None = None,
    send_email: bool = True,
) -> str:
    """Schedule (and with `now`, finalise) the deletion of `email`'s account. Commits."""
    from tamka.account import emails
    from tamka.account.deletion import AccountError, finalise_deletion, schedule_deletion
    from tamka.core.settings import get_settings

    user = find_user(db, email)
    if user is None:
        return f"no account for {email}"
    uid, address = user.id, user.email
    try:
        scheduled = schedule_deletion(db, uid)
    except AccountError as exc:
        raise SystemExit(exc.message) from exc
    db.commit()
    if now:
        final = finalise_deletion(db, store, uid, action=action or _final_action(None))
        db.commit()
        return (
            f"deleted the account of {email} ({final.action}): subject {final.subject_sha256}, "
            f"{final.recordings_deleted} recording(s) deleted"
        )
    if send_email and address and not scheduled.already:
        settings = get_settings()
        emails.send_soft(
            settings,
            emails.deletion_scheduled(
                address,
                due_at=scheduled.due_at,
                final_action=settings.account_deletion_final_action,
                web=settings.web_base_url,
            ),
        )
    verb = "was already scheduled" if scheduled.already else "scheduled"
    return (
        f"deletion of {email} {verb}: final on {_day(scheduled.due_at)}, "
        f"subject {scheduled.subject_sha256}"
    )


def restore_account_cmd(db: Session, who: str) -> str:
    """Restore by email, or by subject hash (a `restored` log line after a backup restore).
    Commits."""
    from tamka.account.deletion import AccountNotFound, find_by_subject, restore_account

    who = who.strip()
    if "@" in who:
        user = find_user(db, who)
        uid = user.id if user else None
    else:
        uid = find_by_subject(db, who)
    if uid is None:
        return f"no account to restore for {who}"
    try:
        restored = restore_account(db, uid)
    except AccountNotFound:
        return f"the deletion of {who} is already final"
    db.commit()
    return f"restored {who}" if restored else f"{who} wasn't scheduled for deletion"


def finalise_deletions(
    db: Session, store: ObjectStore, *, action: FinalAction | None = None, dry_run: bool = False
) -> list[str]:
    """The daily job: one line per account finalised, then a summary. Commits per account."""
    from tamka.account.deletion import finalise_due

    chosen = action or _final_action(None)
    done = finalise_due(db, store, action=chosen, dry_run=dry_run)
    verb = "would finalise" if dry_run else "finalised"
    lines = [
        f"{verb} {f.subject_sha256} ({f.action}, {f.recordings_deleted} recording(s) deleted)"
        for f in done
    ]
    lines.append(f"{len(done)} account deletion(s) {verb} ({chosen})")
    return lines


def reapply_deletion(
    db: Session,
    store: ObjectStore,
    subject: str,
    *,
    due: date | None = None,
    action: FinalAction | None = None,
) -> str:
    """After a restore the deletion happened already, so the last-admin rule doesn't stop it.
    Commits."""
    from tamka.account.deletion import (
        finalise_deletion,
        find_by_subject,
        schedule_deletion,
        utcnow,
    )

    uid = find_by_subject(db, subject)
    if uid is None:
        return f"no account matches {subject} (already final, or never restored)"
    if due is not None:
        due_at = datetime.combine(due, time(3, 0), tzinfo=UTC)
        scheduled = schedule_deletion(db, uid, due_at=due_at, check_last_admin=False)
        db.commit()
        if scheduled.due_at > utcnow():
            return f"scheduled again: final on {_day(scheduled.due_at)}, subject {subject}"
    final = finalise_deletion(db, store, uid, action=action or _final_action(None))
    db.commit()
    return f"deleted again ({final.action}): subject {final.subject_sha256}"


def withdraw_voice_cmd(db: Session, store: ObjectStore, email: str) -> str:
    """Withdraw the voice consent of every account with this email (a live one, and any whose
    deletion is final but kept it) and delete their recordings. Commits."""
    from tamka.voice import service as voice

    address = nfc(email).strip().lower()
    ids = list(db.scalars(select(User.id).where(User.email == address)))
    if not ids:
        return f"no account for {email}"
    deleted = sum(voice.withdraw(db, store, uid) for uid in ids)
    db.commit()
    return f"withdrew the voice consent of {email}: {deleted} recording(s) deleted"


def import_clips_cmd(
    db: Session,
    store: ObjectStore,
    path: str,
    email: str,
    *,
    replace_existing: bool = False,
    transcode: Transcoder = ffmpeg_transcode,
) -> list[str]:
    """Import a studio-clips zip as `email`'s native word clips. Commits per clip."""
    from tamka.admin import studio
    from tamka.voice.service import VoiceError

    user = find_user(db, email)
    if user is None:
        return [f"no account for {email}"]
    if UserRole.admin not in {
        g.role for g in db.scalars(select(UserRoleGrant).where(UserRoleGrant.user_id == user.id))
    }:
        return [f"{email} isn't an admin"]
    with open(path, "rb") as f:
        data = f.read(studio.MAX_ZIP_BYTES + 1)
    try:
        report = studio.import_zip(
            db, store, transcode, admin_id=user.id, data=data, replace_existing=replace_existing
        )
    except VoiceError as exc:
        db.rollback()
        return [f"not imported: {exc.message} ({exc.code})"]
    return [r.line() for r in report.results] + [report.summary()]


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


def heartbeat(db: Session, job: str, status: str, detail: str | None) -> str:
    """Record one run of a nightly job (A8). Commits nothing itself."""
    from tamka.admin import ops

    row = ops.record(db, job, status == "ok", detail)
    return f"recorded {row.job} {'ok' if row.ok else 'failed'} at {row.finished_at:%Y-%m-%dT%H:%MZ}"


def _when(value: str) -> datetime:
    """An ISO 8601 time (`Z` allowed); a time without a zone is UTC."""
    at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return at if at.tzinfo else at.replace(tzinfo=UTC)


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
    ic = sub.add_parser("import-clips", help="import a studio-clips zip as native word clips")
    ic.add_argument("zip", help="the zip export-clips wrote")
    ic.add_argument("--speaker", required=True, help="the importing admin's email")
    ic.add_argument(
        "--replace-existing", action="store_true", help="replace other native clips of a word"
    )
    da = sub.add_parser("delete-account", help="schedule an account's deletion (as in /settings)")
    da.add_argument("email")
    da.add_argument("--now", action="store_true", help="finalise it now instead of in 30 days")
    rs = sub.add_parser("restore-account", help="restore an account scheduled for deletion")
    rs.add_argument("who", help="the email, or a subject hash from the log")
    fd = sub.add_parser("finalise-deletions", help="the daily job: finalise deletions now due")
    fd.add_argument("--dry-run", action="store_true", help="list what would be finalised")
    ra = sub.add_parser("reapply-deletion", help="after a restore: apply a deletion again")
    ra.add_argument("subject", help="the subject hash from the log or account_deletions")
    ra.add_argument("--due", type=date.fromisoformat, help="a scheduled line's due date")
    ra.add_argument("--action", choices=["retain", "anonymise"], help="a finalised line's action")
    wv = sub.add_parser("withdraw-voice", help="withdraw voice consent, delete the recordings")
    wv.add_argument("email")
    pa = sub.add_parser("purge-analytics", help="delete analytics events past retention")
    pa.add_argument("--older-than", type=parse_days, default=timedelta(days=400))
    pa.add_argument("--dry-run", action="store_true", help="only count")
    hb = sub.add_parser("heartbeat", help="record a run of a nightly job for /admin (A8)")
    hb.add_argument("job", choices=["backup", "export"])
    hb.add_argument("status", choices=["ok", "failed"])
    hb.add_argument("detail", nargs="?", default=None, help="a short summary, no personal data")
    bf = sub.add_parser(
        "backfill-content-approvals",
        help="lead + approval decisions for words the owner verified in content/",
    )
    bf.add_argument("--email", required=True, help="the owner's account")
    bf.add_argument("--lang", required=True)
    bf.add_argument("--at", type=_when, help="decision time, ISO 8601 (default: now)")
    bf.add_argument("--commit", help="the content commit that signed the words")
    bf.add_argument("--dry-run", action="store_true", help="print what would be recorded")
    args = parser.parse_args(argv)
    if args.cmd == "backfill-content-approvals":
        from tamka.trust.backfill import BackfillError, backfill_content_approvals

        with Session(get_engine()) as db:
            try:
                report = backfill_content_approvals(
                    db,
                    args.email,
                    args.lang,
                    at=args.at or datetime.now(UTC),
                    commit=args.commit,
                )
            except BackfillError as exc:
                raise SystemExit(str(exc)) from exc
            print("\n".join(report.lines(email=args.email, lang=args.lang, dry_run=args.dry_run)))
            if args.dry_run:
                db.rollback()
            else:
                db.commit()
        return 0
    if args.cmd == "heartbeat":
        with Session(get_engine()) as db:
            print(heartbeat(db, args.job, args.status, args.detail))
            db.commit()
        return 0
    if args.cmd == "purge-analytics":
        with Session(get_engine()) as db:
            print(purge_analytics(db, args.older_than, dry_run=args.dry_run))
            db.commit()
        return 0
    if args.cmd == "withdraw-voice":
        from tamka.storage import get_object_store

        with Session(get_engine()) as db:
            print(withdraw_voice_cmd(db, get_object_store(), args.email))
        return 0
    if args.cmd in ("delete-account", "restore-account", "finalise-deletions", "reapply-deletion"):
        from tamka.core.logging import configure_logging
        from tamka.core.settings import get_settings
        from tamka.storage import get_object_store

        # The `account deletion …` lines (a subject hash each) go to the log, as from the API:
        # after a backup restore they say what to re-apply (docs/11 → B5).
        configure_logging(get_settings().log_level)

        with Session(get_engine()) as db:
            store = get_object_store()
            if args.cmd == "delete-account":
                print(delete_account_cmd(db, store, args.email, now=args.now))
            elif args.cmd == "restore-account":
                print(restore_account_cmd(db, args.who))
            elif args.cmd == "finalise-deletions":
                print("\n".join(finalise_deletions(db, store, dry_run=args.dry_run)))
            else:
                print(
                    reapply_deletion(
                        db, store, args.subject, due=args.due, action=_final_action(args.action)
                    )
                )
            db.commit()
        return 0
    if args.cmd == "import-clips":
        from tamka.storage import get_object_store

        with Session(get_engine()) as db:
            lines = import_clips_cmd(
                db,
                get_object_store(),
                args.zip,
                args.speaker,
                replace_existing=args.replace_existing,
            )
            print("\n".join(lines))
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
