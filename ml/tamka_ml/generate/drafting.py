"""Draft exercises with the LLM (`LLM_MODEL`, Anthropic API), grounded in the retrieval.

One request per run asks for `n` drafts as JSON. Calls go through `CachedLlm` (the eval harness's
wrapper): per-run cost cap, disk cache keyed by (model, prompt template SHA-256, request), never
on pull_request. Current models take no `temperature` (docs/06 §3 → Reproducibility), so the cache
is what makes a re-run repeatable. The model only proposes; every claim it makes (words, lexeme
ids, distractor ids, confidence) is checked afterwards.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from tamka_ml.evals.systems.llm import LANG_NAMES, CachedLlm
from tamka_ml.generate.content import Retrieval, Spec, example_summary, lexeme_lines

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class DraftError(RuntimeError):
    """The model's reply can't be used at all (refusal, truncation, not JSON)."""


@dataclass
class Draft:
    target: str
    english: str
    lexemes: list[str]
    distractors: list[str]
    confidence: float | None
    raw: dict[str, Any] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)  # malformed fields (the draft is rejected)


def template_sha(template: str) -> str:
    return hashlib.sha256(template.encode("utf-8")).hexdigest()


def _strings(value: Any) -> list[str] | None:
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    return None


def parse_drafts(text: str) -> list[Draft]:
    body = _FENCE.sub("", text.strip())
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end < start:
        raise DraftError("the model's reply has no JSON object")
    try:
        data = json.loads(body[start : end + 1])
    except json.JSONDecodeError as exc:
        raise DraftError(f"the model's reply is not valid JSON: {exc.msg}") from exc
    rows = data.get("drafts") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise DraftError('the model\'s reply has no "drafts" list')
    drafts: list[Draft] = []
    for row in rows:
        row = row if isinstance(row, dict) else {}
        problems: list[str] = []
        target, english = row.get("target"), row.get("english")
        lexemes, distractors = _strings(row.get("lexemes")), _strings(row.get("distractors"))
        confidence = row.get("confidence")
        if not isinstance(target, str) or not target.strip():
            problems.append("malformed draft: no target text")
        if not isinstance(english, str) or not english.strip():
            problems.append("malformed draft: no English meaning")
        if lexemes is None:
            problems.append("malformed draft: lexemes is not a list of ids")
        if distractors is None:
            problems.append("malformed draft: distractors is not a list of ids")
        if isinstance(confidence, bool) or not isinstance(confidence, int | float):
            problems.append("malformed draft: no numeric confidence")
            confidence = None
        drafts.append(
            Draft(
                target=target.strip() if isinstance(target, str) else "",
                english=english.strip() if isinstance(english, str) else "",
                lexemes=lexemes or [],
                distractors=distractors or [],
                confidence=float(confidence) if confidence is not None else None,
                raw=row,
                problems=problems,
            )
        )
    return drafts


class LlmDrafter:
    system_id = "llm-rag-gen"

    def __init__(
        self,
        *,
        llm: CachedLlm,
        template: str,
        effort: str = "low",
        words: tuple[int, int] = (2, 5),
    ) -> None:
        """`words`: (min, max) words per sentence, for sentence-mode templates (M8-06)."""
        self.llm, self.template, self.effort, self.words = llm, template, effort, words
        self.template_sha = template_sha(template)

    def prompt(self, spec: Spec, retrieval: Retrieval) -> str:
        examples = "\n".join(
            json.dumps(example_summary(e), ensure_ascii=False) for e in retrieval.examples
        )
        return self.template.format(
            lang_name=LANG_NAMES.get(spec.lang, spec.lang),
            n=spec.n,
            unit_title=retrieval.unit_title,
            lesson_title=retrieval.lesson_title,
            targets=lexeme_lines(retrieval.targets),
            glossary=lexeme_lines(retrieval.glossary),
            examples=examples or "(none)",
            min_words=self.words[0],
            max_words=self.words[1],
        )

    def request(self, prompt: str) -> dict[str, Any]:
        return {
            "model": self.llm.model,
            "max_tokens": self.llm.max_tokens,
            "output_config": {"effort": self.effort},
            "messages": [{"role": "user", "content": prompt}],
        }

    def draft(self, spec: Spec, retrieval: Retrieval) -> tuple[list[Draft], dict[str, Any]]:
        """(drafts, the call record: text, stop_reason, model, usage)."""
        record = self.llm.call(self.request(self.prompt(spec, retrieval)))
        if record["stop_reason"] == "refusal":
            raise DraftError("the model refused the request")
        if record["stop_reason"] == "max_tokens":
            raise DraftError("the reply was truncated (max_tokens); raise it in the config")
        return parse_drafts(record["text"]), record
