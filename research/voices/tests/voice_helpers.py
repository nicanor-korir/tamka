"""Helpers for the own-voice pipeline tests (R-09): a tmp studio with consent and accepted takes,
and a tmp config whose budget ledger is a tmp copy (the committed budget.json is never written).

Script texts are fixture strings ("Fixture line 3") or words already verified in content/
("Habari", "Asante sana"); the tests write no new Kiswahili or Nandi text.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import yaml

from tamka_voices import VOICES_DIR
from tamka_voices.dataset import Paths, build
from tamka_voices.ftconfig import FinetuneConfig, default_config_path, load_config
from tamka_voices.studio import StudioPaths
from tamka_voices.studio.qc import analyse
from tamka_voices.studio.scripts import eval_exclusions, load_script
from tamka_voices.studio.store import Store
from tamka_voices.studio.wavcheck import parse_wav
from tests.studio_helpers import make_paths, take_wav

SPEAKER = "owner"


def script_tsv(lines: dict[str, str]) -> str:
    rows = "".join(f"{line_id}\t{text}\t\towner\n" for line_id, text in lines.items())
    return "id\ttext\tgloss_en\tsource\n" + rows


def _letters(i: int) -> str:
    """1 → "a", 26 → "z", 27 → "ba": fixture words without digits (digits are refused)."""
    word = ""
    while True:
        i, r = divmod(i, 26)
        word = chr(ord("a") + r) + word
        if i == 0:
            return word


def fixture_lines(n: int, start: int = 1) -> dict[str, str]:
    return {f"fx-{i:03d}": f"Fixture line {_letters(i)}" for i in range(start, start + n)}


def record(paths: StudioPaths, lang: str, line_id: str, wav: bytes, speaker: str = SPEAKER) -> None:
    """Consent (if needed), a take, and accepting it, through the studio's own Store."""
    store = Store(paths.recordings)
    if not store.has_consent(speaker):
        store.save_consent(speaker, {"adult": True, "train_tts": True, "product_voice": True})
    line = load_script(paths.scripts, lang, eval_exclusions(paths.evals)).get(line_id)
    assert line is not None, line_id
    pcm = parse_wav(wav)
    qc = analyse(pcm.samples, pcm.rate, line.text)
    rec = store.add_take(speaker, line, wav, pcm.rate, qc, "test mic")
    store.accept(speaker, line, rec["take"])


def make_studio(
    tmp_path: Path,
    lines: dict[str, str],
    lang: str = "sw",
    wavs: dict[str, bytes] | None = None,
    skip: tuple[str, ...] = (),
) -> StudioPaths:
    """Scripts with `lines`, each recorded (a clean synthetic take unless `wavs` has one)."""
    paths = make_paths(tmp_path, {lang: script_tsv(lines)})
    for line_id in lines:
        if line_id not in skip:
            record(paths, lang, line_id, (wavs or {}).get(line_id) or take_wav())
    return paths


def _merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def make_config(
    tmp_path: Path, lang: str = "sw", overrides: dict[str, Any] | None = None
) -> FinetuneConfig:
    """The shipped config for `lang`, with `overrides` merged in and a tmp copy of the ledger."""
    data = yaml.safe_load(default_config_path(lang).read_text("utf-8"))
    ledger = tmp_path / "budget.json"
    if not ledger.exists():
        shutil.copy(VOICES_DIR / "budget.json", ledger)
    data = _merge(data, {"budget": {"ledger": str(ledger)}})
    data = _merge(data, overrides or {})
    path = tmp_path / f"finetune.{lang}.test.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), "utf-8")
    return load_config(path).with_speaker(SPEAKER)


TINY = {
    "dataset": {
        "min_minutes": 0.01,
        "recommended_minutes": 0.02,
        "split": {"min_val_lines": 1, "min_test_lines": 1},
    }
}


def built_dataset(
    tmp_path: Path,
    content_dir: Path,
    n: int = 12,
    extra: dict[str, str] | None = None,
    lang: str = "sw",
    overrides: dict[str, Any] | None = None,
) -> tuple[FinetuneConfig, Paths]:
    """A studio with `n` fixture lines (+ `extra`), recorded and built into a ready dataset."""
    lines = {**fixture_lines(n), **(extra or {})}
    studio = make_studio(tmp_path / "studio", lines, lang=lang)
    cfg = make_config(tmp_path, lang, _merge(TINY, overrides or {}))
    paths = Paths(studio=studio, content=content_dir, out_root=tmp_path / "out" / "datasets")
    result = build(cfg, SPEAKER, paths, log=lambda _: None)
    assert result.ready, result.message
    return cfg, paths
