"""Deterministic scoring for the word-knowledge probe (P6; docs/06 → Word-knowledge probe).

No LLM judge. The model's English answer is compared with the verified gloss, sense by sense:

1. **Normalise** both: NFC, casefold, curly apostrophes made straight, parenthesised notes dropped
   ("hello (greeting)" → "hello"), split into **senses** on `;` `,` `/` and the word "or".
2. **Words** of a sense: punctuation dropped (the eval tokenizer), a light plural rule (a final
   "s" is dropped from words of 4+ letters not ending in "ss": "thanks" → "thank"), and the
   stop words "a", "an", "the", "to" removed (so "to eat" = "eat"). A sense made only of stop
   words keeps them.
3. **Compare** every gloss sense G with every answer sense A, as sets of words:
   recall = |G ∩ A| ÷ |G| (how much of the verified meaning the answer has), extra = |A minus G|.
   Two senses spelled the same without spaces ("good bye" / "goodbye") count as equal.

Verdicts (`Verdict`):

- **abstained**: the answer is empty or says it doesn't know ("I don't know", "unknown",
  "not sure", "no idea", …), or the model refused or ran out of tokens before answering.
- **correct**: some pair has recall ≥ 0.75 and at most 2 extra words, and the answer lists at
  most 3 senses (a longer list is hedging and is capped at partial).
- **partial**: some pair has recall ≥ 0.5, or a correct match in an answer of more than 3 senses.
- **wrong**: otherwise.

Every verdict carries the rule that decided it and a one-line explanation, so a reader can check
it by hand. The owner can overrule a verdict with a label file (`probe.py --labels`).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any

from tamka_ml.evals.systems.dictionary import tokens

VERSION = "probe-score.v1"
STOPWORDS = frozenset({"a", "an", "the", "to"})
CORRECT_RECALL = 0.75
PARTIAL_RECALL = 0.5
MAX_EXTRA_WORDS = 2
MAX_SENSES = 3
# Normalised answers that mean "I don't know" (exactly, or as the start of the answer).
ABSTAIN_EXACT = frozenset(
    {"", "unknown", "not sure", "unsure", "no idea", "i'm not sure", "i am not sure", "n a", "none"}
)
ABSTAIN_PREFIXES = (
    "i don't know",
    "i do not know",
    "i dont know",
    "i don't recognise",
    "i don't recognize",
    "unknown word",
    "i'm not familiar",
    "i am not familiar",
)

_PAREN = re.compile(r"\([^)]*\)")
_SPLIT = re.compile(r"[;,/]|\bor\b")
# Curly and modifier apostrophes (U+2019, U+2018, U+02BC) become a straight one.
_APOSTROPHES = str.maketrans({chr(0x2019): "'", chr(0x2018): "'", chr(0x02BC): "'"})


class Verdict(StrEnum):
    CORRECT = "correct"
    PARTIAL = "partial"
    WRONG = "wrong"
    ABSTAINED = "abstained"


@dataclass(frozen=True)
class Score:
    verdict: Verdict
    rule: str  # a stable id: abstained, refusal, truncated, match, hedged, overlap, no_match
    explanation: str
    gloss_sense: str | None = None
    answer_sense: str | None = None
    recall: float | None = None
    extra_words: int | None = None

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["verdict"] = self.verdict.value
        return out


def settings() -> dict[str, Any]:
    """What a run records about the scorer (so a later reader can re-check every verdict)."""
    return {
        "version": VERSION,
        "stopwords": sorted(STOPWORDS),
        "correct_recall": CORRECT_RECALL,
        "partial_recall": PARTIAL_RECALL,
        "max_extra_words": MAX_EXTRA_WORDS,
        "max_senses": MAX_SENSES,
        "plural_rule": "drop a final 's' from words of 4+ letters not ending in 'ss'",
    }


def _clean(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold().translate(_APOSTROPHES)


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _words(sense: str) -> tuple[str, ...]:
    words = [_stem(w) for w in tokens(sense)]
    content = [w for w in words if w not in STOPWORDS]
    return tuple(content or words)


def senses(text: str) -> list[tuple[str, ...]]:
    """ "news; hello (greeting)" → [("new",), ("hello",)] (see the module docstring)."""
    out: list[tuple[str, ...]] = []
    for part in _SPLIT.split(_PAREN.sub(" ", _clean(text))):
        words = _words(part)
        if words and words not in out:
            out.append(words)
    return out


def is_abstention(answer: str) -> bool:
    text = " ".join(tokens(_clean(answer)))
    return text in ABSTAIN_EXACT or text.startswith(ABSTAIN_PREFIXES)


def first_line(text: str) -> str:
    """The answer: the first non-empty line of the reply, without surrounding quotes."""
    for line in text.splitlines():
        line = line.strip().strip('"“”').strip()
        if line:
            return line
    return ""


def _compare(g: tuple[str, ...], a: tuple[str, ...]) -> tuple[float, int]:
    if "".join(g) == "".join(a):
        return 1.0, 0
    gs, as_ = set(g), set(a)
    return len(gs & as_) / len(gs), len(as_ - gs)


def score(answer: str, gloss: str, *, stop_reason: str | None = None) -> Score:
    if stop_reason == "refusal":
        return Score(Verdict.ABSTAINED, "refusal", "the model refused to answer")
    if stop_reason == "max_tokens" and not answer.strip():
        return Score(Verdict.ABSTAINED, "truncated", "the reply ran out of tokens before an answer")
    if is_abstention(answer):
        return Score(Verdict.ABSTAINED, "abstained", "the model said it doesn't know")
    gloss_senses = senses(gloss) or [tuple(tokens(_clean(gloss)))]
    answer_senses = senses(answer)
    if not answer_senses:
        return Score(Verdict.ABSTAINED, "abstained", "the answer has no words")

    best: tuple[float, int, tuple[str, ...], tuple[str, ...]] | None = None
    best_correct: tuple[float, int, tuple[str, ...], tuple[str, ...]] | None = None
    for g in gloss_senses:
        for a in answer_senses:
            recall, extra = _compare(g, a)
            cand = (recall, extra, g, a)
            if best is None or (recall, -extra) > (best[0], -best[1]):
                best = cand
            if (
                recall >= CORRECT_RECALL
                and extra <= MAX_EXTRA_WORDS
                and (best_correct is None or (recall, -extra) > (best_correct[0], -best_correct[1]))
            ):
                best_correct = cand
    assert best is not None

    def detail(c: tuple[float, int, tuple[str, ...], tuple[str, ...]]) -> dict[str, Any]:
        return {
            "gloss_sense": " ".join(c[2]),
            "answer_sense": " ".join(c[3]),
            "recall": round(c[0], 3),
            "extra_words": c[1],
        }

    if best_correct is not None:
        d = detail(best_correct)
        shared = f"the meaning “{d['gloss_sense']}” matches the answer “{d['answer_sense']}”"
        if len(answer_senses) > MAX_SENSES:
            return Score(
                Verdict.PARTIAL,
                "hedged",
                f"{shared}, but the answer lists {len(answer_senses)} meanings "
                f"(more than {MAX_SENSES} is hedging)",
                **d,
            )
        n_extra = int(d["extra_words"])
        note = f", {n_extra} extra word{'s' if n_extra != 1 else ''}" if n_extra else ""
        return Score(
            Verdict.CORRECT,
            "match",
            f"{shared} (recall {d['recall']:.2f}{note})",
            **d,
        )
    d = detail(best)
    if best[0] >= PARTIAL_RECALL:
        return Score(
            Verdict.PARTIAL,
            "overlap",
            f"the answer “{d['answer_sense']}” has {len(set(best[2]) & set(best[3]))} of "
            f"{len(set(best[2]))} words of the meaning “{d['gloss_sense']}”"
            + (f" and {best[1]} other word{'s' if best[1] != 1 else ''}" if best[1] else ""),
            **d,
        )
    return Score(
        Verdict.WRONG,
        "no_match",
        f"no verified meaning shares half its words with the answer (best: “{d['gloss_sense']}” "
        f"vs “{d['answer_sense']}”, recall {d['recall']:.2f})",
        **d,
    )
