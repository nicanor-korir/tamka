"""M6-02 metrics: chrF++ agrees with sacrebleu, exact match keeps diacritics, CIs are seeded."""

import pytest
from sacrebleu import corpus_chrf

from tamka_ml.evals.metrics import bootstrap_ci, chrf_pp, exact_match, normalize

HYPS = ["Asante sana", "Habari", "Kwa heri"]
REFS = [["Asante sana"], ["Habari yako?"], ["Kwaheri"]]


def test_chrf_pp_is_sacrebleu_chrf_with_word_bigrams() -> None:
    expected = corpus_chrf(HYPS, [[r[0] for r in REFS]], word_order=2).score
    assert chrf_pp(HYPS, REFS) == pytest.approx(expected)
    assert chrf_pp(["Asante sana"], [["Asante sana"]]) == pytest.approx(100.0)


def test_chrf_pp_scores_each_line_against_its_best_reference() -> None:
    with_alt = chrf_pp(["Kwaheri"], [["Kwa heri", "Kwaheri"]])
    assert with_alt == pytest.approx(chrf_pp(["Kwaheri"], [["Kwaheri"]]))
    # Lines with fewer references than others still score.
    mixed = chrf_pp(["Kwaheri", "Habari"], [["Kwaheri", "Kwa heri"], ["Habari"]])
    assert mixed == pytest.approx(100.0)


def test_exact_match_normalizes_case_and_punctuation_but_not_diacritics() -> None:
    assert normalize("  Wĩ  mwega? ") == "wĩ mwega"
    assert exact_match(["wĩ mwega"], [["Wĩ mwega?"]]) == 100.0
    assert exact_match(["Wi mwega?"], [["Wĩ mwega?"]]) == 0.0
    assert exact_match(HYPS, REFS) == pytest.approx(100 / 3)


def test_empty_corpus_is_an_error() -> None:
    with pytest.raises(ValueError):
        chrf_pp([], [])
    with pytest.raises(ValueError):
        exact_match([], [])


def test_bootstrap_ci_is_deterministic_and_brackets_the_score() -> None:
    a = bootstrap_ci(chrf_pp, HYPS, REFS, samples=200, seed=13)
    b = bootstrap_ci(chrf_pp, HYPS, REFS, samples=200, seed=13)
    assert a == b
    low, high = a
    assert 0.0 <= low <= chrf_pp(HYPS, REFS) <= high <= 100.0
