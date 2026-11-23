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
(g) length (sentence mode only, M8-06): the target text has `min_words`..`max_words` words.

Sentence mode (M8-06) makes (a) stricter: the target's tokens must split, left to right, into
whole verified entries (`segment`), so a token that only occurs inside a longer verified phrase
doesn't count. Tokens are matched verbatim (NFC, casefolded, punctuation dropped): no stemming and
no morphology, so an inflected form that isn't itself a verified entry is an unverified token.

Every rejection carries a stable tag (`RejectionTag`) next to its human-readable message.
"""

from __future__ import annotations

import random
import string
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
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


class RejectionTag(StrEnum):
    """Why a draft was auto-rejected: a fixed set of stable machine tags (docs/06 §4 → Rejection
    tags). Never rename one; add a new tag instead (run records keep the old ones)."""

    MALFORMED_DRAFT = "malformed_draft"  # the model's JSON row lacks a field or has a bad type
    COVERAGE_UNVERIFIED_TOKEN = "coverage_unverified_token"  # (a) a token not in verified entries
    COVERAGE_BELOW_THRESHOLD = "coverage_below_threshold"  # (a) no unknown token, still too low
    LENGTH = "length"  # (g) sentence mode: too few or too many words
    BACK_TRANSLATION_LOW = "back_translation_low"  # (b) chrF++ below the threshold
    BACK_TRANSLATION_UNAVAILABLE = "back_translation_unavailable"  # (b) no second system
    BACK_TRANSLATION_MISSING = "back_translation_missing"  # (b) no text to back-translate
    LOW_CONFIDENCE = "low_confidence"  # (c) self-rated confidence below the threshold
    BAD_CHARACTERS = "bad_characters"  # (d) a character outside the language's set
    UNGROUNDED = "ungrounded"  # (e) an item lexeme isn't verified or in the text; no target used
    BAD_DISTRACTORS = "bad_distractors"  # (e) a distractor isn't a usable verified lexeme
    OPTIONS_NOT_DISTINCT = "options_not_distinct"  # (e) two options are the same
    DUPLICATE = "duplicate"  # (f) repeats an existing item or an earlier draft of the run


@dataclass(frozen=True)
class Rejection:
    tag: RejectionTag
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"tag": self.tag.value, "message": self.message}


# M8-01 run records have messages only. Their tags are inferred from the (then fixed) wording;
# a message that matches none is "untagged" in the calibration report.
_LEGACY: tuple[tuple[str, RejectionTag], ...] = (
    ("malformed draft:", RejectionTag.MALFORMED_DRAFT),
    ("word not in lexicon:", RejectionTag.COVERAGE_UNVERIFIED_TOKEN),
    ("lexicon coverage below threshold", RejectionTag.COVERAGE_BELOW_THRESHOLD),
    ("back-translation chrF++", RejectionTag.BACK_TRANSLATION_LOW),
    ("back-translation unavailable", RejectionTag.BACK_TRANSLATION_UNAVAILABLE),
    ("confidence ", RejectionTag.LOW_CONFIDENCE),
    ("characters not allowed", RejectionTag.BAD_CHARACTERS),
    ("the English meaning has non-printable", RejectionTag.BAD_CHARACTERS),
    ("lexeme ", RejectionTag.UNGROUNDED),
    ("uses none of the target lexemes", RejectionTag.UNGROUNDED),
    ("distractor ", RejectionTag.BAD_DISTRACTORS),
    ("no usable distractors", RejectionTag.BAD_DISTRACTORS),
    ("options are not distinct", RejectionTag.OPTIONS_NOT_DISTINCT),
    ("duplicates ", RejectionTag.DUPLICATE),
)


def legacy_tag(message: str) -> RejectionTag | None:
    """The tag of an M8-01 reason message (run records written before tags existed)."""
    return next((tag for prefix, tag in _LEGACY if message.startswith(prefix)), None)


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


@dataclass(frozen=True)
class SentenceRules:
    """Sentence mode (M8-06): the word-count bounds of check (g); (a) needs a whole-entry split."""

    min_words: int = 2
    max_words: int = 5

    def __post_init__(self) -> None:
        if not 1 <= self.min_words <= self.max_words:
            raise ValueError("sentence length needs 1 <= min_words <= max_words")


@dataclass
class Outcome:
    draft: Draft
    item: dict[str, Any] | None  # the exercise (no id yet); None when it can't be built
    checks: dict[str, dict[str, Any]] = field(default_factory=dict)
    rejections: list[Rejection] = field(default_factory=list)

    @property
    def reasons(self) -> list[str]:
        """Human-readable rejection messages, in the order the checks found them."""
        return [r.message for r in self.rejections]

    @property
    def tags(self) -> list[str]:
        """Distinct rejection tags, in order of first occurrence."""
        return list(dict.fromkeys(r.tag.value for r in self.rejections))

    @property
    def accepted(self) -> bool:
        return self.item is not None and not self.rejections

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


def segment(text: str, verified: Sequence[Lexeme]) -> tuple[list[str] | None, list[str]]:
    """Sentence-mode coverage: split the text's tokens, left to right, into whole verified
    entries (a multi-word entry only as its full token sequence, in order).

    Returns (lexeme ids of the split with the fewest pieces, or None when there is no split;
    tokens that no verified entry covers at their position, in order). Entries with the same
    tokens resolve to the smallest lexeme id. Matching is verbatim on `tokens()` (NFC, casefold,
    punctuation dropped): no stemming, affix stripping or morphology (docs/06 §4 → Sentence mode).
    """
    entries: dict[tuple[str, ...], str] = {}
    for x in sorted(verified, key=lambda v: v.id):
        key = tuple(tokens(x.text))
        if key:
            entries.setdefault(key, x.id)
    toks = tokens(text)
    n, longest = len(toks), max((len(k) for k in entries), default=0)
    covered = [False] * n
    best: list[list[str] | None] = [None] * n + [[]]  # best[i]: fewest-piece split of toks[i:]
    for i in range(n - 1, -1, -1):
        for size in range(1, min(longest, n - i) + 1):
            lid = entries.get(tuple(toks[i : i + size]))
            if lid is None:
                continue
            covered[i : i + size] = [True] * size
            rest, current = best[i + size], best[i]
            if rest is not None and (current is None or len(rest) + 1 < len(current)):
                best[i] = [lid, *rest]
    unknown = [t for t, ok in zip(toks, covered, strict=True) if not ok]
    return (best[0] if n else None), unknown


def word_count(text: str) -> int:
    """Words as the coverage check counts them (`tokens()`: punctuation dropped)."""
    return len(tokens(text))


def bad_characters(text: str, lang: str) -> list[str]:
    allowed = CHARSETS.get(lang)
    if allowed is None:
        return sorted(set(text))
    return sorted({c for c in text if c not in allowed})


def sentence_chrf(hyp: str, ref: str) -> float:
    return chrf_pp([nfc(hyp).casefold()], [[nfc(ref).casefold()]])


def _ground(
    draft: Draft, spec: Spec, verified: dict[str, Lexeme], split: Sequence[str] = ()
) -> tuple[list[str], list[Lexeme], list[Rejection]]:
    """(item lexeme ids, distractor lexemes, problems). `split`: the sentence-mode segmentation,
    whose entries are the item's lexemes too (every word of a sentence is linked)."""
    problems: list[Rejection] = []

    def problem(tag: RejectionTag, message: str) -> None:
        problems.append(Rejection(tag, message))

    target_toks = set(tokens(draft.target))
    lexemes: list[str] = list(dict.fromkeys(split))
    for lid in draft.lexemes:
        if lid not in verified:
            problem(RejectionTag.UNGROUNDED, f"lexeme {lid} is not a verified {spec.lang} entry")
        elif not set(tokens(verified[lid].text)) <= target_toks:
            problem(RejectionTag.UNGROUNDED, f"lexeme {lid} does not occur in the target text")
        elif lid not in lexemes:
            lexemes.append(lid)
    if not set(lexemes) & set(spec.lexeme_ids):
        problem(RejectionTag.UNGROUNDED, "uses none of the target lexemes")
    distractors: list[Lexeme] = []
    for lid in draft.distractors:
        if lid not in verified:
            problem(
                RejectionTag.BAD_DISTRACTORS,
                f"distractor {lid} is not a verified {spec.lang} entry",
            )
        elif lid in lexemes:
            problem(
                RejectionTag.BAD_DISTRACTORS, f"distractor {lid} is one of the item's own lexemes"
            )
        elif all(d.id != lid for d in distractors):
            distractors.append(verified[lid])
    if not distractors:
        problem(
            RejectionTag.BAD_DISTRACTORS,
            "no usable distractors (need at least one verified lexeme)",
        )
    return lexemes, distractors[:MAX_DISTRACTORS], problems


