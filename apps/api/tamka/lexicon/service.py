"""Lexicon search query (docs/05-API.md → Lexicon).

Accent-insensitive: the query is folded with `tamka.text.fold` and matched against
`lexemes.text_folded` (the loader stores `fold(text)` there) and `lower(gloss_en)`. Matching is
ILIKE substring, plus pg_trgm similarity (`%`) on the folded text for small typos. Ranking uses
the trigram indexes `lexemes_trgm` and `lexemes_gloss_trgm`.
"""

import base64
import binascii
import json
from dataclasses import dataclass

from sqlalchemy import ColumnElement, Select, and_, case, exists, func, literal, or_, select, tuple_
from sqlalchemy.orm import Session

from tamka.core.errors import ApiError
from tamka.models import Language, Lexeme, TrustStatus
from tamka.text import fold, nfc

# Statuses a learner may see. Rule 1 (CLAUDE.md): unreviewed text only when the dev flag is on.
VERIFIED_ONLY: tuple[TrustStatus, ...] = (TrustStatus.verified,)
WITH_PENDING: tuple[TrustStatus, ...] = (
    TrustStatus.verified,
    TrustStatus.pending_review,
    TrustStatus.ai_generated,
)


def visible_statuses(*, verified: bool, serve_pending_content: bool) -> tuple[TrustStatus, ...]:
    """`verified=false` widens the filter only if SERVE_PENDING_CONTENT is on. Never `rejected`."""
    if not verified and serve_pending_content:
        return WITH_PENDING
    return VERIFIED_ONLY


@dataclass(frozen=True)
class LexiconHit:
    lexeme: Lexeme
    audio_url: str | None


@dataclass(frozen=True)
class LexiconResult:
    hits: list[LexiconHit]
    next_cursor: str | None


# ── Cursor ──────────────────────────────────────────────────────────────────────────────────
# Opaque base64url JSON. Without `q`: keyset {"k": [lang, text, id]} (stable under inserts).
# With `q`: {"o": offset} into the ranked list (MVP; ranking is not a stable key).


def encode_cursor(payload: dict[str, object]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> dict[str, object]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        data = json.loads(raw)
    except (binascii.Error, ValueError) as exc:
        raise ApiError(400, "invalid_cursor", "The cursor is malformed") from exc
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_cursor", "The cursor is malformed")
    return data


def _keyset(data: dict[str, object]) -> tuple[str, str, str]:
    key = data.get("k")
    if isinstance(key, list) and len(key) == 3 and all(isinstance(p, str) for p in key):
        return key[0], key[1], key[2]
    raise ApiError(400, "invalid_cursor", "The cursor does not belong to this query")


def _offset(data: dict[str, object]) -> int:
    off = data.get("o")
    if isinstance(off, int) and not isinstance(off, bool) and off >= 0:
        return off
    raise ApiError(400, "invalid_cursor", "The cursor does not belong to this query")


# ── Query ───────────────────────────────────────────────────────────────────────────────────


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def audio_url_for(lexeme: Lexeme) -> str | None:
    """Hook for signed audio URLs (M2-01). Until storage signing exists, no URL is returned."""
    return None


def search_lexicon(
    session: Session,
    *,
    lang: str | None,
    q: str | None,
    statuses: tuple[TrustStatus, ...],
    limit: int,
    cursor: str | None,
) -> LexiconResult:
    if lang is not None:
        lang = nfc(lang)
        if not session.scalar(select(exists().where(Language.code == lang))):
            raise ApiError(404, "language_not_found", f"Language {lang} does not exist")

    filters: list[ColumnElement[bool]] = [Lexeme.trust.in_(statuses)]
    if lang is not None:
        filters.append(Lexeme.lang == lang)

    folded = fold(nfc(q)) if q else ""
    cursor_data = decode_cursor(cursor) if cursor else None
    stmt: Select[Lexeme]

    if folded:
        gloss = func.lower(Lexeme.gloss_en)
        needle = literal(folded)
        contains = f"%{_escape_like(folded)}%"
        prefix = f"{_escape_like(folded)}%"
        filters.append(
            or_(
                Lexeme.text_folded.ilike(contains, escape="\\"),
                gloss.ilike(contains, escape="\\"),
                Lexeme.text_folded.op("%")(needle),
            )
        )
        tier = case(
            (or_(Lexeme.text_folded == needle, gloss == needle), 0),
            (
                or_(
                    Lexeme.text_folded.ilike(prefix, escape="\\"),
                    gloss.ilike(prefix, escape="\\"),
                ),
                1,
            ),
            else_=2,
        )
        score = func.greatest(
            func.similarity(Lexeme.text_folded, needle), func.similarity(gloss, needle)
        )
        offset = _offset(cursor_data) if cursor_data is not None else 0
        stmt = (
            select(Lexeme)
            .where(and_(*filters))
            .order_by(tier, score.desc(), Lexeme.id)
            .offset(offset)
            .limit(limit + 1)
        )
        rows = list(session.scalars(stmt))
        more = len(rows) > limit
        rows = rows[:limit]
        next_cursor = encode_cursor({"o": offset + limit}) if more else None
    else:
        if cursor_data is not None:
            filters.append(
                tuple_(Lexeme.lang, Lexeme.text, Lexeme.id) > tuple_(*_keyset(cursor_data))
            )
        stmt = (
            select(Lexeme)
            .where(and_(*filters))
            .order_by(Lexeme.lang, Lexeme.text, Lexeme.id)
            .limit(limit + 1)
        )
        rows = list(session.scalars(stmt))
        more = len(rows) > limit
        rows = rows[:limit]
        last = rows[-1] if rows else None
        next_cursor = (
            encode_cursor({"k": [last.lang, last.text, last.id]}) if more and last else None
        )

    return LexiconResult(
        hits=[LexiconHit(lexeme=r, audio_url=audio_url_for(r)) for r in rows],
        next_cursor=next_cursor,
    )
