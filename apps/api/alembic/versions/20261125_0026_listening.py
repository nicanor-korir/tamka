"""R-13: blind A/B listening tests with invite links (owner decision 14)

The owner uploads a listening-test bundle (`python -m tamka_voices.eval_voice --bundle`: rendered
clips and a manifest, never a model) on `/admin/listening` and invites Nandi listeners with
per-listener links. No listener account: the link's token is the credential, stored only as its
sha256.

- `listening_tests`: one per bundle (`bundle_sha256` unique), open or closed;
- `listening_clips`: the bundle's WAVs, stored privately; served only by short-lived signed URLs;
- `listening_pairs`: clip A, clip B and which one is the real take (never sent to a listener);
- `listening_invites`: a label (no PII), the token hash, expiry, revocation;
- `listening_answers`: one per invite and pair (A, B or unsure); answering again replaces it.

Revision ID: 0026_listening
Revises: 0025_studio_clips
Create Date: 2026-11-25 18:00:00
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0026_listening"
down_revision: str | None = "0025_studio_clips"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)


def _id() -> "sa.Column[Any]":
    return sa.Column("id", UUID, server_default=sa.text("gen_random_uuid()"), nullable=False)


def _now(name: str) -> "sa.Column[Any]":
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "listening_tests",
        _id(),
        sa.Column("lang", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'open'"), nullable=False),
        sa.Column("bundle_sha256", sa.Text(), nullable=False),
        sa.Column("created_by", UUID, nullable=True),
        _now("created_at"),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('open', 'closed')", name="listening_tests_status_check"),
        sa.ForeignKeyConstraint(["lang"], ["languages.code"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("bundle_sha256"),
    )
    op.create_table(
        "listening_clips",
        _id(),
        sa.Column("test_id", UUID, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["test_id"], ["listening_tests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("test_id", "name"),
    )
    op.create_table(
        "listening_pairs",
        _id(),
        sa.Column("test_id", UUID, nullable=False),
        sa.Column("pair_key", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("system", sa.Text(), nullable=False),
        sa.Column("clip_a", UUID, nullable=False),
        sa.Column("clip_b", UUID, nullable=False),
        sa.Column("real", sa.Text(), nullable=False),
        sa.CheckConstraint("real IN ('A', 'B')", name="listening_pairs_real_check"),
        sa.ForeignKeyConstraint(["test_id"], ["listening_tests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["clip_a"], ["listening_clips.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["clip_b"], ["listening_clips.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("test_id", "pair_key"),
    )
    op.create_table(
        "listening_invites",
        _id(),
        sa.Column("test_id", UUID, nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("token_sha256", sa.Text(), nullable=False),
        _now("created_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("char_length(label) <= 40", name="listening_invites_label_check"),
        sa.ForeignKeyConstraint(["test_id"], ["listening_tests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_sha256"),
    )
    op.create_table(
        "listening_answers",
        sa.Column("invite_id", UUID, nullable=False),
        sa.Column("pair_id", UUID, nullable=False),
        sa.Column("picked", sa.Text(), nullable=False),
        _now("answered_at"),
        sa.CheckConstraint("picked IN ('A', 'B', 'unsure')", name="listening_answers_picked_check"),
        sa.ForeignKeyConstraint(["invite_id"], ["listening_invites.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pair_id"], ["listening_pairs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("invite_id", "pair_id"),
    )


def downgrade() -> None:
    # The clips stay in object storage under listening/ (delete them with the bucket tools).
    op.drop_table("listening_answers")
    op.drop_table("listening_invites")
    op.drop_table("listening_pairs")
    op.drop_table("listening_clips")
    op.drop_table("listening_tests")
