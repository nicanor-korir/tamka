"""lexeme review: lexeme tasks, lexeme revisions and suggested words (M7-07, owner 2026-11-23)

Reviewers approve, correct or reject lexemes in the app with the same rules as items, and can
suggest a new word. This adds:
- task kinds `lexeme` (a pending lexeme from content/, or a corrected revision) and `new_lexeme`
  (a word a reviewer suggested in the app);
- at most one open task per lexeme (as for items);
- `lexeme_revisions`: a snapshot of every lexeme revision, so the loader can tell JSON that is
  older than a reviewer's correction (and keep the correction) from a real edit;
- `lexemes.suggested_by`: who suggested the word in the app (their own approval never counts).

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-23 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Postgres allows ADD VALUE inside a transaction (the values are usable after commit; this
    # migration doesn't use them).
    op.execute("ALTER TYPE task_kind ADD VALUE IF NOT EXISTS 'lexeme'")
    op.execute("ALTER TYPE task_kind ADD VALUE IF NOT EXISTS 'new_lexeme'")
    op.create_index(
        "review_tasks_one_open_per_lexeme",
        "review_tasks",
        ["lexeme_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open' AND lexeme_id IS NOT NULL"),
    )
    op.add_column("lexemes", sa.Column("suggested_by", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "lexemes_suggested_by_fkey",
        "lexemes",
        "users",
        ["suggested_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_table(
        "lexeme_revisions",
        sa.Column("lexeme_id", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("gloss_en", sa.Text(), nullable=False),
        sa.Column("gloss_sw", sa.Text(), nullable=True),
        sa.Column("pos", sa.Text(), nullable=True),
        sa.Column("dialect", sa.Text(), nullable=True),
        sa.Column("register", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["lexeme_id"], ["lexemes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("lexeme_id", "revision"),
    )
    # Every existing lexeme gets a snapshot of its current revision.
    op.execute(
        "INSERT INTO lexeme_revisions "
        "(lexeme_id, revision, text, gloss_en, gloss_sw, pos, dialect, register, notes, "
        "content_hash) "
        "SELECT id, revision, text, gloss_en, gloss_sw, pos, dialect, register, notes, "
        "content_hash FROM lexemes"
    )


def downgrade() -> None:
    op.drop_table("lexeme_revisions")
    op.drop_constraint("lexemes_suggested_by_fkey", "lexemes", type_="foreignkey")
    op.drop_column("lexemes", "suggested_by")
    op.drop_index("review_tasks_one_open_per_lexeme", table_name="review_tasks")
    # Enum values can't be dropped: remove their tasks, then rebuild the type without them.
    op.execute(
        "DELETE FROM review_decisions WHERE task_id IN "
        "(SELECT id FROM review_tasks WHERE kind IN ('lexeme', 'new_lexeme'))"
    )
    op.execute("DELETE FROM review_tasks WHERE kind IN ('lexeme', 'new_lexeme')")
    op.execute("ALTER TYPE task_kind RENAME TO task_kind_old")
    op.execute("CREATE TYPE task_kind AS ENUM ('new_content', 'learner_report', 'revision')")
    op.execute(
        "ALTER TABLE review_tasks ALTER COLUMN kind TYPE task_kind USING kind::text::task_kind"
    )
    op.execute("DROP TYPE task_kind_old")
