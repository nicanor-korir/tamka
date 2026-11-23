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
    assert record["config"]["systems"]["dict-baseline"]["lexicon_entries"] == {
        "kln-nandi": 5,
        "sw": 23,
    }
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
