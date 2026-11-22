import unicodedata

from tamka.text import fold, nfc, nfc_deep


def test_nfc_composes_tilde() -> None:
    nfd = unicodedata.normalize("NFD", "Wĩ mwega?")
    assert nfd != "Wĩ mwega?"
    assert nfc(nfd) == "Wĩ mwega?"


def test_nfc_deep_normalises_keys_and_values() -> None:
    nfd = unicodedata.normalize("NFD", "ĩ")
    assert nfc_deep({nfd: [nfd, 1, {"k": nfd}]}) == {"ĩ": ["ĩ", 1, {"k": "ĩ"}]}


def test_fold_strips_diacritics_and_case() -> None:
    assert fold("Nĩ wega") == "ni wega"
    assert fold("  ITHATŨ  ") == "ithatu"
    assert fold(unicodedata.normalize("NFD", "Wĩ  mwega?")) == "wi mwega?"
