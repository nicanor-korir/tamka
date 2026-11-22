"""Pure planning logic: audio text per item type, licensed models, Nandi, native priority."""

from collections.abc import Mapping
from typing import Any

import pytest

from tamka.storage import audio_key
from tamka_ml.tts.targets import (
    LICENSED_TTS_MODELS,
    AssetInfo,
    AudioTarget,
    AudioTextError,
    TargetKind,
    check_speakable,
    item_audio_status,
    item_audio_text,
    plan_synthesis,
    text_sha256,
    tts_models_by_lang,
)

LANGS: list[dict[str, Any]] = [
    {"code": "sw", "tts": "facebook/mms-tts-swh"},
    {"code": "ki", "tts": "facebook/mms-tts-kik"},
    {"code": "kln-nandi", "tts": None},
]
MODELS = tts_models_by_lang(LANGS)
KIK = LICENSED_TTS_MODELS["facebook/mms-tts-kik"]


def no_metadata(key: str) -> Mapping[str, str] | None:
    return None


# ── which text an item speaks ──


def test_choose_meaning_speaks_the_prompt_text() -> None:
    text = item_audio_text("choose_meaning", {"text": "Nĩ wega", "audio": True}, {})
    assert text == "Nĩ wega"


def test_listen_type_speaks_the_first_accepted_answer() -> None:
    answer = {"accepted": ["Wĩ mwega?", "Wi mwega?"], "strict_diacritics": False}
    assert item_audio_text("listen_type", {"audio": True}, answer) == "Wĩ mwega?"


def test_items_without_audio_need_none() -> None:
    assert item_audio_text("choose_target", {"text_en": "Thank you"}, {}) is None
    assert item_audio_text("match_pairs", {"instruction": "Match"}, {"pairs": []}) is None
    assert item_audio_text("choose_meaning", {"text": "Nĩ wega", "audio": False}, {}) is None


def test_text_is_nfc_normalised() -> None:
    decomposed = "Nĩ wega"  # i + combining tilde
    assert item_audio_text("choose_meaning", {"text": decomposed, "audio": True}, {}) == "Nĩ wega"


def test_audio_without_text_is_an_error() -> None:
    with pytest.raises(AudioTextError):
        item_audio_text("listen_type", {"audio": True}, {"accepted": []})


# ── models and licences ──


def test_nandi_has_no_tts_model() -> None:
    assert set(MODELS) == {"sw", "ki"}
    assert all(m.licence == "CC BY-NC 4.0" for m in MODELS.values())


def test_unregistered_model_is_rejected() -> None:
    with pytest.raises(ValueError, match="licence-register"):
        tts_models_by_lang([{"code": "kln-nandi", "tts": "someone/unlicensed-tts"}])


def test_speaker_names_the_pinned_revision() -> None:
    assert KIK.speaker == "mms-tts-kik@063336ad2feb161690834f94d3a2b53ccdb06c91"


def test_kikuyu_tilde_vowels_are_speakable_but_unknown_letters_are_not() -> None:
    check_speakable("Wĩ mwega? Ũhoro waku?", KIK)
    with pytest.raises(AudioTextError, match="can't say"):
        check_speakable("café", KIK)
    with pytest.raises(AudioTextError, match="numerals"):
        check_speakable("shilingi 5", MODELS["sw"])


def test_storage_key_format() -> None:
    sha = text_sha256("x")
    assert audio_key("ki", "ki.u01.l01.i01", "synthetic", sha) == (
        f"audio/ki/ki.u01.l01.i01/synthetic-{sha[:12]}.opus"
    )


# ── planning ──


def _t(id_: str, lang: str, text: str | None, kind: TargetKind = "item") -> AudioTarget:
    return AudioTarget(kind=kind, id=id_, lang=lang, text=text, needs_audio=text is not None)


def test_nandi_is_never_synthesised() -> None:
    plan = plan_synthesis([_t("kln-nandi.x", "kln-nandi", "Chamgei")], {}, MODELS, no_metadata)
    assert plan.jobs == []
    assert [t.id for t in plan.no_tts] == ["kln-nandi.x"]


def test_native_recording_means_no_synthesis() -> None:
    native = AssetInfo("native", "audio/ki/i/native-a.opus", "A speaker", "a" * 64)
    assets: dict[tuple[TargetKind, str], list[AssetInfo]] = {("item", "i"): [native]}
    plan = plan_synthesis([_t("i", "ki", "Nĩ wega")], assets, MODELS, no_metadata)
    assert plan.jobs == []
    assert plan.native == 1


def test_up_to_date_synthetic_clip_is_skipped_and_stale_one_redone() -> None:
    key = "audio/ki/i/synthetic-abc.opus"
    clip = AssetInfo("synthetic", key, KIK.speaker, "b" * 64)
    meta = {key: {"text-sha256": text_sha256("Nĩ wega")}}
    assets: dict[tuple[TargetKind, str], list[AssetInfo]] = {("item", "i"): [clip]}
    same = plan_synthesis([_t("i", "ki", "Nĩ wega")], assets, MODELS, meta.get)
    assert (same.jobs, same.up_to_date) == ([], 1)
    changed = plan_synthesis([_t("i", "ki", "Wĩ mwega?")], assets, MODELS, meta.get)
    assert [j.text for j in changed.jobs] == ["Wĩ mwega?"]
    old_model = AssetInfo("synthetic", key, "mms-tts-kik@0000", "b" * 64)
    assets[("item", "i")] = [old_model]
    redo = plan_synthesis([_t("i", "ki", "Nĩ wega")], assets, MODELS, meta.get)
    assert len(redo.jobs) == 1


def test_same_text_shares_one_synthesis() -> None:
    plan = plan_synthesis(
        [_t("i", "ki", "Nĩ wega"), _t("ki.ni_wega", "ki", "Nĩ wega", kind="lexeme")],
        {},
        MODELS,
        no_metadata,
    )
    assert len(plan.jobs) == 2
    assert len({j.synth_key for j in plan.jobs}) == 1


def test_unspeakable_text_is_reported_not_synthesised() -> None:
    plan = plan_synthesis([_t("i", "sw", "Bei ni 5")], {}, MODELS, no_metadata)
    assert plan.jobs == []
    assert plan.errors and "numerals" in plan.errors[0]


def test_audio_status() -> None:
    assert item_audio_status(_t("i", "ki", None), has_asset=False) == "not_needed"
    assert item_audio_status(_t("i", "ki", "Nĩ wega"), has_asset=False) == "missing"
    assert item_audio_status(_t("i", "ki", "Nĩ wega"), has_asset=True) == "ready"
