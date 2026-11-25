"""Granting and revoking roles, shared by the admin CLI, the applications page (P7) and the admin
console (A-01, `/v1/admin/roles/*`).

Every grant, revoke, invitation and decline is written to `role_events` (append-only; docs/09 →
Reviewer interest): who (user id), which language and role, who did it (`actor_id`, NULL for the
CLI), whether an email went out, when. Never an email address.

Rules for taking roles away (A-01, the same for the CLI and the console): Tamka always keeps at
least one admin (`last_admin`), and in the console an admin can't remove their own admin role
(`own_admin`: another admin has to). Removing a reviewer's last language also removes the reviewer
role (A7, C-01): no reviewer is left with an empty queue; the caller logs both changes.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from tamka.models import ReviewerLanguage, RoleEvent, User, UserRole, UserRoleGrant
from tamka.text import nfc

RoleEventKind = Literal["invited", "declined", "granted", "revoked"]
EventRole = Literal["reviewer", "lead", "admin"]


class RoleError(Exception):
    """A role change the rules refuse. The CLI prints `message`; the API answers `status`/`code`."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def normalise_email(email: str) -> str:
    return nfc(email).strip().lower()


def find_user(db: Session, email: str) -> User | None:
    """The account for `email` that isn't finally deleted (one at most: `users_email_live`). It may
    be scheduled for deletion (M8-03)."""
    return db.scalar(
        select(User).where(User.email == normalise_email(email), User.deleted_at.is_(None))
    )


def find_or_create_user(db: Session, email: str) -> User:
    """The account for `email`, created if there is none yet (they sign in with a magic link)."""
    user = find_user(db, email)
    if user is None:
        user = User(email=normalise_email(email))
        db.add(user)
        db.flush()
    return user


def grant_role(db: Session, user: User, role: UserRole) -> None:
    if db.get(UserRoleGrant, (user.id, role)) is None:
        db.add(UserRoleGrant(user_id=user.id, role=role))
        db.flush()


AREA_MAX = 80  # reviewer_languages.area, as reviewer_interest.dialect


def grant_reviewer(
    db: Session,
    user: User,
    lang: str,
    dialect: str = "standard",
    *,
    lead: bool = False,
    area: str | None = None,
) -> None:
    """The reviewer role plus `lang`/`dialect`. `lead` makes them a lead for it; granting without
    `lead` never takes a lead flag away. `area` (A4): the dialect or area they gave when they
    signed up, in their own words; kept on the grant (a later sign-up's replaces it, None keeps
    what is there)."""
    grant_role(db, user, UserRole.reviewer)
    area = (nfc(area).strip()[:AREA_MAX] or None) if area is not None else None
    row = db.get(ReviewerLanguage, (user.id, lang, dialect))
    if row is None:
        db.add(
            ReviewerLanguage(user_id=user.id, lang=lang, dialect=dialect, is_lead=lead, area=area)
        )
    else:
        if lead:
            row.is_lead = True
        if area is not None:
            row.area = area
    db.flush()


def check_admin_removal(db: Session, user: User, *, actor_id: uuid.UUID | None) -> None:
    """Refuse to take admin from `user` if they are the last admin, or (console) themselves.

    The admin rows are locked first, so two admins removing each other at the same moment can't
    leave Tamka with none: the second waits, then sees only one admin left. Only active accounts
    count: an admin whose account is scheduled for deletion (M8-03) can't sign in."""
    if actor_id is not None and actor_id == user.id:
        raise RoleError(
            403, "own_admin", "You can't remove your own admin role. Ask another admin to do it."
        )
    admins = db.scalars(
        select(UserRoleGrant.user_id)
        .join(User, User.id == UserRoleGrant.user_id)
        .where(
            UserRoleGrant.role == UserRole.admin,
            User.deletion_requested_at.is_(None),
            User.deleted_at.is_(None),
        )
        .with_for_update(of=UserRoleGrant)
    ).all()
    if user.id in admins and len(admins) <= 1:
        raise RoleError(
            409, "last_admin", "That's the last admin. Make someone else an admin first."
        )


def revoke_lead(db: Session, user: User, lang: str, dialect: str | None = None) -> bool:
    """Only the lead flag for `lang` (one dialect, or all). True if a flag was set."""
    stmt = update(ReviewerLanguage).where(
        ReviewerLanguage.user_id == user.id,
        ReviewerLanguage.lang == lang,
        ReviewerLanguage.is_lead.is_(True),
    )
    if dialect is not None:
        stmt = stmt.where(ReviewerLanguage.dialect == dialect)
    changed = db.scalars(stmt.values(is_lead=False).returning(ReviewerLanguage.lang)).all()
    return bool(changed)


@dataclass(frozen=True)
class LanguageRevoked:
    language: bool  # a reviewer_languages row went
    role: bool  # it was their last language, so the reviewer role went too (A7)


def revoke_language(
    db: Session, user: User, lang: str, dialect: str | None = None
) -> LanguageRevoked:
    """`lang` (one dialect, or all) from a reviewer's languages. If that was their last language,
    the reviewer role goes too (A7, C-01; console and CLI): log a `revoked` event for each."""
    stmt = delete(ReviewerLanguage).where(
        ReviewerLanguage.user_id == user.id, ReviewerLanguage.lang == lang
    )
    if dialect is not None:
        stmt = stmt.where(ReviewerLanguage.dialect == dialect)
    removed = bool(db.scalars(stmt.returning(ReviewerLanguage.lang)).all())
    role = False
    left = db.scalar(
        select(ReviewerLanguage.lang).where(ReviewerLanguage.user_id == user.id).limit(1)
    )
    if removed and left is None:
        role = bool(
            db.scalars(
                delete(UserRoleGrant)
                .where(UserRoleGrant.user_id == user.id, UserRoleGrant.role == UserRole.reviewer)
                .returning(UserRoleGrant.role)
            ).all()
        )
    return LanguageRevoked(language=removed, role=role)


def revoke_role(db: Session, user: User, role: UserRole, *, actor_id: uuid.UUID | None) -> bool:
    """The whole role (`reviewer`: with every language). Admin: `check_admin_removal` first.
    True if they had it."""
    if role is UserRole.admin:
        check_admin_removal(db, user, actor_id=actor_id)
    had = db.scalars(
        delete(UserRoleGrant)
        .where(UserRoleGrant.user_id == user.id, UserRoleGrant.role == role)
        .returning(UserRoleGrant.role)
    ).all()
    langs: list[str] = []
    if role is UserRole.reviewer:
        langs = list(
            db.scalars(
                delete(ReviewerLanguage)
                .where(ReviewerLanguage.user_id == user.id)
                .returning(ReviewerLanguage.lang)
            ).all()
        )
    return bool(had) or bool(langs)


def log_role_event(
    db: Session,
    event: RoleEventKind,
    role: EventRole,
    *,
    lang: str | None,
    user_id: uuid.UUID | None,
    actor_id: uuid.UUID | None,
    emailed: bool = False,
) -> None:
    db.add(
        RoleEvent(
            event=event,
            role=role,
            lang=lang,
            user_id=user_id,
            actor_id=actor_id,
            emailed=emailed,
        )
    )
