"""attempts.idempotency_key (owner decision 2026-11-23, raised by M7-02)

The offline queue can retry a sync whose response was lost after the server stored the attempt.
Clients now send a UUID per answer (`idempotency_key` in the POST /attempts body); the same key
from the same learner returns the original verdict instead of logging the answer again.

- `attempts.idempotency_key uuid NULL` (NULL for older clients and rows logged before this);
- unique per learner: (user_id, idempotency_key) and (guest_id, idempotency_key), partial on the
  owner column being set and the key being present.

The attempt log stays append-only: adding a column fires no row trigger, and the guest -> user
merge exception (0004) already compares every column except user_id/guest_id, so a merge still
can't change a key.

Revision ID: 0014_idempotency
Revises: 0013
Create Date: 2026-11-23 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# Named distinctly (not "0014"): another branch may add a 0014; renumber when linearising.
revision: str = "0014_idempotency"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("attempts", sa.Column("idempotency_key", sa.UUID(), nullable=True))
    op.create_index(
        "attempts_user_idempotency_key",
        "attempts",
        ["user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL AND idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "attempts_guest_idempotency_key",
        "attempts",
        ["guest_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("guest_id IS NOT NULL AND idempotency_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("attempts_guest_idempotency_key", table_name="attempts")
    op.drop_index("attempts_user_idempotency_key", table_name="attempts")
    # Dropping a column is DDL: the append-only row trigger doesn't fire.
    op.drop_column("attempts", "idempotency_key")
