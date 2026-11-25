"""Account deletion with a 30-day grace period (M8-03; docs/09 → User rights, docs/04 → Account
deletion). Owner, 2026-11-24: "grace period, within 30 days. only soft deletion. no user is ever
permanently deleted".

Three steps, each in the caller's transaction (the caller commits; `finalise_due` commits per
account):

1. **Schedule** (`schedule_deletion`: "Delete account" in /settings, `delete-account`). The account
   is deactivated at once: `deletion_requested_at` and `deletion_due_at` (30 days on) are set, so
   no session resolves to it any more (tamka.auth.session), signing in offers "Restore" instead
   (tamka.auth.magic) and its voice recordings stop being served (tamka.voice.clips). Nothing is
   moved or erased. The last admin can't (A-01's rule: make someone else an admin first).
2. **Restore** (`restore_account`: `POST /v1/me/restore` after signing in with a magic link, or an
   admin in the console or with `restore-account`) before the due date: both columns are cleared
   and everything is as it was.
3. **Finalise** (`finalise_deletion`: the daily job `finalise-deletions` once the due date has
   passed, or `delete-account --now`). The row stays: `deleted_at` is set, the account never signs
   in again and its roles end (a `revoked` role event each). Then, per
   `ACCOUNT_DELETION_FINAL_ACTION`:
   - **retain** (default): everything is kept, the email too. The recordings stay stored under the
     consent given but are never served or used (tamka.voice.clips skips a deactivated recorder).
     The same email can sign up again as a new, empty account.
   - **anonymise**: the email, phone number (M8-05), display name and settings are cleared;
     sign-in links and reviewer sign-ups under the email are deleted; the voice recordings are
     deleted and the consent withdrawn (the voice-v1 consent promises deletion on withdrawal,
     docs/09). Learning data,
     review decisions, reports with their details (owner decision 3) and the audit logs stay on
     the account id, which no longer names anyone.

Every step writes an `account_deletions` row and a log line holding only a SHA-256 of the account
id (`subject_hash`), so it can be re-applied to a database restored from a backup (docs/11 → B5).
Withdrawing voice consent (M7-08) still deletes recordings at once, as before.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from tamka.auth import grants
from tamka.models import (
    AccountDeletion,
    AudioAsset,
    Item,
    MagicLink,
    PhoneCode,
    ReviewerInterest,
    ReviewerLanguage,
    User,
    UserRole,
    UserRoleGrant,
)
from tamka.storage import ObjectStore
from tamka.voice import service as voice
from tamka.voice.clips import refresh_audio_status, refresh_word_items

log = logging.getLogger("tamka.account")

GRACE = timedelta(days=30)
FinalAction = Literal["retain", "anonymise"]
FINAL_ACTIONS: tuple[FinalAction, ...] = ("retain", "anonymise")


def utcnow() -> datetime:
    """The clock (tests freeze it)."""
    return datetime.now(UTC)


class AccountNotFound(LookupError):
    """No such account, or its deletion is already final."""


class AccountError(Exception):
    """A step the rules refuse (the last admin). The API answers `status`/`code`."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Scheduled:
    subject_sha256: str
    due_at: datetime
    already: bool  # it was scheduled before this call (nothing changed)


@dataclass(frozen=True)
class Finalised:
    subject_sha256: str
    action: FinalAction
    recordings_deleted: int


def subject_hash(user_id: uuid.UUID) -> str:
    """What the deletion records keep of the account: not reversible without the account list."""
    return hashlib.sha256(f"tamka-account:{user_id}".encode()).hexdigest()


def is_active(user: User) -> bool:
    """Signs in and is served: not scheduled for deletion, not deleted."""
    return user.deletion_requested_at is None and user.deleted_at is None


