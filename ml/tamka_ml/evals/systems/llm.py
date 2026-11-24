"""`llm-fewshot-rag`: an Anthropic model with retrieved verified examples and a glossary of the
source words from the lexicon (docs/06 → Systems; owner approval 2026-11-23).

- Model from `LLM_MODEL` (required; the id is recorded in the run). `ANTHROPIC_API_KEY` comes from
  the environment and is never written anywhere.
- Per-run cost cap (`max_cost_usd`, default $2; `EVAL_MAX_COST_USD` overrides). Before each uncached
  call the worst case (input estimate + `max_tokens` of output, thinking included) is checked
  against what's left; the run aborts rather than go over. Prices come from the config's table;
  a model without a price is refused.
- Responses are cached on disk, keyed by (model, prompt template SHA-256, request), so re-runs
  are free and reproducible (current models take no `temperature`, so the cache is what makes a
  run repeatable).
- Never on pull_request (`GITHUB_EVENT_NAME`): schedule and workflow_dispatch only.
- No refusal fallbacks: a fallback would score a different model under this system's name. A
  refusal or a truncated reply becomes an empty output and is counted in the run record.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tamka_ml.evals.sets import EvalLine
from tamka_ml.evals.systems.dictionary import Entry, gloss_variants, ref_in_lexicon, tokens

LANG_NAMES = {
    "en": "English",
    "sw": "Kiswahili",
    "ki": "Gĩkũyũ",
    "kln-nandi": "Nandi (Kalenjin)",
    # The public-heldout corpus doesn't record the Kalenjin dialect (docs/06 §2), so its target is
    # named "Kalenjin"; retrieval reads the verified Nandi lexicon (`lang_fallbacks`, P6).
    "kln": "Kalenjin",
}
# Conservative input estimate for the pre-call check: ~2 characters per token (real text is ~4).
CHARS_PER_TOKEN_ESTIMATE = 2


class LlmConfigError(ValueError):
    pass


class CostCapExceeded(RuntimeError):
    pass


@dataclass(frozen=True)
class Price:
    input_per_mtok: float
    output_per_mtok: float

    def cost(self, usage: dict[str, int]) -> float:
        inputs = (
            usage.get("input_tokens", 0)
            + 1.25 * usage.get("cache_creation_input_tokens", 0)
            + 0.1 * usage.get("cache_read_input_tokens", 0)
        )
        return (
            inputs * self.input_per_mtok + usage.get("output_tokens", 0) * self.output_per_mtok
        ) / 1e6


@dataclass
class Ledger:
    cap_usd: float
    spent_usd: float = 0.0
    calls: int = 0
    cached: int = 0
    refusals: int = 0
    truncated: int = 0
    usage: dict[str, int] = field(default_factory=dict)

    def add(self, usage: dict[str, int], cost: float) -> None:
        self.spent_usd += cost
        self.calls += 1
        for k, v in usage.items():
            self.usage[k] = self.usage.get(k, 0) + v


def _usage(response: Any) -> dict[str, int]:
    u = response.usage
    out = {"input_tokens": u.input_tokens, "output_tokens": u.output_tokens}
    for k in ("cache_creation_input_tokens", "cache_read_input_tokens"):
        v = getattr(u, k, None)
        if v:
            out[k] = int(v)
    return out


def _text(response: Any) -> str:
    parts = [b.text for b in response.content if getattr(b, "type", None) == "text"]
    lines = "".join(parts).strip().splitlines()
    return lines[0].strip().strip('"“”') if lines else ""


def first_line(response: Any) -> str:
    return _text(response)


def all_text(response: Any) -> str:
    """Every text block, joined (for JSON replies; thinking blocks are skipped)."""
    return "".join(b.text for b in response.content if getattr(b, "type", None) == "text").strip()


def refuse_on_pull_request() -> None:
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        raise LlmConfigError("the LLM system never runs on pull_request (owner, 2026-11-23)")


class CachedLlm:
    """Anthropic Messages calls with a per-run cost cap and a disk cache keyed by (model, prompt
    template SHA-256, request). Shared by the eval system and the generation CLI (M8-01)."""

    def __init__(
        self,
        *,
        model: str,
        template_sha: str,
        prices: dict[str, Price],
        cache_dir: Path,
        max_cost_usd: float,
        max_tokens: int,
        cap_env: str = "EVAL_MAX_COST_USD",
        extract: Callable[[Any], str] = first_line,
        client: Any = None,
    ) -> None:
        refuse_on_pull_request()
        if not model:
            raise LlmConfigError("set LLM_MODEL to the model id to use")
        if model not in prices:
            raise LlmConfigError(f"no price for {model}; add it to prices_per_mtok first")
        self.model, self.template_sha, self.price = model, template_sha, prices[model]
        self.cache_dir, self.max_tokens, self.cap_env = cache_dir, max_tokens, cap_env
        self.extract = extract
        self.ledger = Ledger(cap_usd=max_cost_usd)
        self._client = client

    def cache_path(self, request: dict[str, Any]) -> Path:
        key = json.dumps(
            {"model": self.model, "template_sha256": self.template_sha, "request": request},
            sort_keys=True,
            ensure_ascii=False,
        )
        return self.cache_dir / f"{hashlib.sha256(key.encode('utf-8')).hexdigest()}.json"

    def _client_or_default(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(max_retries=4)
        return self._client

    def call(self, request: dict[str, Any]) -> dict[str, Any]:
        path = self.cache_path(request)
        if path.is_file():
            self.ledger.cached += 1
            cached: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            return cached
        prompt_chars = sum(len(m["content"]) for m in request["messages"])
        worst = self.price.cost(
            {
                "input_tokens": prompt_chars // CHARS_PER_TOKEN_ESTIMATE + 50,
                "output_tokens": self.max_tokens,
            }
        )
        if self.ledger.spent_usd + worst > self.ledger.cap_usd:
            raise CostCapExceeded(
                f"next call could cost up to ${worst:.4f}; ${self.ledger.spent_usd:.4f} of the "
                f"${self.ledger.cap_usd:.2f} cap is spent. Raise max_cost_usd or "
                f"{self.cap_env} deliberately."
            )
        response = self._client_or_default().messages.create(**request)
        usage = _usage(response)
        self.ledger.add(usage, self.price.cost(usage))
        record = {
            "text": self.extract(response),
            "stop_reason": response.stop_reason,
            "model": response.model,
            "usage": usage,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return record

    def cost(self) -> dict[str, Any]:
        ledger = self.ledger
        return {
            "cap_usd": ledger.cap_usd,
            "spent_usd": round(ledger.spent_usd, 6),
            "api_calls": ledger.calls,
            "cache_hits": ledger.cached,
            "usage": ledger.usage,
        }


class LlmFewshotRag:
    system_id = "llm-fewshot-rag"

    def __init__(
        self,
        *,
        model: str,
        template: str,
        lexicon: Sequence[Entry],
        prices: dict[str, Price],
        cache_dir: Path,
        max_cost_usd: float,
        examples: int = 5,
        effort: str = "low",
        max_tokens: int = 2048,
        lang_fallbacks: dict[str, str] | None = None,
        client: Any = None,
    ) -> None:
        self.model, self.template, self.lexicon = model, template, list(lexicon)
        # A language with no lexicon of its own → the lexicon it retrieves from (kln → kln-nandi).
        self.fallbacks = dict(lang_fallbacks or {})
        self.template_sha = hashlib.sha256(template.encode("utf-8")).hexdigest()
        self.llm = CachedLlm(
            model=model,
            template_sha=self.template_sha,
            prices=prices,
            cache_dir=cache_dir,
            max_cost_usd=max_cost_usd,
            max_tokens=max_tokens,
            client=client,
        )
        self.price, self.ledger = self.llm.price, self.llm.ledger
        self.examples, self.effort, self.max_tokens = examples, effort, max_tokens

    # ── retrieval ────────────────────────────────────────────────────────────────────────
    def _lang(self, code: str) -> str:
        return self.fallbacks.get(code, code)

    def supports(self, src_lang: str, tgt_lang: str) -> bool:
        langs = {e.lang for e in self.lexicon}
        return src_lang in LANG_NAMES and tgt_lang in LANG_NAMES and self._lang(tgt_lang) in langs

    def _source_english(self, line: EvalLine) -> set[str]:
        """English words that describe the source: the source itself, or the glosses of the
        source-language entries it contains."""
        if line.src_lang == "en":
            return set(tokens(line.src))
        src = set(tokens(line.src))
        src_lang = self._lang(line.src_lang)
        words: set[str] = set()
        for e in self.lexicon:
            if e.lang == src_lang and set(tokens(e.text)) <= src:
                for v in gloss_variants(e.gloss_en):
                    words |= set(v)
        return words

    def _retrieve(self, line: EvalLine) -> tuple[list[Entry], list[Entry]]:
        """(examples in the target language, glossary entries for the source words)."""
        english = self._source_english(line)

        def overlap(e: Entry) -> int:
            return len(english & {t for v in gloss_variants(e.gloss_en) for t in v})

        tgt_lang, src_lang = self._lang(line.tgt_lang), self._lang(line.src_lang)
        targets = sorted(
            (e for e in self.lexicon if e.lang == tgt_lang), key=lambda e: (-overlap(e), e.id)
        )
        glossary = [e for e in targets if overlap(e) > 0]
        if line.src_lang != "en":
            src = set(tokens(line.src))
            glossary = [
                e for e in self.lexicon if e.lang == src_lang and set(tokens(e.text)) <= src
            ] + glossary
        return targets[: self.examples], glossary

    def prompt(self, line: EvalLine) -> str:
        examples, glossary = self._retrieve(line)

        def fmt(e: Entry) -> str:
            return f"- {LANG_NAMES[e.lang]} “{e.text}” = English “{e.gloss_en}”"

        return self.template.format(
            src_name=LANG_NAMES[line.src_lang],
            tgt_name=LANG_NAMES[line.tgt_lang],
            examples="\n".join(fmt(e) for e in examples) or "(none)",
            glossary="\n".join(fmt(e) for e in glossary) or "(none)",
            src=line.src,
        )

    # ── calls ────────────────────────────────────────────────────────────────────────────
    def _request(self, prompt: str) -> dict[str, Any]:
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "output_config": {"effort": self.effort},
            "messages": [{"role": "user", "content": prompt}],
        }

    def _call(self, request: dict[str, Any]) -> dict[str, Any]:
        return self.llm.call(request)

    def translate(self, lines: Iterable[EvalLine]) -> list[str]:
        hyps: list[str] = []
        for line in lines:
            record = self._call(self._request(self.prompt(line)))
            if record["stop_reason"] == "refusal":
                self.ledger.refusals += 1
                hyps.append("")
            elif record["stop_reason"] == "max_tokens" and not record["text"]:
                self.ledger.truncated += 1
                hyps.append("")
            else:
                hyps.append(record["text"])
        return hyps

    def ref_in_lexicon(self, lines: Sequence[EvalLine]) -> float:
        return ref_in_lexicon(self.lexicon, lines, self.fallbacks)

    def describe(self) -> dict[str, Any]:
        ledger = self.ledger
        return {
            **({"lang_fallbacks": dict(sorted(self.fallbacks.items()))} if self.fallbacks else {}),
            "model": self.model,
            "prompt_template_sha256": self.template_sha,
            "examples": self.examples,
            "effort": self.effort,
            "max_tokens": self.max_tokens,
            "fallbacks": None,
            "price_per_mtok": {
                "input": self.price.input_per_mtok,
                "output": self.price.output_per_mtok,
            },
            "cost": self.llm.cost(),
            "refusals": ledger.refusals,
            "truncated": ledger.truncated,
        }
