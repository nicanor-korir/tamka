"""Automatic checks on each draft (docs/06 §4). Every check runs, so a rejected draft carries all
its reasons (they are negative examples for later preference tuning).

(a) lexicon coverage: share of target-language tokens found in the VERIFIED lexicon of that
    language; below `coverage_min` (1.0) → "word not in lexicon: …".
(b) back-translation: the target text back to English with a different system than the drafter
    (NLLB for sw); chrF++ (lowercased) vs the intended English ≥ `backtranslation_chrf_min`. No
    second system (Nandi: NLLB has no Kalenjin) → "back-translation unavailable", a failed check
    until the owner decides otherwise.
(c) confidence: the model's self-rated score (0 to 1) ≥ `confidence_min`.
(d) characters: text is NFC-normalised (CLAUDE.md rule 3), then every character of the target
    text must be in the language's set (`CHARSETS`); the English must be printable.
(e) grounding: the item's lexemes and distractors are verified lexemes of the language, the item
    uses at least one target lexeme, and the options are distinct. Distractors are always verified
    lexeme texts or glosses, never generated words (docs/07 → Writing rules 4).
(f) novelty: the exercise doesn't repeat an existing item of the same type (any trust) or an
    earlier draft of this run.
"""

from __future__ import annotations

import random
import string
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from tamka_ml.evals.metrics import chrf_pp
from tamka_ml.evals.systems.dictionary import tokens
from tamka_ml.generate.content import Lexeme, Retrieval, Spec, exercise_key
from tamka_ml.generate.drafting import Draft

# Allowed characters per language, after NFC. Deliberately small; widen with the owner, not ad hoc.
# - sw: ASCII Latin letters (Kiswahili orthography uses no diacritics; ng' uses the apostrophe).
# - ki: sw + ĩ/ũ (Gĩkũyũ's two tilde vowels, precomposed U+0129/U+0169 and capitals).
# - kln-nandi: ASCII Latin letters + apostrophe (no tone marks in the course orthography).
# Every set adds space and . , ? ! - … and both apostrophes (' and U+2019). No digits: numbers
# are written as words (the TTS batch refuses digits too).
_BASE = frozenset(string.ascii_letters + " .,?!-…'\u2019")
CHARSETS: dict[str, frozenset[str]] = {
    "sw": _BASE,
    "ki": _BASE | frozenset("ĩĨũŨ"),
    "kln-nandi": _BASE,
}
MAX_DISTRACTORS = 3


class BackTranslator(Protocol):
    system_id: str

    def supports(self, lang: str) -> bool: ...

    def to_english(self, texts: Sequence[str], lang: str) -> list[str]: ...

    def describe(self) -> dict[str, Any]: ...


@dataclass(frozen=True)
class Thresholds:
    coverage_min: float = 1.0
    backtranslation_chrf_min: float = 45.0
    confidence_min: float = 0.7


@dataclass
class Outcome:
    draft: Draft
    item: dict[str, Any] | None  # the exercise (no id yet); None when it can't be built
    checks: dict[str, dict[str, Any]] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        return self.item is not None and not self.reasons

    @property
    def needs_lead(self) -> bool:
        """No back-translation was possible: only a lead reviewer's approval can verify it."""
        return self.checks.get("back_translation", {}).get("status") == "unavailable"

    @property
    def scores(self) -> dict[str, float | None]:
        return {
            "coverage": self.checks.get("lexicon_coverage", {}).get("value"),
            "backtranslation_chrf": self.checks.get("back_translation", {}).get("chrf"),
            "confidence": self.checks.get("confidence", {}).get("value"),
        }


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def coverage(text: str, verified: Sequence[Lexeme]) -> tuple[float, list[str]]:
    """(share of tokens in the verified lexicon, unknown tokens in order)."""
    known = {t for x in verified for t in tokens(x.text)}
    toks = tokens(text)
    unknown = [t for t in toks if t not in known]
    return ((len(toks) - len(unknown)) / len(toks) if toks else 0.0), unknown


def bad_characters(text: str, lang: str) -> list[str]:
    allowed = CHARSETS.get(lang)
    if allowed is None:
        return sorted(set(text))
    return sorted({c for c in text if c not in allowed})


def sentence_chrf(hyp: str, ref: str) -> float:
    return chrf_pp([nfc(hyp).casefold()], [[nfc(ref).casefold()]])


def _ground(
    draft: Draft, spec: Spec, retrieval: Retrieval, verified: dict[str, Lexeme]
) -> tuple[list[str], list[Lexeme], list[str]]:
    """(item lexeme ids, distractor lexemes, problems)."""
    problems: list[str] = []
    target_toks = set(tokens(draft.target))
    lexemes: list[str] = []
    for lid in draft.lexemes:
        if lid not in verified:
            problems.append(f"lexeme {lid} is not a verified {spec.lang} entry")
        elif not set(tokens(verified[lid].text)) <= target_toks:
            problems.append(f"lexeme {lid} does not occur in the target text")
        elif lid not in lexemes:
            lexemes.append(lid)
    if not set(lexemes) & set(spec.lexeme_ids):
        problems.append("uses none of the target lexemes")
    distractors: list[Lexeme] = []
    for lid in draft.distractors:
        if lid not in verified:
            problems.append(f"distractor {lid} is not a verified {spec.lang} entry")
        elif lid in lexemes:
            problems.append(f"distractor {lid} is one of the item's own lexemes")
        elif all(d.id != lid for d in distractors):
            distractors.append(verified[lid])
    if not distractors:
        problems.append("no usable distractors (need at least one verified lexeme)")
    return lexemes, distractors[:MAX_DISTRACTORS], problems


