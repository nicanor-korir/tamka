"""How often reviewers reject AI candidate words, per language (P3; docs/05 → Evals → quality).

Candidate words come from `python -m tamka_ml.candidates` (lexemes whose `sources` include
`ai-candidate`). Per language, from the live tables at request time (a few hundred words at most,
one grouped count and one join over their reject decisions, so no report pipeline is needed and
the number moves with every decision):

- decided = candidates that are `verified` or `rejected` (pending ones aren't counted);
- rejection rate = rejected / decided, with a 95% Wilson score interval;
- the breakdown by reject reason: each rejected candidate counts once per reason given on its
  reject decision(s); a candidate rejected without a reason code (e.g. a signed `rejected` in
  content/) is counted in `rejected_without_reason`.

Rate, interval and reasons are only given once at least `MIN_DECIDED` (50) candidates of the
language are decided (owner decision for /quality numbers, 2026-11-23); before that they are null
and the page says "Not measured yet". A candidate a reviewer corrected and then verified counts as
verified (not rejected); `corrected` counts them separately.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import Text, any_, func, literal, select
from sqlalchemy.orm import Session

from tamka.models import DecisionKind, Language, Lexeme, ReviewDecision, ReviewTask, TrustStatus

CANDIDATE_SOURCE = "ai-candidate"
# The languages the candidate queue proposes words for (owner direction 2026-11-23: Sheng and
# Kenyan English are paused). They always get a row; another language gets one once it has
# candidates.
CANDIDATE_LANGS = ("sw", "kln-nandi")
MIN_DECIDED = 50
Z_95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """Wilson score interval for k successes in n trials (n > 0), clipped to [0, 1]."""
    if n <= 0:
        raise ValueError("n must be positive")
    p = k / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


@dataclass
class CandidateStats:
    lang: str
    name: str
    proposed: int = 0  # every candidate word of the language, any trust
    verified: int = 0
    rejected: int = 0
    corrected: int = 0  # candidates a reviewer corrected (revision > 1)
    reasons: Counter[str] = field(default_factory=Counter)
    rejected_without_reason: int = 0

    @property
    def decided(self) -> int:
        return self.verified + self.rejected

    @property
    def pending(self) -> int:
        return self.proposed - self.decided

    @property
    def measured(self) -> bool:
        return self.decided >= MIN_DECIDED

    def as_dict(self) -> dict[str, object]:
        measured = self.measured
        rate = round(self.rejected / self.decided, 4) if measured else None
        ci = tuple(round(x, 4) for x in wilson(self.rejected, self.decided)) if measured else None
        reasons = (
            [
                {
                    "reason": code,
                    "words": n,
                    "share": round(n / self.rejected, 4) if self.rejected else None,
                }
                for code, n in sorted(self.reasons.items(), key=lambda kv: (-kv[1], kv[0]))
            ]
            if measured
            else []
        )
        return {
            "lang": self.lang,
            "name": self.name,
            "proposed": self.proposed,
            "decided": self.decided,
            "pending": self.pending,
            "verified": self.verified,
            "rejected": self.rejected,
            "corrected": self.corrected,
            "min_decided": MIN_DECIDED,
            "rejection_rate": rate,
            "ci": ci,
            "reasons": reasons,
            "rejected_without_reason": self.rejected_without_reason if measured else None,
        }


def candidate_stats(db: Session) -> list[CandidateStats]:
    # `sources` is a generic ARRAY column (no .contains()): 'ai-candidate' = ANY(sources).
    is_candidate = literal(CANDIDATE_SOURCE, Text) == any_(Lexeme.sources)
    names = dict(db.execute(select(Language.code, Language.name)).all())
    stats: dict[str, CandidateStats] = {
        lang: CandidateStats(lang, names.get(lang, lang)) for lang in CANDIDATE_LANGS
    }

    def row(lang: str) -> CandidateStats:
        return stats.setdefault(lang, CandidateStats(lang, names.get(lang, lang)))

    counts = db.execute(
        select(
            Lexeme.lang,
            Lexeme.trust,
            func.count(),
            func.count().filter(Lexeme.revision > 1),
        )
        .where(is_candidate)
        .group_by(Lexeme.lang, Lexeme.trust)
    ).all()
    for lang, trust, n, corrected in counts:
        s = row(lang)
        s.proposed += n
        s.corrected += corrected
        if trust == TrustStatus.verified:
            s.verified += n
        elif trust == TrustStatus.rejected:
            s.rejected += n

    given: dict[str, set[str]] = {}
    langs: dict[str, str] = {}
    for lexeme_id, lang, reasons in db.execute(
        select(Lexeme.id, Lexeme.lang, ReviewDecision.reasons)
        .join(ReviewTask, ReviewTask.lexeme_id == Lexeme.id)
        .join(ReviewDecision, ReviewDecision.task_id == ReviewTask.id)
        .where(
            is_candidate,
            Lexeme.trust == TrustStatus.rejected,
            ReviewDecision.decision == DecisionKind.reject,
        )
    ):
        given.setdefault(lexeme_id, set()).update(reasons or [])
        langs[lexeme_id] = lang
    for lexeme_id, codes in given.items():
        row(langs[lexeme_id]).reasons.update(codes)
    for s in stats.values():
        with_reason = sum(1 for lid, codes in given.items() if langs[lid] == s.lang and codes)
        s.rejected_without_reason = s.rejected - with_reason
    order = {lang: i for i, lang in enumerate(CANDIDATE_LANGS)}
    return sorted(stats.values(), key=lambda s: (order.get(s.lang, len(order)), s.lang))
