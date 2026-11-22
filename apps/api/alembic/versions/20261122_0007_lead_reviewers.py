"""lead reviewers (owner decision 2026-11-22)

A per-language lead flag on reviewer_languages: one approval from a lead counts as two.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-22 18:33:35.753412
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "reviewer_languages",
        sa.Column("is_lead", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("reviewer_languages", "is_lead")
