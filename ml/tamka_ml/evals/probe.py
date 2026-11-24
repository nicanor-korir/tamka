"""Word-knowledge probe (P6; docs/06 → Word-knowledge probe).

    uv run python -m tamka_ml.evals.probe [--lang sw,kln-nandi] [--dry-run] [--max-cost 0.50] \
        [--config configs/probe.v1.yaml] [--content DIR] [--out DIR] [--labels DIR] \
        [--run-id ID] [--cache-dir DIR]

Does the model know the words Tamka teaches? For each **verified** lexeme of each language, one
request asks what the word means in English; the gloss is never shown. The answer is scored
against the verified gloss by deterministic rules (`probe_score`, no LLM judge): correct,
partial, wrong or abstained (the prompt invites "I don't know"). Each word's raw answer, verdict
and the rule behind it are stored.

- Its own module and run id (`probe-<UTC time>-<6 hex>`): never part of a drafting run.
- Model: `PROBE_MODEL`, default claude-haiku-5-5 (the candidates model). Through `CachedLlm`: the
  per-run cost cap ($0.50, `--max-cost` or `PROBE_MAX_COST_USD`; the worst case of each next call
  is checked first), the shared disk cache (a re-run is free), never on pull_request.
- `--dry-run` makes no API call: it lists the words and estimates the cost, and writes nothing.
- Writes `evals/results/<run_id>.json` (`kind: "word-probe"`, imported with the eval runs by
  `tamka.evals.load`) and a `.md` summary. Records are immutable.
- The record also carries the P3 candidate runs (`ml/generated/candidates/*.jsonl`: language,
  topic, model, how many words the model proposed), so /quality can show where the model
  abstains from proposing words at all.
- Owner labels (`--labels`, `ml/generated/labels/probe/*.jsonl`): `{"lexeme_id", "answer",
  "verdict"}` (+ `source`, `date`, `note`) overrule the automatic verdict for that exact answer in
  the next run (re-scoring from the cache is free); the record keeps both.

Exit codes: 0 ran, 2 refused or failed before writing (nothing is written; the cache keeps the
answers already paid for).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from tamka_ml.evals.probe_score import Score, Verdict, first_line, score, settings
from tamka_ml.evals.run import git_state
from tamka_ml.evals.systems.llm import (
    CHARS_PER_TOKEN_ESTIMATE,
    LANG_NAMES,
    CachedLlm,
    CostCapExceeded,
    LlmConfigError,
    Price,
    all_text,
)
from tamka_ml.generate.cli import new_run_id
from tamka_ml.generate.content import Lexeme, SpecError, load_tree

KIND = "word-probe"
VERSION = 1
DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "configs" / "probe.v1.yaml"
COST_ENV = "PROBE_MAX_COST_USD"
RAW_MAX_CHARS = 500  # the stored raw reply is cut here (the answer is its first line)


class ConfigError(ValueError):
    pass


class Refused(ValueError):
    pass


def load_config(path: Path) -> dict[str, Any]:
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.get("version") != 1:
        raise ConfigError(f"{path}: expected a probe config with version: 1")
    for key in ("content_dir", "results_dir", "languages", "prompt", "prices_per_mtok"):
        if key not in config:
            raise ConfigError(f"{path}: missing {key}")
    return config


def prompt(template: str, lexeme: Lexeme) -> str:
    """The question for one word. Only the language name and the word: never the gloss."""
    return template.format(lang_name=LANG_NAMES.get(lexeme.lang, lexeme.lang), text=lexeme.text)


def words(tree: Any, langs: Sequence[str]) -> list[Lexeme]:
    """Every verified lexeme of the languages, in language order then by id."""
    return [x for lang in langs for x in tree.verified(lang)]


def _key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def load_labels(path: Path | None) -> dict[tuple[str, str], dict[str, Any]]:
    """{(lexeme id, answer): label} from every *.jsonl under `path` (missing dir: none)."""
    labels: dict[tuple[str, str], dict[str, Any]] = {}
    if path is None or not path.is_dir():
        return labels
    verdicts = {v.value for v in Verdict}
    for file in sorted(path.glob("*.jsonl")):
        for n, raw in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
            if not raw.strip():
                continue
            where = f"{file.name}:{n}"
            try:
                row = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ConfigError(f"{where}: invalid JSON ({exc.msg})") from exc
            if not isinstance(row, dict) or not {"lexeme_id", "answer", "verdict"} <= set(row):
                raise ConfigError(f"{where}: a label needs lexeme_id, answer and verdict")
            if row["verdict"] not in verdicts:
                raise ConfigError(f"{where}: verdict must be one of {sorted(verdicts)}")
            key = (str(row["lexeme_id"]), _key(str(row["answer"])))
            if key in labels and labels[key]["verdict"] != row["verdict"]:
                raise ConfigError(f"{where}: two different labels for {key[0]} / {key[1]!r}")
            labels[key] = row
    return labels


@dataclass
class Answer:
    lexeme: Lexeme
    raw: str
    answer: str
    stop_reason: str | None
    response_model: str | None
    score: Score
    label: dict[str, Any] | None = None

    @property
    def verdict(self) -> str:
        return str(self.label["verdict"]) if self.label else self.score.verdict.value

    def as_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "lexeme_id": self.lexeme.id,
            "lang": self.lexeme.lang,
            "text": self.lexeme.text,
            "gloss_en": self.lexeme.gloss_en,
            "answer": self.answer,
            "raw": self.raw[:RAW_MAX_CHARS],
            "stop_reason": self.stop_reason,
            "verdict": self.verdict,
            "verdict_source": "label" if self.label else "auto",
            "auto": self.score.as_dict(),
        }
        if self.label:
            row["label"] = {
                k: self.label[k] for k in ("verdict", "source", "date", "note") if k in self.label
            }
        return row


def ask(
    llm: CachedLlm,
    template: str,
    lexemes: Sequence[Lexeme],
    *,
    effort: str,
    labels: dict[tuple[str, str], dict[str, Any]],
) -> list[Answer]:
    answers: list[Answer] = []
    for lexeme in lexemes:
        record = llm.call(
            {
                "model": llm.model,
                "max_tokens": llm.max_tokens,
                "output_config": {"effort": effort},
                "messages": [{"role": "user", "content": prompt(template, lexeme)}],
            }
        )
        raw = str(record.get("text") or "")
        answer = first_line(raw)
        stop = record.get("stop_reason")
        answers.append(
            Answer(
                lexeme=lexeme,
                raw=raw,
                answer=answer,
                stop_reason=stop,
                response_model=record.get("model"),
                score=score(answer, lexeme.gloss_en, stop_reason=stop),
                label=labels.get((lexeme.id, _key(answer))),
            )
        )
    return answers


def summarise(answers: Sequence[Answer], langs: Sequence[str]) -> dict[str, dict[str, int]]:
    """Counts per language. The API derives the rates and intervals from these."""
    out: dict[str, dict[str, int]] = {}
    for lang in langs:
        mine = [a for a in answers if a.lexeme.lang == lang]
        verdicts = Counter(a.verdict for a in mine)
        out[lang] = {
            "n": len(mine),
            **{v.value: verdicts.get(v.value, 0) for v in Verdict},
            "refusals": sum(a.score.rule == "refusal" for a in mine),
            "truncated": sum(a.score.rule == "truncated" for a in mine),
            "labelled": sum(a.label is not None for a in mine),
        }
    return out


def candidate_runs(records_dir: Path) -> list[dict[str, Any]]:
    """The `run` line of every P3 candidate run record: how many words the model proposed per
    language and topic (0 proposed = the model abstained from the whole topic)."""
    runs: list[dict[str, Any]] = []
    if not records_dir.is_dir():
        return runs
    for path in sorted(records_dir.glob("*.jsonl")):
        first = path.read_text(encoding="utf-8").split("\n", 1)[0]
        if not first.strip():
            continue
        meta = json.loads(first)
        proposer = meta.get("proposer") or {}
        runs.append(
            {
                "run_id": meta["run_id"],
                "created_at": meta.get("created_at"),
                "lang": meta["lang"],
                "topic": meta["topic"],
                "model": proposer.get("model"),
                "max": meta.get("max"),
                "proposed": meta["proposed"],
                "accepted": meta["accepted"],
            }
        )
    return sorted(runs, key=lambda r: (str(r["created_at"]), r["run_id"]))


def estimate(
    template: str, lexemes: Sequence[Lexeme], price: Price, *, est_output: int, max_tokens: int
) -> dict[str, float]:
    """Dry-run cost: expected (~4 characters per token, `est_output` tokens out) and worst case
    (the cap's own check: 2 characters per token, `max_tokens` out), in USD."""
    chars = [len(prompt(template, x)) for x in lexemes]
    expected = sum(
        price.cost({"input_tokens": c // 4 + 10, "output_tokens": est_output}) for c in chars
    )
    worst = sum(
        price.cost(
            {"input_tokens": c // CHARS_PER_TOKEN_ESTIMATE + 50, "output_tokens": max_tokens}
        )
        for c in chars
    )
    return {"expected_usd": round(expected, 4), "worst_usd": round(worst, 4)}


def markdown(record: dict[str, Any]) -> str:
    lines = [
        f"# Word-knowledge probe {record['run_id']}",
        "",
        f"- model `{record['model']}`, prompt `{record['prompt']['sha256'][:12]}`, "
        f"scorer `{record['scorer']['version']}`",
        f"- git `{record['git_sha'][:12]}`{' (dirty tree)' if record['git_dirty'] else ''}",
        f"- cost ${record['cost']['spent_usd']:.4f} of the ${record['cost']['cap_usd']:.2f} cap "
        f"({record['cost']['api_calls']} API calls, {record['cost']['cache_hits']} cache hits)",
        "",
        "| Language | n | Correct | Partial | Wrong | Abstained |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for lang, s in record["summary"].items():
        lines.append(
            f"| {lang} | {s['n']} | {s['correct']} | {s['partial']} | {s['wrong']} | "
            f"{s['abstained']} |"
        )
    lines += [
        "",
        "| Word | Verified gloss | Answer | Verdict | Why |",
        "| --- | --- | --- | --- | --- |",
    ]
    for w in record["words"]:
        why = w["auto"]["explanation"] if w["verdict_source"] == "auto" else "owner label"
        lines.append(
            f"| {w['text']} ({w['lang']}) | {w['gloss_en']} | {w['answer'] or '—'} | "
            f"{w['verdict']} | {why} |"
        )
    if record["candidate_runs"]:
        lines += ["", "## Candidate-word runs (P3)", ""]
        lines += [
            f"- {r['lang']} / {r['topic']}: {r['proposed']} proposed by {r['model']} "
            f"(run {r['run_id']})"
            for r in record["candidate_runs"]
        ]
    return "\n".join(lines) + "\n"


def write_record(record: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{record['run_id']}.json"
    if json_path.exists():
        raise FileExistsError(f"{json_path} exists; probe records are immutable")
    json_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path = out_dir / f"{record['run_id']}.md"
    md_path.write_text(markdown(record), encoding="utf-8")
    return json_path, md_path


def build_llm(
    config: dict[str, Any],
    base: Path,
    template: str,
    *,
    max_cost: float | None,
    cache_dir: Path | None,
    client: Any,
) -> CachedLlm:
    prices = {
        m: Price(float(p["input"]), float(p["output"]))
        for m, p in config["prices_per_mtok"].items()
    }
    cap = max_cost
    if cap is None:
        cap = float(os.environ.get(COST_ENV) or config.get("max_cost_usd", 0.5))
    model = os.environ.get(config.get("model_env", "PROBE_MODEL")) or config["default_model"]
    return CachedLlm(
        model=model,
        template_sha=hashlib.sha256(template.encode("utf-8")).hexdigest(),
        prices=prices,
        cache_dir=cache_dir or base / config.get("cache_dir", "../.cache/llm"),
        max_cost_usd=cap,
        max_tokens=int(config.get("max_tokens", 1024)),
        cap_env=COST_ENV,
        extract=all_text,
        client=client,
    )


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m tamka_ml.evals.probe", description=__doc__)
    parser.add_argument("--lang", help="comma-separated languages (default: the config's)")
    parser.add_argument("--dry-run", action="store_true", help="no API call; write nothing")
    parser.add_argument("--max-cost", type=float, help="cost cap in USD (default: the config)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--content", type=Path, help="content dir (default: from the config)")
    parser.add_argument("--out", type=Path, help="results dir (default: from the config)")
    parser.add_argument("--labels", type=Path, help="owner label dir (default: from the config)")
    parser.add_argument("--candidates", type=Path, help="P3 run records (default: config)")
    parser.add_argument("--run-id", help="default: probe-<UTC time>-<6 hex>")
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
        FileExistsError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace, *, client: Any) -> int:
    config_path: Path = args.config.resolve()
    config = load_config(config_path)
    base = config_path.parent
    allowed = [str(x) for x in config["languages"]]
    langs = [x for x in (args.lang or "").split(",") if x] or allowed
    unknown = [x for x in langs if x not in allowed]
    if unknown:
        raise Refused(f"--lang must be among {allowed} (got {', '.join(unknown)})")
    content = (args.content or base / config["content_dir"]).resolve()
    out = (args.out or base / config["results_dir"]).resolve()
    labels_dir = args.labels or (base / config["labels_dir"] if config.get("labels_dir") else None)
    candidates_dir = args.candidates or base / config.get(
        "candidates_dir", "../generated/candidates"
    )
    tree = load_tree(content)
    lexemes = words(tree, langs)
    if not lexemes:
        raise Refused(f"no verified words in {', '.join(langs)}")
    run_id = args.run_id or f"probe-{new_run_id()}"
    if not run_id.startswith("probe-"):
        raise Refused("a probe run id starts with 'probe-' (it is never a drafting run)")
    if (out / f"{run_id}.json").exists() and not args.dry_run:
        raise FileExistsError(f"{out / run_id}.json exists: a run id is used once")

    template_path = base / config["prompt"]
    template = template_path.read_text(encoding="utf-8")
    llm = build_llm(
        config, base, template, max_cost=args.max_cost, cache_dir=args.cache_dir, client=client
    )
    counts = Counter(x.lang for x in lexemes)
    print(
        f"probe {run_id}: {len(lexemes)} verified words "
        f"({', '.join(f'{lang} {counts[lang]}' for lang in langs)}), model {llm.model}"
    )
    if args.dry_run:
        cost = estimate(
            template,
            lexemes,
            llm.price,
            est_output=int(config.get("est_output_tokens", 200)),
            max_tokens=llm.max_tokens,
        )
        for x in lexemes:
            print(f"  {x.lang} {x.id}: “{x.text}”")
        print(
            f"dry run: {len(lexemes)} requests, about ${cost['expected_usd']:.4f} "
            f"(worst case ${cost['worst_usd']:.4f}) of the ${llm.ledger.cap_usd:.2f} cap; "
            "no API call made, nothing written"
        )
        return 0

    labels = load_labels(Path(labels_dir) if labels_dir else None)
    answers = ask(llm, template, lexemes, effort=str(config.get("effort", "low")), labels=labels)
    now = datetime.now(UTC)
    sha, dirty = git_state(base)
    record: dict[str, Any] = {
        "kind": KIND,
        "version": VERSION,
        "run_id": run_id,
        "created_at": now.isoformat(timespec="seconds"),
        "git_sha": sha,
        "git_dirty": dirty,
        "config": {
            "path": config_path.name,
            "sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        },
        "model": llm.model,
        "response_models": sorted({a.response_model for a in answers if a.response_model}),
        "prompt": {
            "path": str(template_path.relative_to(base)),
            "sha256": llm.template_sha,
        },
        "request": {"effort": config.get("effort", "low"), "max_tokens": llm.max_tokens},
        "cost": llm.cost(),
        "scorer": settings(),
        "langs": langs,
        "summary": summarise(answers, langs),
        "words": [a.as_dict() for a in answers],
        "candidate_runs": candidate_runs(Path(candidates_dir)),
    }
    json_path, _ = write_record(record, out)
    print(markdown(record))
    print(f"wrote {json_path} and {json_path.with_suffix('.md').name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
