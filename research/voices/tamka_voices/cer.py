"""Character error rate of an ASR transcript against the text a clip was meant to say.

Both sides are normalised like the eval harness's exact match (`ml/tamka_ml/evals/metrics.py`):
NFC, casefold, punctuation dropped, spaces collapsed. Diacritics are kept (CLAUDE.md rule 3).
"""

from __future__ import annotations

import re
import unicodedata

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text).casefold()
    return " ".join(_PUNCT.sub(" ", text).split())


def edit_distance(a: str, b: str) -> int:
    """Levenshtein distance over characters."""
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(reference: str, hypothesis: str) -> float:
    """Edits ÷ reference characters, after `normalize`. Can exceed 1 (a babbling clip)."""
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        raise ValueError("CER against an empty reference")
    return edit_distance(ref, hyp) / len(ref)
