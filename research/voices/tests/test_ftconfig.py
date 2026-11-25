"""configs/finetune.<lang>.yaml: strict loading, and the tie to models.lock (R-09)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tamka_voices.ftconfig import (
    ConfigError,
    check_against_lock,
    default_config_path,
    load_config,
)
from tamka_voices.lock import Lock, LockError
from tests.voice_helpers import make_config


def test_shipped_configs_load() -> None:
    sw = load_config(default_config_path("sw"))
    nandi = load_config(default_config_path("kln-nandi"))
    assert sw.lang == "sw" and nandi.lang == "kln-nandi"
    assert sw.base_model.name == nandi.base_model.name == "sauti-tts"
    assert sw.method == "lora" and sw.speaker is None
    assert len(sw.sha256) == 64 and sw.path.name == "finetune.sw.yaml"
    # The estimate the budget guard checks: (max GPU hours + overhead) x price.
    assert sw.budget.estimate_usd == pytest.approx((1.5 + 1.0) * 0.89, abs=0.01)
    assert sw.budget.estimate_usd < 25


def test_sw_config_matches_the_lock(lock: Lock) -> None:
    check_against_lock(load_config(default_config_path("sw")), lock)


def test_nandi_on_sauti_waits_for_the_owner(lock: Lock, tmp_path: Path) -> None:
    nandi = load_config(default_config_path("kln-nandi"))
    with pytest.raises(LockError, match="owner's decision"):
        check_against_lock(nandi, lock)
    decided = make_config(tmp_path, "kln-nandi", {"base_model": {"new_language_ok": True}})
    check_against_lock(decided, lock)


def _write(tmp_path: Path, data: object) -> Path:
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(data), "utf-8")
    return path


def _shipped() -> dict[str, object]:
    data = yaml.safe_load(default_config_path("sw").read_text("utf-8"))
    assert isinstance(data, dict)
    return data


def test_unknown_and_missing_keys_are_errors(tmp_path: Path) -> None:
    data = _shipped()
    data["trian"] = {}
    with pytest.raises(ConfigError, match="unknown key"):
        load_config(_write(tmp_path, data))
    data = _shipped()
    del data["budget"]
    with pytest.raises(ConfigError, match="missing key"):
        load_config(_write(tmp_path, data))
    data = _shipped()
    train = data["train"]
    assert isinstance(train, dict)
    train["max_steps"] = "lots"
    with pytest.raises(ConfigError, match=r"train\.max_steps: expected a whole number"):
        load_config(_write(tmp_path, data))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"method": "qlora"}, "method must be one of"),
        ({"run_name": "Bad Name"}, "run_name"),
        ({"lang": "ki"}, "lang must be one of"),
        ({"checkpoints": {"export": "best", "keep_best": False}}, "needs keep_best"),
        ({"listen": {"systems": ["finetuned", "magic"]}}, "listen.systems"),
        ({"dataset": {"min_minutes": 90}}, "min_minutes <= recommended"),
        ({"train": {"precision": "fp8"}}, "precision"),
    ],
)
def test_rules(tmp_path: Path, overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        make_config(tmp_path, "sw", overrides)


def test_ref_prompt_is_kiswahili_only(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="ref-prompt is Kiswahili only"):
        make_config(tmp_path, "kln-nandi", {"listen": {"systems": ["finetuned", "ref-prompt"]}})


def test_lock_mismatches_are_refused(lock: Lock, tmp_path: Path) -> None:
    other = "0" * 40
    with pytest.raises(LockError, match="revision"):
        check_against_lock(make_config(tmp_path, "sw", {"base_model": {"revision": other}}), lock)
    with pytest.raises(LockError, match="weights_sha256 differs"):
        check_against_lock(
            make_config(tmp_path, "sw", {"base_model": {"weights_sha256": "a" * 64}}), lock
        )
    with pytest.raises(LockError, match="blocked"):
        check_against_lock(make_config(tmp_path, "sw", {"listen": {"asr_hint": "sauti-asr"}}), lock)
    with pytest.raises(LockError, match="not in"):
        check_against_lock(make_config(tmp_path, "sw", {"base_model": {"name": "nope"}}), lock)


def test_speaker_from_the_command_line(tmp_path: Path) -> None:
    cfg = load_config(default_config_path("sw"))
    with pytest.raises(ConfigError, match="no speaker"):
        cfg.with_speaker(None)
    with pytest.raises(ConfigError, match="speaker"):
        cfg.with_speaker("Bad Name")
    assert cfg.with_speaker("owner").speaker_id == "owner"


def test_ledger_path_relative_or_absolute(tmp_path: Path) -> None:
    cfg = load_config(default_config_path("sw"))
    assert cfg.budget.ledger_path(tmp_path) == tmp_path / "budget.json"
    assert make_config(tmp_path).budget.ledger_path() == tmp_path / "budget.json"