def build_item(
    draft: Draft,
    spec: Spec,
    distractors: Sequence[Lexeme],
    lexemes: Sequence[str],
    *,
    audio: bool,
    rng: random.Random,
) -> tuple[dict[str, Any] | None, list[str]]:
    if spec.type == "choose_meaning":
        correct, others = draft.english, [d.gloss_en for d in distractors]
        prompt: dict[str, Any] = {"text": draft.target}
        if audio:
            prompt["audio"] = True
    else:  # choose_target
        correct, others = draft.target, [d.text for d in distractors]
        prompt = {"text_en": draft.english}
    folded = [o.casefold().strip() for o in [correct, *others]]
    if len(set(folded)) != len(folded):
        return None, ["options are not distinct (a distractor equals the answer or another one)"]
    options = [correct, *others]
    rng.shuffle(options)
    item = {
        "type": spec.type,
        "lexemes": list(lexemes),
        "prompt": prompt,
        "answer": {"options": options, "correct": options.index(correct)},
    }
    return item, []


def run_checks(
    drafts: Sequence[Draft],
    spec: Spec,
    retrieval: Retrieval,
    *,
    thresholds: Thresholds,
    backtranslator: BackTranslator | None,
    audio: bool,
    bt_unavailable_ok: frozenset[str] = frozenset(),
    seed: int,
    run_id: str,
) -> list[Outcome]:
    verified = {x.id: x for x in retrieval.verified}
    for d in drafts:  # rule 3: normalise model output before any comparison or storage
        d.target, d.english = nfc(d.target), nfc(d.english)

    bt_texts: dict[int, str] = {}
    bt_available = backtranslator is not None and backtranslator.supports(spec.lang)
    if bt_available and backtranslator is not None:
        todo = [i for i, d in enumerate(drafts) if d.target]
        outs = backtranslator.to_english([drafts[i].target for i in todo], spec.lang)
        bt_texts = dict(zip(todo, outs, strict=True))

    outcomes: list[Outcome] = []
    seen: dict[str, int] = {}
    for i, d in enumerate(drafts):
        reasons = list(d.problems)
        checks: dict[str, dict[str, Any]] = {}

        value, unknown = coverage(d.target, list(verified.values()))
        passed = bool(d.target) and value >= thresholds.coverage_min
        checks["lexicon_coverage"] = {"passed": passed, "value": round(value, 4)}
        if unknown:
            checks["lexicon_coverage"]["unknown"] = unknown
            reasons.append("word not in lexicon: " + ", ".join(dict.fromkeys(unknown)))
        elif not passed:
            reasons.append("lexicon coverage below threshold")

        if not bt_available and spec.lang in bt_unavailable_ok:
            # Owner 2026-11-23: no second system for this language. Recorded as unavailable
            # (not passed); the draft goes to review but needs a lead reviewer's approval.
            checks["back_translation"] = {"passed": None, "status": "unavailable"}
        elif not bt_available:
            checks["back_translation"] = {"passed": False, "status": "unavailable"}
            reasons.append(f"back-translation unavailable for {spec.lang}")
        elif i in bt_texts and d.english:
            chrf = round(sentence_chrf(bt_texts[i], d.english), 2)
            ok = chrf >= thresholds.backtranslation_chrf_min
            checks["back_translation"] = {
                "passed": ok,
                "chrf": chrf,
                "text": nfc(bt_texts[i]),
                "system": backtranslator.system_id if backtranslator else None,
            }
            if not ok:
                reasons.append(
                    f"back-translation chrF++ {chrf} < {thresholds.backtranslation_chrf_min}"
                )
        else:
            checks["back_translation"] = {"passed": False, "status": "no text"}

        conf_ok = d.confidence is not None and d.confidence >= thresholds.confidence_min
        checks["confidence"] = {"passed": conf_ok, "value": d.confidence}
        if d.confidence is not None and not conf_ok:
            reasons.append(f"confidence {d.confidence} < {thresholds.confidence_min}")

        bad = bad_characters(d.target, spec.lang)
        eng_ok = d.english.isprintable()
        checks["characters"] = {"passed": not bad and eng_ok}
        if bad:
            checks["characters"]["not_allowed"] = bad
            reasons.append(f"characters not allowed in {spec.lang}: {' '.join(bad)}")
        if not eng_ok:
            reasons.append("the English meaning has non-printable characters")

        lexemes, distractors, problems = _ground(d, spec, retrieval, verified)
        item, option_problems = build_item(
            d, spec, distractors, lexemes, audio=audio, rng=random.Random(f"{seed}:{run_id}:{i}")
        )
        problems += option_problems
        checks["grounding"] = {"passed": not problems}
        if problems:
            checks["grounding"]["problems"] = problems
        reasons += problems

        key = exercise_key({"type": spec.type, **item}) if item else ""
        duplicate = retrieval.existing.get(key) if key else None
        if duplicate is None and key in seen:
            duplicate = f"draft {seen[key]} of this run"
        checks["novelty"] = {"passed": duplicate is None}
        if duplicate is not None:
            checks["novelty"]["duplicates"] = duplicate
            reasons.append(f"duplicates {duplicate}")
        elif key:
            seen[key] = i
        outcomes.append(Outcome(draft=d, item=item, checks=checks, reasons=reasons))
    return outcomes