def build_item(
    draft: Draft,
    spec: Spec,
    distractors: Sequence[Lexeme],
    lexemes: Sequence[str],
    *,
    audio: bool,
    rng: random.Random,
) -> tuple[dict[str, Any] | None, list[Rejection]]:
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
        return None, [
            Rejection(
                RejectionTag.OPTIONS_NOT_DISTINCT,
                "options are not distinct (a distractor equals the answer or another one)",
            )
        ]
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
    sentence: SentenceRules | None = None,
    seed: int,
    run_id: str,
) -> list[Outcome]:
    """`sentence`: the sentence-mode rules (M8-06), or None for phrase mode (M8-01)."""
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
        rejections = [Rejection(RejectionTag.MALFORMED_DRAFT, p) for p in d.problems]

        def reject(tag: RejectionTag, message: str, into: list[Rejection] = rejections) -> None:
            into.append(Rejection(tag, message))

        checks: dict[str, dict[str, Any]] = {}

        split: list[str] | None = None
        if sentence is None:
            value, unknown = coverage(d.target, list(verified.values()))
            passed = bool(d.target) and value >= thresholds.coverage_min
        else:
            split, unknown = segment(d.target, list(verified.values()))
            n_toks = word_count(d.target)
            value = (n_toks - len(unknown)) / n_toks if n_toks else 0.0
            passed = split is not None and value >= thresholds.coverage_min
        checks["lexicon_coverage"] = {"passed": passed, "value": round(value, 4)}
        if split is not None:
            checks["lexicon_coverage"]["split"] = split
        if unknown:
            checks["lexicon_coverage"]["unknown"] = unknown
            reject(
                RejectionTag.COVERAGE_UNVERIFIED_TOKEN,
                "word not in lexicon: " + ", ".join(dict.fromkeys(unknown)),
            )
        elif sentence is not None and split is None and d.target:
            reject(
                RejectionTag.COVERAGE_UNVERIFIED_TOKEN,
                "no split into whole verified entries (a word occurs only inside a longer entry)",
            )
        elif not passed:
            reject(RejectionTag.COVERAGE_BELOW_THRESHOLD, "lexicon coverage below threshold")

        if sentence is not None:
            words = word_count(d.target)
            ok = sentence.min_words <= words <= sentence.max_words
            checks["length"] = {
                "passed": ok,
                "words": words,
                "min": sentence.min_words,
                "max": sentence.max_words,
            }
            if not ok:
                reject(
                    RejectionTag.LENGTH,
                    f"{words} words; a sentence has {sentence.min_words} to {sentence.max_words}",
                )

        if not bt_available and spec.lang in bt_unavailable_ok:
            # Owner 2026-11-23: no second system for this language. Recorded as unavailable
            # (not passed); the draft goes to review but needs a lead reviewer's approval.
            checks["back_translation"] = {"passed": None, "status": "unavailable"}
        elif not bt_available:
            checks["back_translation"] = {"passed": False, "status": "unavailable"}
            reject(
                RejectionTag.BACK_TRANSLATION_UNAVAILABLE,
                f"back-translation unavailable for {spec.lang}",
            )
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
                reject(
                    RejectionTag.BACK_TRANSLATION_LOW,
                    f"back-translation chrF++ {chrf} < {thresholds.backtranslation_chrf_min}",
                )
        else:
            checks["back_translation"] = {"passed": False, "status": "no text"}
            reject(
                RejectionTag.BACK_TRANSLATION_MISSING,
                "back-translation not run (no target text or no English meaning)",
            )

        conf_ok = d.confidence is not None and d.confidence >= thresholds.confidence_min
        checks["confidence"] = {"passed": conf_ok, "value": d.confidence}
        if d.confidence is not None and not conf_ok:
            reject(
                RejectionTag.LOW_CONFIDENCE,
                f"confidence {d.confidence} < {thresholds.confidence_min}",
            )

        bad = bad_characters(d.target, spec.lang)
        eng_ok = d.english.isprintable()
        checks["characters"] = {"passed": not bad and eng_ok}
        if bad:
            checks["characters"]["not_allowed"] = bad
            reject(
                RejectionTag.BAD_CHARACTERS,
                f"characters not allowed in {spec.lang}: {' '.join(bad)}",
            )
        if not eng_ok:
            reject(RejectionTag.BAD_CHARACTERS, "the English meaning has non-printable characters")

        lexemes, distractors, problems = _ground(d, spec, verified, split or ())
        item, option_problems = build_item(
            d, spec, distractors, lexemes, audio=audio, rng=random.Random(f"{seed}:{run_id}:{i}")
        )
        problems += option_problems
        checks["grounding"] = {"passed": not problems}
        if problems:
            checks["grounding"]["problems"] = [p.message for p in problems]
        rejections += problems

        key = exercise_key({"type": spec.type, **item}) if item else ""
        duplicate = retrieval.existing.get(key) if key else None
        if duplicate is None and key in seen:
            duplicate = f"draft {seen[key]} of this run"
        checks["novelty"] = {"passed": duplicate is None}
        if duplicate is not None:
            checks["novelty"]["duplicates"] = duplicate
            reject(RejectionTag.DUPLICATE, f"duplicates {duplicate}")
        elif key:
            seen[key] = i
        outcomes.append(Outcome(draft=d, item=item, checks=checks, rejections=rejections))
    return outcomes
