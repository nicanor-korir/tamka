"""Generation CLI (M8-01; docs/06-ML-AND-EVALS.md §4).

    uv run python -m tamka_ml.generate --config configs/generate.v1.yaml --lang sw \
        --lesson sw.u02.l01 --type choose_meaning --lexemes sw.nataka,sw.nyanya --n 5 \
        [--dry-run] [--content ../content] [--records DIR] [--run-id ID]
    # M8-06: short sentences (2-5 words) built only from whole verified entries
    uv run python -m tamka_ml.generate --config configs/generate.v2.yaml --mode sentence …

Needs `uv sync --extra llm --extra nllb`, ANTHROPIC_API_KEY and LLM_MODEL. Real runs happen in
the `Generate` workflow (workflow_dispatch only). `--dry-run` prints the drafts and their checks
and writes nothing (no content/, no run record; the LLM response cache still fills).
Exit codes: 0 ran (even if every draft was rejected), 2 refused or failed before writing.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import secrets
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from tamka_ml.evals.run import git_state
from tamka_ml.evals.systems.llm import (
    CachedLlm,
    CostCapExceeded,
    Ledger,
    LlmConfigError,
    Price,
    all_text,
)
from tamka_ml.generate.checks import (
    BackTranslator,
    Outcome,
    SentenceRules,
    Thresholds,
    run_checks,
)
from tamka_ml.generate.content import MODES, Spec, SpecError, check_spec, load_tree, retrieve
from tamka_ml.generate.drafting import DraftError, LlmDrafter
from tamka_ml.generate.export import ExportError, append_items, finalize, write_records


class ConfigError(ValueError):
    pass


def load_config(path: Path) -> dict[str, Any]:
    """Version 1 (M8-01): prompts per type, phrase mode only. Version 2 (M8-06): prompts per
    mode then type, and the `sentence` rules."""
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.get("version") not in (1, 2):
        raise ConfigError(f"{path}: expected a generation config with version: 1 or 2")
    for key in ("seed", "content_dir", "records_dir", "drafter", "checks", "retrieval"):
        if key not in config:
            raise ConfigError(f"{path}: missing {key}")
    if config["version"] == 2 and "sentence" not in config:
        raise ConfigError(f"{path}: missing sentence")
    return config


def sentence_rules(config: dict[str, Any], mode: str) -> SentenceRules | None:
    """The sentence-mode rules, or None in phrase mode."""
    if mode != "sentence":
        return None
    if config.get("version") != 2:
        raise ConfigError("--mode sentence needs a version 2 config (configs/generate.v2.yaml)")
    spec = config["sentence"]
    try:
        return SentenceRules(int(spec["min_words"]), int(spec["max_words"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigError(f"sentence: {exc}") from exc


def prompt_path(config: dict[str, Any], mode: str, kind: str) -> str:
    prompts = config["drafter"]["prompts"]
    if config.get("version") == 2:
        prompts = prompts.get(mode) or {}
    elif mode != "phrase":
        raise ConfigError(f"--mode {mode} needs a version 2 config (configs/generate.v2.yaml)")
    if kind not in prompts:
        raise ConfigError(f"no prompt template for {kind} ({mode} mode)")
    return str(prompts[kind])


def new_run_id(now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    return f"{now:%Y-%m-%dT%H%MZ}-{secrets.token_hex(3)}"


def build_drafter(
    config: dict[str, Any],
    base: Path,
    kind: str,
    client: Any,
    cache_dir: Path | None = None,
    mode: str = "phrase",
) -> LlmDrafter:
    spec = config["drafter"]
    if spec.get("kind") != "llm":
        raise ConfigError(f"drafter kind {spec.get('kind')!r} is not supported (llm only)")
    template = (base / prompt_path(config, mode, kind)).read_text(encoding="utf-8")
    rules = sentence_rules(config, mode)
    prices = {
        m: Price(float(p["input"]), float(p["output"])) for m, p in spec["prices_per_mtok"].items()
    }
    cap = float(os.environ.get("GEN_MAX_COST_USD") or spec.get("max_cost_usd", 1.0))
    llm = CachedLlm(
        model=os.environ.get(spec.get("model_env", "LLM_MODEL"), ""),
        template_sha=hashlib.sha256(template.encode("utf-8")).hexdigest(),
        prices=prices,
        cache_dir=cache_dir or base / spec["cache_dir"],
        max_cost_usd=cap,
        max_tokens=int(spec.get("max_tokens", 4096)),
        cap_env="GEN_MAX_COST_USD",
        extract=all_text,
        client=client,
    )
    drafter = LlmDrafter(
        llm=llm,
        template=template,
        effort=spec.get("effort", "low"),
        words=(rules.min_words, rules.max_words) if rules else (2, 5),
    )
    drafter.system_id = spec.get("system_id", drafter.system_id)
    return drafter


def build_backtranslator(config: dict[str, Any], seed: int) -> BackTranslator | None:
    spec = config.get("backtranslation")
    if not spec:
        return None
    if spec.get("kind") != "nllb":
        raise ConfigError(f"back-translation kind {spec.get('kind')!r} is not supported")
    from tamka_ml.evals.systems.nllb import NllbSystem
    from tamka_ml.generate.backtranslate import NllbBackTranslator

    system = NllbSystem(
        model=spec["model"],
        revision=spec["revision"],
        seed=seed,
        batch_size=spec.get("batch_size", 16),
        num_beams=spec.get("num_beams", 4),
        max_new_tokens=spec.get("max_new_tokens", 64),
    )
    system.system_id = spec.get("system_id", system.system_id)
    return NllbBackTranslator(system, spec.get("langs", []))


def _print_outcome(o: Outcome) -> None:
    d = o.draft
    head = o.item["id"] if o.accepted and o.item and "id" in o.item else "rejected"
    print(f"[{head}] “{d.target}” = “{d.english}” (confidence {d.confidence})")
    if o.item:
        print(f"    options: {o.item['answer']['options']} correct={o.item['answer']['correct']}")
    for name, check in o.checks.items():
        detail = {k: v for k, v in check.items() if k != "passed"}
        mark = {True: "pass", None: "n/a "}.get(check.get("passed"), "FAIL")
        print(f"    {mark} {name} {detail if detail else ''}")
    for rejection in o.rejections:
        print(f"    - [{rejection.tag}] {rejection.message}")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m tamka_ml.generate", description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--lang", required=True)
    parser.add_argument("--lesson", required=True)
    parser.add_argument("--type", required=True, dest="type_")
    parser.add_argument("--lexemes", required=True, help="comma-separated lexeme ids")
    parser.add_argument("--n", type=int, default=5)
    parser.add_argument(
        "--mode",
        choices=MODES,
        default="phrase",
        help="phrase (M8-01) or sentence (M8-06: 2-5 words from verified entries; v2 config)",
    )
    parser.add_argument("--dry-run", action="store_true", help="print drafts; write nothing")
    parser.add_argument("--content", type=Path, help="content dir (default: from the config)")
    parser.add_argument("--records", type=Path, help="run record dir (default: from the config)")
    parser.add_argument("--run-id", help="default: <UTC time>-<6 hex>")
    parser.add_argument("--cache-dir", type=Path, help="LLM response cache (default: config)")
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    client: Any = None,
    backtranslator: BackTranslator | None = None,
) -> int:
    """`client` (Anthropic) and `backtranslator` are injectable for tests."""
    args = parse_args(argv)
    try:
        return _run(args, client=client, backtranslator=backtranslator)
    except (
        SpecError,
        ConfigError,
        ExportError,
        LlmConfigError,
        CostCapExceeded,
        DraftError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace, *, client: Any, backtranslator: BackTranslator | None) -> int:
    config_path: Path = args.config.resolve()
    config = load_config(config_path)
    base = config_path.parent
    content = (args.content or base / config["content_dir"]).resolve()
    records = (args.records or base / config["records_dir"]).resolve()
    spec = Spec(
        lang=args.lang,
        lesson_id=args.lesson,
        type=args.type_,
        lexeme_ids=tuple(x.strip() for x in args.lexemes.split(",") if x.strip()),
        n=args.n,
        mode=args.mode,
    )
    generate(
        spec,
        config_path=config_path,
        content=content,
        records=records,
        run_id=args.run_id or new_run_id(),
        dry_run=args.dry_run,
        client=client,
        backtranslator=backtranslator,
        cache_dir=args.cache_dir,
    )
    return 0


@dataclass
class Generation:
    """What one generation run did (for callers such as the unit builder, P4)."""

    run_id: str
    lesson_id: str
    accepted: int
    rejected: int
    cost: dict[str, Any]
    record: Path | None  # None on a dry run


def _this_run(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """This run's share of a (possibly shared) ledger; the cap is the ledger's."""
    usage = {k: v - before["usage"].get(k, 0) for k, v in after["usage"].items()}
    return {
        "cap_usd": after["cap_usd"],
        "spent_usd": round(after["spent_usd"] - before["spent_usd"], 6),
        "api_calls": after["api_calls"] - before["api_calls"],
        "cache_hits": after["cache_hits"] - before["cache_hits"],
        "usage": usage,
    }


def nllb_backtranslator(config: dict[str, Any], lang: str) -> BackTranslator | None:
    """The configured back-translator; refuses when it would be needed but NLLB isn't installed."""
    backtranslator = build_backtranslator(config, int(config["seed"]))
    if (
        backtranslator is not None
        and backtranslator.supports(lang)
        and importlib.util.find_spec("torch") is None
    ):
        raise ConfigError("back-translation needs NLLB: run `uv sync --extra nllb` first")
    return backtranslator


