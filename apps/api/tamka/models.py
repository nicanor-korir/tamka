"""SQLAlchemy 2.x models. They mirror `db/schema.sql`; `tests/test_migrations.py` asserts that the
Alembic-migrated database and these models have no differences.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    REAL,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    or_,
)
from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql import CITEXT, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql.elements import ColumnElement

NOW = func.now()
EMPTY_JSON = sql("'{}'::jsonb")
EMPTY_TEXT_ARRAY = sql("'{}'::text[]")
GEN_UUID = sql("gen_random_uuid()")
ONE_LEARNER = "(user_id IS NULL) <> (guest_id IS NULL)"


class Base(DeclarativeBase):
    pass


# ───────────── Enums (domain words) ─────────────


class TrustStatus(enum.StrEnum):
    verified = "verified"
    pending_review = "pending_review"
    rejected = "rejected"
    ai_generated = "ai_generated"


class ExerciseType(enum.StrEnum):
    choose_meaning = "choose_meaning"
    choose_target = "choose_target"
    listen_type = "listen_type"
    match_pairs = "match_pairs"
    speak_compare = "speak_compare"


class Verdict(enum.StrEnum):
    correct = "correct"
    almost = "almost"
    incorrect = "incorrect"
    skipped = "skipped"


class AudioSource(enum.StrEnum):
    native = "native"
    synthetic = "synthetic"


class UserRole(enum.StrEnum):
    learner = "learner"
    reviewer = "reviewer"
    admin = "admin"


class DecisionKind(enum.StrEnum):
    approve = "approve"
    edit = "edit"
    reject = "reject"
    skip = "skip"
    # A reviewer withdraws an earlier approval (e.g. not a native speaker): back to pending_review.
    revoke = "revoke"


class TaskKind(enum.StrEnum):
    new_content = "new_content"
    learner_report = "learner_report"
    revision = "revision"
    lexeme = "lexeme"  # a pending lexeme from content/, or a reviewer's corrected revision
    new_lexeme = "new_lexeme"  # a word a reviewer suggested in the app (M7-07)


ITEM_TASK_KINDS = (TaskKind.new_content, TaskKind.learner_report, TaskKind.revision)
LEXEME_TASK_KINDS = (TaskKind.lexeme, TaskKind.new_lexeme)


def _pg_enum(cls: type[enum.StrEnum], name: str) -> Enum:
    return Enum(cls, name=name, values_callable=lambda e: [m.value for m in e])


trust_enum = _pg_enum(TrustStatus, "trust_status")
exercise_enum = _pg_enum(ExerciseType, "exercise_type")
verdict_enum = _pg_enum(Verdict, "verdict")
audio_source_enum = _pg_enum(AudioSource, "audio_source")
role_enum = _pg_enum(UserRole, "user_role")
decision_enum = _pg_enum(DecisionKind, "decision_kind")
task_enum = _pg_enum(TaskKind, "task_kind")

AUDIO_STATUSES = ("not_needed", "missing", "ready")


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, server_default=GEN_UUID)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=NOW)


# ───────────── Identity ─────────────


class User(Base):
    """An account. Never deleted (owner, 2026-11-24: "no user is ever permanently deleted"):
    deleting an account schedules it (`deletion_requested_at`, `deletion_due_at`; the account is
    deactivated at once) and the daily job finalises it 30 days later (`deleted_at`), keeping the
    row (tamka.account.deletion; docs/04 → Account deletion)."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "(deletion_requested_at IS NULL) = (deletion_due_at IS NULL)",
            name="users_deletion_schedule_check",
        ),
        # One live account per email. A deleted account may keep its email (the `retain` final
        # action), so the same address can sign up again as a new account (migration 0021).
        Index("users_email_live", "email", unique=True, postgresql_where=sql("deleted_at IS NULL")),
        # M8-05 (migration 0024): one live account per phone number, as for email.
        Index("users_phone_live", "phone", unique=True, postgresql_where=sql("deleted_at IS NULL")),
        CheckConstraint(r"phone ~ '^\+[1-9][0-9]{7,14}$'", name="users_phone_e164_check"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str | None] = mapped_column(CITEXT)
    # M8-05: a sign-in phone number in E.164 (tamka.auth.phone_number), or none. An account has an
    # email, a phone number or both (an account made by phone has no email until one is added).
    phone: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sql("'Africa/Nairobi'")
    )
    ui_locale: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql("'en'"))
    # Only what the learner changed (tamka.account.settings fills in the defaults).
    settings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_JSON
    )
    created_at: Mapped[datetime] = _created()
    # Account deletion (M8-03, migration 0021): when the person asked, and when the daily job
    # finalises it (asked + 30 days). Both set = deactivated: no session resolves to the account
    # and its recordings aren't served; signing in offers "Restore" until the due date.
    deletion_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deletion_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when the deletion was finalised (and, before migration 0021, on the anonymous tombstone
    # an immediately deleted account's records moved to). A deleted account never signs in again.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Guest(Base):
    __tablename__ = "guests"
    id: Mapped[uuid.UUID] = _uuid_pk()
    merged_into: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    timezone: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sql("'Africa/Nairobi'")
    )
    created_at: Mapped[datetime] = _created()
    # A guest's settings (M8-03, migration 0020), merged into the account on sign-in.
    settings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_JSON
    )


class UserRoleGrant(Base):
    """One row per (user, role). Learner is implicit for every user."""

    __tablename__ = "user_roles"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[UserRole] = mapped_column(role_enum, primary_key=True)
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )


