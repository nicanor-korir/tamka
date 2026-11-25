"""C-01 cleanup wave: reviewer areas, ops heartbeats, progress indexes, daily-goal history

- `reviewer_languages.area` (A4): the dialect or area an applicant gave when they signed up to
  review (`reviewer_interest.dialect`, their own words, at most 80 characters), kept on their grant
  when a lead or admin invites them. Free text, separate from `dialect` (the review key, e.g.
  `standard`), so it never changes what someone may review.
- `ops_heartbeats` (A8): the nightly backup and the review export report each run here
  (`python -m tamka.admin heartbeat <job> ok|failed "<detail>"`, called by `backup.sh nightly` and
  `export-reviews.sh heartbeat`), so `/admin` shows "last backup / last export, N hours ago". No
  personal data: the job, when it finished, whether it worked and a short scrubbed summary.
- Indexes for the Progress reads (A13): attempts, lesson completions and review sessions by learner
  (partial per `user_id` / `guest_id`, like `cards`), review logs by card and by attempt.
- `enrolment_goals` (A14): each course's daily goal from the day it took effect (the learner's
  local date), so `/progress` judges a past day against the goal of that day. Backfilled with one
  row per enrolment (its current goal, from the day it was created).

Revision ID: 0023_cleanup
Revises: 0022_observability
Create Date: 2026-11-25 05:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0023_cleanup"
down_revision: str | None = "0022_observability"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (name, table, columns, partial WHERE or None)
INDEXES = (
    ("attempts_user_time", "attempts", ["user_id", "created_at"], "user_id IS NOT NULL"),
    ("attempts_guest_time", "attempts", ["guest_id", "created_at"], "guest_id IS NOT NULL"),
    (
        "lesson_completions_user",
        "lesson_completions",
        ["user_id", "lesson_id", "completed_at"],
        "user_id IS NOT NULL",
    ),
    (
        "lesson_completions_guest",
        "lesson_completions",
        ["guest_id", "lesson_id", "completed_at"],
        "guest_id IS NOT NULL",
    ),
    (
        "review_sessions_user",
        "review_sessions",
        ["user_id", "lang", "completed_at"],
        "user_id IS NOT NULL",
    ),
    (
        "review_sessions_guest",
        "review_sessions",
        ["guest_id", "lang", "completed_at"],
        "guest_id IS NOT NULL",
    ),
    ("review_logs_card", "review_logs", ["card_id", "reviewed_at"], None),
    ("review_logs_attempt", "review_logs", ["attempt_id"], "attempt_id IS NOT NULL"),
)


def upgrade() -> None:
    op.add_column("reviewer_languages", sa.Column("area", sa.Text(), nullable=True))
    op.create_check_constraint(
        "reviewer_languages_area_check",
        "reviewer_languages",
        "area IS NULL OR char_length(area) <= 80",
    )

    op.create_table(
        "ops_heartbeats",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("job", sa.Text(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "finished_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("job IN ('backup', 'export')", name="ops_heartbeats_job_check"),
        sa.CheckConstraint(
            "detail IS NULL OR char_length(detail) <= 200", name="ops_heartbeats_detail_check"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ops_heartbeats_job_time", "ops_heartbeats", ["job", "finished_at"])

    for name, table, columns, where in INDEXES:
        op.create_index(
            name,
            table,
            columns,
            postgresql_where=sa.text(where) if where else None,
        )

    op.create_table(
        "enrolment_goals",
        sa.Column("enrolment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("effective_on", sa.Date(), nullable=False),
        sa.Column("daily_min", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("daily_min BETWEEN 1 AND 240", name="enrolment_goals_daily_min_check"),
        sa.ForeignKeyConstraint(["enrolment_id"], ["enrolments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("enrolment_id", "effective_on"),
    )
    # Backfill: each course's current goal, from the day it was created (UTC: the learner's zone
    # may be one Postgres doesn't know). Days before a course's first row use that row's goal.
    op.execute(
        "INSERT INTO enrolment_goals (enrolment_id, effective_on, daily_min) "
        "SELECT id, (created_at AT TIME ZONE 'UTC')::date, LEAST(GREATEST(daily_min, 1), 240) "
        "FROM enrolments"
    )


def downgrade() -> None:
    op.drop_table("enrolment_goals")
    for name, table, _columns, _where in reversed(INDEXES):
        op.drop_index(name, table_name=table)
    op.drop_index("ops_heartbeats_job_time", table_name="ops_heartbeats")
    op.drop_table("ops_heartbeats")
    op.drop_constraint("reviewer_languages_area_check", "reviewer_languages", type_="check")
    op.drop_column("reviewer_languages", "area")
