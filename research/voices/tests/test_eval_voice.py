"""tamka_voices.eval_voice: rendering, the listen sheet format, the blind A/B page, scoring (R-09).

Synthesis, ASR and resampling are fakes (no PyTorch, no model).
"""

from __future__ import annotations

import array
import csv
import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tamka_voices import DEFAULT_LOCK
from tamka_voices.build_listen import SCRIPT as STOCK_PAGE_SCRIPT
from tamka_voices.check_asr import NANDI_NOTE
from tamka_voices.dataset import load_dataset
from tamka_voices.eval_voice import (
    REAL,
    SHEET_HEADER,
    choose_reference,
    eval_targets,
    main,
    make_pairs,
    score,
)
from tamka_voices.ftconfig import FinetuneConfig
from tamka_voices.lock import load_lock
from tests.voice_helpers import SPEAKER, built_dataset

RATE = 24_000


class FakeSynth:
    def __init__(self, system: str, reference: Path | None) -> None:
        self.system = system
        self.reference = reference
        self.calls: list[tuple[str, int]] = []

    def synthesize(
        self, text: str, voice: str, seed: int
    ) -> tuple[Sequence[float], int, dict[str, Any]]:
        self.calls.append((text, seed))
        silence = [0.0] * int(0.5 * RATE)
        tone = [0.5 * math.sin(2 * math.pi * 180 * i / RATE) for i in range(int(0.8 * RATE))]
        return silence + tone + silence, RATE, {"fake": self.system}


class FakeAsr:
    def __init__(self) -> None:
        self.calls: list[tuple[Path, str]] = []

    def transcribe(self, wav: Path, language: str) -> str:
        self.calls.append((wav, language))
        return "fixture" if ".real" in wav.name or "/real/" in wav.as_posix() else "something"


def nearest(samples: array.array[int], rate: int, target: int) -> array.array[int]:
    n = int(len(samples) * target / rate)
    return array.array(
        "h", (samples[min(len(samples) - 1, int(i * rate / target))] for i in range(n))
    )


def _setup(
    tmp_path: Path, content_dir: Path, lang: str = "sw", systems: Sequence[str] | None = None
) -> FinetuneConfig:
    overrides: dict[str, Any] = {
        "dataset": {"split": {"test_fraction": 0.25, "min_test_lines": 3}},
        "listen": {"systems": list(systems or ["finetuned", "ref-prompt"]), "seeds": 1},
    }
    extra = {"own": "Habari"} if lang == "sw" else {"own": "Chamgei"}
    cfg, _paths = built_dataset(
        tmp_path, content_dir, n=14, extra=extra, lang=lang, overrides=overrides
    )
    return cfg


def _run(
    tmp_path: Path, cfg: FinetuneConfig, content_dir: Path, *extra: str
) -> tuple[int, dict[str, FakeSynth]]:
    made: dict[str, FakeSynth] = {}

    def factory(system: str, reference: Path | None) -> FakeSynth:
        made[system] = FakeSynth(system, reference)
        return made[system]

    code = main(
        ["--config", str(cfg.path), "--speaker", SPEAKER, *extra],
        out=tmp_path / "out",
        content_dir=content_dir,
        make_synth=factory,
        asr=FakeAsr(),
        resample=nearest,
    )
    return code, made


def _listen(tmp_path: Path, cfg: FinetuneConfig) -> Path:
    return tmp_path / "out" / "finetune" / cfg.run_name / "listen"


