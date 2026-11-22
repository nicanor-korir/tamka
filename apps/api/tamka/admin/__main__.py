"""Admin CLI (M5-02): grant and revoke roles and reviewer languages.

    uv run python -m tamka.admin grant <email> reviewer --lang ki --dialect standard [--lead]
    uv run python -m tamka.admin grant <email> admin
    uv run python -m tamka.admin revoke <email> reviewer [--lang ki [--dialect standard]] [--lead]
    uv run python -m tamka.admin list

The user is created if the email has no account yet; they sign in with a magic link.
`--lead` makes the reviewer a lead for that language: one approval from a lead counts as two.
`revoke ... --lead --lang ki` removes only the lead flag.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from tamka.core.db import get_engine
from tamka.models import Language, ReviewerLanguage, User, UserRole, UserRoleGrant
from tamka.text import nfc


def _user(db: Session, email: str, *, create: bool) -> User | None:
    email = nfc(email).strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None and create:
        user = User(email=email)
        db.add(user)
        db.flush()
    return user


def grant(
    db: Session, email: str, role: str, lang: str | None, dialect: str, lead: bool = False
) -> str:
    user = _user(db, email, create=True)
    assert user is not None
    role_enum = UserRole(role)
    if db.get(UserRoleGrant, (user.id, role_enum)) is None:
        db.add(UserRoleGrant(user_id=user.id, role=role_enum))
    if role_enum is UserRole.reviewer:
        if lang is None:
            raise SystemExit("reviewers need --lang (e.g. --lang ki)")
        if db.get(Language, lang) is None:
            raise SystemExit(f"unknown language {lang}")
        row = db.get(ReviewerLanguage, (user.id, lang, dialect))
        if row is None:
            row = ReviewerLanguage(user_id=user.id, lang=lang, dialect=dialect, is_lead=lead)
            db.add(row)
        elif lead:
            row.is_lead = True
    elif lead:
        raise SystemExit("--lead only applies to reviewers")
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
        return f"{user.email} is no longer a lead for {lang}"
    if role == "reviewer" and lang is not None:
        stmt = delete(ReviewerLanguage).where(
            ReviewerLanguage.user_id == user.id, ReviewerLanguage.lang == lang
        )
        if dialect is not None:
            stmt = stmt.where(ReviewerLanguage.dialect == dialect)
        db.execute(stmt)
        return f"removed {lang}{'/' + dialect if dialect else ''} from {user.email}"
    db.execute(
        delete(UserRoleGrant).where(
            UserRoleGrant.user_id == user.id, UserRoleGrant.role == UserRole(role)
        )
    )
    if role == "reviewer":
        db.execute(delete(ReviewerLanguage).where(ReviewerLanguage.user_id == user.id))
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
    args = parser.parse_args(argv)
    with Session(get_engine()) as db:
        if args.cmd == "grant":
            print(grant(db, args.email, args.role, args.lang, args.dialect, args.lead))
        elif args.cmd == "revoke":
            print(revoke(db, args.email, args.role, args.lang, args.dialect, args.lead))
        else:
            print("\n".join(listing(db)) or "no roles granted yet")
        db.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
