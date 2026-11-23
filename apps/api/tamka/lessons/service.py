"""Lesson payloads and attempt grading (M2-01).

The correct answer never leaves the server before an attempt:
- choose_* options are shuffled with a permutation derived from HMAC(secret, item, revision), so
  the authored order (often correct-first) isn't visible and the same payload can be cached
  offline. The client answers with the index it saw; the server maps it back.
- match_pairs tiles get opaque HMAC ids per side, shuffled independently.
- Item lexemes are sent as ids only (their text/gloss would reveal answers); the attempt
  response carries the full lexemes for the feedback sheet.
"""

from __future__ import annotations

import hashlib
import hmac
import random
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fsrs import Scheduler
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import ColumnElement, and_, func, literal, select
from sqlalchemy.orm import Session, aliased

from tamka.core.settings import Settings
from tamka.grading import Grade, grade_choice, grade_taps, grade_text
from tamka.models import (
    Attempt,
    AudioAsset,
    AudioSource,
    Card,
    ExerciseType,
    Item,
    ItemLexeme,
    ItemRevision,
    Lesson,
    LessonCompletion,
    Lexeme,
    TrustStatus,
    Unit,
    Verdict,
    audio_is_current,
)
from tamka.srs.scheduler import Review, rating_for, replay
from tamka.storage import ObjectStore
from tamka.trust.provenance import CheckedBy

CHOICE_TYPES = (ExerciseType.choose_meaning, ExerciseType.choose_target)
ACCEPTED = (Verdict.correct, Verdict.almost)


def servable_trust(settings: Settings) -> tuple[TrustStatus, ...]:
    """CLAUDE.md rule 1: only verified items, unless SERVE_PENDING_CONTENT (dev)."""
    if settings.serve_pending_content:
        return (TrustStatus.verified, TrustStatus.pending_review, TrustStatus.ai_generated)
    return (TrustStatus.verified,)


def servable_item(settings: Settings) -> ColumnElement[bool]:
    """CLAUDE.md rule 1 for items, strictly (M7-07): the item is servable *and* so is every lexeme
    it practises. A word a reviewer rejected or corrected (back to pending_review) takes its items
    out of lessons and reviews until it is verified again."""
    trust = servable_trust(settings)
    # Aliases + explicit correlation: callers may join item_lexemes / lexemes themselves.
    link, word = aliased(ItemLexeme), aliased(Lexeme)
    unservable_word = (
        select(literal(1))
        .select_from(link)
        .join(word, word.id == link.lexeme_id)
        .where(link.item_id == Item.id, word.trust.not_in(trust))
        .correlate(Item)
        .exists()
    )
    return and_(Item.trust.in_(trust), ~unservable_word)


# ───────────── deterministic, secret-keyed shuffles ─────────────


def _digest(secret: str, *parts: object) -> bytes:
    msg = ":".join(str(p) for p in parts).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).digest()


def permutation(secret: str, item_id: str, revision: int, n: int, salt: str = "opts") -> list[int]:
    """perm[i] = authored index of the option shown at position i."""
    order = list(range(n))
    random.Random(_digest(secret, salt, item_id, revision)).shuffle(order)
    return order


def tile_id(secret: str, item_id: str, revision: int, side: str, index: int) -> str:
    return _digest(secret, "tile", item_id, revision, side, index).hex()[:10]


def pair_key(secret: str, item_id: str, revision: int, index: int) -> str:
    """Opaque key shared by the two tiles of a pair, for instant client-side feedback.
    It reveals which tiles belong together (by design, owner decision 2026-11-22); the server
    still re-grades the tap log and never trusts the client's verdict (CLAUDE.md rule 8)."""
    return _digest(secret, "pair", item_id, revision, index).hex()[:8]


@dataclass(frozen=True)
class ItemContent:
    """The gradeable content of one revision of an item (current or a snapshot)."""

    id: str
    revision: int
    type: ExerciseType
    prompt: dict[str, Any]
    answer: dict[str, Any]


def present_choices(content: ItemContent, secret: str) -> list[str]:
    options: list[str] = content.answer["options"]
    perm = permutation(secret, content.id, content.revision, len(options))
    return [options[i] for i in perm]


def present_pairs(content: ItemContent, secret: str) -> dict[str, list[dict[str, str]]]:
    pairs: list[list[str]] = content.answer["pairs"]
    left = [
        {
            "id": tile_id(secret, content.id, content.revision, "a", i),
            "text": p[0],
            "key": pair_key(secret, content.id, content.revision, i),
        }
        for i, p in enumerate(pairs)
    ]
    right = [
        {
            "id": tile_id(secret, content.id, content.revision, "b", i),
            "text": p[1],
            "key": pair_key(secret, content.id, content.revision, i),
        }
        for i, p in enumerate(pairs)
    ]
    for side, tiles in (("a", left), ("b", right)):
        perm = permutation(secret, content.id, content.revision, len(tiles), salt=f"tiles-{side}")
        tiles[:] = [tiles[i] for i in perm]
    return {"left": left, "right": right}