def test_renders_held_out_lines_and_course_words(tmp_path: Path, content_dir: Path) -> None:
    cfg = _setup(tmp_path, content_dir)
    code, made = _run(tmp_path, cfg, content_dir)
    assert code == 0
    listen = _listen(tmp_path, cfg)
    rows = [json.loads(x) for x in (listen / "eval.jsonl").read_text("utf-8").splitlines()]
    data, _card = load_dataset(tmp_path / "out" / "datasets" / SPEAKER / "sw")
    test_lines = {r["text"] for r in data if r["split"] == "test"}
    texts = {r["text"] for r in rows}
    assert test_lines <= texts
    assert {"Habari", "Habari yako?"} <= texts  # the verified course texts
    by_text: dict[str, set[str]] = {}
    for r in rows:
        by_text.setdefault(r["text"], set()).add(r["system"])
    # Every text gets every system; a real take only where the owner recorded the text.
    assert all({"finetuned", "ref-prompt"} <= s for s in by_text.values())
    assert REAL in by_text["Habari"] and REAL not in by_text["Habari yako?"]
    assert all(REAL in by_text[t] for t in test_lines)
    habari = next(r for r in rows if r["text"] == "Habari" and r["system"] == REAL)
    assert habari["in_training"] is (habari["split"] in ("train", "val"))
    # The fine-tune gets no reference; ref-prompt gets the owner's own clip.
    assert made["finetuned"].reference is None
    ref = made["ref-prompt"].reference
    assert ref is not None and ref.name == "ref.json"
    manifest = json.loads(ref.read_text("utf-8"))
    assert manifest["language"] == "sw" and manifest["audio"] == "ref.wav"
    assert (ref.parent / "ref.wav").exists() and manifest["transcript"]
    # One rate for every clip; synthetic clips trimmed like the dataset.
    for r in rows:
        from tamka_voices.audio import read_pcm16

        rate, samples = read_pcm16(listen / r["file"])
        assert rate == RATE and len(samples) > 0
        if r["system"] != REAL:
            assert r["seconds"] < 1.5  # 1.8 s rendered, trimmed to the tone + 2 x 0.2 s
            assert r["speaker_similarity"] is None
            assert r["asr"]["note"] == "hint only"
    pairs = [r for r in rows if r["system"] != REAL and r.get("duration_ratio") is not None]
    assert pairs and all(r["duration_ratio"] > 0 for r in pairs)
    # Re-running renders nothing new.
    code, made = _run(tmp_path, cfg, content_dir)
    assert code == 0 and not made


def test_listen_sheet_has_the_owners_format(tmp_path: Path, content_dir: Path) -> None:
    cfg = _setup(tmp_path, content_dir)
    assert _run(tmp_path, cfg, content_dir)[0] == 0
    sheet = (_listen(tmp_path, cfg) / "listen-sheet.csv").read_text("utf-8")
    header = "clip_id,language,model,voice,text,seconds,cer,sounds_right,notes"
    assert sheet.splitlines()[0] == header
    assert ",".join(SHEET_HEADER) == header
    # The same columns, in the same order, as the stock page's "Save as CSV".
    head = re.search(r"const head = \[(.*?)\];", STOCK_PAGE_SCRIPT, re.S)
    assert head is not None
    assert [x.strip().strip('"') for x in head.group(1).split(",")] == list(SHEET_HEADER)
    rows = list(csv.DictReader(sheet.splitlines()))
    assert all(r["sounds_right"] == "" and r["notes"] == "" for r in rows)
    models = {r["model"] for r in rows}
    assert models == {cfg.run_name, "sauti-tts", "owner-recording"}
    assert {r["voice"] for r in rows if r["model"] == cfg.run_name} == {SPEAKER}
    assert all(r["cer"] for r in rows)  # Kiswahili: a CER hint on every clip


def test_page_is_blind_self_contained_and_accessible(tmp_path: Path, content_dir: Path) -> None:
    cfg = _setup(tmp_path, content_dir)
    assert _run(tmp_path, cfg, content_dir)[0] == 0
    page = (_listen(tmp_path, cfg) / "listen.html").read_text("utf-8")
    assert "Content-Security-Policy" in page and "default-src 'none'" in page
    assert not re.search(r"(src|href)=\"https?:", page)
    assert page.count("<select") <= page.count("<label")
    assert 'aria-live="polite"' in page
    assert '<section id="hints" hidden>' in page and "hint only" in page
    assert "data-answer hidden" in page
    assert "Save notes (CSV)" in page and "Save A/B (CSV)" in page
    assert "Sauti TTS (msingiai/dia) by Msingi-AI" in page
    rows = [json.loads(x) for x in (_listen(tmp_path, cfg) / "eval.jsonl").read_text().splitlines()]
    synthetic_with_real = [
        r
        for r in rows
        if r["system"] != REAL
        and any(o["system"] == REAL and o["target_id"] == r["target_id"] for o in rows)
    ]
    assert page.count("Which is your real recording?") == len(synthetic_with_real)
    # Before "Show answers", the visible table never names a model next to a pair.
    pairs_table = page.split("<h2>Pairs")[1].split("<h2>No real recording")[0]
    assert cfg.run_name not in re.sub(
        r"<p class=\"muted\" data-answer hidden>.*?</p>", "", pairs_table
    )


def test_pairs_are_seeded(tmp_path: Path, content_dir: Path) -> None:
    cfg = _setup(tmp_path, content_dir)
    assert _run(tmp_path, cfg, content_dir)[0] == 0
    rows = [json.loads(x) for x in (_listen(tmp_path, cfg) / "eval.jsonl").read_text().splitlines()]
    first, again = make_pairs(rows, 1), make_pairs(rows, 1)
    assert first == again and first
    for p in first:
        real = p["a"] if p["real"] == "A" else p["b"]
        assert real.endswith(".real")


