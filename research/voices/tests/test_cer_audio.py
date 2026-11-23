from __future__ import annotations

from pathlib import Path

import pytest

from tamka_voices.audio import wav_info, write_wav
from tamka_voices.cer import cer, edit_distance, normalize


def test_cer_ignores_case_and_punctuation_but_keeps_diacritics() -> None:
    assert cer("Habari yako?", "habari yako") == 0.0
    assert cer("Nĩ wega", "Ni wega") == pytest.approx(1 / 7)  # ĩ vs i is an error


def test_cer_counts_edits_over_reference_length() -> None:
    assert edit_distance("kitten", "sitting") == 3
    assert cer("asante", "asanta") == pytest.approx(1 / 6)
    assert cer("asante", "") == 1.0  # an empty transcript misses everything
    assert cer("ndiyo", "ndiyo ndiyo ndiyo") > 1.0  # babble can exceed 1


def test_cer_needs_a_reference() -> None:
    with pytest.raises(ValueError):
        cer("?!", "habari")


def test_normalize_is_nfc() -> None:
    assert normalize("Ni\u0303 WEGA!") == normalize("N\u0129 wega")


def test_wav_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "a" / "clip.wav"
    seconds = write_wav(path, [0.0, 0.5, -0.5, 2.0] * 6000, 24_000)
    assert seconds == pytest.approx(1.0)
    rate, channels, duration = wav_info(path)
    assert (rate, channels) == (24_000, 1)
    assert duration == pytest.approx(1.0)
    assert not path.with_name("clip.wav.part").exists()