# ───────────── loading ─────────────


def lesson_with_lang(db: Session, lesson_id: str) -> tuple[Lesson, str] | None:
    row = db.execute(
        select(Lesson, Unit.lang)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Lesson.id == lesson_id)
    ).first()
    return (row[0], row[1]) if row else None


def servable_items(db: Session, lesson_id: str, settings: Settings) -> list[Item]:
    return list(
        db.scalars(
            select(Item)
            .where(Item.lesson_id == lesson_id, servable_item(settings))
            .order_by(Item.position)
        )
    )


def lexeme_ids_by_item(db: Session, item_ids: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {i: [] for i in item_ids}
    rows = db.execute(
        select(ItemLexeme.item_id, ItemLexeme.lexeme_id)
        .where(ItemLexeme.item_id.in_(item_ids))
        .order_by(ItemLexeme.item_id, ItemLexeme.lexeme_id)
    )
    for item_id, lexeme_id in rows:
        out[item_id].append(lexeme_id)
    return out


def best_audio_by_item(db: Session, item_ids: list[str]) -> dict[str, AudioAsset]:
    """Native recordings first, then the newest synthetic clip. A reviewer clip recorded for an
    earlier revision of its item is left out until it's confirmed (owner decision 2026-11-23)."""
    rows = db.scalars(
        select(AudioAsset)
        .join(Item, Item.id == AudioAsset.item_id)
        .where(AudioAsset.item_id.in_(item_ids), audio_is_current())
        .order_by(AudioAsset.created_at.desc())
    )
    best: dict[str, AudioAsset] = {}
    for asset in rows:
        assert asset.item_id is not None
        current = best.get(asset.item_id)
        if current is None or (
            current.source is not AudioSource.native and asset.source is AudioSource.native
        ):
            best[asset.item_id] = asset
    return best


def item_dto(
    item: Item,
    lexeme_ids: list[str],
    audio: AudioAsset | None,
    store: ObjectStore,
    secret: str,
    origin: str = "unknown",
    checked: CheckedBy | None = None,
    *,
    offline: bool = False,
) -> dict[str, Any]:
    content = ItemContent(item.id, item.revision, item.type, item.prompt, item.answer)
    dto: dict[str, Any] = {
        "id": item.id,
        "revision": item.revision,
        "type": item.type.value,
        "prompt": dict(item.prompt),
        "trust": item.trust.value,
        "origin": origin,
        "lexemes": [{"id": lx} for lx in lexeme_ids],
        "audio_status": item.audio_status,
    }
    if item.type in CHOICE_TYPES:
        dto["options"] = present_choices(content, secret)
    if item.type is ExerciseType.match_pairs:
        dto["pairs"] = present_pairs(content, secret)
    if audio is not None:
        dto["audio_url"] = store.presigned_get_url(audio.storage_key)
        dto["audio_source"] = audio.source.value
    if checked is not None:
        dto["checked_by"] = checked.model_dump()
    if offline:
        key = answer_key(content, secret)
        if key:
            dto["answer_key"] = key
    return dto


def answer_key(content: ItemContent, secret: str) -> dict[str, Any]:
    """The client's provisional-grading key (M7-02 offline). Choice indexes are as shown (the same
    permutation as present_choices). match_pairs needs none: tiles already carry pair keys."""
    a = content.answer
    if content.type in CHOICE_TYPES:
        perm = permutation(secret, content.id, content.revision, len(a["options"]))
        return {"correct": perm.index(int(a["correct"]))}
    if content.type is ExerciseType.listen_type:
        return {"accepted": list(a["accepted"]), "strict": bool(a.get("strict_diacritics", False))}
    return {}


# ───────────── grading an attempt ─────────────


class AnswerMismatch(ValueError):
    """The answer's shape doesn't fit the item type."""


def content_at_revision(db: Session, item: Item, revision: int) -> ItemContent | None:
    if revision == item.revision:
        return ItemContent(item.id, item.revision, item.type, item.prompt, item.answer)
    snap = db.get(ItemRevision, (item.id, revision))
    if snap is None:
        return None
    return ItemContent(item.id, snap.revision, snap.type, snap.prompt, snap.answer)


MAX_TAPS = 40


@dataclass(frozen=True)
class AttemptGrade:
    grade: Grade
    server_hints: int | None = None  # set when the server counts hints itself (match_pairs)


def grade_attempt(
    content: ItemContent, answer: dict[str, Any], secret: str, *, strict_setting: bool
) -> AttemptGrade:
    """Grade the raw answer against the server's own answer (CLAUDE.md rule 8)."""
    a = content.answer
    if content.type in CHOICE_TYPES:
        if "choice" not in answer:
            raise AnswerMismatch("this item needs {choice}")
        options: list[str] = a["options"]
        shown = int(answer["choice"])
        if not 0 <= shown < len(options):
            raise AnswerMismatch("choice is out of range")
        perm = permutation(secret, content.id, content.revision, len(options))
        return AttemptGrade(grade_choice(perm[shown], int(a["correct"]), options))
    if content.type is ExerciseType.listen_type:
        if "text" not in answer:
            raise AnswerMismatch("this item needs {text}")
        strict = strict_setting or bool(a.get("strict_diacritics", False))
        return AttemptGrade(grade_text(str(answer["text"]), list(a["accepted"]), strict=strict))
    if content.type is ExerciseType.match_pairs:
        if "taps" not in answer:
            raise AnswerMismatch("this item needs {taps}: the full ordered tap log")
        pairs: list[list[str]] = a["pairs"]
        left = {tile_id(secret, content.id, content.revision, "a", i): i for i in range(len(pairs))}
        right = {
            tile_id(secret, content.id, content.revision, "b", i): i for i in range(len(pairs))
        }
        taps = answer["taps"]
        if len(taps) > MAX_TAPS:
            raise AnswerMismatch(f"at most {MAX_TAPS} taps")
        try:
            indices = [(left[x], right[y]) for x, y in taps]
        except (KeyError, ValueError, TypeError) as exc:
            raise AnswerMismatch("unknown tile id") from exc
        result = grade_taps(indices, [(p[0], p[1]) for p in pairs])
        return AttemptGrade(result.grade, server_hints=result.wrong_taps)
    raise AnswerMismatch(f"{content.type.value} items aren't graded by the server")


def lexemes_for(db: Session, item_id: str) -> list[Lexeme]:
    return list(
        db.scalars(
            select(Lexeme)
            .join(ItemLexeme, ItemLexeme.lexeme_id == Lexeme.id)
            .where(ItemLexeme.item_id == item_id)
            .order_by(Lexeme.id)
        )
    )


# ───────────── lesson completion (M2-06) ─────────────

LESSON_XP = 10
PERFECT_BONUS_XP = 5


@dataclass(frozen=True)
class NewWord:
    lexeme: Lexeme
    next_review_at: datetime


@dataclass(frozen=True)
class Completion:
    xp: int
    accuracy: float
    new_words: list[NewWord]


RunRows = list[tuple[Attempt, ExerciseType]]


def run_attempts(
    db: Session, learner_column: str, learner_id: object, lesson_id: str, since: datetime
) -> RunRows:
    """The learner's `lesson` attempts on this lesson since `since`, in time order, with types."""
    learner = getattr(Attempt, learner_column)
    rows = db.execute(
        select(Attempt, Item.type)
        .join(Item, Item.id == Attempt.item_id)
        .where(
            learner == learner_id,
            Item.lesson_id == lesson_id,
            Attempt.context == "lesson",
            Attempt.created_at >= since,
        )
        .order_by(Attempt.created_at, Attempt.id)
    ).all()
    return [(att, item_type) for att, item_type in rows]


def summarize_run(
    db: Session,
    learner_column: str,
    learner_id: object,
    rows: RunRows,
    started_at: datetime,
    scheduler: Scheduler,
) -> Completion | None:
    """XP, accuracy and new words for a run (`run_attempts` since `started_at`).

    XP (M3-05): 10 per lesson + 1 per accepted answer + 5 if every item was right first time.
    Accuracy: share of items whose first attempt was accepted (re-queued retries don't count).
    New words: lexemes first met in this run; next review = the stored card's due date (cards are
    written at completion, before this runs), else an FSRS replay of this run's attempts.
    """
    learner = getattr(Attempt, learner_column)
    if not rows:
        return None

    first: dict[str, Attempt] = {}
    accepted_count = 0
    for att, _ in rows:
        first.setdefault(att.item_id, att)
        accepted_count += att.verdict in ACCEPTED
    first_ok = sum(a.verdict in ACCEPTED for a in first.values())
    accuracy = first_ok / len(first)
    xp = LESSON_XP + accepted_count + (PERFECT_BONUS_XP if first_ok == len(first) else 0)

    links = db.execute(
        select(ItemLexeme.item_id, ItemLexeme.lexeme_id).where(ItemLexeme.item_id.in_(list(first)))
    ).all()
    lexemes_by_item: dict[str, list[str]] = {}
    for item_id, lexeme_id in links:
        lexemes_by_item.setdefault(item_id, []).append(lexeme_id)
    met_before = set(
        db.scalars(
            select(ItemLexeme.lexeme_id)
            .join(Attempt, Attempt.item_id == ItemLexeme.item_id)
            .where(learner == learner_id, Attempt.created_at < started_at)
            .distinct()
        )
    )
    reviews: dict[str, list[Review]] = {}
    order: list[str] = []
    for att, item_type in rows:
        rating = rating_for(att.verdict, item_type, att.latency_ms, att.hints_used)
        for lexeme_id in lexemes_by_item.get(att.item_id, []):
            if lexeme_id in met_before:
                continue
            if lexeme_id not in reviews:
                reviews[lexeme_id] = []
                order.append(lexeme_id)
            reviews[lexeme_id].append(Review(att.created_at, rating))
    lexemes = {lx.id: lx for lx in db.scalars(select(Lexeme).where(Lexeme.id.in_(order)))}
    # The stored FSRS card is the truth (M4-01); the replay is only a fallback.
    card_due = dict(
        db.execute(
            select(Card.lexeme_id, Card.due).where(
                getattr(Card, learner_column) == learner_id, Card.lexeme_id.in_(order)
            )
        ).all()
    )
    new_words = [
        NewWord(lexemes[lid], card_due.get(lid) or replay(scheduler, reviews[lid]).due)
        for lid in order
        if lid in lexemes
    ]
    return Completion(xp=xp, accuracy=round(accuracy, 4), new_words=new_words)


# ───────────── lesson sessions (server clock, not the browser's) ─────────────

LESSON_SESSION_SLACK = timedelta(seconds=30)
LESSON_SESSION_MAX_AGE_S = 24 * 3600
RESUME_WINDOW = timedelta(seconds=LESSON_SESSION_MAX_AGE_S)


@dataclass(frozen=True)
class Resume:
    """An unfinished run of a lesson: answers after the learner's last completion of it, within
    RESUME_WINDOW. `done_item_ids` are the items the player counts as finished (accepted, or
    missed twice), in the order they were first answered."""

    started_at: datetime  # the run's first attempt (server clock)
    done_item_ids: list[str]


def unfinished_run(
    db: Session, learner_column: str, learner_id: object, lesson_id: str, now: datetime
) -> Resume | None:
    owner = getattr(LessonCompletion, learner_column)
    last = db.scalar(
        select(func.max(LessonCompletion.completed_at)).where(
            owner == learner_id, LessonCompletion.lesson_id == lesson_id
        )
    )
    since = now - RESUME_WINDOW
    if last is not None and last > since:
        since = last
    rows = run_attempts(db, learner_column, learner_id, lesson_id, since)
    if not rows:
        return None
    tries: dict[str, list[Verdict]] = {}
    for att, _ in rows:
        tries.setdefault(att.item_id, []).append(att.verdict)
    done = [
        item_id
        for item_id, verdicts in tries.items()
        if any(v in ACCEPTED for v in verdicts) or len(verdicts) >= 2
    ]
    return Resume(started_at=rows[0][0].created_at, done_item_ids=done)


_LESSON_SALT = "tamka.lesson-session.v1"


class InvalidLessonSession(ValueError):
    pass


def issue_lesson_session(secret: str, lesson_id: str, started_at: datetime | None = None) -> str:
    """A signed, stateless token: which lesson, and when the server started it."""
    at = (started_at or datetime.now(UTC)).astimezone(UTC)
    payload = {"l": lesson_id, "t": at.isoformat(), "n": secrets.token_hex(4)}
    return URLSafeTimedSerializer(secret, salt=_LESSON_SALT).dumps(payload)


def read_lesson_session(secret: str, token: str, lesson_id: str) -> datetime:
    """The server-side start time of the lesson run (apply LESSON_SESSION_SLACK when querying)."""
    try:
        data = URLSafeTimedSerializer(secret, salt=_LESSON_SALT).loads(
            token, max_age=LESSON_SESSION_MAX_AGE_S
        )
        if data["l"] != lesson_id:
            raise InvalidLessonSession("this lesson session belongs to another lesson")
        started = datetime.fromisoformat(data["t"])
    except (BadSignature, KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, InvalidLessonSession):
            raise
        raise InvalidLessonSession("invalid or expired lesson session") from exc
    return started


def lesson_session_key(secret: str, token: str) -> str:
    """The key a session token was issued for (a lesson id, or "review:<lang>")."""
    try:
        data = URLSafeTimedSerializer(secret, salt=_LESSON_SALT).loads(
            token, max_age=LESSON_SESSION_MAX_AGE_S
        )
        return str(data["l"])
    except (BadSignature, KeyError, TypeError, ValueError) as exc:
        raise InvalidLessonSession("invalid or expired session") from exc
