"""Compare two eval runs as a markdown table (M6-04: the PR comment).

    uv run python -m tamka_ml.evals.compare BASE.json HEAD.json [--title "..."]

One row per (split, pair, system): chrF++ and exact match on the base and the head, and the
change. Unsupported pairs stay "not supported" on both sides (never 0); a row only one run has
is marked new or removed. Smoke rows carry the "Harness check, not a benchmark" label.

In CI (.github/workflows/evals.yml, pull requests touching ml/ or evals/) the base and the head are
run in the same job on the same runner, so a delta reflects the change, not the machine.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from tamka_ml.evals.run import SPLIT_LABELS

MARKER = "<!-- tamka-evals -->"
Key = tuple[str, str, str]  # (split, lang_pair, system_id)


def _index(record: dict[str, Any]) -> dict[Key, dict[str, dict[str, Any]]]:
    out: dict[Key, dict[str, dict[str, Any]]] = {}
    for r in record["results"]:
        out.setdefault((r["split"], r["lang_pair"], r["system_id"]), {})[r["metric"]] = r
    return out


def _value(row: dict[str, dict[str, Any]] | None, metric: str) -> float | str | None:
    if row is None or metric not in row:
        return "missing"
    r = row[metric]
    return None if r["status"] == "unsupported" else float(r["value"])


def _cell(v: float | str | None) -> str:
    if v == "missing":
        return "n/a"
    return "not supported" if v is None else f"{v:.1f}"


def _delta(base: float | str | None, head: float | str | None) -> str:
    if base == "missing" and head == "missing":
        return ""
    if base == "missing":
        return "new"
    if head == "missing":
        return "removed"
    if base is None or head is None:
        return "" if base == head else "changed support"
    assert isinstance(base, float) and isinstance(head, float)
    d = head - base
    return "0.0" if abs(d) < 0.05 else f"{d:+.1f}"


def compare_markdown(base: dict[str, Any], head: dict[str, Any], title: str) -> str:
    b, h = _index(base), _index(head)
    keys = sorted(set(b) | set(h))
    lines = [
        MARKER,
        f"### {title}",
        "",
        f"Base `{base['git_sha'][:7]}` → head `{head['git_sha'][:7]}` · sets manifest "
        f"`{head['sets_manifest_sha'][:12]}`"
        + ("" if base["sets_manifest_sha"] == head["sets_manifest_sha"] else " (changed)"),
        "",
    ]
    for split in dict.fromkeys(k[0] for k in keys):
        lines += [
            f"**{split}: {SPLIT_LABELS.get(split, split)}**",
            "",
            "| System | Pair | chrF++ base | chrF++ head | Δ | Exact base | Exact head | Δ |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for key in (k for k in keys if k[0] == split):
            _, pair, system = key
            cb, ch = _value(b.get(key), "chrf++"), _value(h.get(key), "chrf++")
            eb, eh = _value(b.get(key), "exact"), _value(h.get(key), "exact")
            lines.append(
                f"| {system} | {pair} | {_cell(cb)} | {_cell(ch)} | {_delta(cb, ch)} "
                f"| {_cell(eb)} | {_cell(eh)} | {_delta(eb, eh)} |"
            )
        lines.append("")
    lines.append(
        "Smoke sets are 2 to 5 phrases per pair: they show the harness still runs and whether "
        "outputs changed, not which system is better. The LLM system never runs on pull requests."
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka_ml.evals.compare", description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("head", type=Path)
    parser.add_argument("--title", default="Eval harness: this PR vs its base")
    args = parser.parse_args(argv)
    base = json.loads(args.base.read_text(encoding="utf-8"))
    head = json.loads(args.head.read_text(encoding="utf-8"))
    print(compare_markdown(base, head, args.title), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
