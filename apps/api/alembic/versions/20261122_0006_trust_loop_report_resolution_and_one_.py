"""trust loop: report resolution and one open task per item (M5)

- reports get resolved_at / resolution / seen_at so learners get an in-app note (M5-04)
- at most one open review task per item; reports attach to it (docs/05 → Trust loop)

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-22 17:45:29.240560
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("reports", sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("reports", sa.Column("resolution", sa.Text(), nullable=True))
    op.add_column("reports", sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "reports_resolution_check",
        "reports",
        "resolution IS NULL OR resolution IN ('kept', 'corrected', 'removed')",
    )
    op.create_check_constraint(
        "review_tasks_status_check", "review_tasks", "status IN ('open', 'resolved')"
    )
    op.create_index(
        "review_tasks_one_open_per_item",
        "review_tasks",
        ["item_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open' AND item_id IS NOT NULL"),
    )
    op.create_index("review_tasks_queue", "review_tasks", ["lang", "status", "priority"])


def downgrade() -> None:
    op.drop_index("review_tasks_queue", table_name="review_tasks")
    op.drop_index("review_tasks_one_open_per_item", table_name="review_tasks")
    op.drop_constraint("review_tasks_status_check", "review_tasks", type_="check")
    op.drop_constraint("reports_resolution_check", "reports", type_="check")
    op.drop_column("reports", "seen_at")
    op.drop_column("reports", "resolution")
    op.drop_column("reports", "resolved_at")
