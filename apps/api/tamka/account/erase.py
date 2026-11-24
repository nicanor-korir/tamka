"""Delete an account (M8-03; docs/09 → User rights → Delete).

In one transaction (the caller commits):

1. **Voice:** every recording the person made is deleted from storage and the database, and their
   voice consents are withdrawn (`tamka.voice.service.withdraw`, the same as "Withdraw voice
   consent"; logged as usual).
2. **Tombstone:** a new anonymous `users` row (no email, `deleted_at` set) takes over what Tamka
   keeps: attempts and FSRS cards with their review logs (the event log and aggregate evals stay
   valid), lesson completions and review sessions, reports, review decisions (approved review work
   stays, without a name), suggested words, voice consents and the voice, listen-check and role
   audit logs. Each account gets its own tombstone, so "two different reviewers approved this"
   stays true. The append-only guards allow exactly this move while `tamka.erasing` is on
   (migration 0020). `reviewed_by` signatures on items and words (`user:<id>`) are rewritten to
   the tombstone, so the nightly export carries the opaque new id from then on.
3. **Deleted:** the account row and its email, roles and reviewer languages, settings, enrolments,
   sign-in links, reviewer sign-ups under its email, and the guest sessions merged into it. Every
   session cookie of the account stops working (its user id no longer exists).
4. **Recorded:** an `account_deletions` row and a log line with only a SHA-256 of the deleted
   account's id (to re-apply the deletion after a backup restore, docs/11 → B5), and a `revoked`
   role event (about the tombstone) for each role the account held, so the A-01 audit log shows
   where they ended.

**The last admin** (A-01's rule, `tamka.auth.grants.check_admin_removal`): an account that is the
only admin can't be deleted (`409 last_admin`); make someone else an admin first. Re-applying a
deletion after a restore skips this (the deletion already happened).

Backups keep a copy until they rotate out (docs/09 → Backups).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from tamka.auth import grants
from tamka.models import (
    AccountDeletion,
    Guest,
    MagicLink,
    ReviewerInterest,
    ReviewerLanguage,
    User,
    UserRole,
    UserRoleGrant,
)
from tamka.storage import ObjectStore
from tamka.voice import service as voice

log = logging.getLogger("tamka.account")

# (table, column): rows that move from the deleted user to the tombstone.
KEPT: tuple[tuple[str, str], ...] = (
    ("attempts", "user_id"),
    ("cards", "user_id"),
    ("lesson_completions", "user_id"),
    ("review_sessions", "user_id"),
    ("reports", "user_id"),
    ("review_decisions", "reviewer_id"),
    ("lexemes", "suggested_by"),
    ("voice_consents", "user_id"),
    ("voice_events", "user_id"),
    ("audio_ratings", "user_id"),
    ("role_events", "user_id"),
    ("role_events", "actor_id"),
)
# Personal rows deleted outright (user_roles and reviewer_languages also cascade).
DELETED: tuple[tuple[str, str], ...] = (
    ("enrolments", "user_id"),
    ("user_roles", "user_id"),
    ("reviewer_languages", "user_id"),
)


class AccountNotFound(LookupError):
    """No such account (or it is already a tombstone)."""


class AccountError(Exception):
    """A deletion the rules refuse (the last admin). The API answers `status`/`code`."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Erased:
    subject_sha256: str
    tombstone_id: uuid.UUID
    recordings_deleted: int


def subject_hash(user_id: uuid.UUID) -> str:
    """What the deletion record keeps of the account: not reversible without the account list
    (which, after the deletion, only old backups have)."""
    return hashlib.sha256(f"tamka-account:{user_id}".encode()).hexdigest()


def _tag(user_id: uuid.UUID) -> str:
    return f"user:{user_id}"  # as in tamka.trust.service / tamka.trust.lexemes


