"""`nllb-600m-zs`: NLLB-200-distilled-600M, zero-shot (docs/06 → Systems; licence CC BY-NC 4.0,
evals only, owner approval 2026-11-23).

Pinned to an HF commit (`revision`). NLLB covers Kiswahili (swh_Latn) and Gĩkũyũ (kik_Latn) but
not Kalenjin, so pairs with kln-* are "unsupported" (no score), never 0. Needs the `nllb` extra
(`uv sync --extra nllb`; Linux or Apple Silicon: PyTorch has no macOS x86_64 wheels). torch and
transformers are imported only when the model loads. Decoding is deterministic (beam search,
no sampling), and `torch.manual_seed(seed)` is set anyway.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from importlib import metadata
from typing import Any

from tamka_ml.evals.sets import EvalLine

# Tamka language → FLORES-200 code. Kalenjin languages are absent on purpose.
DEFAULT_CODES = {"en": "eng_Latn", "sw": "swh_Latn", "ki": "kik_Latn"}


class NllbSystem:
    system_id = "nllb-600m-zs"

    def __init__(
        self,
        *,
        model: str,
        revision: str,
        seed: int,
        batch_size: int = 16,
        num_beams: int = 4,
        max_new_tokens: int = 64,
        lang_codes: dict[str, str] | None = None,
    ) -> None:
        if len(revision) != 40:
            raise ValueError(f"{model}: pin `revision` to a full HF commit SHA")
        self.model_name, self.revision, self.seed = model, revision, seed
        self.batch_size, self.num_beams, self.max_new_tokens = batch_size, num_beams, max_new_tokens
        self.codes = dict(lang_codes or DEFAULT_CODES)
        self._model: Any = None
        self._tokenizer: Any = None

    def supports(self, src_lang: str, tgt_lang: str) -> bool:
        return src_lang in self.codes and tgt_lang in self.codes

    def describe(self) -> dict[str, Any]:
        versions: dict[str, str | None] = {}
        for pkg in ("torch", "transformers"):
            try:
                versions[pkg] = metadata.version(pkg)
            except metadata.PackageNotFoundError:
                versions[pkg] = None
        return {
            "model": self.model_name,
            "revision": self.revision,
            "decoding": {
                "num_beams": self.num_beams,
                "do_sample": False,
                "max_new_tokens": self.max_new_tokens,
                "batch_size": self.batch_size,
            },
            "lang_codes": self.codes,
            "versions": versions,
        }

    def _load(self) -> None:
        if self._model is not None:
            return
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        torch.manual_seed(self.seed)
        torch.set_num_threads(max(1, torch.get_num_threads()))
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_name, revision=self.revision)
        self._model = AutoModelForSeq2SeqLM.from_pretrained(self.model_name, revision=self.revision)
        self._model.eval()

    def _generate(self, texts: Sequence[str], src: str, tgt: str) -> list[str]:
        import torch

        tok, model = self._tokenizer, self._model
        tok.src_lang = self.codes[src]
        out: list[str] = []
        for start in range(0, len(texts), self.batch_size):
            batch = list(texts[start : start + self.batch_size])
            enc = tok(batch, return_tensors="pt", padding=True)
            with torch.inference_mode():
                generated = model.generate(
                    **enc,
                    forced_bos_token_id=tok.convert_tokens_to_ids(self.codes[tgt]),
                    num_beams=self.num_beams,
                    do_sample=False,
                    max_new_tokens=self.max_new_tokens,
                )
            out += tok.batch_decode(generated, skip_special_tokens=True)
        return out

    def translate(self, lines: Iterable[EvalLine]) -> list[str]:
        items = list(lines)
        if not items:
            return []
        self._load()
        hyps: list[str] = [""] * len(items)
        groups: dict[tuple[str, str], list[int]] = {}
        for i, line in enumerate(items):
            if not self.supports(line.src_lang, line.tgt_lang):
                raise ValueError(f"{line.id}: {line.src_lang}-{line.tgt_lang} is not supported")
            groups.setdefault((line.src_lang, line.tgt_lang), []).append(i)
        for (src, tgt), idx in groups.items():
            for i, hyp in zip(
                idx, self._generate([items[i].src for i in idx], src, tgt), strict=True
            ):
                hyps[i] = hyp
        return hyps
