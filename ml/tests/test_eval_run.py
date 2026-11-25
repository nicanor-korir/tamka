"""M6-02 harness: results record, unsupported pairs, reproducibility, immutability."""

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tamka_ml.evals.run import ConfigError, main, run, summary_markdown, write_results

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "ml" / "configs" / "eval.v1.yaml"
NOW = datetime(2026, 11, 23, 3, 0, tzinfo=UTC)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A copy of the sets and a lexicon without Gĩkũyũ, so en-ki is unsupported."""
    shutil.copytree(REPO / "evals" / "sets", tmp_path / "sets")
    (tmp_path / "lexicon").mkdir()
    for lang in ("sw", "kln-nandi"):
        shutil.copy(REPO / "content" / "lexicon" / f"{lang}.jsonl", tmp_path / "lexicon")
    (tmp_path / "eval.yaml").write_text(
        "version: 1\nseed: 13\nsets_dir: sets\nresults_dir: results\nsplits: [smoke]\n"
        "bootstrap_samples: 100\n"
        "systems:\n  dict-baseline:\n    kind: dict\n    lexicon_dir: lexicon\n",
        encoding="utf-8",
    )
    return tmp_path


def verified_counts(lexicon_dir: Path) -> dict[str, int]:
    """Verified rows per language, as the dict baseline reads them (verified only)."""
    counts: dict[str, int] = {}
    for path in sorted(lexicon_dir.glob("*.jsonl")):
        for line in path.read_text("utf-8").splitlines():
            if line.strip() and (row := json.loads(line))["trust"] == "verified":
                counts[row["lang"]] = counts.get(row["lang"], 0) + 1
    return counts


def by(record: dict[str, Any], pair: str, metric: str) -> dict[str, Any]:
    rows = [r for r in record["results"] if r["lang_pair"] == pair and r["metric"] == metric]
    assert len(rows) == 1
    row: dict[str, Any] = rows[0]
    return row


def test_record_shape(workspace: Path) -> None:
    record = run(workspace / "eval.yaml", now=NOW)
    assert record["run_id"].startswith("2026-11-23T030000Z-")
    assert record["sets_frozen"] is True and len(record["sets_manifest_sha"]) == 64
    assert {s["name"] for s in record["sets"]} == {
        "en-ki/smoke",
        "en-sw/smoke",
        "sw-kln-nandi/smoke",
    }
    # Derived from the copied lexicon, not pinned: reviewers verify words all the time.
    entries = record["config"]["systems"]["dict-baseline"]["lexicon_entries"]
    assert entries == verified_counts(workspace / "lexicon")
    assert set(entries) == {"kln-nandi", "sw"} and all(n > 0 for n in entries.values())
    assert {"platform", "python", "cpus"} <= set(record["hardware"])
    sw = by(record, "en-sw", "chrf++")
    assert sw["status"] == "ok" and sw["split"] == "smoke" and sw["n"] == 5
    assert isinstance(sw["ci"], list) and len(sw["ci"]) == 2
    assert len([o for o in record["outputs"] if o["set"] == "en-sw/smoke"]) == 5


def test_unsupported_pairs_get_no_score(workspace: Path) -> None:
    record = run(workspace / "eval.yaml", now=NOW)
    ki = by(record, "en-ki", "chrf++")
    assert (ki["status"], ki["value"], ki["ci"]) == ("unsupported", None, None)
    assert not [o for o in record["outputs"] if o["set"] == "en-ki/smoke"]
    assert "| dict-baseline | en-ki | 5 | not supported | n/a |" in summary_markdown(record)


def test_reproducible_with_the_seed(workspace: Path) -> None:
    a = run(workspace / "eval.yaml", now=NOW)
    b = run(workspace / "eval.yaml", now=NOW)
    assert a["results"] == b["results"] and a["outputs"] == b["outputs"]


def test_smoke_is_labelled_and_lookup_is_flagged() -> None:
    record = run(CONFIG, systems=["dict-baseline"], now=NOW)
    text = summary_markdown(record)
    assert "## smoke: Harness check, not a benchmark" in text
    assert by(record, "en-sw", "chrf++")["ref_in_lexicon"] == 1.0
    assert "References found verbatim in the lexicon" in text


def test_results_are_immutable(workspace: Path) -> None:
    record = run(workspace / "eval.yaml", now=NOW)
    json_path, md_path = write_results(record, workspace / "results")
    assert json.loads(json_path.read_text(encoding="utf-8"))["run_id"] == record["run_id"]
    assert md_path.read_text(encoding="utf-8").startswith(f"# Eval run {record['run_id']}")
    with pytest.raises(FileExistsError):
        write_results(record, workspace / "results")


def test_unfrozen_sets_are_refused_or_marked(workspace: Path) -> None:
    (workspace / "sets" / "en-sw" / "smoke.jsonl").write_text(
        '{"id": "x", "src_lang": "en", "tgt_lang": "sw", "src": "Goodbye", "refs": ["Kwaheri"],'
        ' "source": "test", "license": "CC-BY-SA-4.0"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="hash does not match"):
        run(workspace / "eval.yaml", now=NOW)
    record = run(workspace / "eval.yaml", now=NOW, allow_unfrozen=True)
    assert record["sets_frozen"] is False
    assert "UNFROZEN" in summary_markdown(record)


def test_unknown_system(workspace: Path) -> None:
    with pytest.raises(ConfigError, match="unknown systems: nope"):
        run(workspace / "eval.yaml", systems=["nope"])


def _two_splits(workspace: Path, system_splits: str = "") -> Path:
    """Config with smoke and public-heldout; dict-baseline optionally narrowed to some splits."""
    config = workspace / "eval2.yaml"
    config.write_text(
        "version: 1\nseed: 13\nsets_dir: sets\nresults_dir: results\n"
        "splits: [smoke, public-heldout]\nbootstrap_samples: 20\n"
        "systems:\n  dict-baseline:\n    kind: dict\n    lexicon_dir: lexicon\n"
        "    lang_fallbacks: {kln: kln-nandi}\n" + system_splits,
        encoding="utf-8",
    )
    return config


def test_a_system_can_narrow_its_splits_and_the_cli_overrides(workspace: Path) -> None:
    """P6: the LLM runs on smoke only by default (the nightly schedule never pays for the 200
    public-heldout lines); `--splits public-heldout` runs every chosen system on exactly that."""
    narrowed = _two_splits(workspace, "    splits: [smoke]\n")
    record = run(narrowed, now=NOW)
    assert {r["split"] for r in record["results"]} == {"smoke"}
    assert {s["split"] for s in record["sets"]} == {"smoke"}
    record = run(narrowed, splits=["public-heldout"], now=NOW)
    assert {r["split"] for r in record["results"]} == {"public-heldout"}
    assert record["config"]["splits"] == ["public-heldout"]
    assert [s["name"] for s in record["sets"]] == ["sw-kln/public-heldout"]
    with pytest.raises(ConfigError, match="unknown splits: nope"):
        run(narrowed, splits=["nope"])
    bad = _two_splits(workspace, "    splits: [clean]\n")
    with pytest.raises(ConfigError, match="not in the config's splits"):
        run(bad, now=NOW)


def test_kalenjin_reads_the_nandi_lexicon(workspace: Path) -> None:
    """The public-heldout target is `kln` (dialect not recorded); with the fallback the floor runs
    on it (from the Nandi lexicon) instead of being unsupported, and the run says so."""
    record = run(_two_splits(workspace), splits=["public-heldout"], now=NOW)
    row = by(record, "sw-kln", "chrf++")
    assert row["status"] == "ok" and row["n"] == 200 and row["split"] == "public-heldout"
    described = record["config"]["systems"]["dict-baseline"]
    assert described["lang_fallbacks"] == {"kln": "kln-nandi"}
    assert "## public-heldout: Public held-out (contamination risk)" in summary_markdown(record)


def test_dry_run_estimates_the_llm_and_calls_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """P6: the Measure workflow's default dry run: the real config on public-heldout, the LLM's
    cost estimated from its prompts, no API call (no key needed), nothing written."""
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("LLM_MODEL", "claude-haiku-5-5")
    out = tmp_path / "results"
    argv = ["--config", str(CONFIG), "--splits", "public-heldout", "--out", str(out), "--dry-run"]
    assert main(argv) == 0
    text = capsys.readouterr().out
    assert "dict-baseline: 200 lines on public-heldout: no API cost" in text
    assert "llm-fewshot-rag: 200 lines on public-heldout: about $" in text
    assert "on claude-haiku-5-5, cap $2.00" in text and "no API call made" in text
    assert not out.exists()


def test_cli_splits(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = _two_splits(workspace)
    assert main(["--config", str(config), "--splits", "public-heldout"]) == 0
    out = capsys.readouterr().out
    assert "public-heldout" in out and "Harness check" not in out


def test_cli_writes_json_and_markdown(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--config", str(workspace / "eval.yaml")]) == 0
    written = sorted(p.suffix for p in (workspace / "results").iterdir())
    assert written == [".json", ".md"]
    assert "Harness check, not a benchmark" in capsys.readouterr().out


def test_dirty_means_tracked_changes_only(tmp_path: Path) -> None:
    """Caches (HF_HOME, LLM responses) are untracked; they must not mark a run dirty."""
    import subprocess

    from tamka_ml.evals.run import git_state

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "code.py").write_text("x = 1\n", encoding="utf-8")
    git("add", "code.py")
    git("-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "-m", "init")
    (tmp_path / ".hf-cache").mkdir()
    (tmp_path / ".hf-cache" / "weights.bin").write_bytes(b"0")
    sha, dirty = git_state(tmp_path)
    assert len(sha) == 40 and dirty is False
    (tmp_path / "code.py").write_text("x = 2\n", encoding="utf-8")
    assert git_state(tmp_path)[1] is True
