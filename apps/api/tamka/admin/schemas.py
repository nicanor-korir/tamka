"""Response and request models of the admin console API (A-01; docs/05-API.md → Admin)."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

from tamka.auth.grants import normalise_email
from tamka.text import nfc

ConsoleRole = Literal["reviewer", "lead", "admin"]
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DIALECT = re.compile(r"^[\w-]+( [\w-]+)*$")

# ───────────── overview and status ─────────────


class TrustCounts(BaseModel):
    verified: int = 0
    pending_review: int = 0
    rejected: int = 0
    ai_generated: int = 0


class OpenTasks(BaseModel):
    items: int = 0
    words: int = 0


class AudioCoverage(BaseModel):
    """Verified lesson items that play audio, by what learners hear: native > approved synthetic
    > none (`tamka.voice.clips`)."""

    needs_audio: int = 0
    native: int = 0
    synthetic: int = 0
    none: int = 0


class ReviewerTotals(BaseModel):
    leads: int = 0
    regular: int = 0


class LanguageHealth(BaseModel):
    code: str
    name: str
    status: str
    lexemes: TrustCounts
    items: TrustCounts
    open_tasks: OpenTasks
    pending_candidates: int  # AI-proposed words (P3) still waiting for review
    audio: AudioCoverage
    reviewers: ReviewerTotals
    decisions_7d: int  # approve, correct, reject and revoke decisions (skips aren't decisions)
    applications: int  # reviewer sign-ups waiting on /reviewer/applications


class Overview(BaseModel):
    languages: list[LanguageHealth]
    window_days: int
    generated_at: datetime


class EvalRunRef(BaseModel):
    id: str
    created_at: datetime
    git_sha: str


class ProbeRunRef(BaseModel):
    id: str
    created_at: datetime
    model: str


class JobHeartbeat(BaseModel):
    """The newest reports of a server job (A8, C-01: `ops_heartbeats`, written by
    `python -m tamka.admin heartbeat` from `backup.sh nightly` and `export-reviews.sh`)."""

    job: Literal["backup", "export"]
    last_run_at: datetime | None  # the newest report, ok or not (None: never reported)
    last_ok: bool | None  # whether that run worked
    detail: str | None  # its summary (scrubbed, no personal data)
    last_ok_at: datetime | None  # the newest successful run
    hours_since_ok: int | None  # whole hours since then (None: never)
    stale: bool  # no successful run in the last `stale_after_hours` (or never): shown red


class Status(BaseModel):
    """What's deployed. Only what the server knows for sure: no secrets, no hosts, no paths."""

    version: str
    env: str
    git_sha: str | None  # TAG from the deploy (a hex sha), None when not deployed by the workflow
    migration: str | None  # the database's Alembic revision
    latest_eval_run: EvalRunRef | None
    latest_probe_run: ProbeRunRef | None
    # A8 (C-01): the nightly backup and review export, as they last reported.
    jobs: list[JobHeartbeat] = []
    stale_after_hours: int = 36
    checked_at: datetime | None = None


# ───────────── people and roles ─────────────


class PersonLanguage(BaseModel):
    lang: str
    dialect: str
    is_lead: bool
    # A4 (C-01): the dialect or area they gave when they signed up, in their own words (or None).
    area: str | None = None


class Person(BaseModel):
    id: uuid.UUID
    email: str | None
    created_at: datetime
    roles: list[Literal["reviewer", "admin"]]
    languages: list[PersonLanguage]
    last_decision_at: datetime | None
    you: bool
    # M8-03: the account is scheduled for deletion, final on this date (restorable until then).
    deletion_due_at: datetime | None = None


class PeoplePage(BaseModel):
    people: list[Person]
    total: int
    limit: int
    offset: int
    q: str


def _clean_email(v: str) -> str:
    v = normalise_email(v)
    if not _EMAIL.match(v):
        raise ValueError("enter an email address like name@example.com")
    return v


def _clean_dialect(v: str) -> str:
    v = " ".join(nfc(v).split())
    if not _DIALECT.match(v):
        raise ValueError("a dialect is letters, digits and hyphens, e.g. standard or nandi")
    return v


Email = Annotated[str, Field(max_length=254), AfterValidator(_clean_email)]
Dialect = Annotated[str, Field(max_length=32), AfterValidator(_clean_dialect)]


class GrantIn(BaseModel):
    email: Email
    role: ConsoleRole
    lang: str | None = Field(default=None, max_length=16)  # reviewer and lead only
    dialect: Dialect = "standard"
    # A6 (C-01): email them a sign-in link (72 hours, as an invitation) with "You can now review
    # <language>" (admin: "You're now an admin"). Only when the grant changed something.
    send_email: bool = True


class RevokeIn(BaseModel):
    user_id: uuid.UUID
    role: ConsoleRole
    # reviewer: that language only (the role stays), or None for the whole role and every
    # language; lead: required (only the lead flag goes); admin: ignored.
    lang: str | None = Field(default=None, max_length=16)
    dialect: Dialect | None = None


