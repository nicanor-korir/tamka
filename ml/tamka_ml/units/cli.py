"""Unit builder CLI (P4; docs/06-ML-AND-EVALS.md §4 → Unit builder).

    uv run python -m tamka_ml.units plan --lang sw [--units 1-10] \\
        [--audio-from URL | --audio-ids FILE]
    uv run python -m tamka_ml.units topics --lang sw [--dry-run]
    uv run python -m tamka_ml.units verify --lang kln-nandi [--dry-run]
    uv run python -m tamka_ml.units build --lang sw [--units 1-10] \\
        [--sentences | --no-sentences] [--dry-run] [--max-cost 0.50] \\
        [--audio-from URL | --audio-ids FILE] [--run-id ID]

- `plan` writes nothing: the outline with words per unit, unassigned words, the items `build`
  would make and the estimated cost of the sentence drafts.
- `topics` pre-fills `content/topics/<lang>.yaml` (suggestions for the owner to review).
- `verify` applies the owner verification file `content/verify/<lang>-words.yaml` to the lexicon
  and writes the studio script `<lang>/20-verify-words.tsv` (`verify.py`; docs/07).
- `build` appends template lessons to `content/<lang>/unit-NN-<topic>.json` (no LLM call), then,
  with `--sentences`, asks the M8-06 generator for sentence drafts per lesson (Anthropic API,
  `LLM_MODEL`, one cost cap for the whole build). `--dry-run` builds in a scratch copy of the
  content and writes nothing (sentence drafts still call the LLM, as the generator's dry run
  does). Run record: `ml/generated/units/<run_id>.json`.

Audio (for listen_type items and `audio` flags): `--audio-from <API base URL>` reads the public
`GET /v1/lexicon` (verified words with a servable clip, e.g. `https://<staging host>/api`), or
`--audio-ids FILE` (one word id per line). Without either, no listen_type item is made.
Exit codes: 0 ran, 2 refused or failed before writing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tamka_ml.evals.run import git_state
from tamka_ml.evals.systems.llm import (
    CHARS_PER_TOKEN_ESTIMATE,
    CostCapExceeded,
    Ledger,
    LlmConfigError,
    Price,
    refuse_on_pull_request,
)
from tamka_ml.generate import cli as gen
from tamka_ml.generate.checks import BackTranslator
from tamka_ml.generate.content import Lexeme as GenLexeme
from tamka_ml.generate.content import Spec, SpecError, lexeme_lines
from tamka_ml.generate.drafting import DraftError
from tamka_ml.generate.export import ExportError, run_short
from tamka_ml.units.outline import (
    Config,
    OutlineError,
    lexicon_rows,
    load_config,
    read_topics,
    topic_file_lines,
    topics_path,
    write_topic_file,
)
from tamka_ml.units.planner import (
    Plan,
    UnitPlan,
    is_generated,
    make_plan,
    taught_units,
    unit_files,
    write_plan,
)
from tamka_ml.units.verify import (
    STUDIO_FILE,
    apply_entries,
    read_verify,
    studio_script,
    used_by_items,
    verify_path,
    write_lexicon,
)

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "configs" / "units.v1.yaml"
COST_ENV = "UNITS_MAX_COST_USD"
Fetch = Callable[[str], dict[str, Any]]


class Refused(ValueError):
    pass


# ───────────── arguments ─────────────


def parse_units(spec: str | None) -> set[int] | None:
    """ "1-10", "3", "1,3,5-7" → unit numbers; None/"" → all."""
    if not spec:
        return None
    out: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        lo, _, hi = part.partition("-")
        try:
            a, b = int(lo), int(hi or lo)
        except ValueError as exc:
            raise Refused(f"--units: {spec!r} is not like 1-10 or 1,3,5-7") from exc
        if not 1 <= a <= b <= 99:
            raise Refused(f"--units: {part!r} is out of range")
        out.update(range(a, b + 1))
    return out


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m tamka_ml.units", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--lang", required=True)
        p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
        p.add_argument("--content", type=Path, help="content dir (default: from the config)")

    def building(p: argparse.ArgumentParser) -> None:
        p.add_argument("--units", help="unit numbers, e.g. 1-10 or 3,5 (default: all)")
        p.add_argument("--sentences", action=argparse.BooleanOptionalAction, default=False)
        p.add_argument("--max-cost", type=float, help="USD cap for all LLM calls of the build")
        audio = p.add_mutually_exclusive_group()
        audio.add_argument("--audio-from", help="API base URL whose /v1/lexicon lists the clips")
        audio.add_argument("--audio-ids", type=Path, help="file of word ids that have a clip")

    plan = sub.add_parser("plan", help="print what build would do; writes nothing")
    common(plan)
    building(plan)

    topics = sub.add_parser("topics", help="pre-fill content/topics/<lang>.yaml (suggestions)")
    common(topics)
    topics.add_argument("--dry-run", action="store_true", help="print the new lines only")

    verify = sub.add_parser("verify", help="apply content/verify/<lang>-words.yaml (owner)")
    common(verify)
    verify.add_argument("--dry-run", action="store_true", help="print the changes only")
    verify.add_argument("--date", help="decision date (default: today, UTC)")
    verify.add_argument("--studio-scripts", type=Path, help="default: from the config")

    build = sub.add_parser("build", help="write template lessons (+ sentence drafts)")
    common(build)
    building(build)
    build.add_argument("--dry-run", action="store_true", help="build in a scratch copy")
    build.add_argument("--run-id", help="default: <UTC time>-<6 hex>")
    build.add_argument("--records", type=Path, help="run record dir (default: from the config)")
    build.add_argument("--cache-dir", type=Path, help="LLM response cache (default: generator's)")
    build.add_argument(
        "--auto-verify-templates",
        action="store_true",
        help="write template items as verified (OWNER DECISION PENDING: off; docs/07)",
    )
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    client: Any = None,
    backtranslator: BackTranslator | None = None,
    fetch: Fetch | None = None,
) -> int:
    """`client` (Anthropic), `backtranslator` and `fetch` (HTTP GET → JSON) are injectable."""
    args = parse_args(argv)
    try:
        config = load_config(args.config)
        if args.lang not in config.slots:
            raise Refused(f"--lang must be one of {sorted(config.slots)}")
        content = (args.content or config.path_of("content_dir")).resolve()
        if args.command == "topics":
            return topics(args, config, content)
        if args.command == "verify":
            return verify_cmd(args, config, content)
        audio = load_audio(args, fetch)
        if args.command == "plan":
            return plan_cmd(args, config, content, audio)
        return build_cmd(args, config, content, audio, client=client, backtranslator=backtranslator)
    except (
        Refused,
        OutlineError,
        SpecError,
        gen.ConfigError,
        ExportError,
        LlmConfigError,
        DraftError,
        FileExistsError,
        OSError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


# ───────────── audio ─────────────


def http_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": "tamka-units/1"})
    with urllib.request.urlopen(request, timeout=30) as response:
        data: dict[str, Any] = json.loads(response.read().decode("utf-8"))
        return data


def audio_from_api(base: str, lang: str, fetch: Fetch) -> set[str]:
    """Verified words of `lang` that `GET /v1/lexicon` lists with a clip (native, or synthetic a
    reviewer approved: the only clips the API serves)."""
    if not base.startswith(("https://", "http://")):
        raise Refused("--audio-from must be an http(s) URL such as https://<host>/api")
    ids: set[str] = set()
    cursor: str | None = None
    for _ in range(1000):  # 100 per page; a guard against a cursor that never ends
        query = {"lang": lang, "limit": "100", **({"cursor": cursor} if cursor else {})}
        page = fetch(f"{base.rstrip('/')}/v1/lexicon?{urllib.parse.urlencode(query)}")
        for entry in page.get("items", []):
            if entry.get("lang") == lang and entry.get("audio_url"):
                ids.add(str(entry["id"]))
        cursor = page.get("next_cursor")
        if not cursor:
            return ids
    raise Refused("--audio-from: the lexicon kept paging; giving up")


def audio_from_file(path: Path) -> set[str]:
    """One word id per line (# comments allowed), or a JSON list of ids, or a saved
    /v1/lexicon page ({"items": [...]}: entries with an audio_url)."""
    text = path.read_text(encoding="utf-8")
    if text.lstrip().startswith(("[", "{")):
        data = json.loads(text)
        if isinstance(data, list):
            return {str(x) for x in data}
        return {str(e["id"]) for e in data.get("items", []) if e.get("audio_url")}
    return {
        line.split("#", 1)[0].strip() for line in text.splitlines() if line.split("#", 1)[0].strip()
    }


def load_audio(args: argparse.Namespace, fetch: Fetch | None) -> set[str] | None:
    if getattr(args, "audio_ids", None):
        return audio_from_file(args.audio_ids)
    if getattr(args, "audio_from", None):
        return audio_from_api(args.audio_from, args.lang, fetch or http_json)
    return None


# ───────────── topics ─────────────


def topics(args: argparse.Namespace, config: Config, content: Path) -> int:
    rows = lexicon_rows(content, args.lang)
    existing = read_topics(config, content, args.lang)
    slots = {s.unit_id: s.topic.name for s in config.slots[args.lang]}
    taught = {
        wid: slots[uid]
        for wid, uid in taught_units(unit_files(content, args.lang)).items()
        if uid in slots
    }
    lines = topic_file_lines(rows, existing, config, taught, args.lang)
    path = topics_path(config, content, args.lang)
    for line in lines:
        print(line)
    if args.dry_run:
        print(f"dry run: {len(lines)} new entries for {path}; nothing written")
        return 0
    n = write_topic_file(path, args.lang, config, lines)
    print(f"{n} new entries in {path}" if n else f"{path}: every word already has an entry")
    return 0


# ───────────── owner verification file ─────────────


def verify_cmd(args: argparse.Namespace, config: Config, content: Path) -> int:
    lang = args.lang
    path = verify_path(config, content, lang)
    if not path.is_file():
        print(f"{path}: no owner verification file for {lang}; nothing to do")
        return 0
    entries = read_verify(config, content, lang)
    rows = lexicon_rows(content, lang)
    used = used_by_items([unit for _, unit in unit_files(content, lang).values()])
    via = f"{content.name}/{path.relative_to(content).as_posix()}"
    date = args.date or datetime.now(UTC).date().isoformat()
    report = apply_entries(entries, rows, lang=lang, used=used, date=date, via=via)
    verb = "would " if args.dry_run else ""
    corrected = set(report.corrected)
    for wid in report.verified:
        print(f"  {verb}verify {wid}" + (" (corrected)" if wid in corrected else ""))
    for wid in report.rejected:
        print(f"  {verb}reject {wid}")
    for wid, why in report.skipped:
        print(f"  ! skipped {wid}: {why}")
    for note in report.notes:
        print(f"  note: {note}")
    studio_dir = (args.studio_scripts or config.path_of("studio_scripts_dir")).resolve()
    studio = studio_dir / lang / STUDIO_FILE
    tsv, lines = studio_script(entries, rows, lang, via)
    if not args.dry_run:
        if report.changed:
            write_lexicon(content / "lexicon" / f"{lang}.jsonl", rows,
                          {*report.verified, *report.rejected})  # fmt: skip
        if not studio.is_file() or studio.read_text(encoding="utf-8") != tsv:
            studio.parent.mkdir(parents=True, exist_ok=True)
            studio.write_text(tsv, encoding="utf-8")
    print(f"studio script: {lines} lines → {studio}" + (" (dry run)" if args.dry_run else ""))
    print(f"verify {lang}: {report.summary()}" + ("; dry run, nothing written" if args.dry_run
                                                 else ""))  # fmt: skip
    return 0


# ───────────── sentences ─────────────


@dataclass
class SentenceCall:
    unit_id: str
    lesson_id: str
    type: str
    targets: list[str]  # lesson words first, then the rest of the unit's words


@dataclass
class SentencePlan:
    calls: list[SentenceCall] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (unit id, why)


def sentence_calls(plan: Plan, config: Config, content: Path) -> SentencePlan:
    """One call per lesson that teaches verified words, in units with at least `min_unit_words`
    verified words, unless the lesson already has sentence drafts (any trust)."""
    spec = config.sentences()
    low = int(spec.get("min_unit_words", 6))
    types = [str(t) for t in spec.get("types", ["choose_meaning", "choose_target"])]
    files = unit_files(content, plan.lang)
    out = SentencePlan()
    for unit in plan.units:
        words = [w.id for w in unit.words]
        if len(words) < low:
            out.skipped.append((unit.slot.unit_id, f"{len(words)} verified words (< {low})"))
            continue
        verified = set(words)
        found = files.get(unit.slot.unit_id)
        existing: list[dict[str, Any]] = found[1]["lessons"] if found else []
        new = [les.as_json(0) for les in unit.lessons]
        for lesson in [*existing, *new]:
            items = lesson["items"]
            if any(
                is_generated(i) and (i.get("provenance") or {}).get("mode") == "sentence"
                for i in items
            ):
                continue
            taught = [
                lid
                for i in items
                if not is_generated(i) and i["type"] in ("choose_meaning", "choose_target")
                for lid in i["lexemes"]
                if lid in verified
            ]
            taught = list(dict.fromkeys(taught))
            if not taught:
                continue
            kind = types[(int(lesson["position"]) - 1) % len(types)]
            targets = taught + [w for w in words if w not in taught]
            out.calls.append(SentenceCall(unit.slot.unit_id, lesson["id"], kind, targets))
    return out


def gen_config_path(config: Config) -> Path:
    return (config.base / str(config.sentences().get("config", "generate.v2.yaml"))).resolve()


def estimate(
    calls: list[SentenceCall], config: Config, content: Path, lang: str
) -> tuple[str, float, float]:
    """(model, estimated USD, worst case USD) for the sentence calls, from prompt length (chars
    / CHARS_PER_TOKEN_ESTIMATE, as the cost cap does) and `est_output_tokens`."""
    gcfg = gen.load_config(gen_config_path(config))
    spec = config.sentences()
    drafter = gcfg["drafter"]
    model = os.environ.get(drafter.get("model_env", "LLM_MODEL")) or str(spec["estimate_model"])
    if not calls:
        return model, 0.0, 0.0
    prices = {
        m: Price(float(p["input"]), float(p["output"]))
        for m, p in drafter["prices_per_mtok"].items()
    }
    if model not in prices:
        raise LlmConfigError(f"no price for {model}; add it to prices_per_mtok first")
    price = prices[model]
    rows = {r["id"]: r for r in lexicon_rows(content, lang) if r.get("trust") == "verified"}
    max_glossary = int(gcfg["retrieval"].get("max_glossary", 200))
    examples = int(gcfg["retrieval"].get("examples", 5))
    est = worst = 0.0
    for call in calls:
        kind_prompts = drafter["prompts"]["sentence"]
        template = (gen_config_path(config).parent / kind_prompts[call.type]).read_text("utf-8")
        glossary_ids = call.targets + [i for i in rows if i not in call.targets]
        glossary = [
            GenLexeme(i, lang, rows[i]["text"], rows[i]["gloss_en"], "verified")
            for i in glossary_ids[: max(max_glossary, len(call.targets))]
            if i in rows
        ]
        chars = len(template) + 2 * len(lexeme_lines(glossary)) + 300 * examples
        tokens_in = chars // CHARS_PER_TOKEN_ESTIMATE + 50
        out_tokens = int(spec.get("est_output_tokens", 1500))
        est += price.cost({"input_tokens": tokens_in, "output_tokens": out_tokens})
        worst += price.cost(
            {"input_tokens": tokens_in, "output_tokens": int(drafter.get("max_tokens", 4096))}
        )
    return model, est, worst


# ───────────── plan ─────────────


def _ids(words: list[Any]) -> str:
    return ", ".join(w.id for w in words)


def print_plan(
    plan: Plan, sentences: SentencePlan, cost: tuple[str, float, float], cap: float
) -> None:
    audio = "known" if plan.audio_known else "unknown (no listen_type items; pass --audio-from)"
    print(f"Unit plan for {plan.lang}: {plan.verified} verified words; audio {audio}")
    print(
        f"{'unit':<14}{'topic':<14}{'file':<10}{'words':>6}{'new':>5}{'wait':>5}"
        f"{'pending':>8}{'lessons':>8}{'items':>6}{'listen':>7}{'sent.':>6}"
    )
    calls_by_unit: dict[str, int] = {}
    for call in sentences.calls:
        calls_by_unit[call.unit_id] = calls_by_unit.get(call.unit_id, 0) + 1
    for u in plan.units:
        listen = sum(1 for les in u.lessons for i in les.items if i["type"] == "listen_type")
        print(
            f"{u.slot.unit_id:<14}{u.slot.topic.name:<14}{'existing' if u.exists else 'new':<10}"
            f"{len(u.words):>6}{len(u.new):>5}{len(u.waiting):>5}{u.pending_assigned:>8}"
            f"{len(u.lessons):>8}{u.new_items:>6}{listen:>7}"
            f"{calls_by_unit.get(u.slot.unit_id, 0):>6}"
        )
    print(
        "(words: verified words the unit teaches after the build; new: placed in new lessons; "
        "wait: verified, too few for a lesson; pending: unverified words with this topic; "
        "sent.: sentence-draft calls)"
    )
    for u in plan.units:
        for les in u.lessons:
            kinds: dict[str, int] = {}
            for i in les.items:
                kinds[i["type"]] = kinds.get(i["type"], 0) + 1
            detail = ", ".join(f"{n} {k}" for k, n in kinds.items())
            print(f"  + {les.id} “{les.title}” ({_ids(les.words)}): {detail}")
        if u.waiting:
            print(f"  … {u.slot.unit_id} waits for one more verified word: {_ids(u.waiting)}")
        for w, why in u.skipped:
            print(f"  ! {u.slot.unit_id} skips {w.id}: {why}")
        if u.listen_waiting:
            print(f"  … {u.slot.unit_id} listening practice waits: {_ids(u.listen_waiting)}")
    if plan.outside:
        print(f"Existing units outside the outline (left alone): {', '.join(plan.outside)}")
    if plan.unassigned:
        print(f"Unassigned verified words ({len(plan.unassigned)}): give them a topic in "
              f"content/topics/{plan.lang}.yaml")  # fmt: skip
        for w in plan.unassigned:
            print(f"  - {w.id} “{w.gloss}”")
    else:
        print("Unassigned verified words: none")
    if plan.no_entry:
        print(f"{plan.no_entry} words have no entry in content/topics/{plan.lang}.yaml "
              f"(run `python -m tamka_ml.units topics --lang {plan.lang}`)")  # fmt: skip
    model, est, worst = cost
    print(f"Template items: {plan.new_items} (pending_review; no LLM call)")
    if sentences.skipped:
        print(
            "  no sentence drafts (too few verified words) for "
            + ", ".join(f"{u} ({why.split(' ', 1)[0]})" for u, why in sentences.skipped)
        )
    print(
        f"Sentence drafts (--sentences): {len(sentences.calls)} calls with {model}: "
        f"estimated ${est:.4f}, worst case ${worst:.4f}; cap ${cap:.2f}"
    )
    if worst > cap:
        print("  the cap stops the build before the worst case: raise --max-cost or use --units")


def cost_cap(args: argparse.Namespace, config: Config) -> float:
    if args.max_cost is not None:
        return float(args.max_cost)
    return float(os.environ.get(COST_ENV) or config.raw.get("max_cost_usd", 0.5))


def plan_cmd(
    args: argparse.Namespace, config: Config, content: Path, audio: set[str] | None
) -> int:
    plan = make_plan(
        config, content, args.lang, audio=audio, units=parse_units(args.units), run_id="plan"
    )
    sentences = sentence_calls(plan, config, content)
    cost = estimate(sentences.calls, config, content, args.lang)
    print_plan(plan, sentences, cost, cost_cap(args, config))
    return 0


# ───────────── build ─────────────


def build_cmd(
    args: argparse.Namespace,
    config: Config,
    content: Path,
    audio: set[str] | None,
    *,
    client: Any,
    backtranslator: BackTranslator | None,
) -> int:
    run_id = args.run_id or gen.new_run_id()
    run_short(run_id)  # the run id must end in -<6 hex> (template provenance, like the generator)
    records = (args.records or config.path_of("records_dir")).resolve()
    record_path = records / f"{run_id}.json"
    if record_path.exists() and not args.dry_run:
        raise FileExistsError(f"{record_path} exists: a run id is used once")
    if args.auto_verify_templates:
        print(
            "WARNING: --auto-verify-templates writes template items as verified. The owner "
            "has not approved this (docs/07 → Template items); don't use it until they do."
        )
    if args.sentences:
        refuse_on_pull_request()  # before anything is written (owner, 2026-11-23)
    cap = cost_cap(args, config)
    if not args.dry_run:
        return _build(args, config, content, records, audio, run_id, cap, client, backtranslator)
    with tempfile.TemporaryDirectory(prefix="tamka-units-") as tmp:
        scratch = Path(tmp) / "content"
        shutil.copytree(content, scratch)
        _build(args, config, scratch, Path(tmp) / "records", audio, run_id, cap, client,
               backtranslator, label=content)  # fmt: skip
    print("dry run: nothing written")
    return 0


def _build(
    args: argparse.Namespace,
    config: Config,
    content: Path,
    records: Path,
    audio: set[str] | None,
    run_id: str,
    cap: float,
    client: Any,
    backtranslator: BackTranslator | None,
    label: Path | None = None,
) -> int:
    gcfg_path = gen_config_path(config)
    if args.sentences and backtranslator is None:
        # Before anything is written: refuses when NLLB would be needed but isn't installed.
        backtranslator = gen.nllb_backtranslator(gen.load_config(gcfg_path), args.lang)
    plan = make_plan(
        config,
        content,
        args.lang,
        audio=audio,
        units=parse_units(args.units),
        run_id=run_id,
        auto_verify=args.auto_verify_templates,
    )
    written = write_plan(plan)
    shown = label or content
    verb = "would write" if label is not None else "wrote"
    for path in written:
        print(f"{verb} {shown / path.relative_to(content)}")
    sentences = sentence_calls(plan, config, content) if args.sentences else SentencePlan()
    print_plan(plan, sentences, estimate(sentences.calls, config, content, args.lang), cap)

    runs: list[dict[str, Any]] = []
    stopped: str | None = None
    ledger = Ledger(cap_usd=cap)
    if sentences.calls:
        n = int(config.sentences().get("per_lesson", 3))
        # The generator's run records sit next to the units records (default: ml/generated).
        gen_records = records.parent
        for call in sentences.calls:
            sub_id = gen.new_run_id()
            try:
                result = gen.generate(
                    Spec(args.lang, call.lesson_id, call.type, tuple(call.targets), n, "sentence"),
                    config_path=gcfg_path,
                    content=content,
                    records=gen_records,
                    run_id=sub_id,
                    dry_run=False,
                    client=client,
                    backtranslator=backtranslator,
                    cache_dir=args.cache_dir,
                    ledger=ledger,
                )
            except CostCapExceeded as exc:
                stopped = str(exc)
                print(f"stopped at the cost cap before {call.lesson_id}: {exc}")
                break
            except (DraftError, SpecError) as exc:  # this lesson only; the build goes on
                print(f"no sentence drafts for {call.lesson_id}: {exc}")
                runs.append({"lesson": call.lesson_id, "type": call.type, "error": str(exc),
                             "accepted": 0, "rejected": 0})  # fmt: skip
                continue
            runs.append(
                {
                    "lesson": call.lesson_id,
                    "type": call.type,
                    "run_id": result.run_id,
                    "accepted": result.accepted,
                    "rejected": result.rejected,
                    "cost": result.cost,
                }
            )
    accepted = sum(r["accepted"] for r in runs)
    print(
        f"\nBuild {run_id}: {plan.new_items} template items in "
        f"{sum(len(u.lessons) for u in plan.units)} new lessons; "
        f"{accepted} sentence drafts accepted from {len(runs)} calls; "
        f"${ledger.spent_usd:.4f} spent of ${cap:.2f} ({ledger.calls} API calls, "
        f"{ledger.cached} cache hits)"
    )
    write_record(
        records / f"{run_id}.json",
        args=args,
        config=config,
        plan=plan,
        written=[p.relative_to(content) for p in written],
        sentences=sentences,
        runs=runs,
        ledger=ledger,
        stopped=stopped,
    )
    if label is None:
        print(f"run record: {records / f'{run_id}.json'}")
    return 0


def _unit_record(u: UnitPlan) -> dict[str, Any]:
    return {
        "unit": u.slot.unit_id,
        "topic": u.slot.topic.name,
        "file": u.path.name,
        "created": not u.exists and bool(u.lessons),
        "taught": [w.id for w in u.taught],
        "new": [w.id for w in u.new],
        "waiting": [w.id for w in u.waiting],
        "skipped": [{"id": w.id, "reason": why} for w, why in u.skipped],
        "listen_waiting": [w.id for w in u.listen_waiting],
        "pending_with_topic": u.pending_assigned,
        "lessons": [
            {
                "id": les.id,
                "kind": les.kind,
                "words": [w.id for w in les.words],
                "items": [i["id"] for i in les.items],
            }
            for les in u.lessons
        ],
    }


def write_record(
    path: Path,
    *,
    args: argparse.Namespace,
    config: Config,
    plan: Plan,
    written: list[Path],
    sentences: SentencePlan,
    runs: list[dict[str, Any]],
    ledger: Ledger,
    stopped: str | None,
) -> None:
    sha, dirty = git_state(config.base)
    record = {
        "run_id": plan.run_id,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": sha,
        "git_dirty": dirty,
        "config": config.path.name,
        "config_sha256": hashlib.sha256(config.path.read_bytes()).hexdigest(),
        "lang": plan.lang,
        "units": args.units or "all",
        "audio": {
            "source": ("api" if args.audio_from else ("file" if args.audio_ids else None)),
            "known": plan.audio_known,
        },
        "auto_verify_templates": bool(args.auto_verify_templates),
        "template_version": str(config.templates().get("version")),
        "verified_words": plan.verified,
        "template_items": plan.new_items,
        "files": [str(p) for p in written],
        "unit_plans": [_unit_record(u) for u in plan.units],
        "unassigned": [w.id for w in plan.unassigned],
        "sentences": {
            "enabled": bool(args.sentences),
            "calls_planned": len(sentences.calls),
            "skipped_units": [{"unit": u, "reason": why} for u, why in sentences.skipped],
            "runs": runs,
            "stopped": stopped,
            "cost": {
                "cap_usd": ledger.cap_usd,
                "spent_usd": round(ledger.spent_usd, 6),
                "api_calls": ledger.calls,
                "cache_hits": ledger.cached,
                "usage": ledger.usage,
            },
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
