"""review decision 'revoke': a reviewer withdraws an approval (owner trust audit, 2026-11-23)

The owner approved the Gĩkũyũ seed content but is not a native Gĩkũyũ speaker, so those approvals
are withdrawn: the item or lexeme goes back to pending_review and the decision is kept as a record.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-23 05:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Postgres allows ADD VALUE inside a transaction (the value is usable after commit).
    op.execute("ALTER TYPE decision_kind ADD VALUE IF NOT EXISTS 'revoke'")


def downgrade() -> None:
    # Enum values can't be dropped: rebuild the type without 'revoke'.
    op.execute("DELETE FROM review_decisions WHERE decision = 'revoke'")
    op.execute("ALTER TYPE decision_kind RENAME TO decision_kind_old")
    op.execute("CREATE TYPE decision_kind AS ENUM ('approve', 'edit', 'reject', 'skip')")
    op.execute(
        "ALTER TABLE review_decisions ALTER COLUMN decision TYPE decision_kind "
        "USING decision::text::decision_kind"
    )
    op.execute("DROP TYPE decision_kind_old")