def test_nandi_never_gets_a_number(tmp_path: Path, content_dir: Path) -> None:
    cfg = _setup(tmp_path, content_dir, lang="kln-nandi", systems=["finetuned"])
    assert _run(tmp_path, cfg, content_dir)[0] == 0
    listen = _listen(tmp_path, cfg)
    rows = [json.loads(x) for x in (listen / "eval.jsonl").read_text("utf-8").splitlines()]
    assert rows and all(r["asr"]["cer"] is None for r in rows)
    assert all(NANDI_NOTE in r["asr"]["note"] for r in rows)
    sheet = list(csv.DictReader((listen / "listen-sheet.csv").read_text("utf-8").splitlines()))
    assert all(r["cer"] == "" for r in sheet)
    summary = json.loads((listen / "summary.json").read_text("utf-8"))
    assert summary["systems"]["finetuned"]["cer_hint_median"] is None


def test_page_only_and_scoring(tmp_path: Path, content_dir: Path) -> None:
    cfg = _setup(tmp_path, content_dir)
    assert _run(tmp_path, cfg, content_dir)[0] == 0
    listen = _listen(tmp_path, cfg)
    (listen / "listen.html").unlink()
    assert _run(tmp_path, cfg, content_dir, "--page-only")[0] == 0
    assert (listen / "listen.html").exists()
    rows = [json.loads(x) for x in (listen / "eval.jsonl").read_text("utf-8").splitlines()]
    notes = listen / "listen-notes.csv"
    with notes.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(SHEET_HEADER)
        for n, r in enumerate(rows):
            answer = "yes" if r["system"] == REAL or n % 2 else "no"
            w.writerow(
                [
                    r["clip_id"],
                    r["language"],
                    r["model"],
                    r["voice"],
                    r["text"],
                    r["seconds"],
                    "",
                    answer,
                    "",
                ]
            )
    pairs = make_pairs(rows, cfg.train.seed)
    ab = listen / "ab-notes.csv"
    with ab.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "pair_id",
                "text",
                "language",
                "system",
                "clip_a",
                "clip_b",
                "real",
                "picked",
                "correct",
            ]
        )
        for n, p in enumerate(pairs):
            picked = p["real"] if n % 2 else ("B" if p["real"] == "A" else "A")
            w.writerow(
                [
                    p["pair_id"],
                    p["text"],
                    p["language"],
                    p["system"],
                    p["a"],
                    p["b"],
                    p["real"],
                    picked,
                    "yes" if picked == p["real"] else "no",
                ]
            )
    result = score(notes, ab, rows)
    assert result["systems"][REAL]["sounds_right_rate"] == 1.0
    assert result["systems"]["finetuned"]["n"] > 0
    total = sum(v["n"] for v in result["ab"].values())
    assert total == len(pairs)
    assert all(0 <= v["fooled_rate"] <= 1 for v in result["ab"].values())
    code, _ = _run(tmp_path, cfg, content_dir, "--score", str(notes), "--ab", str(ab))
    assert code == 0 and (listen / "results.json").exists()


def test_reference_choice_stays_in_range(tmp_path: Path, content_dir: Path) -> None:
    cfg = _setup(tmp_path, content_dir)
    rows, _card = load_dataset(tmp_path / "out" / "datasets" / SPEAKER / "sw")
    chosen = choose_reference(rows, (5.0, 10.0))
    total = sum(float(r["seconds"]) for r in chosen) + 0.3 * (len(chosen) - 1)
    assert 5.0 <= total + 0.3 <= 10.3 and all(r["split"] == "train" for r in chosen)
    assert choose_reference([], (5.0, 10.0)) == []
    assert cfg.lang == "sw"


def test_targets_merge_held_out_and_course(tmp_path: Path, content_dir: Path) -> None:
    _setup(tmp_path, content_dir)
    rows, _card = load_dataset(tmp_path / "out" / "datasets" / SPEAKER / "sw")
    targets = eval_targets(rows, content_dir, "sw")
    assert len({t.text for t in targets}) == len(targets)
    habari = next(t for t in targets if t.text == "Habari")
    assert "course" in habari.sets and habari.real is not None
    assert habari.sources == ["sw.habari", "sw.i1"]


def test_missing_render_is_an_error(tmp_path: Path, content_dir: Path) -> None:
    cfg = _setup(tmp_path, content_dir)
    assert _run(tmp_path, cfg, content_dir, "--page-only")[0] == 2
    assert load_lock(DEFAULT_LOCK).model("whisper-large-v3")  # the hint model is approved
