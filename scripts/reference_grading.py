"""Reference implementation of Tamka's grading rules (docs/05-API.md → Grading).

Port this to apps/api/tamka/grading.py and keep the table tests in sync.
Run: python scripts/reference_grading.py
"""
from __future__ import annotations

import re
import unicodedata

PUNCT = re.compile(r"[?!.,;:¿¡\"“”‘’]")


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFC", s).replace("’", "'").replace("‘", "'")
    s = PUNCT.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s.casefold()


def fold(s: str) -> str:
    d = unicodedata.normalize("NFD", s)
    return unicodedata.normalize("NFC", "".join(c for c in d if not unicodedata.combining(c)))


def damerau_levenshtein(a: str, b: str) -> int:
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


def grade(answer: str, accepted: list[str], strict: bool = False) -> tuple[str, str | None]:
    """Return (verdict, tip)."""
    na = normalize(answer)
    for a in accepted:
        nb = normalize(a)
        if na == nb:
            return "correct", None
        if fold(na) == fold(nb):
            return ("incorrect", None) if strict else ("almost", "Mind the special letters: " + a)
    for a in accepted:
        nb = normalize(a)
        if len(nb) >= 6 and damerau_levenshtein(na, nb) <= 1:
            return "almost", "Check your spelling: " + a
    return "incorrect", None


CASES = [
    ("Wĩ mwega?", ["Wĩ mwega?"], False, "correct"),
    ("wĩ mwega", ["Wĩ mwega?"], False, "correct"),
    ("Wi mwega?", ["Wĩ mwega?"], False, "almost"),
    ("Wi mwega?", ["Wĩ mwega?"], True, "incorrect"),
    (unicodedata.normalize("NFD", "Wĩ mwega?"), ["Wĩ mwega?"], True, "correct"),
    ("Nĩ wega", ["Nĩ wega"], False, "correct"),
    ("Habari yaako", ["Habari yako"], False, "almost"),
    ("Asante", ["Habari yako"], False, "incorrect"),
    ("ithatu", ["ithatũ"], False, "almost"),
    ("“Chamgei!”", ["Chamgei"], False, "correct"),
]

if __name__ == "__main__":
    failed = 0
    for ans, acc, strict, want in CASES:
        got, _ = grade(ans, acc, strict)
        ok = got == want
        failed += not ok
        print(("PASS" if ok else "FAIL"), repr(ans), acc, "strict" if strict else "", "→", got)
    raise SystemExit(1 if failed else 0)
