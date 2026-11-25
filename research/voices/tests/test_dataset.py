"""tamka_voices.dataset: validation, cleaning, split determinism, the minimum and coverage (R-09).

Synthetic takes only (tone between near-silence, tests/studio_helpers.py), recorded through the
studio's own Store so the dataset reads exactly what the studio writes.
"""

from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from pathlib import Path

import pytest

from tamka_voices.audio import read_pcm16
from tamka_voices.dataset import (
    EXIT_TOO_LITTLE,
    DatasetError,
    Paths,
    assign_splits,
    build,
    load_dataset,
    main,
    verify_files,
)
from tamka_voices.ftconfig import SplitRules
from tamka_voices.studio.qc import analyse
from tamka_voices.studio.wavcheck import encode_wav
from tests.studio_helpers import noise, sine, take_wav, to_int16, write_clean_eval
from tests.voice_helpers import (
    SPEAKER,
    TINY,
    built_dataset,
    fixture_lines,
    make_config,
    make_studio,
    record,
    script_tsv,
)


def _paths(tmp_path: Path, studio: object, content_dir: Path) -> Paths:
    from tamka_voices.studio import StudioPaths

    assert isinstance(studio, StudioPaths)
    return Paths(studio=studio, content=content_dir, out_root=tmp_path / "out" / "datasets")