class RoleChangeOut(BaseModel):
    changed: bool  # False: they already had it (grant) or didn't have it (revoke); nothing logged
    created_account: bool  # grant only: no account had the email, so one was made
    person: Person
    # A6, grant only: True sent, False the email failed (the grant stands), None not sent (not
    # asked, nothing changed, or the account is closed).
    emailed: bool | None = None
    # A7, revoke of a language: it was their last one, so the reviewer role went too.
    role_removed: bool = False


class EventPerson(BaseModel):
    id: uuid.UUID
    email: str | None  # None for a deleted account ("Deleted account"), whatever was kept
    deleted: bool = False  # the account's deletion is final (M8-03): it never signs in again


class RoleEventOut(BaseModel):
    id: int
    event: Literal["invited", "declined", "granted", "revoked"]
    role: ConsoleRole
    lang: str | None
    user: EventPerson | None  # None: a declined applicant (no account)
    actor: EventPerson | None  # None: the admin CLI
    emailed: bool
    created_at: datetime


class RoleEventsPage(BaseModel):
    events: list[RoleEventOut]
    next_before: int | None  # pass as `before` for older events


# ───────────── reviewer quality ─────────────


class ReviewerQuality(BaseModel):
    user_id: uuid.UUID
    email: str | None
    deleted: bool = False  # the reviewer deleted their account (M8-03); their decisions stay
    lang: str
    is_lead: bool
    decisions: int  # approve, correct, reject and revoke in the language (not skips)
    approvals: int
    overturned: int  # approvals someone else later rejected or corrected (P7's agreement figure)
    last_active: datetime | None  # their newest decision in the language, skips included


class ReviewersPage(BaseModel):
    reviewers: list[ReviewerQuality]


# ───────────── account deletions (M8-03) ─────────────


class ScheduledDeletion(BaseModel):
    user_id: uuid.UUID
    email: str | None
    requested_at: datetime
    due_at: datetime  # when the daily job finalises it
    roles: list[Literal["reviewer", "admin"]]


class DeletionsPage(BaseModel):
    scheduled: list[ScheduledDeletion]  # soonest first
    final_action: Literal["retain", "anonymise"]  # what finalising does (the server's setting)
    grace_days: int


class RestoreOut(BaseModel):
    restored: bool  # False: it wasn't scheduled (restored already)


# ───────────── audio ─────────────


class ClipCount(BaseModel):
    source: Literal["native", "synthetic"]
    listen_status: str | None  # synthetic only: pending | approved | rejected | retired
    clips: int


class OldClip(BaseModel):
    id: uuid.UUID
    source: Literal["native", "synthetic"]
    lang: str | None
    target_kind: Literal["item", "lexeme"]
    target_id: str
    format: str  # the key's extension: webm, ogg or m4a
    created_at: datetime


class StudioImportInfo(BaseModel):
    """The "Import studio recordings" panel (R-11): may this admin import, and limits."""

    consent: bool  # the admin has a current voice consent
    credit_name: str | None  # ... and the name it credits (None: no credit, import refused)
    imported: int  # studio clips in Tamka (anyone's)
    max_mb: int
    max_clips: int


class AudioPage(BaseModel):
    by_source: list[ClipCount]
    total: int
    opus: int
    not_opus: int
    old_clips: list[OldClip]  # the oldest first, at most `listed`
    listed: int
    transcode_max: int  # the most one Transcode request converts
    studio: StudioImportInfo


class TranscodeIn(BaseModel):
    limit: int = Field(default=5, ge=1, le=20)
    dry_run: bool = False


class TranscodeResultOut(BaseModel):
    id: uuid.UUID
    outcome: Literal["transcoded", "would_transcode", "skipped"]
    old_key: str
    new_key: str | None
    old_bytes: int | None
    new_bytes: int | None
    # skipped: no_target, object_missing, or the transcoder's code (invalid_audio,
    # recording_too_long, transcoder_busy, transcoder_unavailable)
    reason: str | None


class TranscodeOut(BaseModel):
    results: list[TranscodeResultOut]
    remaining: int  # clips still not stored as Opus (skipped ones included)


class StudioClipOut(BaseModel):
    line_id: str
    lexeme_id: str | None
    text: str | None
    kind: Literal["word", "sentence"] = "word"  # sentence: a corpus line (R-13)
    created: bool = False  # a sentence whose pending phrase this import created
    outcome: Literal["imported", "replaced", "skipped"]
    # skipped: bad_entry, duplicate, unknown_word, wrong_language, text_changed, missing_file,
    # sha256_mismatch, invalid_wav, already_imported, has_native_clip, text_in_lexicon,
    # sentence_text_changed, or the transcoder's code
    reason: str | None
    detail: str | None


class StudioImportOut(BaseModel):
    speaker: str  # the studio speaker id from the manifest
    lang: str
    imported: int
    replaced: int
    skipped: int
    phrases_created: int = 0  # R-13: pending phrases made from corpus sentences
    results: list[StudioClipOut]
