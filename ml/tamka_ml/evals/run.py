"""Eval harness v1 (M6-02; docs/06 → Eval harness v1).

    uv run python -m tamka_ml.evals.run --config configs/eval.v1.yaml \
        [--systems a,b] [--splits smoke,public-heldout] [--allow-unfrozen]

Runs the configured systems over the frozen sets and writes `evals/results/{run_id}.json`
(immutable: git SHA, resolved config, set manifest SHA, hardware, timings, scores and every output)
plus `{run_id}.md`. A system that can't translate a pair gets status "unsupported" and no score,
never 0. Paths in the config are relative to the config file.

Splits: the config's `splits` are the default; a system can narrow them with its own `splits` (the
LLM runs on smoke only by default, so the nightly schedule never pays for public-heldout, P6).
`--splits` overrides both: every chosen system runs on exactly those splits (the Measure workflow
runs `--splits public-heldout`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from tamka_ml.evals.metrics import bootstrap_ci, chrf_pp, exact_match
from tamka_ml.evals.sets import EvalSet, load_sets, published_records
from tamka_ml.evals.systems import System
from tamka_ml.evals.systems.dictionary import DictBaseline, load_lexicon

TASK = "translate"
SPLIT_LABELS = {
    "smoke": "Harness check, not a benchmark",
    "public-heldout": "Public held-out (contamination risk)",
    "clean": "Clean (headline)",
}
# Share of references that are lexicon entries above which the summary flags a score as lookup.
CONTAMINATION_WARN = 0.5
Metric = Callable[[Sequence[str], Sequence[Sequence[str]]], float]
METRICS: dict[str, Metric] = {"chrf++": chrf_pp, "exact": exact_match}


class ConfigError(ValueError):
    pass


def load_config(path: Path) -> dict[str, Any]:
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.get("version") != 1:
        raise ConfigError(f"{path}: expected an eval config with version: 1")
    for key in ("seed", "sets_dir", "results_dir", "splits", "bootstrap_samples", "systems"):
        if key not in config:
            raise ConfigError(f"{path}: missing {key}")
    return config


def build_system(system_id: str, spec: dict[str, Any], base: Path, seed: int) -> System:
    kind = spec.get("kind")
    # Kalenjin with the dialect not recorded ("kln") reads the verified Nandi lexicon (P6).
    fallbacks = {str(k): str(v) for k, v in (spec.get("lang_fallbacks") or {}).items()}
    if kind == "dict":
        lexicon = load_lexicon(
            base / spec["lexicon_dir"], verified_only=spec.get("verified_only", True)
        )
        system = DictBaseline(lexicon, lang_fallbacks=fallbacks)
        system.system_id = system_id
        return system
    if kind == "nllb":
        from tamka_ml.evals.systems.nllb import NllbSystem

        nllb = NllbSystem(
            model=spec["model"],
            revision=spec["revision"],
            seed=seed,
            batch_size=spec.get("batch_size", 16),
            num_beams=spec.get("num_beams", 4),
            max_new_tokens=spec.get("max_new_tokens", 64),
            lang_codes=spec.get("lang_codes"),
        )
        nllb.system_id = system_id
        return nllb
    if kind == "llm":
        from tamka_ml.evals.systems.llm import LlmFewshotRag, Price

        prices = {
            model: Price(float(p["input"]), float(p["output"]))
            for model, p in spec["prices_per_mtok"].items()
        }
        cap = float(os.environ.get("EVAL_MAX_COST_USD") or spec.get("max_cost_usd", 2.0))
        llm = LlmFewshotRag(
            model=os.environ.get(spec.get("model_env", "LLM_MODEL"), ""),
            template=(base / spec["prompt"]).read_text(encoding="utf-8"),
            lexicon=load_lexicon(base / spec["lexicon_dir"]),
            prices=prices,
            cache_dir=base / spec["cache_dir"],
            max_cost_usd=cap,
            examples=spec.get("examples", 5),
            effort=spec.get("effort", "low"),
            max_tokens=spec.get("max_tokens", 2048),
            lang_fallbacks=fallbacks,
        )
        llm.system_id = system_id
        return llm
    raise ConfigError(f"system {system_id}: unknown kind {kind!r}")


def git_state(cwd: Path) -> tuple[str, bool]:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
        ).stdout.strip()

    try:
        # Tracked changes only: caches (HF_HOME, LLM responses) are untracked and don't change code.
        return git("rev-parse", "HEAD"), bool(git("status", "--porcelain", "--untracked-files=no"))
    except (OSError, subprocess.CalledProcessError):
        return "unknown", True


def hardware() -> dict[str, Any]:
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpus": os.cpu_count(),
        "ci": os.environ.get("CI") == "true",
    }


def score(
    system: System, eval_set: EvalSet, *, seed: int, samples: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    """(result rows, per-line outputs, seconds) for one system on one set."""
    base = {
        "system_id": system.system_id,
        "lang_pair": eval_set.lang_pair,
        "split": eval_set.split,
        "set": eval_set.name,
        "task": TASK,
        "n": len(eval_set.lines),
    }
    overlap = getattr(system, "ref_in_lexicon", None)
    if callable(overlap):
        base["ref_in_lexicon"] = round(float(overlap(eval_set.lines)), 3)
    first = eval_set.lines[0]
    if not system.supports(first.src_lang, first.tgt_lang):
        rows = [
            base | {"metric": m, "status": "unsupported", "value": None, "ci": None}
            for m in METRICS
        ]
        return rows, [], 0.0
    started = time.perf_counter()
    hyps = system.translate(eval_set.lines)
    seconds = time.perf_counter() - started
    refs = [list(line.refs) for line in eval_set.lines]
    rows = []
    for name, metric in METRICS.items():
        low, high = bootstrap_ci(metric, hyps, refs, samples=samples, seed=seed)
        value = metric(hyps, refs)
        rows.append(
            base
            | {
                "metric": name,
                "status": "ok",
                "value": round(value, 2),
                "ci": [round(low, 2), round(high, 2)],
            }
        )
    outputs = [
        {"system_id": system.system_id, "set": eval_set.name, "id": line.id, "hyp": hyp}
        for line, hyp in zip(eval_set.lines, hyps, strict=True)
    ]
    return rows, outputs, seconds


def system_splits(
    spec: dict[str, Any], default: Sequence[str], override: Sequence[str] | None
) -> list[str]:
    """The splits one system runs on: `--splits` if given, else the system's own `splits` (a
    subset of the config's), else the config's."""
    if override:
        return list(override)
    own = spec.get("splits")
    if own is None:
        return list(default)
    extra = [s for s in own if s not in default]
    if extra:
        raise ConfigError(f"system splits {extra} are not in the config's splits {list(default)}")
    return list(own)


def refuse_published_clean(eval_sets: Sequence[EvalSet], roots: Sequence[Path]) -> None:
    """A clean set published after its first run (`clean_set publish`) is seen data: scoring it
    again as `clean` would put a contaminated number in the headline (docs/06 §8.2). Checked by
    hash against the records in the sets directory used and the public one, so a private copy
    of a published set is refused too."""
    published: dict[str, dict[str, Any]] = {}
    for root in roots:
        published |= published_records(root)
    for s in eval_sets:
        record = published.get(s.sha256)
        if s.split == "clean" and record is not None:
            raise ConfigError(
                f"{s.name} was published after run {record.get('published_after_run')}: it is "
                "seen data now, not a clean set; measure a fresh owner-written set "
                "(docs/06 §8.2)"
            )


def run(
    config_path: Path,
    *,
    systems: Sequence[str] | None = None,
    splits: Sequence[str] | None = None,
    sets_dir: Path | None = None,
    allow_unfrozen: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """`sets_dir` replaces the config's (e.g. the private Nandi clean set, which stays out of git
    until its first run: `--sets ../evals/private/sets`, docs/06 §8.2)."""
    config = load_config(config_path)
    base = config_path.resolve().parent
    wanted = list(systems) if systems else list(config["systems"])
    unknown = [s for s in wanted if s not in config["systems"]]
    if unknown:
        raise ConfigError(f"unknown systems: {', '.join(unknown)}")
    bad = [s for s in splits or () if s not in SPLIT_LABELS]
    if bad:
        raise ConfigError(f"unknown splits: {', '.join(bad)}")
    run_splits = list(splits) if splits else list(config["splits"])

    bundle = load_sets(sets_dir or base / config["sets_dir"], allow_unfrozen=allow_unfrozen)
    eval_sets = [s for s in bundle.sets if s.split in run_splits]
    if not eval_sets:
        raise ConfigError(f"no sets for splits {run_splits}")
    refuse_published_clean(eval_sets, [bundle.root, base / config["sets_dir"]])

    git_sha, dirty = git_state(base)
    created = (now or datetime.now(UTC)).astimezone(UTC)
    run_id = f"{created:%Y-%m-%dT%H%M%SZ}-{git_sha[:7]}"
    seed, samples = int(config["seed"]), int(config["bootstrap_samples"])

    results: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    timings: dict[str, float] = {}
    described: dict[str, Any] = {}
    for system_id in wanted:
        spec = config["systems"][system_id]
        mine = system_splits(spec, config["splits"], splits)
        system = build_system(system_id, spec, base, seed)
        total = 0.0
        for eval_set in (s for s in eval_sets if s.split in mine):
            rows, outs, seconds = score(system, eval_set, seed=seed, samples=samples)
            results += rows
            outputs += outs
            total += seconds
        timings[system_id] = round(total, 3)
        described[system_id] = spec | system.describe()

    config_text = config_path.read_text(encoding="utf-8")
    return {
        "run_id": run_id,
        "created_at": created.isoformat(),
        "git_sha": git_sha,
        "git_dirty": dirty,
        "sets_manifest_sha": bundle.manifest_sha,
        "sets_frozen": bundle.frozen,
        "sets": [
            {"name": s.name, "split": s.split, "sha256": s.sha256, "n": len(s.lines)}
            for s in eval_sets
            if any(r["set"] == s.name for r in results)
        ],
        "config": {
            "path": config_path.name,
            "sha256": hashlib.sha256(config_text.encode("utf-8")).hexdigest(),
            "seed": seed,
            "bootstrap_samples": samples,
            "splits": run_splits,
            "systems": described,
        },
        "hardware": hardware(),
        "timings_s": timings,
        "results": results,
        "outputs": outputs,
    }


def summary_markdown(record: dict[str, Any]) -> str:
    lines = [
        f"# Eval run {record['run_id']}",
        "",
        f"- git `{record['git_sha'][:12]}`{' (dirty tree)' if record['git_dirty'] else ''}",
        f"- sets manifest `{record['sets_manifest_sha'][:12]}`"
        + ("" if record["sets_frozen"] else " **UNFROZEN: not publishable**"),
        f"- seed {record['config']['seed']}, {record['config']['bootstrap_samples']} bootstrap "
        "samples (95% CI)",
        "",
    ]
    for split in dict.fromkeys(r["split"] for r in record["results"]):
        lines += [
            f"## {split}: {SPLIT_LABELS.get(split, split)}",
            "",
            "| System | Pair | n | chrF++ (95% CI) | Exact % |",
            "| --- | --- | --- | --- | --- |",
        ]
        looked_up: list[str] = []
        rows: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
        for r in record["results"]:
            if r["split"] == split:
                rows.setdefault((r["system_id"], r["lang_pair"]), {})[r["metric"]] = r
        for (system_id, pair), metrics in rows.items():
            chrf, exact = metrics["chrf++"], metrics["exact"]
            if chrf["status"] == "unsupported":
                lines.append(f"| {system_id} | {pair} | {chrf['n']} | not supported | n/a |")
                continue
            low, high = chrf["ci"]
            lines.append(
                f"| {system_id} | {pair} | {chrf['n']} | {chrf['value']:.1f} "
                f"({low:.1f} to {high:.1f}) | {exact['value']:.0f} |"
            )
            if chrf.get("ref_in_lexicon", 0) >= CONTAMINATION_WARN:
                looked_up.append(f"{system_id} on {pair} ({chrf['ref_in_lexicon']:.0%})")
        if looked_up:
            lines += [
                "",
                "References found verbatim in the lexicon the system reads (it can look the "
                "answers up, so these scores say nothing about skill): "
                + "; ".join(looked_up)
                + ".",
            ]
        lines.append("")
    return "\n".join(lines)


def write_results(record: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{record['run_id']}.json"
    if json_path.exists():
        raise FileExistsError(f"{json_path} exists; results are immutable")
    json_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path = out_dir / f"{record['run_id']}.md"
    md_path.write_text(summary_markdown(record), encoding="utf-8")
    return json_path, md_path


# Dry-run estimate only: a one-line translation plus a little thinking at effort "low".
EST_OUTPUT_TOKENS = 150


def estimate(
    config_path: Path,
    *,
    systems: Sequence[str] | None = None,
    splits: Sequence[str] | None = None,
    sets_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """`--dry-run`: what each system would cost on these splits, with no API call and nothing
    written. LLM systems: expected = ~4 characters per input token and EST_OUTPUT_TOKENS out per
    line; worst = the cost cap's own check (2 characters per token, `max_tokens` out). Other
    systems run locally and cost nothing."""
    from tamka_ml.evals.systems.llm import CHARS_PER_TOKEN_ESTIMATE, LlmFewshotRag

    config = load_config(config_path)
    base = config_path.resolve().parent
    wanted = list(systems) if systems else list(config["systems"])
    unknown = [s for s in wanted if s not in config["systems"]]
    if unknown:
        raise ConfigError(f"unknown systems: {', '.join(unknown)}")
    bundle = load_sets(sets_dir or base / config["sets_dir"])
    rows: list[dict[str, Any]] = []
    for system_id in wanted:
        spec = config["systems"][system_id]
        mine = system_splits(spec, config["splits"], splits)
        sets = [s for s in bundle.sets if s.split in mine]
        row: dict[str, Any] = {"system_id": system_id, "kind": spec.get("kind"), "splits": mine}
        if spec.get("kind") != "llm":
            rows.append(row | {"lines": sum(len(s.lines) for s in sets), "expected_usd": 0.0})
            continue
        llm = build_system(system_id, spec, base, int(config["seed"]))
        assert isinstance(llm, LlmFewshotRag)
        lines = [
            line
            for s in sets
            if llm.supports(s.lines[0].src_lang, s.lines[0].tgt_lang)
            for line in s.lines
        ]
        chars = [len(llm.prompt(line)) for line in lines]
        expected = sum(
            llm.price.cost({"input_tokens": c // 4 + 10, "output_tokens": EST_OUTPUT_TOKENS})
            for c in chars
        )
        worst = sum(
            llm.price.cost(
                {
                    "input_tokens": c // CHARS_PER_TOKEN_ESTIMATE + 50,
                    "output_tokens": llm.max_tokens,
                }
            )
            for c in chars
        )
        rows.append(
            row
            | {
                "model": llm.model,
                "lines": len(lines),
                "expected_usd": round(expected, 4),
                "worst_usd": round(worst, 4),
                "cap_usd": llm.ledger.cap_usd,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tamka_ml.evals.run", description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--systems", help="comma-separated system ids (default: all in config)")
    parser.add_argument(
        "--splits", help="comma-separated splits for every system (default: config, per system)"
    )
    parser.add_argument("--sets", type=Path, help="sets directory (default: from config)")
    parser.add_argument("--out", type=Path, help="results directory (default: from config)")
    parser.add_argument("--allow-unfrozen", action="store_true")
    parser.add_argument(
        "--dry-run", action="store_true", help="estimate the LLM cost; no API call, write nothing"
    )
    args = parser.parse_args(argv)
    systems = [s for s in (args.systems or "").split(",") if s] or None
    splits = [s for s in (args.splits or "").split(",") if s] or None
    if args.dry_run:
        try:
            rows = estimate(args.config, systems=systems, splits=splits, sets_dir=args.sets)
        except (ConfigError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        for r in rows:
            cost = (
                f"about ${r['expected_usd']:.4f} (worst case ${r['worst_usd']:.4f}) on "
                f"{r['model']}, cap ${r['cap_usd']:.2f}"
                if r["kind"] == "llm"
                else "no API cost"
            )
            print(f"{r['system_id']}: {r['lines']} lines on {', '.join(r['splits'])}: {cost}")
        print("dry run: no API call made, nothing written")
        return 0
    try:
        record = run(
            args.config,
            systems=systems,
            splits=splits,
            sets_dir=args.sets,
            allow_unfrozen=args.allow_unfrozen,
        )
    except (ConfigError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:  # CostCapExceeded: abort, write nothing
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ImportError as exc:
        print(f"error: {exc.name} is missing; uv sync --extra nllb (or llm)", file=sys.stderr)
        return 1
    out = args.out or args.config.resolve().parent / load_config(args.config)["results_dir"]
    json_path, md_path = write_results(record, out)
    print(summary_markdown(record))
    print(f"wrote {json_path} and {md_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
