"""reviewer interest: people who offered to review a language (owner decision 2026-11-23)

Gĩkũyũ is coming soon until native reviewers check its content; its onboarding card asks speakers
to help. Personal data (docs/09 → Reviewer interest): kept until the person is contacted or
declines, then deleted with the admin CLI.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-23 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reviewer_interest",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column("lang", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("contacted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["lang"], ["languages.code"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", "lang"),
    )


def downgrade() -> None:
    op.drop_table("reviewer_interest")
