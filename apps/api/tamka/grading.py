"""Grading (docs/05-API.md → Grading rules). Deterministic and rule-based on purpose: no ML.

Ported from scripts/reference_grading.py. Typed answers:

1. `normalize`: NFC, typographic apostrophes → `'`, strip ?!.,;:¿¡ and quotes, collapse spaces,
   casefold. Apostrophes inside words are kept (they're spelling in Kiswahili); apostrophes used as
   quotation marks around the answer are removed.
2. Equal after normalize → correct.
3. Equal after folding diacritics (ĩ→i, ũ→u) → almost ("Mind the tilde"), or incorrect when
   strict_diacritics is on (learner setting or item flag).
4. Damerau-Levenshtein distance ≤ 1 for answers of ≥ 6 characters → almost ("Check your spelling").
5. Otherwise incorrect. Almost counts as accepted (no re-queue; FSRS rates it Hard).
"""

from __future__ import annotations

import enum
import re
import unicodedata
from dataclasses import dataclass, field

from tamka.text import nfc

# Right/left single quotation marks, modifier apostrophe and backtick all become "'".
_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u02bc": "'", "`": "'"})
_PUNCT = re.compile(r"[?!.,;:¿¡\"“”«»]")
_SPACES = re.compile(r"\s+")
TYPO_MIN_LENGTH = 6
TILDE_LETTERS = frozenset("ĩũĨŨ")


class Verdict(enum.StrEnum):
    correct = "correct"
    almost = "almost"
    incorrect = "incorrect"


@dataclass(frozen=True)
class DiffMark:
    """One character the learner got wrong, at a position in the expected answer."""

    pos: int
    expected: str
    got: str


@dataclass(frozen=True)
class Grade:
    verdict: Verdict
    correct_answer: str | None = None
    tip: str | None = None
    diff: list[DiffMark] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        return self.verdict in (Verdict.correct, Verdict.almost)


def normalize(s: str) -> str:
    s = nfc(s).translate(_APOSTROPHES)
    s = _PUNCT.sub("", s)
    # Apostrophes inside words are spelling; at the edges they're quotation marks.
    return _SPACES.sub(" ", s).strip().strip("'").strip().casefold()


def fold(s: str) -> str:
    """Strip combining marks: NFD, drop marks, NFC. Maps ĩ→i and ũ→u."""
    decomposed = unicodedata.normalize("NFD", s)
    return unicodedata.normalize(
        "NFC", "".join(c for c in decomposed if not unicodedata.combining(c))
    )


def damerau_levenshtein(a: str, b: str) -> int:
    """Optimal string alignment distance (adjacent transpositions count as 1)."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[len(a)][len(b)]


def diacritic_diff(answer: str, expected: str) -> list[DiffMark]:
    """Characters that differ only in diacritics, positioned in the normalized expected answer.
    Both strings must be equal after folding (so they have the same length in NFC)."""
    got, want = normalize(answer), normalize(expected)
    if len(got) != len(want):
        return []
    return [DiffMark(i, w, g) for i, (w, g) in enumerate(zip(want, got, strict=True)) if w != g]


def _tilde_tip(expected: str, diff: list[DiffMark]) -> str:
    if any(m.expected in TILDE_LETTERS for m in diff):
        return f"Mind the tilde: {expected}"
    return f"Mind the accents: {expected}"


def grade_text(answer: str, accepted: list[str], *, strict: bool = False) -> Grade:
    """Grade a typed answer against the accepted answers (first one is the canonical answer)."""
    if not accepted:
        raise ValueError("an item needs at least one accepted answer")
    canonical = nfc(accepted[0])
    got = normalize(answer)
    # Exact matches against every accepted answer first: an alternative spelled exactly right is
    # correct even if an earlier one only matches without diacritics (M7-02 grading table).
    if any(got == normalize(option) for option in accepted):
        return Grade(Verdict.correct, correct_answer=canonical)
    for option in accepted:
        want = normalize(option)
        if fold(got) == fold(want):
            if strict:
                return Grade(Verdict.incorrect, correct_answer=canonical)
            diff = diacritic_diff(answer, option)
            return Grade(
                Verdict.almost,
                correct_answer=canonical,
                tip=_tilde_tip(nfc(option), diff),
                diff=diff,
            )
    for option in accepted:
        want = normalize(option)
        if len(want) >= TYPO_MIN_LENGTH and damerau_levenshtein(got, want) <= 1:
            return Grade(
                Verdict.almost,
                correct_answer=canonical,
                tip=f"Check your spelling: {nfc(option)}",
            )
    return Grade(Verdict.incorrect, correct_answer=canonical)


def grade_choice(choice: int, correct: int, options: list[str]) -> Grade:
    verdict = Verdict.correct if choice == correct else Verdict.incorrect
    return Grade(verdict, correct_answer=nfc(options[correct]))


@dataclass(frozen=True)
class TapGrade:
    grade: Grade
    wrong_taps: int


def grade_taps(taps: list[tuple[int, int]], pairs: list[tuple[str, str]]) -> TapGrade:
    """Replay a match_pairs tap log. Each tap is (left pair index, right pair index), in order.

    A tap matches when both tiles belong to the same pair and neither is matched yet; any other
    tap is wrong (counted as a hint). All pairs matched → correct, else incorrect. The client's
    own opinion of the outcome is never consulted (CLAUDE.md rule 8).
    """
    matched: set[int] = set()
    wrong = 0
    for left, right in taps:
        if left == right and left not in matched:
            matched.add(left)
        else:
            wrong += 1
    verdict = Verdict.correct if len(matched) == len(pairs) else Verdict.incorrect
    answer = "; ".join(f"{nfc(a)} = {nfc(b)}" for a, b in pairs)
    return TapGrade(Grade(verdict, correct_answer=answer), wrong_taps=wrong)
