"""Roles (M5-02): learner (implicit) | reviewer | admin. Reviewers review only their languages.

docs/04-DATA-MODEL.md → Roles. Grant roles in the admin console (`/admin/people`, A-01) or with the
admin CLI: `python -m tamka.admin`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from tamka.auth.session import CurrentLearner, DbSession
from tamka.core.errors import ApiError
from tamka.models import ReviewerLanguage, UserRole, UserRoleGrant


@dataclass(frozen=True)
class Reviewer:
    user_id: uuid.UUID
    is_admin: bool
    # lang → dialects the reviewer may review
    languages: dict[str, set[str]] = field(default_factory=dict)
    # languages where this reviewer is a lead (their approval counts as two)
    leads: set[str] = field(default_factory=set)

    def can_review(self, lang: str) -> bool:
        return self.is_admin or lang in self.languages

    def check(self, lang: str) -> None:
        if not self.can_review(lang):
            raise ApiError(403, "language_not_assigned", f"You don't review {lang}.")


def roles_of(db: Session, user_id: uuid.UUID) -> set[UserRole]:
    return set(db.scalars(select(UserRoleGrant.role).where(UserRoleGrant.user_id == user_id)))


def reviewer_languages(db: Session, user_id: uuid.UUID) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for lang, dialect in db.execute(
        select(ReviewerLanguage.lang, ReviewerLanguage.dialect).where(
            ReviewerLanguage.user_id == user_id
        )
    ):
        out.setdefault(lang, set()).add(dialect)
    return out


def require_reviewer(learner: CurrentLearner, db: DbSession) -> Reviewer:
    """403 forbidden_role unless signed in as a user with the reviewer (or admin) role."""
    if learner.kind != "user":
        raise ApiError(403, "forbidden_role", "Reviewing needs a reviewer account.")
    roles = roles_of(db, learner.id)
    is_admin = UserRole.admin in roles
    if not is_admin and UserRole.reviewer not in roles:
        raise ApiError(403, "forbidden_role", "Reviewing needs a reviewer account.")
    leads = set(
        db.scalars(
            select(ReviewerLanguage.lang).where(
                ReviewerLanguage.user_id == learner.id, ReviewerLanguage.is_lead.is_(True)
            )
        )
    )
    return Reviewer(learner.id, is_admin, reviewer_languages(db, learner.id), leads)


CurrentReviewer = Annotated[Reviewer, Depends(require_reviewer)]


@dataclass(frozen=True)
class Admin:
    """A signed-in admin (the owner console, A-01)."""

    user_id: uuid.UUID


def require_admin(learner: CurrentLearner, db: DbSession) -> Admin:
    """401 without a session; 403 forbidden_role for anyone who isn't an admin (leads included)."""
    if learner.kind != "user" or UserRole.admin not in roles_of(db, learner.id):
        raise ApiError(403, "forbidden_role", "The admin console is for admins.")
    return Admin(learner.id)


CurrentAdmin = Annotated[Admin, Depends(require_admin)]
