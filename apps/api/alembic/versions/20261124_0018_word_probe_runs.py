"""word_probe_runs: imported word-knowledge probe runs (P6)

`python -m tamka_ml.evals.probe` asks the model the English meaning of every verified word and
scores each answer against the gloss (correct / partial / wrong / abstained). Its record
(`evals/results/probe-<id>.json`, `kind: "word-probe"`) is imported by `python -m tamka.evals.load`
with the eval runs: one row per run id, immutable; the whole record is kept as JSON. /quality
shows, per language, the newest run that probed it.

Revision ID: 0018_word_probe_runs
Revises: 0017_lexeme_provenance
Create Date: 2026-11-24 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0018_word_probe_runs"
down_revision: str | None = "0017_lexeme_provenance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "word_probe_runs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("record", JSONB(), nullable=False),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("word_probe_runs")
