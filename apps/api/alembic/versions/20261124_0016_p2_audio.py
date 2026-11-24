"""P2 audio: word recordings, listen checks for synthetic clips, human audio ratings

Owner direction 2026-11-23 (P2) and decisions 2026-11-24 after the stock-voice listening test:
- reviewers record words as well as items. `audio_assets.lexeme_revision` pins a word clip to the
  lexeme revision it was recorded for (stale until re-confirmed, as item clips), and a reviewer
  has at most one recording per word;
- every synthetic clip has a `listen_status`: `pending` (a draft: never served), `approved` (a
  reviewer of the language said it sounds right), `rejected`, or `retired`. Learners hear native
  first, then an approved synthetic clip, else nothing. Existing synthetic clips (MMS-TTS,
  Kiswahili and Gĩkũyũ) are `retired`: Kiswahili is native-only now, and MMS-TTS is CC BY-NC;
- `audio_ratings`: append-only listen checks ("Sounds right" / "Doesn't sound right" + note),
  the stored human audio ratings;
- `voice_events.lexeme_id` for word recordings;
- `items.audio_status` is recomputed: an item whose only clips are retired is `missing` again.

Revision ID: 0016_p2_audio
Revises: 0014_clip_revision
Create Date: 2026-11-24 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016_p2_audio"
down_revision: str | None = "0014_clip_revision"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `IS NOT NULL` is needed: `NULL IN (...)` is NULL, and a CHECK that evaluates to NULL passes.
LISTEN_CHECK = (
    "(source = 'native' AND listen_status IS NULL) OR (source = 'synthetic' AND "
    "listen_status IS NOT NULL AND "
    "listen_status IN ('pending', 'approved', 'rejected', 'retired'))"
)

# Only native clips (current for their item revision) were servable before this migration added
# word fan-out and approvals, so this is the whole rule for existing rows.
AUDIO_STATUS = """
UPDATE items i SET audio_status = 'missing'
WHERE i.audio_status = 'ready' AND NOT EXISTS (
  SELECT 1 FROM audio_assets a
  WHERE a.item_id = i.id AND a.source = 'native'
    AND (a.item_revision IS NULL OR a.item_revision = i.revision))
"""


def upgrade() -> None:
    op.add_column("audio_assets", sa.Column("lexeme_revision", sa.Integer(), nullable=True))
    op.add_column("audio_assets", sa.Column("listen_status", sa.Text(), nullable=True))
    op.execute("UPDATE audio_assets SET listen_status = 'retired' WHERE source = 'synthetic'")
    op.create_check_constraint(
        "audio_assets_lexeme_pin_check",
        "audio_assets",
        "lexeme_revision IS NULL OR lexeme_id IS NOT NULL",
    )
    op.create_check_constraint("audio_assets_listen_status_check", "audio_assets", LISTEN_CHECK)
    op.create_index(
        "audio_assets_one_per_recorder_lexeme",
        "audio_assets",
        ["recorded_by", "lexeme_id"],
        unique=True,
        postgresql_where=sa.text("recorded_by IS NOT NULL AND lexeme_id IS NOT NULL"),
    )
    op.execute(AUDIO_STATUS)

    # voice_events is append-only (row triggers); adding a nullable column touches no rows.
    op.add_column("voice_events", sa.Column("lexeme_id", sa.Text(), nullable=True))

    op.create_table(
        "audio_ratings",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("asset_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("lang", sa.Text(), nullable=False),
        sa.Column("item_id", sa.Text(), nullable=True),
        sa.Column("lexeme_id", sa.Text(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("speaker", sa.Text(), nullable=True),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "verdict IN ('sounds_right', 'doesnt_sound_right')", name="audio_ratings_verdict_check"
        ),
        sa.CheckConstraint(
            "(item_id IS NULL) <> (lexeme_id IS NULL)", name="audio_ratings_target_check"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("audio_ratings_lang", "audio_ratings", ["lang", "created_at"])
    # forbid_any_mutation() comes from 0013 (voice_events).
    op.execute(
        "CREATE TRIGGER audio_ratings_no_update BEFORE UPDATE OR DELETE ON audio_ratings "
        "FOR EACH ROW EXECUTE FUNCTION forbid_any_mutation()"
    )
    op.execute(
        "CREATE TRIGGER audio_ratings_no_truncate BEFORE TRUNCATE ON audio_ratings "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_any_mutation()"
    )


def downgrade() -> None:
    # Ratings go with their table. Word recordings stay (unpinned). Before this migration every
    # synthetic clip was served, so drafts nobody approved (pending, rejected) are deleted first
    # (their objects stay in the bucket); approved and retired clips stay and are served again.
    op.execute(
        "DELETE FROM audio_assets WHERE source = 'synthetic' "
        "AND listen_status IN ('pending', 'rejected')"
    )
    op.drop_table("audio_ratings")  # its triggers go with it
    op.drop_column("voice_events", "lexeme_id")
    op.drop_index("audio_assets_one_per_recorder_lexeme", table_name="audio_assets")
    op.drop_constraint("audio_assets_listen_status_check", "audio_assets", type_="check")
    op.drop_constraint("audio_assets_lexeme_pin_check", "audio_assets", type_="check")
    op.drop_column("audio_assets", "listen_status")
    op.drop_column("audio_assets", "lexeme_revision")
