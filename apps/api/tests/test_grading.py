"""M2-02: table-driven grading tests (docs/05-API.md → Grading, docs/10-TESTING-QA.md).

Only answer strings that exist in content/ (or deliberate misspellings of them) are used.
"""

import unicodedata

import pytest

from tamka.grading import (
    DiffMark,
    Verdict,
    damerau_levenshtein,
    grade_choice,
    grade_taps,
    grade_text,
    normalize,
)


def NFD(s: str) -> str:
    return unicodedata.normalize("NFD", s)


# answer, accepted, strict, verdict
TABLE = [
    # The required table from docs/05-API.md
    ("Wĩ mwega?", ["Wĩ mwega?"], False, Verdict.correct),
    ("wĩ mwega", ["Wĩ mwega?"], False, Verdict.correct),
    ("Wi mwega?", ["Wĩ mwega?"], False, Verdict.almost),
    ("Wi mwega?", ["Wĩ mwega?"], True, Verdict.incorrect),
    (NFD("Wĩ mwega?"), ["Wĩ mwega?"], True, Verdict.correct),
    ("Nĩ wega", ["Nĩ wega"], False, Verdict.correct),
    ("nĩ wega", ["Nĩ wega"], False, Verdict.correct),
    ("Habari yaako", ["Habari yako"], False, Verdict.almost),
    ("Asante", ["Habari yako"], False, Verdict.incorrect),
    # Reference-script extras
    ("ithatu", ["ithatũ"], False, Verdict.almost),
    ("“Chamgei!”", ["Chamgei"], False, Verdict.correct),
    # docs/10 must-haves: NFD input, mixed-case ĩ, smart quotes
    (NFD("wĩ mwega"), ["Wĩ mwega?"], False, Verdict.correct),
    ("WĨ MWEGA", ["Wĩ mwega?"], False, Verdict.correct),
    ("WI MWEGA", ["Wĩ mwega?"], False, Verdict.almost),
    ("\u2018Chamgei\u2019", ["Chamgei"], False, Verdict.correct),
    # Whitespace and trailing punctuation
    ("  Nĩ   wega ! ", ["Nĩ wega"], False, Verdict.correct),
    # Typo rule only for answers of 6+ characters
    ("Asanet", ["Asante"], False, Verdict.almost),  # transposition
    ("Nzur", ["Nzuri"], False, Verdict.incorrect),  # too short for the typo rule
    ("Habari yakoo sana", ["Habari yako"], False, Verdict.incorrect),
    # Accepted alternatives
    ("Asante sana", ["Asante", "Asante sana"], False, Verdict.correct),
    # Strict mode doesn't stop exact answers
    ("Nĩ wega", ["Nĩ wega"], True, Verdict.correct),
]


@pytest.mark.parametrize(("answer", "accepted", "strict", "verdict"), TABLE)
def test_grade_text_table(answer: str, accepted: list[str], strict: bool, verdict: Verdict) -> None:
    assert grade_text(answer, accepted, strict=strict).verdict is verdict


def test_almost_tilde_tip_and_diff() -> None:
    g = grade_text("Wi mwega?", ["Wĩ mwega?"])
    assert g.verdict is Verdict.almost
    assert g.accepted
    assert g.correct_answer == "Wĩ mwega?"
    assert g.tip == "Mind the tilde: Wĩ mwega?"
    assert g.diff == [DiffMark(pos=1, expected="ĩ", got="i")]


def test_typo_tip() -> None:
    g = grade_text("Habari yaako", ["Habari yako"])
    assert g.tip == "Check your spelling: Habari yako"
    assert g.diff == []


def test_incorrect_still_returns_correct_answer() -> None:
    g = grade_text("Asante", ["Habari yako"])
    assert (g.verdict, g.correct_answer, g.tip, g.accepted) == (
        Verdict.incorrect,
        "Habari yako",
        None,
        False,
    )


def test_apostrophe_is_kept_and_typographic_ones_map_to_ascii() -> None:
    assert normalize("it\u2019s") == "it's"
    assert normalize("it's") != normalize("its")
    assert normalize("'it's'") == "it's"


def test_empty_accepted_is_a_bug() -> None:
    with pytest.raises(ValueError, match="accepted"):
        grade_text("x", [])


def test_damerau_levenshtein() -> None:
    assert damerau_levenshtein("asante", "asanet") == 1
    assert damerau_levenshtein("habari", "habari") == 0
    assert damerau_levenshtein("", "abc") == 3


def test_grade_choice() -> None:
    options = ["How are you?", "Thank you", "Goodbye", "Welcome"]
    assert grade_choice(0, 0, options).verdict is Verdict.correct
    wrong = grade_choice(2, 0, options)
    assert (wrong.verdict, wrong.correct_answer) == (Verdict.incorrect, "How are you?")


def test_grade_taps() -> None:
    pairs = [("Chamgei", "hello"), ("Saisere", "bye bye"), ("Kongoi", "thank you")]
    clean = grade_taps([(0, 0), (2, 2), (1, 1)], pairs)
    assert (clean.grade.verdict, clean.wrong_taps) == (Verdict.correct, 0)
    with_mistakes = grade_taps([(0, 1), (0, 0), (1, 2), (1, 1), (2, 2)], pairs)
    assert (with_mistakes.grade.verdict, with_mistakes.wrong_taps) == (Verdict.correct, 2)
    unfinished = grade_taps([(0, 0), (1, 1)], pairs)
    assert unfinished.grade.verdict is Verdict.incorrect
    replayed = grade_taps([(0, 0), (0, 0), (0, 0)], pairs)  # one pair tapped three times
    assert (replayed.grade.verdict, replayed.wrong_taps) == (Verdict.incorrect, 2)
    assert clean.grade.correct_answer == "Chamgei = hello; Saisere = bye bye; Kongoi = thank you"
