"""M6-02 dict-baseline over the real (verified) lexicon in content/lexicon."""

from pathlib import Path

import pytest

from tamka_ml.evals.sets import EvalLine
from tamka_ml.evals.systems.dictionary import DictBaseline, gloss_variants, load_lexicon

# The frozen test copy of content/ (apps/api/tests/fixtures/README.md): the live lexicon changes
# with reviewer decisions (Gĩkũyũ is pending since the owner's trust audit).
LEXICON = Path(__file__).resolve().parents[2] / "apps/api/tests/fixtures/content/lexicon"


@pytest.fixture(scope="module")
def baseline() -> DictBaseline:
    return DictBaseline(load_lexicon(LEXICON))


def ask(baseline: DictBaseline, src: str, src_lang: str, tgt_lang: str) -> str:
    line = EvalLine("t", src_lang, tgt_lang, src, ("x",), "test", "CC-BY-SA-4.0")
    return baseline.translate([line])[0]


def test_gloss_variants() -> None:
    assert gloss_variants("news; hello (greeting)") == [("news",), ("hello",)]
    assert gloss_variants("bye bye, goodbye") == [("bye", "bye"), ("goodbye",)]
    assert gloss_variants("shilling(s)") == [("shilling",)]


def test_longest_match_wins(baseline: DictBaseline) -> None:
    assert ask(baseline, "Thank you very much", "en", "sw") == "Asante sana"
    assert ask(baseline, "Thank you", "en", "sw") == "Asante"


def test_unknown_words_are_copied(baseline: DictBaseline) -> None:
    assert ask(baseline, "two onions please", "en", "sw") == "mbili vitunguu please"


def test_pivots_through_english_glosses(baseline: DictBaseline) -> None:
    assert ask(baseline, "Habari", "sw", "kln-nandi") == "Chamgei"
    assert ask(baseline, "Kwaheri", "sw", "kln-nandi") == "Saisere"


def test_supports(baseline: DictBaseline) -> None:
    assert baseline.supports("en", "ki") and baseline.supports("sw", "kln-nandi")
    assert not baseline.supports("en", "luo")


def test_only_verified_entries(tmp_path: Path) -> None:
    (tmp_path / "sw.jsonl").write_text(
        '{"id": "sw.asante", "lang": "sw", "text": "Asante", "gloss_en": "thank you",'
        ' "trust": "pending_review"}\n',
        encoding="utf-8",
    )
    assert load_lexicon(tmp_path) == []
    assert len(load_lexicon(tmp_path, verified_only=False)) == 1


def test_ref_in_lexicon(baseline: DictBaseline) -> None:
    looked_up = EvalLine("a", "en", "sw", "Goodbye", ("Kwaheri",), "test", "CC-BY-SA-4.0")
    novel = EvalLine("b", "en", "sw", "Goodbye", ("Kwaheri rafiki",), "test", "CC-BY-SA-4.0")
    assert baseline.ref_in_lexicon([looked_up, novel]) == 0.5
