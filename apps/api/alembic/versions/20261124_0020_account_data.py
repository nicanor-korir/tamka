"""account data (M8-03): settings for guests, account deletion with tombstones, deletion audit

- `guests.settings` (jsonb, default `{}`): a guest's settings, like `users.settings`; merged into
  the account on sign-in (the account's own choices win).
- `users.deleted_at`: set only on a **tombstone**, the anonymous row an account's kept records
  move to when the account is deleted (docs/09 → User rights). A tombstone has no email.
- `account_deletions`: an append-only, non-personal record of each deletion (a SHA-256 of the
  deleted account's id, how many recordings were deleted, when).
- Narrow exceptions to the append-only guards, for account deletion only: inside a transaction
  that ran `SET LOCAL tamka.erasing = 'on'`, an UPDATE may move a row of `attempts`,
  `voice_consents`, `voice_events`, `audio_ratings` or `role_events` from the deleted user to a
  tombstone (`is_account_tombstone()`), and change nothing else. Everything else still raises.

Revision ID: 0020_account_data
Revises: 0019_reviewer_signup
Create Date: 2026-11-24 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0020_account_data"
down_revision: str | None = "0019_reviewer_signup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

IS_TOMBSTONE = """
CREATE FUNCTION is_account_tombstone(uid uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM users WHERE id = uid AND deleted_at IS NOT NULL)
$$
"""

# attempts: the guest -> user merge (0004) and, now, account deletion. Nested IFs: PL/pgSQL
# doesn't short-circuit, and OLD/NEW have no fields on TRUNCATE.
ATTEMPTS_GUARD = """
CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND TG_TABLE_NAME = 'attempts' THEN
    IF current_setting('tamka.merging', true) = 'on'
       AND OLD.guest_id IS NOT NULL AND OLD.user_id IS NULL
       AND NEW.guest_id IS NULL AND NEW.user_id IS NOT NULL
       AND (to_jsonb(NEW) - 'user_id' - 'guest_id') = (to_jsonb(OLD) - 'user_id' - 'guest_id')
    THEN
      RETURN NEW;
    END IF;
    IF current_setting('tamka.erasing', true) = 'on'
       AND OLD.user_id IS NOT NULL AND NEW.user_id IS NOT NULL AND NEW.user_id <> OLD.user_id
       AND (to_jsonb(NEW) - 'user_id') = (to_jsonb(OLD) - 'user_id')
       AND is_account_tombstone(NEW.user_id)
    THEN
      RETURN NEW;
    END IF;
  END IF;
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END; $$ LANGUAGE plpgsql
"""
ATTEMPTS_GUARD_0004 = """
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

CONSENT_GUARD = """
CREATE OR REPLACE FUNCTION voice_consents_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF OLD.withdrawn_at IS NULL AND NEW.withdrawn_at IS NOT NULL
       AND (NEW.credit_name IS NULL OR NEW.credit_name = OLD.credit_name)
       AND (to_jsonb(NEW) - 'withdrawn_at' - 'credit_name')
         = (to_jsonb(OLD) - 'withdrawn_at' - 'credit_name')
    THEN
      RETURN NEW;
    END IF;
    IF current_setting('tamka.erasing', true) = 'on'
       AND NEW.user_id <> OLD.user_id
       AND (to_jsonb(NEW) - 'user_id') = (to_jsonb(OLD) - 'user_id')
       AND is_account_tombstone(NEW.user_id)
    THEN
      RETURN NEW;
    END IF;
  END IF;
  RAISE EXCEPTION '% is append-only (withdrawing is the only change)', TG_TABLE_NAME;
END; $$ LANGUAGE plpgsql
"""
CONSENT_GUARD_0013 = """
CREATE OR REPLACE FUNCTION voice_consents_guard() RETURNS trigger AS $$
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

# voice_events, audio_ratings, role_events (and account_deletions): only the person columns
# (`user_id`, `actor_id`) may change, and only to a tombstone, while erasing.
APPEND_ONLY = """
CREATE OR REPLACE FUNCTION forbid_any_mutation() RETURNS trigger AS $$
DECLARE
  o jsonb;
  n jsonb;
  k text;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF current_setting('tamka.erasing', true) = 'on' THEN
      o := to_jsonb(OLD);
      n := to_jsonb(NEW);
      IF (o - 'user_id' - 'actor_id') = (n - 'user_id' - 'actor_id') THEN
        FOREACH k IN ARRAY ARRAY['user_id', 'actor_id'] LOOP
          IF (n ->> k) IS DISTINCT FROM (o ->> k) THEN
            IF (n ->> k) IS NULL THEN
              RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
            END IF;
            IF NOT is_account_tombstone((n ->> k)::uuid) THEN
              RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
            END IF;
          END IF;
        END LOOP;
        RETURN NEW;
      END IF;
    END IF;
  END IF;
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END; $$ LANGUAGE plpgsql
"""
APPEND_ONLY_0013 = """
CREATE OR REPLACE FUNCTION forbid_any_mutation() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql
"""


def upgrade() -> None:
    op.add_column(
        "guests",
        sa.Column("settings", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.add_column("users", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "users_tombstone_check", "users", "deleted_at IS NULL OR email IS NULL"
    )
    op.create_table(
        "account_deletions",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("subject_sha256", sa.Text(), nullable=False),
        sa.Column("recordings_deleted", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(IS_TOMBSTONE)
    op.execute(ATTEMPTS_GUARD)
    op.execute(CONSENT_GUARD)
    op.execute(APPEND_ONLY)
    op.execute(
        "CREATE TRIGGER account_deletions_no_update BEFORE UPDATE OR DELETE ON account_deletions "
        "FOR EACH ROW EXECUTE FUNCTION forbid_any_mutation()"
    )
    op.execute(
        "CREATE TRIGGER account_deletions_no_truncate BEFORE TRUNCATE ON account_deletions "
        "FOR EACH STATEMENT EXECUTE FUNCTION forbid_any_mutation()"
    )


def downgrade() -> None:
    op.execute(APPEND_ONLY_0013)
    op.execute(CONSENT_GUARD_0013)
    op.execute(ATTEMPTS_GUARD_0004)
    op.execute("DROP FUNCTION IF EXISTS is_account_tombstone(uuid)")
    op.drop_table("account_deletions")  # its triggers go with it
    # Tombstones stay as users without an email (their kept records still point at them).
    op.drop_constraint("users_tombstone_check", "users", type_="check")
    op.drop_column("users", "deleted_at")
    op.drop_column("guests", "settings")
