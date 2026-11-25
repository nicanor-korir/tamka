"""phone number + SMS code sign-in (M8-05)

- `users.phone`: a sign-in phone number in E.164 (`users_phone_e164_check`), or none. Unique
  among accounts not finally deleted (`users_phone_live`), like the email, so a number a deleted
  account kept (`retain`) can sign up again as a new account.
- `phone_codes`: one row per code texted. Only HMACs (with a key derived from SESSION_SECRET) of
  the number and of the code; the session that asked for it (a guest, or an account adding a
  phone: exactly one, `phone_codes_learner_check`); when it expires (10 minutes), how many wrong
  tries it has had (5 burn it) and when it was used. The API deletes rows older than two days.

Revision ID: 0023_phone_sign_in
Revises: 0022_observability
Create Date: 2026-11-25 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0023_phone_sign_in"
down_revision: str | None = "0022_observability"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("phone", sa.Text(), nullable=True))
    op.create_check_constraint("users_phone_e164_check", "users", r"phone ~ '^\+[1-9][0-9]{7,14}$'")
    op.create_index(
        "users_phone_live",
        "users",
        ["phone"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "phone_codes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("phone_hash", sa.Text(), nullable=False),
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("guest_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(user_id IS NULL) <> (guest_id IS NULL)", name="phone_codes_learner_check"
        ),
        sa.CheckConstraint("attempts >= 0", name="phone_codes_attempts_check"),
        sa.ForeignKeyConstraint(["guest_id"], ["guests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("phone_codes_phone_created", "phone_codes", ["phone_hash", "created_at"])


def downgrade() -> None:
    op.drop_table("phone_codes")
    op.drop_index("users_phone_live", table_name="users")
    op.drop_constraint("users_phone_e164_check", "users", type_="check")
    op.drop_column("users", "phone")