class ReviewerLanguage(Base):
    __tablename__ = "reviewer_languages"
    __table_args__ = (
        CheckConstraint(
            "area IS NULL OR char_length(area) <= 80", name="reviewer_languages_area_check"
        ),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    lang: Mapped[str] = mapped_column(ForeignKey("languages.code"), primary_key=True)
    dialect: Mapped[str] = mapped_column(Text, primary_key=True, server_default=sql("'standard'"))
    # A lead's approval counts as two for this language (owner decision 2026-11-22).
    is_lead: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sql("false"))
    # A4 (C-01, migration 0023): the dialect or area the person gave when they signed up to review
    # (`reviewer_interest.dialect`, their own words), kept when they're invited. Shown to admins and
    # on their own desk; never a review key (that's `dialect`).
    area: Mapped[str | None] = mapped_column(Text)


class MagicLink(Base):
    __tablename__ = "magic_links"
    token_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    email: Mapped[str] = mapped_column(CITEXT, nullable=False)
    guest_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("guests.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PhoneCode(Base):
    """A sign-in code sent by text (M8-05, migration 0024; tamka.auth.phone). Neither the number
    nor the code is stored: both are HMACs with a key derived from SESSION_SECRET. A code belongs
    to the session that asked for it (a guest, or an account adding a phone) and works only there,
    once, for 10 minutes, with 5 tries. Rows older than two days are deleted."""

    __tablename__ = "phone_codes"
    __table_args__ = (
        CheckConstraint(ONE_LEARNER, name="phone_codes_learner_check"),
        CheckConstraint("attempts >= 0", name="phone_codes_attempts_check"),
        Index("phone_codes_phone_created", "phone_hash", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    phone_hash: Mapped[str] = mapped_column(Text, nullable=False)
    code_hash: Mapped[str] = mapped_column(Text, nullable=False)
    guest_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("guests.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=sql("0"))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ───────────── Course content ─────────────


class Language(Base):
    __tablename__ = "languages"
    code: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql("'core'"))
    color_token: Mapped[str] = mapped_column(Text, nullable=False)


class Unit(Base):
    __tablename__ = "units"
    __table_args__ = (UniqueConstraint("lang", "position"),)
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    lang: Mapped[str] = mapped_column(ForeignKey("languages.code"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    subtitle: Mapped[str | None] = mapped_column(Text)
    guidebook_md: Mapped[str | None] = mapped_column(Text)


class Lesson(Base):
    __tablename__ = "lessons"
    __table_args__ = (UniqueConstraint("unit_id", "position"),)
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.id"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    est_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sql("5"))


class Lexeme(Base):
    __tablename__ = "lexemes"
    __table_args__ = (
        Index(
            "lexemes_trgm",
            "text_folded",
            postgresql_using="gin",
            postgresql_ops={"text_folded": "gin_trgm_ops"},
        ),
    )
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    lang: Mapped[str] = mapped_column(ForeignKey("languages.code"), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_folded: Mapped[str] = mapped_column(Text, nullable=False)
    gloss_en: Mapped[str] = mapped_column(Text, nullable=False)
    gloss_sw: Mapped[str | None] = mapped_column(Text)
    pos: Mapped[str | None] = mapped_column(Text)
    dialect: Mapped[str | None] = mapped_column(Text)
    register: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql("'neutral'"))
    notes: Mapped[str | None] = mapped_column(Text)
    first_seen: Mapped[date | None] = mapped_column(Date)
    last_seen: Mapped[date | None] = mapped_column(Date)
    trust: Mapped[TrustStatus] = mapped_column(
        trust_enum, nullable=False, server_default=sql("'pending_review'")
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sql("1"))
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    sources: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=EMPTY_TEXT_ARRAY
    )
    reviewed_by: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=EMPTY_TEXT_ARRAY
    )
    embedding: Mapped[Any] = mapped_column(Vector(384), nullable=True)
    # Who suggested the word in the reviewer desk (M7-07); their own approval never counts.
    suggested_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # Where an AI-proposed word came from (P3: {source: "ai-candidate", model, run_id, topic, …,
    # needs_lead?}). Not part of the content hash. Empty for hand-written words.
    provenance: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_JSON
    )
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )


class LexemeRevision(Base):
    """Immutable snapshot of every revision a lexeme has had (M7-07). The loader uses it to keep a
    reviewer's correction when content/ still has the older text."""

    __tablename__ = "lexeme_revisions"
    lexeme_id: Mapped[str] = mapped_column(
        ForeignKey("lexemes.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    gloss_en: Mapped[str] = mapped_column(Text, nullable=False)
    gloss_sw: Mapped[str | None] = mapped_column(Text)
    pos: Mapped[str | None] = mapped_column(Text)
    dialect: Mapped[str | None] = mapped_column(Text)
    register: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created()


# Functional trigram index on the English gloss (label lets postgresql_ops name the opclass).
Index(
    "lexemes_gloss_trgm",
    func.lower(Lexeme.gloss_en).label("gloss_lower"),
    postgresql_using="gin",
    postgresql_ops={"gloss_lower": "gin_trgm_ops"},
)


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (
        UniqueConstraint("lesson_id", "position"),
        CheckConstraint(
            "audio_status IN ('not_needed', 'missing', 'ready')", name="items_audio_status_check"
        ),
    )
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[ExerciseType] = mapped_column(exercise_enum, nullable=False)
    prompt: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    answer: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    explanation: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sql("1"))
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    trust: Mapped[TrustStatus] = mapped_column(
        trust_enum, nullable=False, server_default=sql("'pending_review'")
    )
    reviewed_by: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=EMPTY_TEXT_ARRAY
    )
    audio_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=sql("'not_needed'")
    )
    provenance: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_JSON
    )
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )


