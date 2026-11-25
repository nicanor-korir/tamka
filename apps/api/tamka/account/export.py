"""Download my data (M8-03; docs/09 → User rights → Export).

Everything Tamka holds about the learner, as one JSON document: their own rows only. Where a row
of theirs mentions someone else (a reviewer role they granted, say), that person's id is left
out. Content ids (items, words, review tasks) are included: they're public course content.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from tamka.account.settings import resolve, stored_settings
from tamka.auth.session import Learner
from tamka.models import (
    Attempt,
    AudioAsset,
    AudioRating,
    Card,
    Enrolment,
    EnrolmentGoal,
    Guest,
    LessonCompletion,
    Lexeme,
    Report,
    ReviewDecision,
    ReviewerInterest,
    ReviewerLanguage,
    ReviewLog,
    ReviewSession,
    ReviewTask,
    RoleEvent,
    User,
    UserRoleGrant,
    VoiceConsent,
    VoiceEvent,
)
from tamka.storage import ObjectStore

FORMAT = "tamka-export-v1"


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v is not None else None


def _rows(db: Session, stmt: Select[Any]) -> list[Any]:
    return list(db.scalars(stmt))


def _progress(db: Session, learner: Learner) -> dict[str, Any]:
    def mine(model: Any) -> Any:
        return getattr(model, learner.column) == learner.id

    cards = _rows(db, select(Card).where(mine(Card)).order_by(Card.lexeme_id))
    logs: dict[Any, list[ReviewLog]] = {}
    if cards:
        for row in db.scalars(
            select(ReviewLog)
            .where(ReviewLog.card_id.in_([c.id for c in cards]))
            .order_by(ReviewLog.reviewed_at, ReviewLog.id)
        ):
            logs.setdefault(row.card_id, []).append(row)
    enrolments = _rows(db, select(Enrolment).where(mine(Enrolment)).order_by(Enrolment.lang))
    goal_history: dict[Any, list[dict[str, Any]]] = {}
    if enrolments:
        for g in db.scalars(
            select(EnrolmentGoal)
            .where(EnrolmentGoal.enrolment_id.in_([e.id for e in enrolments]))
            .order_by(EnrolmentGoal.effective_on)
        ):
            goal_history.setdefault(g.enrolment_id, []).append(
                {"effective_on": g.effective_on.isoformat(), "daily_min": g.daily_min}
            )
    return {
        "enrolments": [
            {
                "lang": e.lang,
                "goal": e.goal,
                "daily_min": e.daily_min,
                "level": e.level,
                "created_at": _iso(e.created_at),
                # A14: each daily goal and the day it took effect (the learner's local date).
                "daily_min_history": goal_history.get(e.id, []),
            }
            for e in enrolments
        ],
        "lesson_completions": [
            {
                "lesson_id": c.lesson_id,
                "xp": c.xp,
                "accuracy": c.accuracy,
                "duration_ms": c.duration_ms,
                "completed_at": _iso(c.completed_at),
            }
            for c in _rows(
                db,
                select(LessonCompletion)
                .where(mine(LessonCompletion))
                .order_by(LessonCompletion.completed_at),
            )
        ],
        "review_sessions": [
            {
                "lang": s.lang,
                "reviewed": s.reviewed,
                "accuracy": s.accuracy,
                "duration_ms": s.duration_ms,
                "completed_at": _iso(s.completed_at),
            }
            for s in _rows(
                db, select(ReviewSession).where(mine(ReviewSession)).order_by(ReviewSession.id)
            )
        ],
        "attempts": [
            {
                "id": a.id,
                "item_id": a.item_id,
                "item_revision": a.item_revision,
                "context": a.context,
                "answer": a.answer,
                "verdict": a.verdict.value,
                "latency_ms": a.latency_ms,
                "hints_used": a.hints_used,
                "client_ts": _iso(a.client_ts),
                "app_version": a.app_version,
                "idempotency_key": str(a.idempotency_key) if a.idempotency_key else None,
                "created_at": _iso(a.created_at),
            }
            for a in _rows(db, select(Attempt).where(mine(Attempt)).order_by(Attempt.id))
        ],
        "cards": [
            {
                "lexeme_id": c.lexeme_id,
                "due": _iso(c.due),
                "stability": c.stability,
                "difficulty": c.difficulty,
                "last_review": _iso(c.last_review),
                "state": c.state,
                "reviews": [
                    {
                        "rating": r.rating,
                        "reviewed_at": _iso(r.reviewed_at),
                        "attempt_id": r.attempt_id,
                        "elapsed_days": r.elapsed_days,
                        "scheduled_days": r.scheduled_days,
                        "retrievability_before": r.retrievability_before,
                    }
                    for r in logs.get(c.id, [])
                ],
            }
            for c in cards
        ],
        "reports": [
            {
                "id": str(r.id),
                "item_id": r.item_id,
                "reason": r.reason,
                "details": r.details,
                "created_at": _iso(r.created_at),
                "resolved_at": _iso(r.resolved_at),
                "resolution": r.resolution,
            }
            for r in _rows(db, select(Report).where(mine(Report)).order_by(Report.created_at))
        ],
    }


def _reviewer(db: Session, store: ObjectStore, user: User) -> dict[str, Any]:
    uid = user.id
    decisions = db.execute(
        select(ReviewDecision, ReviewTask)
        .join(ReviewTask, ReviewTask.id == ReviewDecision.task_id)
        .where(ReviewDecision.reviewer_id == uid)
        .order_by(ReviewDecision.created_at, ReviewDecision.id)
    ).all()
    recordings = _rows(
        db, select(AudioAsset).where(AudioAsset.recorded_by == uid).order_by(AudioAsset.created_at)
    )
    role_events = _rows(
        db,
        select(RoleEvent)
        .where((RoleEvent.user_id == uid) | (RoleEvent.actor_id == uid))
        .order_by(RoleEvent.created_at, RoleEvent.id),
    )
    return {
        "roles": sorted(
            str(r.value)
            for r in db.scalars(select(UserRoleGrant.role).where(UserRoleGrant.user_id == uid))
        ),
        "reviewer_languages": [
            {"lang": r.lang, "dialect": r.dialect, "is_lead": r.is_lead, "area": r.area}
            for r in _rows(
                db,
                select(ReviewerLanguage)
                .where(ReviewerLanguage.user_id == uid)
                .order_by(ReviewerLanguage.lang, ReviewerLanguage.dialect),
            )
        ],
        "review_decisions": [
            {
                "id": str(d.id),
                "task_id": str(t.id),
                "task_kind": t.kind.value,
                "item_id": t.item_id,
                "lexeme_id": t.lexeme_id,
                "lang": t.lang,
                "revision": d.item_revision,
                "decision": d.decision.value,
                "dialect": d.dialect,
                "reasons": list(d.reasons),
                "correction": d.correction,
                "created_at": _iso(d.created_at),
            }
            for d, t in decisions
        ],
        "suggested_words": [
            {
                "id": lx.id,
                "lang": lx.lang,
                "text": lx.text,
                "gloss_en": lx.gloss_en,
                "trust": lx.trust.value,
                "created_at": _iso(lx.created_at),
            }
            for lx in _rows(
                db, select(Lexeme).where(Lexeme.suggested_by == uid).order_by(Lexeme.id)
            )
        ],
        "voice_consents": [
            {
                "id": str(c.id),
                "adult": c.adult,
                "training": c.training,
                "open_dataset": c.open_dataset,
                "credit": c.credit,
                "credit_name": c.credit_name,
                "dialect": c.dialect,
                "age_range": c.age_range,
                "consent_version": c.consent_version,
                "created_at": _iso(c.created_at),
                "withdrawn_at": _iso(c.withdrawn_at),
            }
            for c in _rows(
                db,
                select(VoiceConsent)
                .where(VoiceConsent.user_id == uid)
                .order_by(VoiceConsent.created_at),
            )
        ],
        "voice_events": [
            {
                "kind": e.kind,
                "asset_id": str(e.asset_id) if e.asset_id else None,
                "item_id": e.item_id,
                "lexeme_id": e.lexeme_id,
                "created_at": _iso(e.created_at),
            }
            for e in _rows(
                db, select(VoiceEvent).where(VoiceEvent.user_id == uid).order_by(VoiceEvent.id)
            )
        ],
        # The files themselves: signed links, valid for an hour.
        "recordings": [
            {
                "id": str(a.id),
                "item_id": a.item_id,
                "lexeme_id": a.lexeme_id,
                "duration_ms": a.duration_ms,
                "speaker": a.speaker,
                "created_at": _iso(a.created_at),
                "url": store.presigned_get_url(a.storage_key),
            }
            for a in recordings
        ],
        "listen_checks": [
            {
                "lang": r.lang,
                "item_id": r.item_id,
                "lexeme_id": r.lexeme_id,
                "revision": r.revision,
                "text": r.text,
                "speaker": r.speaker,
                "verdict": r.verdict,
                "note": r.note,
                "created_at": _iso(r.created_at),
            }
            for r in _rows(
                db, select(AudioRating).where(AudioRating.user_id == uid).order_by(AudioRating.id)
            )
        ],
        # About you (granted, revoked, invited) or done by you; the other person's id is left out.
        "role_events": [
            {
                "event": e.event,
                "role": e.role,
                "lang": e.lang,
                "about_you": e.user_id == uid,
                "by_you": e.actor_id == uid,
                "emailed": e.emailed,
                "created_at": _iso(e.created_at),
            }
            for e in role_events
        ],
        "reviewer_interest": [
            {
                "lang": r.lang,
                "proficiency": r.proficiency,
                "dialect": r.dialect,
                "can_record": r.can_record,
                "note": r.note,
                "created_at": _iso(r.created_at),
                "contacted_at": _iso(r.contacted_at),
            }
            for r in (
                _rows(
                    db,
                    select(ReviewerInterest)
                    .where(ReviewerInterest.email == user.email)
                    .order_by(ReviewerInterest.lang),
                )
                if user.email
                else []
            )
        ],
    }


def build_export(db: Session, store: ObjectStore, learner: Learner) -> dict[str, Any]:
    """The learner's data (module doc)."""
    row = db.get(User if learner.kind == "user" else Guest, learner.id)
    account: dict[str, Any] = {"kind": learner.kind, "id": str(learner.id)}
    if isinstance(row, User):
        account |= {
            "email": row.email,
            "phone": row.phone,  # M8-05
            "display_name": row.display_name,
            "timezone": row.timezone,
            "ui_locale": row.ui_locale,
            "created_at": _iso(row.created_at),
        }
    elif isinstance(row, Guest):
        account |= {"timezone": row.timezone, "created_at": _iso(row.created_at)}
    out: dict[str, Any] = {
        "format": FORMAT,
        "exported_at": datetime.now(UTC).isoformat(),
        "account": account,
        "settings": resolve(stored_settings(db, learner)).model_dump(),
        **_progress(db, learner),
    }
    if isinstance(row, User):
        out |= _reviewer(db, store, row)
    return out
