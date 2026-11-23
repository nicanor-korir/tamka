"""reviewer clips are pinned to an item revision (owner decision 2026-11-23)

"A clip after its item's text changes stays hidden until re-confirmed." A reviewer's recording
(M7-08) is a reading of the item's text at one revision; once a reviewer correction (or a content
change) makes a new revision, learners must not hear the old reading. This adds:
- `audio_assets.item_revision`: the item revision a reviewer clip was recorded (or last
  confirmed) for. NULL for TTS clips, the offline native uploader and lexeme clips: never stale.
  Existing reviewer clips are backfilled with the item's revision at the time they were recorded
  (from `item_revisions.created_at`), else the item's current revision;
- a check that a pinned clip belongs to an item;
- `recording_confirmed` in `voice_events` (the recorder or a lead re-pins a stale clip).

Revision ID: 0014_clip_revision
Revises: 0014_idempotency
Create Date: 2026-11-23 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0014_clip_revision"
down_revision: str | None = "0014_idempotency"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = "('consent_given', 'consent_withdrawn', 'recording_uploaded', 'recording_deleted')"
NEW_KINDS = (
    "('consent_given', 'consent_withdrawn', 'recording_uploaded', 'recording_deleted', "
    "'recording_confirmed')"
)

BACKFILL = """
UPDATE audio_assets a SET item_revision = COALESCE(
  (SELECT max(r.revision) FROM item_revisions r
    WHERE r.item_id = a.item_id AND r.created_at <= a.created_at),
  (SELECT i.revision FROM items i WHERE i.id = a.item_id))
WHERE a.recorded_by IS NOT NULL AND a.item_id IS NOT NULL
"""


def upgrade() -> None:
    op.add_column("audio_assets", sa.Column("item_revision", sa.Integer(), nullable=True))
    op.execute(BACKFILL)
    op.create_check_constraint(
        "audio_assets_pin_check", "audio_assets", "item_revision IS NULL OR item_id IS NOT NULL"
    )
    # voice_events is append-only (row triggers); changing its constraint touches no rows.
    op.drop_constraint("voice_events_kind_check", "voice_events", type_="check")
    op.create_check_constraint("voice_events_kind_check", "voice_events", f"kind IN {NEW_KINDS}")


def downgrade() -> None:
    # The audit log keeps its `recording_confirmed` rows (append-only), so the old constraint
    # comes back NOT VALID: it holds for new rows and leaves the existing ones alone.
    op.drop_constraint("voice_events_kind_check", "voice_events", type_="check")
    op.execute(
        "ALTER TABLE voice_events ADD CONSTRAINT voice_events_kind_check "
        f"CHECK (kind IN {OLD_KINDS}) NOT VALID"
    )
    op.drop_constraint("audio_assets_pin_check", "audio_assets", type_="check")
    op.drop_column("audio_assets", "item_revision")
