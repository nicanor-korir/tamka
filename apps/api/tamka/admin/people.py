"""People, roles, the role audit log and reviewer quality for the admin console (A-01).

Admins see whole email addresses here (docs/09 → Who sees what). Grants and revokes follow the
CLI's rules (`tamka.auth.grants`), never take away the last admin or the caller's own admin role,
and are written to the append-only `role_events` with the admin as `actor_id`.

C-01: a grant that changed something emails the person a sign-in link (A6; the invitation's
72-hour link, "You can now review <language>"), unless the admin unticks it; removing a reviewer's
last language removes the reviewer role too (A7), logged as a second `revoked` event.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime
from typing import cast
from urllib.parse import urlencode

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tamka.auth import grants
from tamka.auth.magic import create_magic_link
from tamka.core.errors import ApiError
from tamka.core.settings import Settings
from tamka.models import (
    DecisionKind,
    Language,
    ReviewDecision,
    ReviewerLanguage,
    ReviewTask,
    RoleEvent,
    User,
    UserRole,
    UserRoleGrant,
)
from tamka.trust import emails
from tamka.trust.applications import INVITE_LINK_TTL, WELCOME_PATH, approval_outcomes

from .schemas import (
    ConsoleRole,
    EventPerson,
    GrantIn,
    PeoplePage,
    Person,
    PersonLanguage,
    ReviewerQuality,
    RevokeIn,
    RoleChangeOut,
    RoleEventOut,
    RoleEventsPage,
)

STAFF_ROLES = (UserRole.reviewer, UserRole.admin)


def _like(q: str) -> str:
    """`q` as a literal ILIKE pattern (its % and _ match themselves)."""
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def people_rows(db: Session, users: list[User], me: uuid.UUID) -> list[Person]:
    """Roles, languages and the last decision of `users`: three queries for the whole page."""
    ids = [u.id for u in users]
    roles: dict[uuid.UUID, set[str]] = defaultdict(set)
    for user_id, role in db.execute(
        select(UserRoleGrant.user_id, UserRoleGrant.role).where(
            UserRoleGrant.user_id.in_(ids), UserRoleGrant.role.in_(STAFF_ROLES)
        )
    ):
        roles[user_id].add(role.value)
    langs: dict[uuid.UUID, list[PersonLanguage]] = defaultdict(list)
    for row in db.scalars(
        select(ReviewerLanguage)
        .where(ReviewerLanguage.user_id.in_(ids))
        .order_by(ReviewerLanguage.lang, ReviewerLanguage.dialect)
    ):
        langs[row.user_id].append(
            PersonLanguage(lang=row.lang, dialect=row.dialect, is_lead=row.is_lead, area=row.area)
        )
    last = dict(
        db.execute(
            select(ReviewDecision.reviewer_id, func.max(ReviewDecision.created_at))
            .where(ReviewDecision.reviewer_id.in_(ids))
            .group_by(ReviewDecision.reviewer_id)
        ).all()
    )
    return [
        Person(
            id=u.id,
            email=u.email,
            created_at=u.created_at,
            roles=sorted(roles[u.id]),  # type: ignore[arg-type]
            languages=langs[u.id],
            last_decision_at=last.get(u.id),
            you=u.id == me,
            deletion_due_at=u.deletion_due_at,
        )
        for u in users
    ]


def list_people(
    db: Session, me: uuid.UUID, *, q: str, role: str, lang: str, limit: int, offset: int
) -> PeoplePage:
    """Everyone who holds a role (admins first, then by email), or, with `q`, every account whose
    email contains `q` (to find a learner to make a reviewer). `role` and `lang` narrow it.
    Accounts whose deletion is final (M8-03) are never listed; scheduled ones are, with the date."""
    stmt = select(User).where(User.deleted_at.is_(None))
    q = q.strip()
    if q:
        stmt = stmt.where(User.email.ilike(_like(q), escape="\\"))
    elif not role and not lang:
        stmt = stmt.where(
            select(UserRoleGrant.user_id)
            .where(UserRoleGrant.user_id == User.id, UserRoleGrant.role.in_(STAFF_ROLES))
            .exists()
        )
    if role == "lead":
        stmt = stmt.where(
            select(ReviewerLanguage.user_id)
            .where(
                ReviewerLanguage.user_id == User.id,
                ReviewerLanguage.is_lead.is_(True),
                *([ReviewerLanguage.lang == lang] if lang else []),
            )
            .exists()
        )
    elif role in ("reviewer", "admin"):
        stmt = stmt.where(
            select(UserRoleGrant.user_id)
            .where(UserRoleGrant.user_id == User.id, UserRoleGrant.role == UserRole(role))
            .exists()
        )
    if lang and role != "lead":
        stmt = stmt.where(
            select(ReviewerLanguage.user_id)
            .where(ReviewerLanguage.user_id == User.id, ReviewerLanguage.lang == lang)
            .exists()
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    is_admin = (
        select(UserRoleGrant.user_id)
        .where(UserRoleGrant.user_id == User.id, UserRoleGrant.role == UserRole.admin)
        .exists()
    )
    users = list(
        db.scalars(stmt.order_by(is_admin.desc(), User.email, User.id).limit(limit).offset(offset))
    )
    return PeoplePage(
        people=people_rows(db, users, me), total=total, limit=limit, offset=offset, q=q
    )


def person(db: Session, user: User, me: uuid.UUID) -> Person:
    return people_rows(db, [user], me)[0]


def _language(db: Session, lang: str | None) -> str:
    if not lang:
        raise ApiError(400, "language_required", "Pick a language for a reviewer or lead role.")
    if db.get(Language, lang) is None:
        raise ApiError(404, "language_not_found", f"There's no language {lang}.")
    return lang


ADMIN_PATH = "/admin"


def _grant_email(
    db: Session, settings: Settings, user: User, role: str, lang: str | None
) -> bool | None:
    """A6: a sign-in link for the person just granted `role` (the invitation's 72 hours), with
    "You can now review <language>". Commits the link first. None: not sent (a closed account, or
    no email); False: the provider failed (the grant stands)."""
    if not user.email or user.deletion_due_at is not None or user.deleted_at is not None:
        return None
    address = str(user.email)
    token = create_magic_link(db, address, ttl=INVITE_LINK_TTL)
    db.commit()  # the role and the link exist before the email that points at them goes out
    web = settings.web_base_url.rstrip("/")
    after = ADMIN_PATH if role == "admin" else WELCOME_PATH
    link = f"{web}/auth/callback?{urlencode({'token': token, 'next': after})}"
    language = db.get(Language, lang) if lang else None
    message = emails.role_granted(
        address,
        role=role,
        lang_name=language.name if language else lang,
        link=link,
        hours=int(INVITE_LINK_TTL.total_seconds() // 3600),
        web=web,
    )
    return emails.send_soft(settings, message, "role_granted")


def grant(db: Session, actor: uuid.UUID, body: GrantIn, settings: Settings) -> RoleChangeOut:
    """Grant a role (creating the account if the email has none, as the CLI does). Logged only
    when something changed; then, unless `send_email` is off, the person gets a sign-in link
    (A6). The event records whether it went out."""
    lang = None if body.role == "admin" else _language(db, body.lang)  # before any account
    existing = grants.find_user(db, body.email)
    user = existing or grants.find_or_create_user(db, body.email)
    if lang is None:
        changed = db.get(UserRoleGrant, (user.id, UserRole.admin)) is None
        grants.grant_role(db, user, UserRole.admin)
    else:
        row = db.get(ReviewerLanguage, (user.id, lang, body.dialect))
        had_role = db.get(UserRoleGrant, (user.id, UserRole.reviewer)) is not None
        lead = body.role == "lead"
        changed = not had_role or row is None or (lead and not row.is_lead)
        grants.grant_reviewer(db, user, lang, body.dialect, lead=lead)
    emailed: bool | None = None
    if changed and body.send_email:
        emailed = _grant_email(db, settings, user, body.role, lang)
    if changed:
        grants.log_role_event(
            db,
            "granted",
            body.role,
            lang=lang,
            user_id=user.id,
            actor_id=actor,
            emailed=bool(emailed),
        )
    db.commit()
    return RoleChangeOut(
        changed=changed,
        created_account=existing is None,
        person=person(db, user, actor),
        emailed=emailed,
    )


def revoke(db: Session, actor: uuid.UUID, body: RevokeIn) -> RoleChangeOut:
    """Take a role away: `lead` (the flag only, for `lang`), `reviewer` with `lang` (that
    language only; the role stays, as in the CLI) or without (the role and every language), or
    `admin` (never the last admin, never your own). Logged only when something changed."""
    user = db.get(User, body.user_id)
    if user is None or user.deleted_at is not None:
        raise ApiError(404, "user_not_found", "There's no such account.")
    lang: str | None = None
    role_removed = False
    try:
        if body.role == "lead":
            lang = _language(db, body.lang)
            changed = grants.revoke_lead(db, user, lang, body.dialect)
        elif body.role == "reviewer" and body.lang:
            lang = _language(db, body.lang)
            revoked = grants.revoke_language(db, user, lang, body.dialect)
            changed, role_removed = revoked.language, revoked.role
        else:
            changed = grants.revoke_role(db, user, UserRole(body.role), actor_id=actor)
    except grants.RoleError as exc:
        db.rollback()
        raise ApiError(exc.status, exc.code, exc.message) from exc
    if changed:
        grants.log_role_event(db, "revoked", body.role, lang=lang, user_id=user.id, actor_id=actor)
    if role_removed:  # A7: their last language, so the reviewer role went with it
        grants.log_role_event(db, "revoked", "reviewer", lang=None, user_id=user.id, actor_id=actor)
    db.commit()
    return RoleChangeOut(
        changed=changed or role_removed,
        created_account=False,
        person=person(db, user, actor),
        role_removed=role_removed,
    )


# ───────────── the audit log ─────────────


def role_events(
    db: Session, *, lang: str, event: str, role: str, before: int | None, limit: int
) -> RoleEventsPage:
    """Newest first, `limit` per page; `before` = the last id of the previous page."""
    stmt = select(RoleEvent)
    if lang:
        stmt = stmt.where(RoleEvent.lang == lang)
    if event:
        stmt = stmt.where(RoleEvent.event == event)
    if role:
        stmt = stmt.where(RoleEvent.role == role)
    if before is not None:
        stmt = stmt.where(RoleEvent.id < before)
    rows = list(db.scalars(stmt.order_by(RoleEvent.id.desc()).limit(limit + 1)))
    more = len(rows) > limit
    rows = rows[:limit]
    ids = {i for r in rows for i in (r.user_id, r.actor_id) if i is not None}
    accounts = {
        uid: (None if deleted else email, deleted is not None)
        for uid, email, deleted in db.execute(
            select(User.id, User.email, User.deleted_at).where(User.id.in_(ids))
        )
    }

    def who(user_id: uuid.UUID | None) -> EventPerson | None:
        if user_id is None:
            return None
        email, deleted = accounts.get(user_id, (None, False))
        return EventPerson(id=user_id, email=email, deleted=deleted)

    return RoleEventsPage(
        events=[
            RoleEventOut(
                id=r.id,
                event=r.event,  # type: ignore[arg-type]
                role=cast(ConsoleRole, r.role),
                lang=r.lang,
                user=who(r.user_id),
                actor=who(r.actor_id),
                emailed=r.emailed,
                created_at=r.created_at,
            )
            for r in rows
        ],
        next_before=rows[-1].id if more and rows else None,
    )


# ───────────── reviewer quality ─────────────


def reviewer_quality(db: Session, lang: str) -> list[ReviewerQuality]:
    """Per reviewer and language: decisions, approvals, how many approvals someone else later
    rejected or corrected (P7's agreement figure, `approval_outcomes`), and the last decision."""
    rl = select(ReviewerLanguage.lang, ReviewerLanguage.user_id, ReviewerLanguage.is_lead)
    if lang:
        rl = rl.where(ReviewerLanguage.lang == lang)
    leads: dict[tuple[str, uuid.UUID], bool] = {}
    for code, user_id, is_lead in db.execute(rl):
        leads[(code, user_id)] = leads.get((code, user_id), False) or bool(is_lead)
    # Anyone who decided in a language (an admin reviewing every language, someone whose language
    # was taken away) is listed too, so no decision goes unaccounted for.
    activity = select(
        ReviewTask.lang,
        ReviewDecision.reviewer_id,
        func.count(ReviewDecision.id).filter(ReviewDecision.decision != DecisionKind.skip),
        func.max(ReviewDecision.created_at),
    ).join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
    if lang:
        activity = activity.where(ReviewTask.lang == lang)
    stats: dict[tuple[str, uuid.UUID], tuple[int, datetime | None]] = {}
    for code, user_id, n, newest in db.execute(
        activity.group_by(ReviewTask.lang, ReviewDecision.reviewer_id)
    ):
        stats[(code, user_id)] = (n, newest)
        leads.setdefault((code, user_id), False)
    langs = sorted({code for code, _ in leads})
    outcomes = approval_outcomes(db, langs) if langs else {}
    user_ids = {user_id for _, user_id in leads}
    accounts = {
        uid: (None if deleted else email, deleted is not None)
        for uid, email, deleted in db.execute(
            select(User.id, User.email, User.deleted_at).where(User.id.in_(user_ids))
        )
    }
    out = []
    for (code, user_id), is_lead in leads.items():
        n, last = stats.get((code, user_id), (0, None))
        approvals, overturned = outcomes.get((code, user_id), (0, 0))
        out.append(
            ReviewerQuality(
                user_id=user_id,
                email=accounts.get(user_id, (None, False))[0],
                deleted=accounts.get(user_id, (None, False))[1],
                lang=code,
                is_lead=is_lead,
                decisions=n,
                approvals=approvals,
                overturned=overturned,
                last_active=last,
            )
        )
    out.sort(key=lambda r: (r.lang, not r.is_lead, -r.decisions, r.email or ""))
    return out
