"""M6-02 nllb-600m-zs: no Kalenjin (unsupported, not 0), pinned revision, lazy model load."""

import os
from pathlib import Path

import pytest

from tamka_ml.evals.run import build_system, load_config, score
from tamka_ml.evals.sets import load_sets
from tamka_ml.evals.systems.nllb import NllbSystem

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "ml" / "configs" / "eval.v1.yaml"
REVISION = "f8d333a098d19b4fd9a8b18f94170487ad3f821d"


def nllb() -> NllbSystem:
    return NllbSystem(model="facebook/nllb-200-distilled-600M", revision=REVISION, seed=13)


def test_supports_sw_and_ki_but_not_kalenjin() -> None:
    system = nllb()
    assert system.supports("en", "sw") and system.supports("en", "ki")
    assert not system.supports("sw", "kln-nandi")


def test_revision_must_be_a_full_commit_sha() -> None:
    with pytest.raises(ValueError, match="full HF commit SHA"):
        NllbSystem(model="facebook/nllb-200-distilled-600M", revision="main", seed=13)


def test_config_pins_the_revision_and_records_decoding() -> None:
    config = load_config(CONFIG)
    system = build_system("nllb-600m-zs", config["systems"]["nllb-600m-zs"], CONFIG.parent, 13)
    info = system.describe()
    assert info["revision"] == REVISION
    assert info["decoding"] == {
        "num_beams": 4,
        "do_sample": False,
        "max_new_tokens": 64,
        "batch_size": 16,
    }


def test_kalenjin_is_unsupported_without_loading_the_model() -> None:
    (kln,) = [s for s in load_sets(REPO / "evals" / "sets").sets if s.lang_pair == "sw-kln-nandi"]
    system = nllb()
    rows, outputs, seconds = score(system, kln, seed=13, samples=10)
    assert {(r["metric"], r["status"], r["value"]) for r in rows} == {
        ("chrf++", "unsupported", None),
        ("exact", "unsupported", None),
    }
    assert outputs == [] and seconds == 0.0
    assert system._model is None  # never loaded


@pytest.mark.skipif(
    os.environ.get("TAMKA_NLLB_TEST") != "1", reason="downloads ~2.5 GB; set TAMKA_NLLB_TEST=1"
)
def test_real_model_translates_deterministically() -> None:
    pytest.importorskip("transformers")
    (en_sw,) = [s for s in load_sets(REPO / "evals" / "sets").sets if s.lang_pair == "en-sw"]
    system = nllb()
    first = system.translate(en_sw.lines[:2])
    assert len(first) == 2 and all(first)
    assert system.translate(en_sw.lines[:2]) == first
