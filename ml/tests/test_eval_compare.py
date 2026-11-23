"""M6-04: the PR comment's delta table (synthetic run records; numbers are test fixtures)."""

import json
from pathlib import Path
from typing import Any

import pytest

from tamka_ml.evals.compare import MARKER, compare_markdown, main


def row(system: str, pair: str, metric: str, value: float | None) -> dict[str, Any]:
    return {
        "system_id": system,
        "lang_pair": pair,
        "split": "smoke",
        "metric": metric,
        "status": "ok" if value is not None else "unsupported",
        "value": value,
    }


def record(sha: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"git_sha": sha * 8, "sets_manifest_sha": "f" * 64, "results": rows}


BASE = record(
    "a",
    [
        row("nllb-600m-zs", "en-sw", "chrf++", 40.0),
        row("nllb-600m-zs", "en-sw", "exact", 20.0),
        row("nllb-600m-zs", "sw-kln-nandi", "chrf++", None),
        row("nllb-600m-zs", "sw-kln-nandi", "exact", None),
        row("dict-baseline", "en-ki", "chrf++", 80.0),
    ],
)
HEAD = record(
    "b",
    [
        row("nllb-600m-zs", "en-sw", "chrf++", 42.36),
        row("nllb-600m-zs", "en-sw", "exact", 20.0),
        row("nllb-600m-zs", "sw-kln-nandi", "chrf++", None),
        row("nllb-600m-zs", "sw-kln-nandi", "exact", None),
        row("dict-baseline", "en-sw", "chrf++", 100.0),
    ],
)


def test_deltas_unsupported_new_and_removed() -> None:
    text = compare_markdown(BASE, HEAD, "Evals")
    assert text.startswith(MARKER)
    assert "**smoke: Harness check, not a benchmark**" in text
    assert "| nllb-600m-zs | en-sw | 40.0 | 42.4 | +2.4 | 20.0 | 20.0 | 0.0 |" in text
    assert "| nllb-600m-zs | sw-kln-nandi | not supported | not supported |  |" in text
    assert "| dict-baseline | en-sw | n/a | 100.0 | new |" in text
    assert "| dict-baseline | en-ki | 80.0 | n/a | removed |" in text
    assert "`aaaaaaa` → head `bbbbbbb`" in text


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "b.json").write_text(json.dumps(BASE), encoding="utf-8")
    (tmp_path / "h.json").write_text(json.dumps(HEAD), encoding="utf-8")
    assert main([str(tmp_path / "b.json"), str(tmp_path / "h.json"), "--title", "T"]) == 0
    assert "### T" in capsys.readouterr().out
