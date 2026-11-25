"""R-11: studio takes imported as native word clips

Owner, 2026-11-25: the takes recorded in the local voice studio (research/voices/studio) may be
published in Tamka as native word clips, credited to the owner. An admin exports them on their Mac
(`python -m tamka_voices.studio export-clips`) and uploads the zip on `/admin/audio` ("Import
studio recordings") or with `python -m tamka.admin import-clips`. Each clip is stored like a
reviewer's word recording (recorded_by = the importing admin, under their voice consent), plus:

- `audio_assets.studio_sha256`: the sha256 of the WAV in the zip, so the same take imported again
  is a no-op and a newer take of the word replaces the older import;
- `audio_assets.studio_line`: the studio's script line id, so a clip can be traced to its take.

Both are NULL for every other clip; a check keeps them on native word clips with a recorder.

Revision ID: 0025_studio_clips
Revises: 0024_phone_sign_in
Create Date: 2026-11-25 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0025_studio_clips"
down_revision: str | None = "0024_phone_sign_in"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STUDIO_CHECK = (
    "studio_sha256 IS NULL OR (source = 'native' AND recorded_by IS NOT NULL "
    "AND lexeme_id IS NOT NULL AND studio_line IS NOT NULL)"
)


def upgrade() -> None:
    op.add_column("audio_assets", sa.Column("studio_sha256", sa.Text(), nullable=True))
    op.add_column("audio_assets", sa.Column("studio_line", sa.Text(), nullable=True))
    op.create_check_constraint("audio_assets_studio_check", "audio_assets", STUDIO_CHECK)


def downgrade() -> None:
    # Imported clips stay (as ordinary word recordings by the admin who imported them).
    op.drop_constraint("audio_assets_studio_check", "audio_assets", type_="check")
    op.drop_column("audio_assets", "studio_line")
    op.drop_column("audio_assets", "studio_sha256")