def test_build_writes_a_clean_dataset(tmp_path: Path, content_dir: Path) -> None:
    cfg, paths = built_dataset(tmp_path, content_dir, n=10)
    out = paths.out(SPEAKER, "sw")
    rows, card = load_dataset(out)
    assert len(rows) == 10 and card["ready"] is True
    verify_files(out, rows)
    for row in rows:
        data = (out / row["file"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == row["sha256"]
        assert unicodedata.is_normalized("NFC", row["text"])
        rate, samples = read_pcm16(out / row["file"])
        assert rate == 48_000
        qc = analyse(samples, rate, row["text"])
        # Trimmed to the pad (0.2 s) around the speech, from 0.3 s in the take.
        assert qc.leading_silence_s == pytest.approx(cfg.dataset.trim_pad_s, abs=0.03)
        assert qc.trailing_silence_s == pytest.approx(cfg.dataset.trim_pad_s, abs=0.03)
        # Loudness: speech RMS at the target (the tone is -13.5 dBFS RMS before).
        assert qc.speech_dbfs == pytest.approx(cfg.dataset.target_speech_dbfs, abs=0.5)
        assert row["split"] in ("train", "val", "test")
    assert card["totals"]["lines"] == 10
    assert card["consent"]["train_tts"] is True and card["consent"]["product_voice"] is True
    assert card["consent"]["share_recordings"] is False
    assert (out / "DATACARD.md").read_text("utf-8").startswith("# Data card: owner / sw")
    assert json.loads((out / "datacard.json").read_text("utf-8"))["manifest_sha256"]


def test_no_consent_no_dataset(tmp_path: Path, content_dir: Path) -> None:
    studio = make_studio(tmp_path / "studio", fixture_lines(2))
    consent = studio.recordings / SPEAKER / "consent.json"
    record_ = json.loads(consent.read_text("utf-8"))
    record_["withdrawn"] = True
    consent.write_text(json.dumps(record_), "utf-8")
    cfg = make_config(tmp_path, "sw", TINY)
    with pytest.raises(DatasetError, match="no consent"):
        build(cfg, SPEAKER, _paths(tmp_path, studio, content_dir))


def _wav(signal: list[float], rate: int = 48_000) -> bytes:
    return encode_wav(to_int16(signal), rate)


def test_bad_takes_are_left_out_with_the_reason(tmp_path: Path, content_dir: Path) -> None:
    lines = {
        **fixture_lines(4),
        "low-rate": "Fixture low rate",
        "clipped": "Fixture clipped",
        "silent": "Fixture silent",
        "noisy": "Fixture noisy",
        "long": "Fixture long",
        "short": "Fixture short",
        "digits": "Fixture 12",
        "frame": "Fixture name …",
        "changed": "Fixture changed",
        "eval": "Fixture eval line",
    }
    hiss = 0.05
    wavs = {
        "low-rate": take_wav(rate=16_000),
        "clipped": _wav(noise(0.3, 0.0002) + sine(1.0, 1.2) + noise(0.3, 0.0002)),
        "silent": _wav(noise(1.5, 0.0002)),
        "noisy": _wav(
            noise(0.3, hiss)
            + [s + n for s, n in zip(sine(1.0, 0.3), noise(1.0, hiss), strict=True)]
            + noise(0.3, hiss, seed=3)
        ),
        "long": take_wav(speech=17.5),
        "short": take_wav(lead=0.05, speech=0.2, tail=0.05),  # 0.3 s even with the pad
    }
    studio = make_studio(tmp_path / "studio", lines, wavs=wavs)
    # After recording: the script text changes, and a line turns up in the Nandi clean eval set.
    changed = {**lines, "changed": "Fixture changed again"}
    (studio.scripts / "sw" / "00-test.tsv").write_text(script_tsv(changed), "utf-8")
    write_clean_eval(studio, ["Fixture eval line"])
    cfg = make_config(tmp_path, "sw", TINY)
    result = build(cfg, SPEAKER, _paths(tmp_path, studio, content_dir))
    reasons = {r["id"]: r["reason"] for r in result.rejected}
    assert reasons == {
        "low-rate": "low_sample_rate",
        "clipped": "clipping",
        "silent": "no_speech",
        "noisy": "noisy",
        "long": "too_long",
        "short": "too_short",
        "digits": "digits",
        "frame": "flagged",
        "changed": "text_changed",
        "eval": "eval_set",
    }
    assert {r["id"] for r in result.clips} == set(fixture_lines(4))
    assert result.card["rejected"]["clipping"] == 1
    assert all(r["why"] for r in result.rejected)


def test_below_the_minimum_it_refuses_and_says_how_much_more(
    tmp_path: Path, content_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _cfg, paths = built_dataset(tmp_path, content_dir, n=6)
    out = paths.out(SPEAKER, "sw")
    assert (out / "manifest.jsonl").exists()
    strict = make_config(tmp_path, "sw", {"dataset": {"min_minutes": 20}})
    result = build(strict, SPEAKER, paths)
    assert not result.ready and result.exit_code == EXIT_TOO_LITTLE
    short_by = 20 - sum(float(c["seconds"]) for c in result.clips) / 60
    assert "Not enough Kiswahili to train yet" in result.message
    assert f"Record about {short_by:.1f} more minutes" in result.message
    assert f"roughly {math.ceil(short_by * 60 / 4)} more lines" in result.message
    # The older, ready dataset can't be trained on any more.
    assert not (out / "manifest.jsonl").exists()
    with pytest.raises(DatasetError, match="below its minimum"):
        load_dataset(out)
    code = main(
        ["build", "--speaker", SPEAKER, "--lang", "sw", "--config", str(strict.path)], paths=paths
    )
    assert code == EXIT_TOO_LITTLE
    assert "Record about" in capsys.readouterr().err


def test_check_only_writes_nothing(tmp_path: Path, content_dir: Path) -> None:
    studio = make_studio(tmp_path / "studio", fixture_lines(3))
    cfg = make_config(tmp_path, "sw", TINY)
    paths = _paths(tmp_path, studio, content_dir)
    result = build(cfg, SPEAKER, paths, check_only=True)
    assert result.ready and not result.written
    assert not paths.out(SPEAKER, "sw").exists()


def test_unchanged_takes_are_reused(tmp_path: Path, content_dir: Path) -> None:
    cfg, paths = built_dataset(tmp_path, content_dir, n=5)
    again = build(cfg, SPEAKER, paths)
    assert again.reused == 5
    record(paths.studio, "sw", "fx-001", take_wav(amp=0.2))  # a new take for one line
    third = build(cfg, SPEAKER, paths)
    assert third.reused == 4


def test_splits_are_deterministic_and_stable() -> None:
    rules = SplitRules(
        seed=7, val_fraction=0.1, test_fraction=0.1, min_val_lines=0, min_test_lines=0
    )
    ids = [f"line-{i:04d}" for i in range(400)]
    first = assign_splits(ids, rules)
    assert first == assign_splits(list(reversed(ids)), rules)
    counts = {s: sum(1 for v in first.values() if v == s) for s in ("train", "val", "test")}
    assert 20 <= counts["test"] <= 60 and 20 <= counts["val"] <= 60
    # Recording more lines never moves an existing line to another split.
    more = assign_splits([*ids, *(f"new-{i}" for i in range(200))], rules)
    assert all(more[i] == first[i] for i in ids)
    other_seed = assign_splits(ids, SplitRules(8, 0.1, 0.1, 0, 0))
    assert other_seed != first


def test_small_sets_are_topped_up_but_train_keeps_half() -> None:
    rules = SplitRules(
        seed=1, val_fraction=0.05, test_fraction=0.05, min_val_lines=5, min_test_lines=10
    )
    split = assign_splits([f"l{i}" for i in range(40)], rules)
    assert sum(1 for s in split.values() if s == "test") == 10
    assert sum(1 for s in split.values() if s == "val") == 5
    tiny = assign_splits([f"l{i}" for i in range(6)], rules)
    assert sum(1 for s in tiny.values() if s == "train") >= 3


def test_coverage_of_course_words(tmp_path: Path, content_dir: Path) -> None:
    extra = {"own": "Habari", "sentence": "Fixture habari yako today"}
    no_holdout = {
        "dataset": {
            "split": {
                "val_fraction": 0.0,
                "test_fraction": 0.0,
                "min_val_lines": 0,
                "min_test_lines": 0,
            }
        }
    }
    _cfg, paths = built_dataset(tmp_path, content_dir, n=2, extra=extra, overrides=no_holdout)
    card = json.loads((paths.out(SPEAKER, "sw") / "datacard.json").read_text("utf-8"))
    words = {w["text"]: w["status"] for w in card["coverage"]["verified_words"]}
    # The verified texts of the fixture content: the word, and the listen_type answer.
    assert words == {"Habari": "own_line", "Habari yako?": "in_sentence"}
    chars = card["coverage"]["characters"]
    assert "h" in chars["train"]
    assert chars["missing"] == sorted(set(chars["course"]) - set(chars["train"]))
    pairs = card["coverage"]["letter_pairs"]
    assert 0 < pairs["covered"] <= pairs["course"]
    lexicon = card["coverage"]["lexicon"]
    assert lexicon["verified"] == {"own_line": 1}  # the unsigned "verified" entry isn't verified
    assert lexicon["pending_review"] == {"not_covered": 2}
    md = (paths.out(SPEAKER, "sw") / "DATACARD.md").read_text("utf-8")
    assert "| Habari | own line (train) |" in md


def test_cli_build(tmp_path: Path, content_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    studio = make_studio(tmp_path / "studio", fixture_lines(4))
    cfg = make_config(tmp_path, "sw", TINY)
    paths = _paths(tmp_path, studio, content_dir)
    argv = ["build", "--speaker", SPEAKER, "--lang", "sw", "--config", str(cfg.path)]
    assert main(argv, paths=paths) == 0
    assert "ready to train" in capsys.readouterr().out
    assert (
        main(
            ["build", "--speaker", "nobody", "--lang", "sw", "--config", str(cfg.path)], paths=paths
        )
        == 2
    )
    assert (
        main(
            ["build", "--speaker", SPEAKER, "--lang", "kln-nandi", "--config", str(cfg.path)],
            paths=paths,
        )
        == 2
    )
