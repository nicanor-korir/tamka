"""eval results: split, status (unsupported ≠ 0), lookup share; run metadata (M6-03)

- eval_results.split (smoke | public-heldout | clean) joins the primary key: the same system and
  pair can be scored on several splits in one run, and /quality labels each one.
- eval_results.status: 'ok' or 'unsupported'. An unsupported pair (NLLB has no Kalenjin) has no
  value, never 0; value is nullable and required only when status = 'ok'.
- eval_results.set_name, ci via ci_low/ci_high (existing), ref_in_lexicon (share of references
  that are lexicon entries the system reads: a lookup warning).
- eval_runs: sets_frozen, git_dirty, hardware, timings_s, imported from the run JSON.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-23 04:10:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "eval_runs", sa.Column("sets_frozen", sa.Boolean(), nullable=False, server_default="true")
    )
    op.add_column(
        "eval_runs", sa.Column("git_dirty", sa.Boolean(), nullable=False, server_default="false")
    )
    op.add_column("eval_runs", sa.Column("hardware", JSONB(), nullable=True))
    op.add_column("eval_runs", sa.Column("timings_s", JSONB(), nullable=True))

    op.add_column(
        "eval_results", sa.Column("split", sa.Text(), nullable=False, server_default="smoke")
    )
    op.add_column(
        "eval_results", sa.Column("status", sa.Text(), nullable=False, server_default="ok")
    )
    op.add_column("eval_results", sa.Column("set_name", sa.Text(), nullable=True))
    op.add_column("eval_results", sa.Column("ref_in_lexicon", sa.REAL(), nullable=True))
    op.alter_column("eval_results", "value", existing_type=sa.REAL(), nullable=True)
    op.create_check_constraint(
        "eval_results_split_check",
        "eval_results",
        "split IN ('smoke', 'public-heldout', 'clean')",
    )
    op.create_check_constraint(
        "eval_results_status_check",
        "eval_results",
        "(status = 'ok' AND value IS NOT NULL) OR (status = 'unsupported' AND value IS NULL)",
    )
    op.drop_constraint("eval_results_pkey", "eval_results", type_="primary")
    op.create_primary_key(
        "eval_results_pkey",
        "eval_results",
        ["run_id", "system_id", "lang_pair", "split", "task", "metric"],
    )


def downgrade() -> None:
    op.execute("DELETE FROM eval_results WHERE status <> 'ok' OR split <> 'smoke'")
    op.drop_constraint("eval_results_pkey", "eval_results", type_="primary")
    op.create_primary_key(
        "eval_results_pkey", "eval_results", ["run_id", "system_id", "lang_pair", "task", "metric"]
    )
    op.drop_constraint("eval_results_status_check", "eval_results", type_="check")
    op.drop_constraint("eval_results_split_check", "eval_results", type_="check")
    op.alter_column("eval_results", "value", existing_type=sa.REAL(), nullable=False)
    for column in ("ref_in_lexicon", "set_name", "status", "split"):
        op.drop_column("eval_results", column)
    for column in ("timings_s", "hardware", "git_dirty", "sets_frozen"):
        op.drop_column("eval_runs", column)
