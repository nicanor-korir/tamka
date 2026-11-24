"""Granting reviewer roles, shared by the admin CLI and the applications page (P7).

Every grant, revoke, invitation and decline is written to `role_events` (append-only; docs/09 →
Reviewer interest): who (user id), which language and role, who did it (`actor_id`, NULL for the
CLI), whether an email went out, when. Never an email address.
"""

from __future__ import annotations

import uuid
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.models import ReviewerLanguage, RoleEvent, User, UserRole, UserRoleGrant
from tamka.text import nfc

RoleEventKind = Literal["invited", "declined", "granted", "revoked"]
EventRole = Literal["reviewer", "lead", "admin"]


def normalise_email(email: str) -> str:
    return nfc(email).strip().lower()


def find_user(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == normalise_email(email)))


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


def grant_reviewer(
    db: Session, user: User, lang: str, dialect: str = "standard", *, lead: bool = False
) -> None:
    """The reviewer role plus `lang`/`dialect`. `lead` makes them a lead for it; granting without
    `lead` never takes a lead flag away."""
    grant_role(db, user, UserRole.reviewer)
    row = db.get(ReviewerLanguage, (user.id, lang, dialect))
    if row is None:
        db.add(ReviewerLanguage(user_id=user.id, lang=lang, dialect=dialect, is_lead=lead))
    elif lead:
        row.is_lead = True
    db.flush()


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
