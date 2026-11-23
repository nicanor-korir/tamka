"""Eval systems. Each has `system_id`, `supports(src, tgt)`, `translate(lines)` and `describe()`
(what the run records about it: model revision, prompt hashes, lexicon size…)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol

from tamka_ml.evals.sets import EvalLine


class System(Protocol):
    system_id: str

    def supports(self, src_lang: str, tgt_lang: str) -> bool: ...

    def translate(self, lines: Iterable[EvalLine]) -> list[str]: ...

    def describe(self) -> dict[str, Any]: ...
