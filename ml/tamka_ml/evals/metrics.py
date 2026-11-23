"""Eval metrics (docs/06 → Metrics): corpus chrF++, exact match, bootstrap 95% CIs."""

from __future__ import annotations

import random
import re
import unicodedata
from collections.abc import Callable, Sequence

from sacrebleu.metrics.chrf import CHRF

# chrF++ = chrF with word bigrams (word_order=2); otherwise sacrebleu's defaults (chars 6, β 2).
_CHRF = CHRF(word_order=2)
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def _ref_streams(refs: Sequence[Sequence[str]]) -> list[list[str]]:
    """sacrebleu wants one stream per reference position. Lines with fewer references repeat their
    first one, which doesn't change chrF (it scores each line against its best reference)."""
    width = max(len(r) for r in refs)
    return [[r[i] if i < len(r) else r[0] for r in refs] for i in range(width)]


def chrf_pp(hyps: Sequence[str], refs: Sequence[Sequence[str]]) -> float:
    """Corpus chrF++ on a 0 to 100 scale."""
    if not hyps:
        raise ValueError("chrF++ of an empty corpus")
    return float(_CHRF.corpus_score(list(hyps), _ref_streams(refs)).score)


def normalize(text: str) -> str:
    """For exact match: NFC, casefold, drop punctuation, collapse spaces. Diacritics are kept, so
    "Nĩ wega" ≠ "Ni wega" (CLAUDE.md rule 3: ĩ/ũ are letters, not decoration)."""
    text = unicodedata.normalize("NFC", text).casefold()
    return " ".join(_PUNCT.sub(" ", text).split())


def exact_match(hyps: Sequence[str], refs: Sequence[Sequence[str]]) -> float:
    """Share of lines whose output equals one of the references after `normalize`, 0 to 100."""
    if not hyps:
        raise ValueError("exact match of an empty corpus")
    hits = sum(normalize(h) in {normalize(r) for r in rs} for h, rs in zip(hyps, refs, strict=True))
    return 100.0 * hits / len(hyps)


def bootstrap_ci(
    metric: Callable[[Sequence[str], Sequence[Sequence[str]]], float],
    hyps: Sequence[str],
    refs: Sequence[Sequence[str]],
    *,
    samples: int,
    seed: int,
) -> tuple[float, float]:
    """95% percentile CI by resampling lines with replacement (deterministic for a seed)."""
    rng = random.Random(seed)
    n = len(hyps)
    scores = sorted(
        metric([hyps[i] for i in idx], [refs[i] for i in idx])
        for idx in ([rng.randrange(n) for _ in range(n)] for _ in range(samples))
    )
    low = scores[int(0.025 * (samples - 1))]
    high = scores[round(0.975 * (samples - 1))]
    return low, high
