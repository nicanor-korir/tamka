"""soft account deletion with a 30-day grace period; learning reasons (M8-03 follow-ups)

Owner, 2026-11-24: "grace period, within 30 days. only soft deletion. no user is ever
permanently deleted", and per-course personal goals (M8-03b).

- `users.deletion_requested_at` / `users.deletion_due_at`: "Delete account" schedules the deletion
  (both set, or neither: `users_deletion_schedule_check`); the account is deactivated at once and
  can be restored until the due date. The daily job then finalises it in place (`deleted_at`),
  per `ACCOUNT_DELETION_FINAL_ACTION` (`retain` keeps the email, `anonymise` removes it). The row
  is never deleted.
- `users_tombstone_check` (a deleted account has no email) goes: under `retain` a finalised
  account keeps its email. The email stays unique among live accounts only (`users_email_live`,
  a partial unique index replacing `users_email_key`), so the same address can sign up again.
- `account_deletions` records each step: `event` (`scheduled | restored | finalised`; existing
  rows were immediate deletions, so `finalised`), `due_at`, `final_action`.
- The append-only guards lose the `tamka.erasing` exception from 0020: nothing moves a deleted
  account's rows any more (they stay on the account), so the guards are back to 0013's / 0004's.
  `is_account_tombstone()` goes with it. Tombstones made under 0020 stay, as finalised
  (anonymised) accounts.
- `enrolments.goal`, the learning reason chosen in onboarding, gains `school` and `other`
  (`enrolments_goal_check`).

Revision ID: 0021_soft_deletion
Revises: 0020_account_data
Create Date: 2026-11-25 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0021_soft_deletion"
down_revision: str | None = "0020_account_data"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The guards as 0020 left them (`*`, for the downgrade) and as they were before it (`*_0004`,
# `*_0013`, for the upgrade): copied from 0020, so this migration stands on its own.
IS_TOMBSTONE = """
CREATE FUNCTION is_account_tombstone(uid uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM users WHERE id = uid AND deleted_at IS NOT NULL)
$$
"""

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

REASONS = ("family", "travel", "work", "school", "culture", "other")


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("users", sa.Column("deletion_due_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "users_deletion_schedule_check",
        "users",
        "(deletion_requested_at IS NULL) = (deletion_due_at IS NULL)",
    )
    op.drop_constraint("users_tombstone_check", "users", type_="check")
    op.drop_constraint("users_email_key", "users", type_="unique")
    op.create_index(
        "users_email_live",
        "users",
        ["email"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # New columns with constants: existing rows take the default without firing the row triggers.
    op.add_column(
        "account_deletions",
        sa.Column("event", sa.Text(), server_default=sa.text("'finalised'"), nullable=False),
    )
    op.add_column(
        "account_deletions", sa.Column("due_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("account_deletions", sa.Column("final_action", sa.Text(), nullable=True))
    op.create_check_constraint(
        "account_deletions_event_check",
        "account_deletions",
        "event IN ('scheduled', 'restored', 'finalised')",
    )
    op.create_check_constraint(
        "account_deletions_final_action_check",
        "account_deletions",
        "final_action IS NULL OR final_action IN ('anonymise', 'retain')",
    )

    op.execute(APPEND_ONLY_0013)
    op.execute(CONSENT_GUARD_0013)
    op.execute(ATTEMPTS_GUARD_0004)
    op.execute("DROP FUNCTION IF EXISTS is_account_tombstone(uuid)")

    allowed = ", ".join(f"'{r}'" for r in REASONS)
    op.execute(f"UPDATE enrolments SET goal = 'other' WHERE goal NOT IN ({allowed})")
    op.create_check_constraint(
        "enrolments_goal_check", "enrolments", f"goal IS NULL OR goal IN ({allowed})"
    )


def downgrade() -> None:
    op.drop_constraint("enrolments_goal_check", "enrolments", type_="check")
    op.execute("UPDATE enrolments SET goal = NULL WHERE goal IN ('school', 'other')")

    op.execute(IS_TOMBSTONE)
    op.execute(ATTEMPTS_GUARD)
    op.execute(CONSENT_GUARD)
    op.execute(APPEND_ONLY)

    op.drop_constraint("account_deletions_final_action_check", "account_deletions", type_="check")
    op.drop_constraint("account_deletions_event_check", "account_deletions", type_="check")
    op.drop_column("account_deletions", "final_action")
    op.drop_column("account_deletions", "due_at")
    op.drop_column("account_deletions", "event")

    # 0020's rules: one row per email, and a deleted account has none. Deactivated accounts
    # (scheduled, or finalised under `retain`) lose the email on the way down.
    op.execute("UPDATE users SET email = NULL WHERE deleted_at IS NOT NULL")
    op.execute(
        "UPDATE users SET email = NULL, deleted_at = COALESCE(deleted_at, now()) "
        "WHERE deletion_requested_at IS NOT NULL"
    )
    op.drop_index("users_email_live", table_name="users")
    op.create_unique_constraint("users_email_key", "users", ["email"])
    op.create_check_constraint(
        "users_tombstone_check", "users", "deleted_at IS NULL OR email IS NULL"
    )
    op.drop_constraint("users_deletion_schedule_check", "users", type_="check")
    op.drop_column("users", "deletion_due_at")
    op.drop_column("users", "deletion_requested_at")
