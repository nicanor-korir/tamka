"""R-13: `eval_voice --bundle` writes the blind A/B pairs as a bundle for /admin/listening.

Rendering is faked as in test_eval_voice (no PyTorch, no model). The bundle holds the rendered
clips and a manifest only: no model file, and no file name that says which system made a clip.
"""

from __future__ import annotations

import json
import wave
import zipfile
from pathlib import Path

import pytest

from tamka_voices.eval_voice import make_pairs
from tamka_voices.listening_bundle import FORMAT, BundleError, write_bundle
from tests.test_eval_voice import _listen, _run, _setup


def test_bundle_has_the_pairs_and_opaque_clips_only(tmp_path: Path, content_dir: Path) -> None:
    cfg = _setup(tmp_path, content_dir, lang="kln-nandi", systems=["finetuned"])
    assert _run(tmp_path, cfg, content_dir)[0] == 0
    code, made = _run(tmp_path, cfg, content_dir, "--page-only", "--bundle", "--title", "Round 1")
    assert code == 0 and made == {}  # --page-only renders nothing
    listen = _listen(tmp_path, cfg)
    path = listen / "listening-bundle.zip"
    rows = [json.loads(x) for x in (listen / "eval.jsonl").read_text("utf-8").splitlines()]
    pairs = make_pairs(rows, cfg.train.seed)
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        manifest = json.loads(zf.read("manifest.json"))
        for name in names:
            if name != "manifest.json":
                with wave.open(zf.open(name)) as w:
                    assert (w.getnchannels(), w.getsampwidth()) == (1, 2)
    assert manifest["format"] == FORMAT and manifest["lang"] == "kln-nandi"
    assert manifest["title"] == "Round 1"
    assert len(manifest["pairs"]) == len(pairs) > 0
    assert len(names) == 1 + 2 * len(pairs)
    for name in names[1:] if names[0] == "manifest.json" else names:
        if name == "manifest.json":
            continue
        assert name.startswith("clips/") and name.endswith(".wav")
        for leak in ("real", "finetuned", "stock", "ref-prompt", cfg.run_name):
            assert leak not in name
        assert not name.endswith((".safetensors", ".pt", ".bin", ".onnx"))
    by_id = {r["clip_id"]: r for r in rows}
    for entry, pair in zip(manifest["pairs"], pairs, strict=True):
        assert entry["real"] == pair["real"] and entry["system"] == "finetuned"
        assert entry["text"] == pair["text"]
        real_side = entry["a"] if entry["real"] == "A" else entry["b"]
        real_clip = pair["a"] if pair["real"] == "A" else pair["b"]
        with zipfile.ZipFile(path) as zf:
            assert zf.read(real_side) == (listen / by_id[real_clip]["file"]).read_bytes()


def test_no_pairs_or_a_missing_clip_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(BundleError, match="no A/B pairs"):
        write_bundle([], [], tmp_path, lang="sw", title="t", seed=1)
    pair = {"pair_id": "x~real", "text": "t", "system": "s", "a": "x", "b": "x.real", "real": "B"}
    rows = [{"clip_id": "x", "file": "clips/s/x.wav"}, {"clip_id": "x.real", "file": "none.wav"}]
    with pytest.raises(BundleError, match="missing"):
        write_bundle(rows, [pair], tmp_path, lang="sw", title="t", seed=1)