def generate(
    spec: Spec,
    *,
    config_path: Path,
    content: Path,
    records: Path,
    run_id: str,
    dry_run: bool,
    client: Any,
    backtranslator: BackTranslator | None,
    cache_dir: Path | None = None,
    ledger: Ledger | None = None,
) -> Generation:
    """One generation run for one lesson spec (the CLI's whole job). `ledger`: share one cost
    ledger (and so one cost cap) across several runs (the unit builder, P4)."""
    config = load_config(config_path)
    base = config_path.parent
    seed = int(config["seed"])
    rules = sentence_rules(config, spec.mode)
    tree = load_tree(content)
    check_spec(spec, tree, dict(config.get("refuse") or {}), int(config.get("max_n", 20)))
    retrieval = retrieve(
        spec,
        tree,
        examples=int(config["retrieval"].get("examples", 5)),
        max_glossary=int(config["retrieval"].get("max_glossary", 200)),
    )

    if backtranslator is None:
        backtranslator = nllb_backtranslator(config, spec.lang)

    out = records / f"{run_id}.jsonl"
    if out.exists() and not dry_run:
        raise ExportError(f"{out} exists: a run id is used once")
    drafter = build_drafter(config, base, spec.type, client, cache_dir, spec.mode)
    if ledger is not None:
        drafter.llm.ledger = ledger
    before = drafter.llm.cost()
    drafts, record = drafter.draft(spec, retrieval)

    thresholds = Thresholds(**{k: float(v) for k, v in config["checks"].items()})
    outcomes = run_checks(
        drafts,
        spec,
        retrieval,
        thresholds=thresholds,
        backtranslator=backtranslator,
        audio=bool((config.get("audio") or {}).get(spec.lang, False)),
        bt_unavailable_ok=frozenset(
            (config.get("backtranslation") or {}).get("unavailable_needs_lead", [])
        ),
        sentence=rules,
        seed=seed,
        run_id=run_id,
    )
    provenance_base: dict[str, Any] = {
        "source": "gen",
        "system_id": drafter.system_id,
        "model": drafter.llm.model,
    }
    if rules is not None:  # phrase-mode items look exactly like M8-01's (no `mode` key)
        provenance_base["mode"] = spec.mode
    if record.get("model") and record["model"] != drafter.llm.model:
        provenance_base["model_revision"] = record["model"]
    provenance_base |= {
        "prompt_template_sha256": drafter.template_sha,
        "retrieved_ids": retrieval.retrieved_ids,
        "seed": seed,
        "run_id": run_id,
    }
    items = finalize(
        outcomes,
        lesson_id=spec.lesson_id,
        run_id=run_id,
        provenance_base=provenance_base,
        taken=tree.item_ids(),
    )

    for o in outcomes:
        _print_outcome(o)
    cost = _this_run(before, drafter.llm.cost())
    print(
        f"\n{len(items)} of {len(outcomes)} drafts accepted for {spec.lesson_id} ({spec.type}, "
        f"{spec.mode} mode); "
        f"run {run_id}; ${cost['spent_usd']:.4f} spent of ${cost['cap_usd']:.2f} "
        f"({cost['api_calls']} API calls, {cost['cache_hits']} cache hits)"
    )
    result = Generation(run_id, spec.lesson_id, len(items), len(outcomes) - len(items), cost, None)
    if dry_run:
        print("dry run: nothing written")
        return result

    sha, dirty = git_state(base)
    run_meta = {
        "run_id": run_id,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": sha,
        "git_dirty": dirty,
        "config": str(config_path.name),
        "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "spec": {
            "lang": spec.lang,
            "lesson": spec.lesson_id,
            "type": spec.type,
            "lexemes": list(spec.lexeme_ids),
            "n": spec.n,
            "mode": spec.mode,
        },
        "sentence": vars(rules) if rules else None,
        "drafter": {
            "system_id": drafter.system_id,
            "model": drafter.llm.model,
            "response_model": record.get("model"),
            "prompt_template_sha256": drafter.template_sha,
            "stop_reason": record.get("stop_reason"),
            "cost": cost,
        },
        "backtranslation": backtranslator.describe() if backtranslator else None,
        "thresholds": vars(thresholds),
        "seed": seed,
        "retrieved_ids": retrieval.retrieved_ids,
        "accepted": len(items),
        "rejected": len(outcomes) - len(items),
    }
    if items:
        append_items(retrieval.path, spec.lesson_id, items)
        print(f"appended {len(items)} pending_review items to {retrieval.path}")
    write_records(out, run_meta, outcomes)
    print(f"run record: {out}")
    result.record = out
    return result
