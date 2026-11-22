"""guest merge can re-own attempts (M3-06)

The attempt log stays append-only, with one narrow exception for the guest -> user merge: inside
a transaction that has run `SET LOCAL tamka.merging = 'on'`, an UPDATE may move an attempt from
a guest to a user and must leave every other column unchanged. Everything else (other UPDATEs,
DELETE, TRUNCATE) is still rejected.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-22 15:44:51.440274
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


GUARDED = """
CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND TG_TABLE_NAME = 'attempts'
     AND current_setting('tamka.merging', true) = 'on'
     AND OLD.guest_id IS NOT NULL AND OLD.user_id IS NULL
     AND NEW.guest_id IS NULL AND NEW.user_id IS NOT NULL
     AND (to_jsonb(NEW) - 'user_id' - 'guest_id') = (to_jsonb(OLD) - 'user_id' - 'guest_id')
  THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END; $$ LANGUAGE plpgsql
"""

ORIGINAL = """
CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql
"""


def upgrade() -> None:
    op.execute(GUARDED)


def downgrade() -> None:
    op.execute(ORIGINAL)
