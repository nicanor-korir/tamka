"""guest timezone (M3-05)

Streak days are local days, so guests need a time zone too (users already have one).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-22 15:25:03.601128
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "guests",
        sa.Column(
            "timezone", sa.Text(), server_default=sa.text("'Africa/Nairobi'"), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("guests", "timezone")