def _locked(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None or user.deleted_at is not None:
        raise AccountNotFound(str(user_id))
    return user


def _record(
    db: Session,
    user_id: uuid.UUID,
    event: Literal["scheduled", "restored", "finalised"],
    *,
    due_at: datetime | None = None,
    action: FinalAction | None = None,
    recordings: int = 0,
) -> str:
    subject = subject_hash(user_id)
    db.add(
        AccountDeletion(
            subject_sha256=subject,
            event=event,
            due_at=due_at,
            final_action=action,
            recordings_deleted=recordings,
        )
    )
    db.flush()
    extra: dict[str, object] = {"subject": subject}
    if due_at is not None:
        extra["due"] = due_at.isoformat()
    if action is not None:
        extra |= {"action": action, "recordings": recordings}
    log.info(f"account deletion {event}", extra=extra)
    return subject


def refresh_recordings(db: Session, user_id: uuid.UUID) -> None:
    """`items.audio_status` for whatever this person recorded: their clips stop (or start again)
    being served when the account is deactivated (or restored)."""
    rows = db.execute(
        select(AudioAsset.item_id, AudioAsset.lexeme_id).where(AudioAsset.recorded_by == user_id)
    ).all()
    item_ids = sorted({i for i, _ in rows if i})
    if item_ids:
        refresh_audio_status(db, list(db.scalars(select(Item).where(Item.id.in_(item_ids)))))
    for lexeme_id in sorted({lx for _, lx in rows if lx}):
        refresh_word_items(db, lexeme_id)


def schedule_deletion(
    db: Session,
    user_id: uuid.UUID,
    *,
    due_at: datetime | None = None,
    check_last_admin: bool = True,
) -> Scheduled:
    """Step 1 (module doc). Idempotent: an account already scheduled keeps its date. `due_at`
    (re-applying a deletion after a restore) overrides now + 30 days. Raises AccountNotFound, or
    AccountError for the last admin (unless `check_last_admin` is off: re-applying)."""
    user = _locked(db, user_id)
    if user.deletion_due_at is not None:
        return Scheduled(subject_hash(user_id), user.deletion_due_at, already=True)
    if check_last_admin and db.get(UserRoleGrant, (user_id, UserRole.admin)) is not None:
        try:
            grants.check_admin_removal(db, user, actor_id=None)
        except grants.RoleError as exc:
            raise AccountError(
                409,
                "last_admin",
                "This is the last admin account. Make someone else an admin before deleting it.",
            ) from exc
    now = utcnow()
    user.deletion_requested_at = now
    user.deletion_due_at = due_at or now + GRACE
    db.flush()
    refresh_recordings(db, user_id)
    subject = _record(db, user_id, "scheduled", due_at=user.deletion_due_at)
    return Scheduled(subject, user.deletion_due_at, already=False)


def restore_account(db: Session, user_id: uuid.UUID) -> bool:
    """Step 2. True if the account was scheduled (and now isn't); False if it wasn't. Raises
    AccountNotFound once the deletion is final."""
    user = _locked(db, user_id)
    if user.deletion_due_at is None:
        return False
    user.deletion_requested_at = None
    user.deletion_due_at = None
    db.flush()
    refresh_recordings(db, user_id)
    _record(db, user_id, "restored")
    return True


def _end_roles(db: Session, user_id: uuid.UUID) -> None:
    """Every role the account held ends, each with a `revoked` event about (and by) them."""
    roles = set(db.scalars(select(UserRoleGrant.role).where(UserRoleGrant.user_id == user_id)))
    held: list[tuple[grants.EventRole, str | None]] = []
    if UserRole.admin in roles:
        held.append(("admin", None))
    if UserRole.reviewer in roles:
        leads: dict[str, bool] = {}
        for lang, is_lead in db.execute(
            select(ReviewerLanguage.lang, ReviewerLanguage.is_lead).where(
                ReviewerLanguage.user_id == user_id
            )
        ):
            leads[lang] = leads.get(lang, False) or is_lead
        held += [("lead" if lead else "reviewer", lang) for lang, lead in sorted(leads.items())]
        if not leads:
            held.append(("reviewer", None))
    db.execute(delete(ReviewerLanguage).where(ReviewerLanguage.user_id == user_id))
    db.execute(delete(UserRoleGrant).where(UserRoleGrant.user_id == user_id))
    for role, role_lang in held:
        grants.log_role_event(
            db, "revoked", role, lang=role_lang, user_id=user_id, actor_id=user_id
        )


def finalise_deletion(
    db: Session, store: ObjectStore, user_id: uuid.UUID, *, action: FinalAction
) -> Finalised:
    """Step 3 (module doc) for one account, scheduled or not (`delete-account --now`, re-applying
    after a restore). Raises AccountNotFound if it is already final."""
    if action not in FINAL_ACTIONS:
        raise ValueError(f"final action must be one of {FINAL_ACTIONS}")
    user = _locked(db, user_id)
    now = utcnow()
    if user.deletion_due_at is None:
        user.deletion_requested_at = user.deletion_due_at = now
    user.deleted_at = now
    db.flush()
    _end_roles(db, user_id)
    recordings = 0
    if action == "anonymise":
        recordings = voice.withdraw(db, store, user_id)
        if user.email:
            db.execute(delete(MagicLink).where(MagicLink.email == user.email))
            db.execute(delete(ReviewerInterest).where(ReviewerInterest.email == user.email))
        user.email = None
        user.phone = None  # M8-05
        db.execute(delete(PhoneCode).where(PhoneCode.user_id == user_id))
        user.display_name = None
        user.settings = {}
        db.flush()
    else:
        refresh_recordings(db, user_id)  # already off since scheduling; `--now` skips that step
    subject = _record(db, user_id, "finalised", action=action, recordings=recordings)
    return Finalised(subject, action, recordings)


def due_accounts(db: Session, now: datetime | None = None) -> list[uuid.UUID]:
    """Scheduled accounts whose grace period is over, oldest first."""
    return list(
        db.scalars(
            select(User.id)
            .where(User.deleted_at.is_(None), User.deletion_due_at <= (now or utcnow()))
            .order_by(User.deletion_due_at, User.id)
        )
    )


def finalise_due(
    db: Session, store: ObjectStore, *, action: FinalAction, dry_run: bool = False
) -> list[Finalised]:
    """The daily job: finalise every account whose grace period is over, committing after each
    (a failure leaves the others done and is retried the next day). Safe to run twice."""
    out: list[Finalised] = []
    for user_id in due_accounts(db):
        if dry_run:
            out.append(Finalised(subject_hash(user_id), action, 0))
            continue
        try:
            out.append(finalise_deletion(db, store, user_id, action=action))
        except AccountNotFound:  # finalised meanwhile (another run)
            db.rollback()
            continue
        db.commit()
    return out


def find_by_subject(db: Session, subject: str) -> uuid.UUID | None:
    """The account not yet finally deleted whose id hashes to `subject` (re-applying a deletion
    after a restore)."""
    subject = subject.strip().lower()
    for uid in db.scalars(select(User.id).where(User.deleted_at.is_(None))):
        if subject_hash(uid) == subject:
            return uid
    return None
