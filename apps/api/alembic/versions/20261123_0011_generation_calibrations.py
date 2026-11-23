"""generation calibrations: imported calibration reports of the generation checks (M8-01)

Owner decision 2026-11-23: once ≥ 50 generated drafts are reviewed, /quality's "Caught by
auto-checks" comes from the latest calibration report (`ml/reports/generation-calibration.json`,
imported by `python -m tamka.evals.load … --calibration …`). One row per report id (a content
hash), immutable; the whole report is kept as JSON.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-23 14:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "generation_calibrations",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("min_reviewed", sa.Integer(), nullable=False),
        sa.Column("n_reviewed", sa.Integer(), nullable=False),
        sa.Column("measured", sa.Boolean(), nullable=False),
        sa.Column("caught_by_auto_checks", sa.REAL(), nullable=True),
        sa.Column("report", JSONB(), nullable=False),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "measured OR caught_by_auto_checks IS NULL",
            name="generation_calibrations_measured_check",
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("generation_calibrations")
