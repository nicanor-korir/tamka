"""reviewer sign-up pipeline (P7): what applicants tell us, and an append-only role audit log

- `reviewer_interest.proficiency` (`native | fluent`; NULL for rows from before P7, the form asks
  for it since), `reviewer_interest.dialect` (free text, at most 80 characters: the area for Nandi,
  the city or estate for Sheng) and `reviewer_interest.can_record` ("I can record audio").
- `role_events`: who invited or declined an applicant, or granted or revoked a reviewer role, for
  which language and role, and when (docs/09 → Reviewer interest). No email address: the person is
  a user id (NULL for a declined applicant, who has no account), the actor a user id (NULL for the
  admin CLI). Append-only, like `voice_events`.

Revision ID: 0019_reviewer_signup
Revises: 0018_word_probe_runs
Create Date: 2026-11-24 22:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0019_reviewer_signup"
down_revision: str | None = "0018_word_probe_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("reviewer_interest", sa.Column("proficiency", sa.Text(), nullable=True))
    op.add_column("reviewer_interest", sa.Column("dialect", sa.Text(), nullable=True))
    op.add_column(
        "reviewer_interest",
        sa.Column("can_record", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_check_constraint(
        "reviewer_interest_proficiency_check",
        "reviewer_interest",
        "proficiency IS NULL OR proficiency IN ('native', 'fluent')",
    )
    op.create_check_constraint(
        "reviewer_interest_dialect_check",
        "reviewer_interest",
        "dialect IS NULL OR char_length(dialect) <= 80",
    )

    op.create_table(
        "role_events",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("lang", sa.Text(), nullable=True),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        sa.Column("emailed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "event IN ('invited', 'declined', 'granted', 'revoked')",
            name="role_events_event_check",
        ),
        sa.CheckConstraint("role IN ('reviewer', 'lead', 'admin')", name="role_events_role_check"),
        sa.ForeignKeyConstraint(["lang"], ["languages.code"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("role_events_lang", "role_events", ["lang", "created_at"])
    # forbid_any_mutation() exists since 0013 (voice_events).
    op.execute(
        "CREATE TRIGGER role_events_no_update BEFORE UPDATE OR DELETE ON role_events "
        "FOR EACH ROW EXECUTE FUNCTION forbid_any_mutation()"
    )
    op.execute(
        "CREATE TRIGGER role_events_no_truncate BEFORE TRUNCATE ON role_events "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_any_mutation()"
    )


def downgrade() -> None:
    op.drop_table("role_events")  # drops its triggers too
    op.drop_constraint("reviewer_interest_dialect_check", "reviewer_interest", type_="check")
    op.drop_constraint("reviewer_interest_proficiency_check", "reviewer_interest", type_="check")
    op.drop_column("reviewer_interest", "can_record")
    op.drop_column("reviewer_interest", "dialect")
    op.drop_column("reviewer_interest", "proficiency")
