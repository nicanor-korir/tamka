"""M7-02: the shared grading table (testdata/grading-cases.json) against tamka.grading.

The same JSON is run by Vitest against the TypeScript port (apps/web/lib/grading), so the
provisional client verdict and the server's verdict can't drift apart. Python is the reference.
"""

import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from tamka.grading import (
    damerau_levenshtein,
    fold,
    grade_choice,
    grade_taps,
    grade_text,
    normalize,
)

TABLE_PATH = Path(__file__).resolve().parents[3] / "testdata" / "grading-cases.json"
TABLE: dict[str, Any] = json.loads(TABLE_PATH.read_text(encoding="utf-8"))


def _ids(cases: list[dict[str, Any]]) -> list[str]:
    return [str(c.get("name") or f"{c.get('a')!r}-{c.get('b')!r}") for c in cases]


def test_table_has_every_section() -> None:
    for key in (
        "normalize",
        "fold",
        "damerau_levenshtein",
        "grade_text",
        "grade_choice",
        "grade_taps",
    ):
        assert TABLE[key], key


def test_nfd_cases_are_really_nfd() -> None:
    # Guards against an editor recomposing the backslash-u0303 escapes.
    raw = TABLE_PATH.read_text(encoding="utf-8")
    assert unicodedata.is_normalized("NFC", raw)
    assert "\\u0303" in raw


@pytest.mark.parametrize("case", TABLE["normalize"], ids=_ids(TABLE["normalize"]))
def test_normalize(case: dict[str, Any]) -> None:
    assert normalize(case["input"]) == case["expected"]


@pytest.mark.parametrize("case", TABLE["fold"], ids=_ids(TABLE["fold"]))
def test_fold(case: dict[str, Any]) -> None:
    assert fold(case["input"]) == case["expected"]


@pytest.mark.parametrize(
    "case", TABLE["damerau_levenshtein"], ids=_ids(TABLE["damerau_levenshtein"])
)
def test_damerau_levenshtein(case: dict[str, Any]) -> None:
    assert damerau_levenshtein(case["a"], case["b"]) == case["expected"]
    assert damerau_levenshtein(case["b"], case["a"]) == case["expected"]


@pytest.mark.parametrize("case", TABLE["grade_text"], ids=_ids(TABLE["grade_text"]))
def test_grade_text(case: dict[str, Any]) -> None:
    g = grade_text(case["answer"], case["accepted"], strict=case["strict"])
    got = {
        "verdict": g.verdict.value,
        "correct_answer": g.correct_answer,
        "tip": g.tip,
        "diff": [{"pos": m.pos, "expected": m.expected, "got": m.got} for m in g.diff],
    }
    want = {k: case[k] for k in ("verdict", "correct_answer", "tip", "diff")}
    assert got == want
    assert g.accepted == (case["verdict"] in ("correct", "almost"))


@pytest.mark.parametrize("case", TABLE["grade_text_errors"], ids=_ids(TABLE["grade_text_errors"]))
def test_grade_text_errors(case: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=case["error"]):
        grade_text(case["answer"], case["accepted"])


@pytest.mark.parametrize("case", TABLE["grade_choice"], ids=_ids(TABLE["grade_choice"]))
def test_grade_choice(case: dict[str, Any]) -> None:
    g = grade_choice(case["choice"], case["correct"], case["options"])
    assert (g.verdict.value, g.correct_answer, g.tip, g.diff) == (
        case["verdict"],
        case["correct_answer"],
        None,
        [],
    )


@pytest.mark.parametrize("case", TABLE["grade_taps"], ids=_ids(TABLE["grade_taps"]))
def test_grade_taps(case: dict[str, Any]) -> None:
    taps = [(left, right) for left, right in case["taps"]]
    pairs = [(a, b) for a, b in case["pairs"]]
    result = grade_taps(taps, pairs)
    assert (result.grade.verdict.value, result.wrong_taps, result.grade.correct_answer) == (
        case["verdict"],
        case["wrong_taps"],
        case["correct_answer"],
    )
