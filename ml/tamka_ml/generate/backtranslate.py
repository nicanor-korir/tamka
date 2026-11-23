"""Back-translation systems for check (b): a different system from the drafter.

`nllb`: the eval harness's pinned NLLB-200-distilled-600M (CC BY-NC 4.0; licence register row
exists; generation is not commercial). It covers sw (and ki) but no Kalenjin, so Nandi drafts
get "back-translation unavailable" (a failed check) until a second Nandi system exists (owner
decision; docs/06 §4). Needs `uv sync --extra nllb`; torch loads only on first use.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from tamka_ml.evals.sets import EvalLine
from tamka_ml.evals.systems.nllb import NllbSystem


class NllbBackTranslator:
    def __init__(self, system: NllbSystem, langs: Sequence[str]) -> None:
        self.system = system
        self.system_id = system.system_id
        self.langs = {lang for lang in langs if system.supports(lang, "en")}

    def supports(self, lang: str) -> bool:
        return lang in self.langs

    def to_english(self, texts: Sequence[str], lang: str) -> list[str]:
        lines = [
            EvalLine(f"bt-{i}", lang, "en", text, ("",), "generate", "n/a")
            for i, text in enumerate(texts)
        ]
        return self.system.translate(lines)

    def describe(self) -> dict[str, Any]:
        return {"system_id": self.system_id, "langs": sorted(self.langs), **self.system.describe()}
