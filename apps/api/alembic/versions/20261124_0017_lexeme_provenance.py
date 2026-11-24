"""lexemes.provenance (P3 candidate-word queue)

AI-proposed candidate words (`python -m tamka_ml.candidates`) enter content/lexicon as
`pending_review` lexemes with `sources: ["ai-candidate"]` and a `provenance` object (model, prompt
template SHA-256, topic, run id, the model's confidence, date; `needs_lead: true` for Nandi). The
loader stores it here, outside the content hash (like `items.provenance`): it describes the word,
it isn't the word. A lexeme whose provenance says `needs_lead` is verified only once a lead
reviewer for its language has approved it.

- `lexemes.provenance jsonb NOT NULL DEFAULT '{}'` (empty for every existing word).

Revision ID: 0017_lexeme_provenance
Revises: 0016_p2_audio
Create Date: 2026-11-24 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0017_lexeme_provenance"
down_revision: str | None = "0016_p2_audio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "lexemes",
        sa.Column(
            "provenance",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("lexemes", "provenance")
