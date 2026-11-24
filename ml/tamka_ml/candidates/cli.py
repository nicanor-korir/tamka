"""Candidate-word CLI (P3; docs/06-ML-AND-EVALS.md §4 → Candidate words).

    uv run python -m tamka_ml.candidates --lang sw --topic greetings [--max 30] [--dry-run] \
        [--max-cost 0.50] [--config configs/candidates.v1.yaml] [--content ../content] \
        [--records DIR] [--run-id ID] [--cache-dir DIR]

Needs `uv sync --extra llm` and ANTHROPIC_API_KEY. The model is `CANDIDATES_MODEL` (default
claude-haiku-5-5, from the config). Real runs happen in the `Candidates` workflow
(workflow_dispatch only). `--dry-run` prints the candidates and their filters and writes nothing
(no content/, no run record; the LLM response cache still fills).

Accepted words are appended to `content/lexicon/<lang>.jsonl` and, with the batch topic, to the
topic file `content/topics/<lang>.yaml` (docs/07 → Topics), so every word keeps a line there for
the owner to review and the unit builder's "every word has a topic" check holds. `--topic` must be
a topic of both this config and the unit outline (`units_config`).
Exit codes: 0 ran (even if every candidate was dropped), 2 refused or failed before writing.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from tamka_ml.candidates.propose import (
    Candidate,
    CandidatesError,
    Filters,
    append_lexicon,
    finalize,
    lexemes_of,
    parse_reply,
    prompt,
    run_filters,
    write_record,
)
from tamka_ml.evals.run import git_state
from tamka_ml.evals.systems.llm import (
    CHARS_PER_TOKEN_ESTIMATE,
    CachedLlm,
    CostCapExceeded,
    LlmConfigError,
    Price,
    all_text,
)
from tamka_ml.generate.cli import new_run_id
from tamka_ml.generate.content import SpecError, load_tree
from tamka_ml.units.outline import (
    OutlineError,
    read_topics,
    topic_file_lines,
    topics_path,
    write_topic_file,
)
from tamka_ml.units.outline import load_config as load_units_config

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "configs" / "candidates.v1.yaml"
COST_ENV = "CANDIDATES_MAX_COST_USD"


class ConfigError(ValueError):
    pass


class Refused(ValueError):
    """The request can't be run (language, topic, size); the CLI prints it and exits 2."""


def load_config(path: Path) -> dict[str, Any]:
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.get("version") != 1:
        raise ConfigError(f"{path}: expected a candidates config with version: 1")
    required = ("content_dir", "records_dir", "units_config", "max_per_batch", "languages")
    for key in (*required, "topics", "proposer"):
        if key not in config:
            raise ConfigError(f"{path}: missing {key}")
    return config


def check_request(config: dict[str, Any], lang: str, topic: str, n: int) -> None:
    refused: dict[str, str] = dict(config.get("refuse") or {})
    if lang in refused:
        raise Refused(f"--lang {lang} is refused: {refused[lang]}")
    if lang not in config["languages"]:
        raise Refused(f"--lang must be one of {sorted(config['languages'])}")
    if topic not in config["topics"]:
        raise Refused(f"--topic must be one of {list(config['topics'])}")
    limit = int(config["max_per_batch"])
    if not 1 <= n <= limit:
        raise Refused(f"--max must be between 1 and {limit}")


def build_llm(
    config: dict[str, Any],
    base: Path,
    template: str,
    *,
    max_cost: float | None,
    client: Any,
    cache_dir: Path | None,
) -> CachedLlm:
    spec = config["proposer"]
    if spec.get("kind") != "llm":
        raise ConfigError(f"proposer kind {spec.get('kind')!r} is not supported (llm only)")
    prices = {
        m: Price(float(p["input"]), float(p["output"])) for m, p in spec["prices_per_mtok"].items()
    }
    cap = max_cost
    if cap is None:
        cap = float(os.environ.get(COST_ENV) or spec.get("max_cost_usd", 0.5))
    return CachedLlm(
        model=os.environ.get(spec.get("model_env", "CANDIDATES_MODEL")) or spec["default_model"],
        template_sha=hashlib.sha256(template.encode("utf-8")).hexdigest(),
        prices=prices,
        cache_dir=cache_dir or base / spec["cache_dir"],
        max_cost_usd=cap,
        max_tokens=int(spec.get("max_tokens", 8000)),
        cap_env=COST_ENV,
        extract=all_text,
        client=client,
    )


