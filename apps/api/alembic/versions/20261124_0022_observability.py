"""observability (M7-03): product analytics events and caught errors

- `analytics_events`: first-party product analytics (`lesson_started`, `lesson_completed`,
  `answer_checked`, `review_completed`, `report_sent`), pseudonymous (docs/09 → Product
  analytics): an `actor_key` (HMAC of the learner, rotated) instead of any id; no email, IP
  address, user agent or free text. CHECKs keep content ids and codes id-shaped. Append-only (a
  trigger), except the retention purge: a DELETE inside a transaction that ran
  `SET LOCAL tamka.purging = 'on'` (python -m tamka.admin purge-analytics).
- `error_events`: unhandled API exceptions and browser error reports, scrubbed, for
  /admin/errors; kept 30 days by the same purge.

Revision ID: 0022_observability
Revises: 0021_soft_deletion
Create Date: 2026-11-24 23:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0022_observability"
down_revision: str | None = "0021_soft_deletion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EVENT_NAMES = (
    "'lesson_started', 'lesson_completed', 'answer_checked', 'review_completed', 'report_sent'"
)
DURATION_BUCKETS = (
    "'0-2s', '2-5s', '5-10s', '10-30s', '30s+', '0-1m', '1-3m', '3-5m', '5-10m', '10-20m', '20m+'"
)

GUARD = """
CREATE FUNCTION analytics_events_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' AND current_setting('tamka.purging', true) = 'on' THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END; $$ LANGUAGE plpgsql
"""


def upgrade() -> None:
    op.create_table(
        "analytics_events",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("actor_key", sa.Text(), nullable=False),
        sa.Column("learner_kind", sa.Text(), nullable=False),
        sa.Column("client", sa.Text(), server_default=sa.text("'web'"), nullable=False),
        sa.Column("device", sa.Text(), nullable=True),
        sa.Column("lang", sa.Text(), nullable=True),
        sa.Column("unit_id", sa.Text(), nullable=True),
        sa.Column("lesson_id", sa.Text(), nullable=True),
        sa.Column("item_id", sa.Text(), nullable=True),
        sa.Column("item_type", sa.Text(), nullable=True),
        sa.Column("context", sa.Text(), nullable=True),
        sa.Column("verdict", sa.Text(), nullable=True),
        sa.Column("correct", sa.Boolean(), nullable=True),
        sa.Column("duration_bucket", sa.Text(), nullable=True),
        sa.Column("item_count", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.CheckConstraint(f"name IN ({EVENT_NAMES})", name="analytics_events_name_check"),
        sa.CheckConstraint("actor_key ~ '^[0-9a-f]{32}$'", name="analytics_events_actor_key_check"),
        sa.CheckConstraint(
            "learner_kind IN ('guest', 'user')", name="analytics_events_learner_kind_check"
        ),
        sa.CheckConstraint(
            "client IN ('web', 'offline_sync')", name="analytics_events_client_check"
        ),
        sa.CheckConstraint(
            "device IS NULL OR device IN ('mobile', 'desktop')",
            name="analytics_events_device_check",
        ),
        sa.CheckConstraint(
            "context IS NULL OR context IN ('lesson', 'review')",
            name="analytics_events_context_check",
        ),
        sa.CheckConstraint(
            "verdict IS NULL OR verdict IN ('correct', 'almost', 'incorrect', 'skipped')",
            name="analytics_events_verdict_check",
        ),
        sa.CheckConstraint(
            f"duration_bucket IS NULL OR duration_bucket IN ({DURATION_BUCKETS})",
            name="analytics_events_duration_bucket_check",
        ),
        sa.CheckConstraint(
            "coalesce(lang, '') ~ '^[A-Za-z0-9-]{0,16}$'"
            " AND coalesce(unit_id, '') ~ '^[A-Za-z0-9._-]{0,64}$'"
            " AND coalesce(lesson_id, '') ~ '^[A-Za-z0-9._-]{0,64}$'"
            " AND coalesce(item_id, '') ~ '^[A-Za-z0-9._-]{0,64}$'"
            " AND coalesce(item_type, '') ~ '^[a-z_]{0,32}$'"
            " AND coalesce(reason, '') ~ '^[a-z_]{0,40}$'",
            name="analytics_events_codes_check",
        ),
        sa.CheckConstraint(
            "item_count IS NULL OR item_count BETWEEN 0 AND 1000",
            name="analytics_events_item_count_check",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("analytics_events_name_time", "analytics_events", ["name", "occurred_at"])
    op.create_index("analytics_events_time", "analytics_events", ["occurred_at"])
    op.execute(GUARD)
    op.execute(
        "CREATE TRIGGER analytics_events_append_only BEFORE UPDATE OR DELETE ON analytics_events "
        "FOR EACH ROW EXECUTE FUNCTION analytics_events_guard()"
    )
    op.execute(
        "CREATE TRIGGER analytics_events_no_truncate BEFORE TRUNCATE ON analytics_events "
        "FOR EACH STATEMENT EXECUTE FUNCTION analytics_events_guard()"
    )

    op.create_table(
        "error_events",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("route", sa.Text(), nullable=True),
        sa.Column("status", sa.Integer(), nullable=True),
        sa.Column("release", sa.Text(), nullable=True),
        sa.Column("request_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("source IN ('api', 'web')", name="error_events_source_check"),
        sa.CheckConstraint("fingerprint ~ '^[0-9a-f]{16}$'", name="error_events_fingerprint_check"),
        sa.CheckConstraint(
            "char_length(kind) <= 64 AND char_length(message) <= 300"
            " AND char_length(coalesce(route, '')) <= 200"
            " AND char_length(coalesce(release, '')) <= 64"
            " AND char_length(coalesce(request_id, '')) <= 32",
            name="error_events_size_check",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("error_events_time", "error_events", ["created_at"])
    op.create_index("error_events_fingerprint", "error_events", ["fingerprint", "created_at"])


def downgrade() -> None:
    op.drop_table("error_events")
    op.drop_table("analytics_events")  # drops its triggers too
    op.execute("DROP FUNCTION analytics_events_guard()")