class ItemRevision(Base):
    """Immutable snapshot of every revision an item has had (content history)."""

    __tablename__ = "item_revisions"
    item_id: Mapped[str] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[ExerciseType] = mapped_column(exercise_enum, nullable=False)
    prompt: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    answer: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    explanation: Mapped[str | None] = mapped_column(Text)
    lexeme_ids: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created()


class ItemLexeme(Base):
    __tablename__ = "item_lexemes"
    item_id: Mapped[str] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    lexeme_id: Mapped[str] = mapped_column(ForeignKey("lexemes.id"), primary_key=True)


class AudioAsset(Base):
    __tablename__ = "audio_assets"
    __table_args__ = (
        CheckConstraint(
            "lexeme_id IS NOT NULL OR item_id IS NOT NULL", name="audio_assets_target_check"
        ),
        # A pin is to an item revision, so it needs an item (owner decision 2026-11-23).
        CheckConstraint(
            "item_revision IS NULL OR item_id IS NOT NULL", name="audio_assets_pin_check"
        ),
        # ... and a word pin needs a word (P2).
        CheckConstraint(
            "lexeme_revision IS NULL OR lexeme_id IS NOT NULL",
            name="audio_assets_lexeme_pin_check",
        ),
        # Native clips need no listen check; every synthetic clip has a listen status (P2).
        CheckConstraint(
            "(source = 'native' AND listen_status IS NULL) OR (source = 'synthetic' AND "
            "listen_status IS NOT NULL AND "
            "listen_status IN ('pending', 'approved', 'rejected', 'retired'))",
            name="audio_assets_listen_status_check",
        ),
        # A studio import (R-11) is a native word clip with the admin who imported it.
        CheckConstraint(
            "studio_sha256 IS NULL OR (source = 'native' AND recorded_by IS NOT NULL "
            "AND lexeme_id IS NOT NULL AND studio_line IS NOT NULL)",
            name="audio_assets_studio_check",
        ),
        # One recording per reviewer and item: recording again replaces it (M7-08).
        Index(
            "audio_assets_one_per_recorder_item",
            "recorded_by",
            "item_id",
            unique=True,
            postgresql_where=sql("recorded_by IS NOT NULL"),
        ),
        # ... and per reviewer and word (P2).
        Index(
            "audio_assets_one_per_recorder_lexeme",
            "recorded_by",
            "lexeme_id",
            unique=True,
            postgresql_where=sql("recorded_by IS NOT NULL AND lexeme_id IS NOT NULL"),
        ),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    lexeme_id: Mapped[str | None] = mapped_column(ForeignKey("lexemes.id"))
    item_id: Mapped[str | None] = mapped_column(ForeignKey("items.id"))
    source: Mapped[AudioSource] = mapped_column(audio_source_enum, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    speaker: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    # A reviewer's recording in the desk (M7-08): who recorded it, under which consent.
    # NULL for the TTS batch and the offline native uploader.
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    consent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("voice_consents.id"))
    # The item revision a reviewer's recording was made (or last confirmed) for (owner decision
    # 2026-11-23, migration 0014_clip_revision). Once the item has a newer revision the clip is
    # stale: learners don't get it until the recorder or a lead confirms it. NULL (TTS, the
    # offline native uploader, lexeme clips) is never stale.
    item_revision: Mapped[int | None] = mapped_column(Integer)
    # The same for a word clip (P2): the lexeme revision a reviewer recorded (or a lead confirmed)
    # it for, or the revision Kakara voiced. NULL (the offline uploader): never stale.
    lexeme_revision: Mapped[int | None] = mapped_column(Integer)
    # Synthetic clips only (P2, owner 2026-11-24): `pending` = a draft nobody has listened to yet
    # (never served); `approved` = a reviewer of the language said it sounds right (served when
    # there's no native clip); `rejected` = it doesn't sound right (never served; kept so the
    # same draft isn't made again); `retired` = taken out of lessons by an owner decision (the
    # MMS-TTS clips: Kiswahili is native-only and MMS is non-commercial). NULL for native clips.
    listen_status: Mapped[str | None] = mapped_column(Text)
    # A studio take imported on /admin/audio (R-11, migration 0025_studio_clips): the sha256 of
    # the WAV in the zip (the same take imported again is a no-op) and the studio's script line
    # id. NULL for every other clip; set only together with `recorded_by` (the importing admin).
    studio_sha256: Mapped[str | None] = mapped_column(Text)
    studio_line: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


LISTEN_STATUSES = ("pending", "approved", "rejected", "retired")


def audio_is_current() -> ColumnElement[bool]:
    """SQL: the clip isn't pinned to an earlier revision of its item. Needs `items` joined on
    `audio_assets.item_id` (an outer join keeps lexeme clips, which are never pinned)."""
    return or_(AudioAsset.item_revision.is_(None), AudioAsset.item_revision == Item.revision)


AGE_RANGES = ("18-24", "25-34", "35-44", "45-54", "55-64", "65+")


class VoiceConsent(Base):
    """Consent to record (M7-08; docs/09 → Voice recording). The current consent is the user's
    latest row with `withdrawn_at IS NULL`. Rows are never deleted or changed (a trigger), except
    that withdrawing sets `withdrawn_at` once."""

    __tablename__ = "voice_consents"
    __table_args__ = (
        CheckConstraint("adult AND training", name="voice_consents_required_check"),
        CheckConstraint(
            "age_range IS NULL OR age_range IN "
            "('18-24', '25-34', '35-44', '45-54', '55-64', '65+')",
            name="voice_consents_age_range_check",
        ),
        CheckConstraint("credit OR credit_name IS NULL", name="voice_consents_credit_check"),
        Index("voice_consents_user", "user_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    adult: Mapped[bool] = mapped_column(Boolean, nullable=False)  # 18 or over (required)
    training: Mapped[bool] = mapped_column(Boolean, nullable=False)  # training use (required)
    open_dataset: Mapped[bool] = mapped_column(Boolean, nullable=False)  # CC BY 4.0, no name
    credit: Mapped[bool] = mapped_column(Boolean, nullable=False)  # named as a contributor
    credit_name: Mapped[str | None] = mapped_column(Text)
    dialect: Mapped[str | None] = mapped_column(Text)
    age_range: Mapped[str | None] = mapped_column(Text)
    consent_version: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created()
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


VOICE_EVENT_KINDS = (
    "consent_given",
    "consent_withdrawn",
    "recording_uploaded",
    "recording_deleted",
    "recording_confirmed",  # a stale clip re-pinned to the item's current revision
)


class VoiceEvent(Base):
    """Append-only audit log of consent and recordings (M7-08). No audio, no PII beyond the user
    id. `asset_id` and `item_id` have no foreign keys: the asset is gone after a deletion."""

    __tablename__ = "voice_events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('consent_given', 'consent_withdrawn', 'recording_uploaded', "
            "'recording_deleted', 'recording_confirmed')",
            name="voice_events_kind_check",
        ),
        Index("voice_events_user", "user_id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    asset_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    item_id: Mapped[str | None] = mapped_column(Text)
    lexeme_id: Mapped[str | None] = mapped_column(Text)  # a word recording (P2)
    created_at: Mapped[datetime] = _created()


AUDIO_VERDICTS = ("sounds_right", "doesnt_sound_right")


class AudioRating(Base):
    """A reviewer's listen check of a synthetic clip (P2, owner 2026-11-24): "Sounds right" or
    "Doesn't sound right", with an optional note. Append-only: these are Tamka's human audio
    ratings, counted per language and voice (later on /quality). They outlive the clip, so there
    is no foreign key to `audio_assets`; `speaker` and `text` keep what was heard."""

    __tablename__ = "audio_ratings"
    __table_args__ = (
        CheckConstraint(
            "verdict IN ('sounds_right', 'doesnt_sound_right')", name="audio_ratings_verdict_check"
        ),
        CheckConstraint(
            "(item_id IS NULL) <> (lexeme_id IS NULL)", name="audio_ratings_target_check"
        ),
        Index("audio_ratings_lang", "lang", "created_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    asset_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    lang: Mapped[str] = mapped_column(Text, nullable=False)
    item_id: Mapped[str | None] = mapped_column(Text)
    lexeme_id: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)  # of the item or word heard
    text: Mapped[str] = mapped_column(Text, nullable=False)  # what the clip says (verified text)
    speaker: Mapped[str | None] = mapped_column(Text)  # the voice, e.g. Kakara's label
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


# ───────────── Learner progress ─────────────


class Enrolment(Base):
    __tablename__ = "enrolments"
    __table_args__ = (
        CheckConstraint(ONE_LEARNER, name="enrolments_learner_check"),
        Index(
            "enrolments_user_lang",
            "user_id",
            "lang",
            unique=True,
            postgresql_where=sql("user_id IS NOT NULL"),
        ),
        Index(
            "enrolments_guest_lang",
            "guest_id",
            "lang",
            unique=True,
            postgresql_where=sql("guest_id IS NOT NULL"),
        ),
        CheckConstraint(
            "goal IS NULL OR goal IN ('family', 'travel', 'work', 'school', 'culture', 'other')",
            name="enrolments_goal_check",
        ),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    guest_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("guests.id"))
    lang: Mapped[str] = mapped_column(ForeignKey("languages.code"), nullable=False)
    # Why the learner is learning this language (onboarding, /settings; M8-03b, migration 0021).
    # It only personalises copy, never what is taught.
    goal: Mapped[str | None] = mapped_column(Text)
    # The course's daily goal in minutes (5, 10, 15 or 20): each course has its own (M8-03b).
    daily_min: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sql("10"))
    level: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql("'new'"))
    created_at: Mapped[datetime] = _created()


class EnrolmentGoal(Base):
    """A course's daily goal from the learner's local date it took effect (A14, migration 0023).
    One row per enrolment and day (a second change the same day replaces the first); /progress
    judges each past day against the goal of that day (tamka.progress.goal)."""

    __tablename__ = "enrolment_goals"
    __table_args__ = (
        CheckConstraint("daily_min BETWEEN 1 AND 240", name="enrolment_goals_daily_min_check"),
    )
    enrolment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("enrolments.id", ondelete="CASCADE"), primary_key=True
    )
    effective_on: Mapped[date] = mapped_column(Date, primary_key=True)
    daily_min: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = _created()


def _by_learner(table: str, *columns: str) -> tuple[Index, Index]:
    """The progress reads' indexes (A13, migration 0023): a table's rows of one learner, partial
    per `user_id` / `guest_id` like `cards_user_lexeme`."""
    return (
        Index(f"{table}_user", "user_id", *columns, postgresql_where=sql("user_id IS NOT NULL")),
        Index(f"{table}_guest", "guest_id", *columns, postgresql_where=sql("guest_id IS NOT NULL")),
    )


class LessonCompletion(Base):
    __tablename__ = "lesson_completions"
    __table_args__ = (
        CheckConstraint(ONE_LEARNER, name="lesson_completions_learner_check"),
        *_by_learner("lesson_completions", "lesson_id", "completed_at"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    guest_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("guests.id"))
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id"), nullable=False)
    xp: Mapped[int] = mapped_column(Integer, nullable=False)
    accuracy: Mapped[float] = mapped_column(REAL, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )


class ReviewSession(Base):
    """A finished review session (M4-02). Its minutes count toward streaks like lessons."""

    __tablename__ = "review_sessions"
    __table_args__ = (
        CheckConstraint(ONE_LEARNER, name="review_sessions_learner_check"),
        *_by_learner("review_sessions", "lang", "completed_at"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    guest_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("guests.id"))
    lang: Mapped[str] = mapped_column(ForeignKey("languages.code"), nullable=False)
    reviewed: Mapped[int] = mapped_column(Integer, nullable=False)
    accuracy: Mapped[float] = mapped_column(REAL, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )


class Attempt(Base):
    """Append-only event log (a trigger rejects UPDATE and DELETE)."""

    __tablename__ = "attempts"
    __table_args__ = (
        CheckConstraint(ONE_LEARNER, name="attempts_learner_check"),
        # A retried POST /attempts with the same key is a replay, per learner (owner, 2026-11-23).
        Index(
            "attempts_user_idempotency_key",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=sql("user_id IS NOT NULL AND idempotency_key IS NOT NULL"),
        ),
        Index(
            "attempts_guest_idempotency_key",
            "guest_id",
            "idempotency_key",
            unique=True,
            postgresql_where=sql("guest_id IS NOT NULL AND idempotency_key IS NOT NULL"),
        ),
        # A13: a learner's answers, newest last (progress, reviews, lesson runs).
        Index(
            "attempts_user_time",
            "user_id",
            "created_at",
            postgresql_where=sql("user_id IS NOT NULL"),
        ),
        Index(
            "attempts_guest_time",
            "guest_id",
            "created_at",
            postgresql_where=sql("guest_id IS NOT NULL"),
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    guest_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("guests.id"))
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"), nullable=False)
    item_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    context: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    verdict: Mapped[Verdict] = mapped_column(verdict_enum, nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    hints_used: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sql("0"))
    client_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    app_version: Mapped[str | None] = mapped_column(Text)
    # Client-generated, one per answer; NULL for older clients (docs/05-API.md → Attempts).
    idempotency_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _created()


class Card(Base):
    """FSRS memory state for (learner, lexeme)."""

    __tablename__ = "cards"
    __table_args__ = (
        CheckConstraint(ONE_LEARNER, name="cards_learner_check"),
        Index(
            "cards_user_lexeme",
            "user_id",
            "lexeme_id",
            unique=True,
            postgresql_where=sql("user_id IS NOT NULL"),
        ),
        Index(
            "cards_guest_lexeme",
            "guest_id",
            "lexeme_id",
            unique=True,
            postgresql_where=sql("guest_id IS NOT NULL"),
        ),
        Index("cards_due", "due"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    guest_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("guests.id"))
    lexeme_id: Mapped[str] = mapped_column(ForeignKey("lexemes.id"), nullable=False)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    due: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    stability: Mapped[float | None] = mapped_column(REAL)
    difficulty: Mapped[float | None] = mapped_column(REAL)
    last_review: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewLog(Base):
    __tablename__ = "review_logs"
    __table_args__ = (
        # A13: a card's history (progress, review sessions) and an attempt's log (replays).
        Index("review_logs_card", "card_id", "reviewed_at"),
        Index("review_logs_attempt", "attempt_id", postgresql_where=sql("attempt_id IS NOT NULL")),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    card_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cards.id", ondelete="CASCADE"), nullable=False
    )
    attempt_id: Mapped[int | None] = mapped_column(ForeignKey("attempts.id"))
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    elapsed_days: Mapped[float | None] = mapped_column(REAL)
    scheduled_days: Mapped[float | None] = mapped_column(REAL)
    retrievability_before: Mapped[float | None] = mapped_column(REAL)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )


# ───────────── Trust loop ─────────────


class ReviewTask(Base):
    __tablename__ = "review_tasks"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'resolved')", name="review_tasks_status_check"),
        Index(
            "review_tasks_one_open_per_item",
            "item_id",
            unique=True,
            postgresql_where=sql("status = 'open' AND item_id IS NOT NULL"),
        ),
        Index(
            "review_tasks_one_open_per_lexeme",
            "lexeme_id",
            unique=True,
            postgresql_where=sql("status = 'open' AND lexeme_id IS NOT NULL"),
        ),
        Index("review_tasks_queue", "lang", "status", "priority"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    kind: Mapped[TaskKind] = mapped_column(task_enum, nullable=False)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("items.id"))
    lexeme_id: Mapped[str | None] = mapped_column(ForeignKey("lexemes.id"))
    lang: Mapped[str] = mapped_column(ForeignKey("languages.code"), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default=sql("0"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql("'open'"))
    created_at: Mapped[datetime] = _created()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewDecision(Base):
    __tablename__ = "review_decisions"
    __table_args__ = (UniqueConstraint("task_id", "reviewer_id"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("review_tasks.id"), nullable=False)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    decision: Mapped[DecisionKind] = mapped_column(decision_enum, nullable=False)
    dialect: Mapped[str | None] = mapped_column(Text)
    correction: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    reasons: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=EMPTY_TEXT_ARRAY
    )
    # The revision of the task's target: the item's, or the lexeme's for a lexeme task.
    item_revision: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _created()


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint(
            "resolution IS NULL OR resolution IN ('kept', 'corrected', 'removed')",
            name="reports_resolution_check",
        ),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    guest_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("guests.id"))
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[str | None] = mapped_column(Text)
    task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("review_tasks.id"))
    created_at: Mapped[datetime] = _created()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution: Mapped[str | None] = mapped_column(Text)  # kept | corrected | removed
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


PROFICIENCIES = ("native", "fluent")


class ReviewerInterest(Base):
    """Someone offered to review a language (docs/09 → Reviewer interest: personal data, kept
    until they're invited or declined, then deleted)."""

    __tablename__ = "reviewer_interest"
    __table_args__ = (
        UniqueConstraint("email", "lang"),
        CheckConstraint(
            "proficiency IS NULL OR proficiency IN ('native', 'fluent')",
            name="reviewer_interest_proficiency_check",
        ),
        CheckConstraint(
            "dialect IS NULL OR char_length(dialect) <= 80", name="reviewer_interest_dialect_check"
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    email: Mapped[str] = mapped_column(CITEXT, nullable=False)
    lang: Mapped[str] = mapped_column(ForeignKey("languages.code"), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )
    contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # P7: how well they speak it (NULL on rows from before P7), the area or dialect in their own
    # words (≤ 80), and whether they can record audio.
    proficiency: Mapped[str | None] = mapped_column(Text)
    dialect: Mapped[str | None] = mapped_column(Text)
    can_record: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sql("false"))


ROLE_EVENTS = ("invited", "declined", "granted", "revoked")


class RoleEvent(Base):
    """Append-only audit log of reviewer applications and role grants (P7). No email address:
    `user_id` is the person (NULL for a declined applicant, who has no account) and `actor_id` who
    did it (NULL = the admin CLI). `role` is `reviewer`, `lead` or `admin`."""

    __tablename__ = "role_events"
    __table_args__ = (
        CheckConstraint(
            "event IN ('invited', 'declined', 'granted', 'revoked')",
            name="role_events_event_check",
        ),
        CheckConstraint("role IN ('reviewer', 'lead', 'admin')", name="role_events_role_check"),
        Index("role_events_lang", "lang", "created_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    lang: Mapped[str | None] = mapped_column(ForeignKey("languages.code"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    emailed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sql("false"))
    created_at: Mapped[datetime] = _created()


class AccountDeletion(Base):
    """One step of an account deletion (M8-03): `scheduled` (with `due_at`), `restored` or
    `finalised` (with `final_action`; rows from before migration 0021 are immediate deletions,
    `final_action` NULL). Not personal: `subject_sha256` is a SHA-256 of the account's id
    (tamka.account.deletion.subject_hash), so a step can be re-applied to a database restored
    from a backup without keeping who it was. Append-only."""

    __tablename__ = "account_deletions"
    __table_args__ = (
        CheckConstraint(
            "event IN ('scheduled', 'restored', 'finalised')", name="account_deletions_event_check"
        ),
        CheckConstraint(
            "final_action IS NULL OR final_action IN ('anonymise', 'retain')",
            name="account_deletions_final_action_check",
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    recordings_deleted: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=sql("0")
    )
    created_at: Mapped[datetime] = _created()
    event: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql("'finalised'"))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    final_action: Mapped[str | None] = mapped_column(Text)


# ───────────── Evals ─────────────


class EvalRun(Base):
    __tablename__ = "eval_runs"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    git_sha: Mapped[str] = mapped_column(Text, nullable=False)
    sets_manifest_sha: Mapped[str] = mapped_column(Text, nullable=False)
    sets_frozen: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sql("true"))
    git_dirty: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sql("false"))
    hardware: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    timings_s: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created()


class EvalResult(Base):
    """One metric for one system on one set. `status` 'unsupported' = no value, never 0."""

    __tablename__ = "eval_results"
    __table_args__ = (
        CheckConstraint(
            "split IN ('smoke', 'public-heldout', 'clean')", name="eval_results_split_check"
        ),
        CheckConstraint(
            "(status = 'ok' AND value IS NOT NULL) OR (status = 'unsupported' AND value IS NULL)",
            name="eval_results_status_check",
        ),
    )
    run_id: Mapped[str] = mapped_column(
        ForeignKey("eval_runs.id", ondelete="CASCADE"), primary_key=True
    )
    system_id: Mapped[str] = mapped_column(Text, primary_key=True)
    lang_pair: Mapped[str] = mapped_column(Text, primary_key=True)
    split: Mapped[str] = mapped_column(Text, primary_key=True, server_default=sql("'smoke'"))
    task: Mapped[str] = mapped_column(Text, primary_key=True)
    metric: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql("'ok'"))
    value: Mapped[float | None] = mapped_column(REAL)
    n: Mapped[int] = mapped_column(Integer, nullable=False)
    ci_low: Mapped[float | None] = mapped_column(REAL)
    ci_high: Mapped[float | None] = mapped_column(REAL)
    set_name: Mapped[str | None] = mapped_column(Text)
    ref_in_lexicon: Mapped[float | None] = mapped_column(REAL)


class ModelRoute(Base):
    __tablename__ = "model_routes"
    lang: Mapped[str] = mapped_column(Text, primary_key=True)
    task: Mapped[str] = mapped_column(Text, primary_key=True)
    system_id: Mapped[str] = mapped_column(Text, nullable=False)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("eval_runs.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )


class GenerationCalibration(Base):
    """An imported generation calibration report (`ml/tamka_ml/generate/calibrate.py`, M8-01).
    Immutable per id; /quality reads the newest one."""

    __tablename__ = "generation_calibrations"
    __table_args__ = (
        CheckConstraint(
            "measured OR caught_by_auto_checks IS NULL",
            name="generation_calibrations_measured_check",
        ),
    )
    id: Mapped[str] = mapped_column(Text, primary_key=True)  # 'calib-<12 hex of the content>'
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    min_reviewed: Mapped[int] = mapped_column(Integer, nullable=False)
    n_reviewed: Mapped[int] = mapped_column(Integer, nullable=False)
    measured: Mapped[bool] = mapped_column(Boolean, nullable=False)
    caught_by_auto_checks: Mapped[float | None] = mapped_column(REAL)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    imported_at: Mapped[datetime] = _created()


class WordProbeRun(Base):
    """An imported word-knowledge probe run (`ml/tamka_ml/evals/probe.py`, P6): the model's
    English answer for each verified word, scored against the gloss. Immutable per id; /quality
    shows, per language, the newest run that probed it."""

    __tablename__ = "word_probe_runs"
    id: Mapped[str] = mapped_column(Text, primary_key=True)  # 'probe-<UTC time>-<6 hex>'
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    record: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    imported_at: Mapped[datetime] = _created()


# ───────────── Observability (M7-03) ─────────────

ANALYTICS_EVENT_NAMES = (
    "lesson_started",
    "lesson_completed",
    "answer_checked",
    "review_completed",
    "report_sent",
)
# Answer latency, then lesson and review session lengths (tamka.analytics.events.duration_bucket).
DURATION_BUCKETS = (
    "0-2s", "2-5s", "5-10s", "10-30s", "30s+", "0-1m", "1-3m", "3-5m", "5-10m", "10-20m", "20m+"
)  # fmt: skip


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class AnalyticsEvent(Base):
    """A product analytics event (M7-03; docs/09 → Product analytics). Pseudonymous and
    append-only: `actor_key` is an HMAC of the learner that rotates (`tamka.analytics.events`);
    there is no email, account or guest id, IP address or user agent, and no free text (a
    report's reason code only). The checks keep content ids and codes id-shaped. Rows are deleted
    only by the retention purge (`SET LOCAL tamka.purging = 'on'`, python -m tamka.admin
    purge-analytics)."""

    __tablename__ = "analytics_events"
    __table_args__ = (
        CheckConstraint(_in("name", ANALYTICS_EVENT_NAMES), name="analytics_events_name_check"),
        CheckConstraint("actor_key ~ '^[0-9a-f]{32}$'", name="analytics_events_actor_key_check"),
        CheckConstraint(
            "learner_kind IN ('guest', 'user')", name="analytics_events_learner_kind_check"
        ),
        CheckConstraint("client IN ('web', 'offline_sync')", name="analytics_events_client_check"),
        CheckConstraint(
            "device IS NULL OR device IN ('mobile', 'desktop')",
            name="analytics_events_device_check",
        ),
        CheckConstraint(
            "context IS NULL OR context IN ('lesson', 'review')",
            name="analytics_events_context_check",
        ),
        CheckConstraint(
            "verdict IS NULL OR verdict IN ('correct', 'almost', 'incorrect', 'skipped')",
            name="analytics_events_verdict_check",
        ),
        CheckConstraint(
            f"duration_bucket IS NULL OR {_in('duration_bucket', DURATION_BUCKETS)}",
            name="analytics_events_duration_bucket_check",
        ),
        CheckConstraint(
            "coalesce(lang, '') ~ '^[A-Za-z0-9-]{0,16}$'"
            " AND coalesce(unit_id, '') ~ '^[A-Za-z0-9._-]{0,64}$'"
            " AND coalesce(lesson_id, '') ~ '^[A-Za-z0-9._-]{0,64}$'"
            " AND coalesce(item_id, '') ~ '^[A-Za-z0-9._-]{0,64}$'"
            " AND coalesce(item_type, '') ~ '^[a-z_]{0,32}$'"
            " AND coalesce(reason, '') ~ '^[a-z_]{0,40}$'",
            name="analytics_events_codes_check",
        ),
        CheckConstraint(
            "item_count IS NULL OR item_count BETWEEN 0 AND 1000",
            name="analytics_events_item_count_check",
        ),
        Index("analytics_events_name_time", "name", "occurred_at"),
        Index("analytics_events_time", "occurred_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )
    actor_key: Mapped[str] = mapped_column(Text, nullable=False)
    learner_kind: Mapped[str] = mapped_column(Text, nullable=False)
    client: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql("'web'"))
    device: Mapped[str | None] = mapped_column(Text)
    lang: Mapped[str | None] = mapped_column(Text)
    unit_id: Mapped[str | None] = mapped_column(Text)
    lesson_id: Mapped[str | None] = mapped_column(Text)
    item_id: Mapped[str | None] = mapped_column(Text)
    item_type: Mapped[str | None] = mapped_column(Text)
    context: Mapped[str | None] = mapped_column(Text)
    verdict: Mapped[str | None] = mapped_column(Text)
    correct: Mapped[bool | None] = mapped_column(Boolean)
    duration_bucket: Mapped[str | None] = mapped_column(Text)
    item_count: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text)


class ErrorEvent(Base):
    """An error Tamka caught (M7-03; /admin/errors): an unhandled API exception or a browser's
    error report. The message is scrubbed (`tamka.core.scrub.scrub_message`: no email, token, IP
    address, id or query string) and the route is a template. Grouped by `fingerprint`. Kept 30
    days (python -m tamka.admin purge-analytics)."""

    __tablename__ = "error_events"
    __table_args__ = (
        CheckConstraint("source IN ('api', 'web')", name="error_events_source_check"),
        CheckConstraint("fingerprint ~ '^[0-9a-f]{16}$'", name="error_events_fingerprint_check"),
        CheckConstraint(
            "char_length(kind) <= 64 AND char_length(message) <= 300"
            " AND char_length(coalesce(route, '')) <= 200"
            " AND char_length(coalesce(release, '')) <= 64"
            " AND char_length(coalesce(request_id, '')) <= 32",
            name="error_events_size_check",
        ),
        Index("error_events_time", "created_at"),
        Index("error_events_fingerprint", "fingerprint", "created_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    route: Mapped[str | None] = mapped_column(Text)
    status: Mapped[int | None] = mapped_column(Integer)
    release: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


# ───────────── Operations (C-01) ─────────────

OPS_JOBS = ("backup", "export")


class OpsHeartbeat(Base):
    """One finished run of a server job (A8, migration 0023): the nightly backup (`backup.sh
    nightly`) and the nightly review export (`export-reviews.sh heartbeat`), written with
    `python -m tamka.admin heartbeat`. `/admin` shows the newest per job. No personal data: the
    detail is a short summary, scrubbed (tamka.core.scrub) and at most 200 characters."""

    __tablename__ = "ops_heartbeats"
    __table_args__ = (
        CheckConstraint("job IN ('backup', 'export')", name="ops_heartbeats_job_check"),
        CheckConstraint(
            "detail IS NULL OR char_length(detail) <= 200", name="ops_heartbeats_detail_check"
        ),
        Index("ops_heartbeats_job_time", "job", "finished_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job: Mapped[str] = mapped_column(Text, nullable=False)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    detail: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )


# ───────────── Listening tests (R-13, owner decision 14) ─────────────

LISTENING_PICKS = ("A", "B", "unsure")


class ListeningTest(Base):
    """A blind A/B listening test (R-13, migration 0026; tamka.listening): the rendered clips of
    `python -m tamka_voices.eval_voice --bundle`, one real take and one synthetic clip per pair.
    Only clips are uploaded, never a model. Listeners answer through invite links."""

    __tablename__ = "listening_tests"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'closed')", name="listening_tests_status_check"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    lang: Mapped[str] = mapped_column(ForeignKey("languages.code"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=sql("'open'"))
    bundle_sha256: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = _created()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ListeningClip(Base):
    """One rendered clip of a test, stored privately (`listening/<test>/<sha>.wav`); listeners
    get it only through a short-lived signed URL."""

    __tablename__ = "listening_clips"
    __table_args__ = (UniqueConstraint("test_id", "name"),)
    id: Mapped[uuid.UUID] = _uuid_pk()
    test_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listening_tests.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)  # its path in the bundle
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)


class ListeningPair(Base):
    """One blind pair: clip A and clip B, one of them the real take (`real`, never sent to a
    listener)."""

    __tablename__ = "listening_pairs"
    __table_args__ = (
        UniqueConstraint("test_id", "pair_key"),
        CheckConstraint("real IN ('A', 'B')", name="listening_pairs_real_check"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    test_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listening_tests.id", ondelete="CASCADE"), nullable=False
    )
    pair_key: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    system: Mapped[str] = mapped_column(Text, nullable=False)
    clip_a: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listening_clips.id", ondelete="CASCADE"), nullable=False
    )
    clip_b: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listening_clips.id", ondelete="CASCADE"), nullable=False
    )
    real: Mapped[str] = mapped_column(Text, nullable=False)


class ListeningInvite(Base):
    """An invite link for one listener: no account. Only the token's sha256 is stored; the link
    is shown once. `label` is the admin's own note (e.g. "Listener 1"), never a name or email."""

    __tablename__ = "listening_invites"
    __table_args__ = (
        CheckConstraint("char_length(label) <= 40", name="listening_invites_label_check"),
    )
    id: Mapped[uuid.UUID] = _uuid_pk()
    test_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listening_tests.id", ondelete="CASCADE"), nullable=False
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    token_sha256: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ListeningAnswer(Base):
    """A listener's answer to one pair: which clip is a real person (A, B) or "unsure". Answering
    again replaces it."""

    __tablename__ = "listening_answers"
    __table_args__ = (
        CheckConstraint("picked IN ('A', 'B', 'unsure')", name="listening_answers_picked_check"),
    )
    invite_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listening_invites.id", ondelete="CASCADE"), primary_key=True
    )
    pair_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listening_pairs.id", ondelete="CASCADE"), primary_key=True
    )
    picked: Mapped[str] = mapped_column(Text, nullable=False)
    answered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=NOW
    )