def _print(c: Candidate) -> None:
    head = c.lexeme_id if c.accepted else "dropped"
    print(
        f"[{head}] “{c.text}” = “{c.gloss_en}” ({c.pos}, {c.register}, confidence {c.confidence})"
    )
    for r in c.rejections:
        print(f"    - [{r.tag}] {r.message}")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m tamka_ml.candidates", description=__doc__)
    parser.add_argument("--lang", required=True)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--max", type=int, default=30, dest="n", help="candidates (1 to 30)")
    parser.add_argument("--dry-run", action="store_true", help="print candidates; write nothing")
    parser.add_argument("--max-cost", type=float, help="cost cap in USD (default: the config)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--content", type=Path, help="content dir (default: from the config)")
    parser.add_argument("--records", type=Path, help="run record dir (default: from the config)")
    parser.add_argument("--run-id", help="default: <UTC time>-<6 hex>")
    parser.add_argument("--cache-dir", type=Path, help="LLM response cache (default: config)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, *, client: Any = None) -> int:
    """`client` (Anthropic) is injectable for tests."""
    args = parse_args(argv)
    try:
        return _run(args, client=client)
    except (
        Refused,
        ConfigError,
        SpecError,
        LlmConfigError,
        CostCapExceeded,
        CandidatesError,
        OutlineError,
        FileExistsError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace, *, client: Any) -> int:
    config_path: Path = args.config.resolve()
    config = load_config(config_path)
    base = config_path.parent
    lang, topic, n = args.lang, args.topic, args.n
    check_request(config, lang, topic, n)
    units = load_units_config(base / config["units_config"])
    if topic not in units.topics:
        raise Refused(f"--topic {topic} is not a topic of the unit outline ({units.path.name})")
    language = config["languages"][lang]
    content = (args.content or base / config["content_dir"]).resolve()
    records = (args.records or base / config["records_dir"]).resolve()
    topics_file = topics_path(units, content, lang)
    known_topics = read_topics(units, content, lang)  # a malformed topic file stops us here
    tree = load_tree(content)
    existing = lexemes_of(tree, lang)
    if not any(x.trust == "verified" for x in existing):
        raise Refused(f"{lang} has no verified words to ground the candidates in")

    run_id = args.run_id or new_run_id()
    out = records / f"{run_id}.jsonl"
    if out.exists() and not args.dry_run:
        raise FileExistsError(f"{out} exists: a run id is used once")

    filters = Filters(**{k: int(v) for k, v in (config.get("filters") or {}).items()})
    grounding = config.get("grounding") or {}
    template_path = base / config["proposer"]["prompt"]
    template = template_path.read_text(encoding="utf-8")
    text, shown = prompt(
        template,
        lang=lang,
        topic=topic,
        topic_hint=str(config["topics"][topic]),
        dialect_note=str(language.get("dialect_note", "")).strip(),
        n=n,
        tree=tree,
        filters=filters,
        max_examples=int(grounding.get("max_examples", 200)),
        max_excluded=int(grounding.get("max_excluded", 3000)),
    )
    max_prompt = int(config["proposer"].get("max_prompt_tokens", 90000))
    if len(text) // CHARS_PER_TOKEN_ESTIMATE > max_prompt:
        raise Refused(
            f"the prompt is ~{len(text) // CHARS_PER_TOKEN_ESTIMATE} tokens, over "
            f"max_prompt_tokens {max_prompt} (the price row only holds below it)"
        )
    llm = build_llm(
        config, base, template, max_cost=args.max_cost, client=client, cache_dir=args.cache_dir
    )
    spec = config["proposer"]
    record = llm.call(
        {
            "model": llm.model,
            "max_tokens": llm.max_tokens,
            "output_config": {"effort": spec.get("effort", "low")},
            "messages": [{"role": "user", "content": text}],
        }
    )
    if record["stop_reason"] == "refusal":
        raise CandidatesError("the model refused the request")
    if record["stop_reason"] == "max_tokens":
        raise CandidatesError("the reply was truncated (max_tokens); raise it in the config")
    candidates = parse_reply(record["text"])
    run_filters(candidates, lang=lang, existing=existing, limit=n, filters=filters)

    provenance_base: dict[str, Any] = {
        "system_id": spec.get("system_id", "llm-candidates"),
        "model": llm.model,
    }
    if record.get("model") and record["model"] != llm.model:
        provenance_base["model_revision"] = record["model"]
    provenance_base["prompt_template_sha256"] = llm.template_sha
    now = datetime.now(UTC)
    lines = finalize(
        candidates,
        lang=lang,
        dialect=str(language["dialect"]),
        topic=topic,
        run_id=run_id,
        taken=set(tree.lexemes),
        provenance_base=provenance_base,
        needs_lead=bool(language.get("needs_lead", False)),
        today=now.date(),
    )

    # Each new word's line in the topic file: the batch topic ("topic of the candidate batch").
    topic_lines = topic_file_lines(lines, known_topics, units, {}, lang)

    for c in candidates:
        _print(c)
    cost = llm.cost()
    print(
        f"\n{len(lines)} of {len(candidates)} candidates accepted for {lang} / {topic}; "
        f"run {run_id}; ${cost['spent_usd']:.4f} spent of ${cost['cap_usd']:.2f} "
        f"({cost['api_calls']} API calls, {cost['cache_hits']} cache hits)"
    )
    if args.dry_run:
        print(f"dry run: nothing written ({len(topic_lines)} lines would go to {topics_file})")
        return 0

    sha, dirty = git_state(base)
    run_meta = {
        "run_id": run_id,
        "created_at": now.isoformat(timespec="seconds"),
        "git_sha": sha,
        "git_dirty": dirty,
        "config": config_path.name,
        "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "lang": lang,
        "topic": topic,
        "max": n,
        "proposer": {
            **provenance_base,
            "response_model": record.get("model"),
            "prompt": str(template_path.relative_to(base)),
            "effort": spec.get("effort", "low"),
            "max_tokens": llm.max_tokens,
            "stop_reason": record.get("stop_reason"),
            "usage": record.get("usage"),
            "cost": cost,
        },
        "prompt_shows": shown,
        "filters": vars(filters),
        "needs_lead": bool(language.get("needs_lead", False)),
        "proposed": len(candidates),
        "accepted": len(lines),
        "rejected": len(candidates) - len(lines),
    }
    if lines:
        path = content / "lexicon" / f"{lang}.jsonl"
        append_lexicon(path, lines)
        print(f"appended {len(lines)} pending_review words to {path}")
        added = write_topic_file(topics_file, lang, units, topic_lines)
        print(f"added {added} lines (topic {topic}) to {topics_file}")
    write_record(out, run_meta, candidates)
    print(f"run record: {out}")
    return 0
