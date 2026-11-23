"""reviewer audio: voice consent, reviewer recordings and their audit log (M7-08, owner 2026-11-23)

Reviewers can record an item's audio in the desk after a one-time consent ("Donate your voice":
18+ and training use required; open dataset and credit optional). This adds:
- `voice_consents`: one row per consent given; the current one is the latest not withdrawn.
  Rows are never deleted; the only change allowed is withdrawing (set `withdrawn_at` once and
  clear `credit_name`);
- `voice_events`: an append-only log of consent_given | consent_withdrawn | recording_uploaded |
  recording_deleted (user id, asset id, item id; no audio, no other personal data);
- `audio_assets.recorded_by` and `audio_assets.consent_id`, and at most one recording per
  (reviewer, item).

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-23 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Withdrawing is the one change a consent row allows: withdrawn_at NULL → a time, and the credit
# name may be cleared. Everything else (and DELETE, TRUNCATE) raises. The IFs are nested because
# PL/pgSQL doesn't short-circuit: OLD/NEW have no fields on TRUNCATE.
CONSENT_GUARD = """
CREATE FUNCTION voice_consents_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF OLD.withdrawn_at IS NULL AND NEW.withdrawn_at IS NOT NULL
       AND (NEW.credit_name IS NULL OR NEW.credit_name = OLD.credit_name)
       AND (to_jsonb(NEW) - 'withdrawn_at' - 'credit_name')
         = (to_jsonb(OLD) - 'withdrawn_at' - 'credit_name')
    THEN
      RETURN NEW;
    END IF;
  END IF;
  RAISE EXCEPTION '% is append-only (withdrawing is the only change)', TG_TABLE_NAME;
END; $$ LANGUAGE plpgsql
"""
# forbid_mutation() reads attempts' columns, so other append-only tables get their own function.
APPEND_ONLY = """
CREATE FUNCTION forbid_any_mutation() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql
"""


def upgrade() -> None:
    op.create_table(
        "voice_consents",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("adult", sa.Boolean(), nullable=False),
        sa.Column("training", sa.Boolean(), nullable=False),
        sa.Column("open_dataset", sa.Boolean(), nullable=False),
        sa.Column("credit", sa.Boolean(), nullable=False),
        sa.Column("credit_name", sa.Text(), nullable=True),
        sa.Column("dialect", sa.Text(), nullable=True),
        sa.Column("age_range", sa.Text(), nullable=True),
        sa.Column("consent_version", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("adult AND training", name="voice_consents_required_check"),
        sa.CheckConstraint(
            "age_range IS NULL OR age_range IN "
            "('18-24', '25-34', '35-44', '45-54', '55-64', '65+')",
            name="voice_consents_age_range_check",
        ),
        sa.CheckConstraint("credit OR credit_name IS NULL", name="voice_consents_credit_check"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("voice_consents_user", "voice_consents", ["user_id", "created_at"])
    op.execute(CONSENT_GUARD)
    op.execute(
        "CREATE TRIGGER voice_consents_no_change BEFORE UPDATE OR DELETE ON voice_consents "
        "FOR EACH ROW EXECUTE FUNCTION voice_consents_guard()"
    )
    op.execute(
        "CREATE TRIGGER voice_consents_no_truncate BEFORE TRUNCATE ON voice_consents "
        "FOR EACH STATEMENT EXECUTE FUNCTION voice_consents_guard()"
    )

    op.create_table(
        "voice_events",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("asset_id", sa.UUID(), nullable=True),
        sa.Column("item_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('consent_given', 'consent_withdrawn', 'recording_uploaded', "
            "'recording_deleted')",
            name="voice_events_kind_check",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("voice_events_user", "voice_events", ["user_id"])
    op.execute(APPEND_ONLY)
    op.execute(
        "CREATE TRIGGER voice_events_no_update BEFORE UPDATE OR DELETE ON voice_events "
        "FOR EACH ROW EXECUTE FUNCTION forbid_any_mutation()"
    )
    op.execute(
        "CREATE TRIGGER voice_events_no_truncate BEFORE TRUNCATE ON voice_events "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_any_mutation()"
    )

    op.add_column("audio_assets", sa.Column("recorded_by", sa.UUID(), nullable=True))
    op.add_column("audio_assets", sa.Column("consent_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "audio_assets_recorded_by_fkey", "audio_assets", "users", ["recorded_by"], ["id"]
    )
    op.create_foreign_key(
        "audio_assets_consent_id_fkey", "audio_assets", "voice_consents", ["consent_id"], ["id"]
    )
    op.create_index(
        "audio_assets_one_per_recorder_item",
        "audio_assets",
        ["recorded_by", "item_id"],
        unique=True,
        postgresql_where=sa.text("recorded_by IS NOT NULL"),
    )


def downgrade() -> None:
    # Reviewer recordings can't outlive their consent rows; their objects stay in the bucket
    # (delete them with the recording endpoints before downgrading).
    op.execute("DELETE FROM audio_assets WHERE recorded_by IS NOT NULL")
    op.drop_index("audio_assets_one_per_recorder_item", table_name="audio_assets")
    op.drop_constraint("audio_assets_consent_id_fkey", "audio_assets", type_="foreignkey")
    op.drop_constraint("audio_assets_recorded_by_fkey", "audio_assets", type_="foreignkey")
    op.drop_column("audio_assets", "consent_id")
    op.drop_column("audio_assets", "recorded_by")
    op.drop_table("voice_events")  # its triggers go with it
    op.drop_table("voice_consents")
    op.execute("DROP FUNCTION IF EXISTS voice_consents_guard()")
    op.execute("DROP FUNCTION IF EXISTS forbid_any_mutation()")
