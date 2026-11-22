"""attempts truncate guard (M2-03)

Row triggers don't fire on TRUNCATE, so add a statement-level guard. The attempt log is
append-only: UPDATE, DELETE and TRUNCATE are all rejected.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-22 14:53:25.545223
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE TRIGGER attempts_no_truncate BEFORE TRUNCATE ON attempts "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS attempts_no_truncate ON attempts")