def _held_roles(db: Session, user_id: uuid.UUID) -> list[tuple[grants.EventRole, str | None]]:
    """(role, lang) for each role the account holds: admin, and reviewer (or lead) per language."""
    roles = set(db.scalars(select(UserRoleGrant.role).where(UserRoleGrant.user_id == user_id)))
    out: list[tuple[grants.EventRole, str | None]] = []
    if UserRole.admin in roles:
        out.append(("admin", None))
    if UserRole.reviewer in roles:
        leads: dict[str, bool] = {}
        for lang, is_lead in db.execute(
            select(ReviewerLanguage.lang, ReviewerLanguage.is_lead).where(
                ReviewerLanguage.user_id == user_id
            )
        ):
            leads[lang] = leads.get(lang, False) or is_lead
        out += [("lead" if lead else "reviewer", lang) for lang, lead in sorted(leads.items())]
        if not leads:
            out.append(("reviewer", None))
    return out


def delete_account(
    db: Session,
    store: ObjectStore,
    user_id: uuid.UUID,
    *,
    by_self: bool = True,
    allow_last_admin: bool = False,
) -> Erased:
    """See the module doc. Raises AccountNotFound, or AccountError for the last admin (unless
    `allow_last_admin`, for re-applying a deletion after a restore). `by_self`: the person asked in
    the app (the role events name them, as the tombstone); else the admin CLI (no actor).
    The caller commits."""
    user = db.get(User, user_id, with_for_update=True)
    if user is None or user.deleted_at is not None:
        raise AccountNotFound(str(user_id))
    if not allow_last_admin and db.get(UserRoleGrant, (user_id, UserRole.admin)) is not None:
        try:
            grants.check_admin_removal(db, user, actor_id=None)
        except grants.RoleError as exc:
            raise AccountError(
                409,
                "last_admin",
                "This is the last admin account. Make someone else an admin before deleting it.",
            ) from exc
    email = user.email
    held = _held_roles(db, user_id)

    recordings = voice.withdraw(db, store, user_id)

    tombstone = User(email=None, deleted_at=datetime.now(UTC))
    db.add(tombstone)
    db.flush()
    p = {"u": user_id, "t": tombstone.id}
    db.execute(text("SET LOCAL tamka.erasing = 'on'"))
    for table, column in KEPT:
        db.execute(text(f"UPDATE {table} SET {column} = :t WHERE {column} = :u"), p)
    db.execute(text("SET LOCAL tamka.erasing = 'off'"))
    tags = {"old": _tag(user_id), "new": _tag(tombstone.id)}
    for table in ("items", "lexemes"):
        db.execute(
            text(
                f"UPDATE {table} SET reviewed_by = array_replace(reviewed_by, :old, :new) "
                "WHERE :old = ANY(reviewed_by)"
            ),
            tags,
        )

    for table, column in DELETED:
        db.execute(text(f"DELETE FROM {table} WHERE {column} = :u"), p)
    merged = list(db.scalars(select(Guest.id).where(Guest.merged_into == user_id)))
    links = delete(MagicLink).where(MagicLink.guest_id.in_(merged)) if merged else None
    if links is not None:
        db.execute(links)
    if email:
        db.execute(delete(MagicLink).where(MagicLink.email == email))
        db.execute(delete(ReviewerInterest).where(ReviewerInterest.email == email))
    if merged:
        db.execute(delete(Guest).where(Guest.id.in_(merged)))
    db.expunge(user)
    db.execute(text("DELETE FROM users WHERE id = :u"), p)

    for role, lang in held:
        actor = tombstone.id if by_self else None
        grants.log_role_event(db, "revoked", role, lang=lang, user_id=tombstone.id, actor_id=actor)
    subject = subject_hash(user_id)
    db.add(AccountDeletion(subject_sha256=subject, recordings_deleted=recordings))
    db.flush()
    log.info("account deleted", extra={"subject": subject, "recordings": recordings})
    return Erased(subject_sha256=subject, tombstone_id=tombstone.id, recordings_deleted=recordings)


def find_by_subject(db: Session, subject: str) -> uuid.UUID | None:
    """The live account whose id hashes to `subject` (re-applying a deletion after a restore)."""
    for uid in db.scalars(select(User.id).where(User.deleted_at.is_(None))):
        if subject_hash(uid) == subject:
            return uid
    return None
