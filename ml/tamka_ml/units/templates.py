"""Template items (P4): exercises built only from verified lexemes, with no AI text.

Every target-language string is a verified lexeme's `text`, every English string its `gloss_en`:

- `choose_meaning`: the word (with `audio: true` only when the word has a servable clip, which
  the item then plays through the word fan-out, `tamka.voice.clips`) → pick its gloss;
- `choose_target`: the gloss → pick the word;
- `listen_type`: only for a word with a servable clip; the accepted answer is the word;
- `match_pairs`: 3 to 5 (word, gloss) pairs per lesson.

**Distractors** are other verified words: the same lesson first, then the same unit, then the
same part of speech, then any verified word of the language (a seeded, per-item order inside each
tier). An option is never ambiguous with another option: no two options share a spelling
(homographs such as Nandi `ui` "hard" / `ui` "go") or a gloss sense (two words glossed "baby").
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from tamka_ml.evals.systems.dictionary import gloss_variants, tokens


@dataclass(frozen=True)
class Word:
    """A verified lexeme as the templates use it."""

    id: str
    text: str
    gloss: str
    pos: str | None = None
    has_audio: bool = False


def clash(a: Word, b: Word) -> bool:
    """True when a learner couldn't tell the two apart as options: same spelling (NFC, casefold,
    punctuation dropped), same gloss, or a shared gloss sense ("evening" / "afternoon, evening")."""
    if a.id == b.id:
        return True
    if tokens(a.text) == tokens(b.text) or tokens(a.gloss) == tokens(b.gloss):
        return True
    return bool(set(gloss_variants(a.gloss)) & set(gloss_variants(b.gloss)))


def _order(seed: str, words: Sequence[Word]) -> list[Word]:
    return sorted(words, key=lambda w: hashlib.sha256(f"{seed}:{w.id}".encode()).hexdigest())


def pick_distractors(
    answer: Word, tiers: Sequence[Sequence[Word]], *, seed: str, k: int
) -> list[Word]:
    """Up to `k` distractors for `answer`, tier by tier, none clashing with the answer or with
    each other. Deterministic for a given `seed` (the item id)."""
    chosen: list[Word] = []
    seen: set[str] = {answer.id}
    for tier in tiers:
        for w in _order(seed, [w for w in tier if w.id not in seen]):
            seen.add(w.id)
            if len(chosen) >= k:
                return chosen
            if clash(w, answer) or any(clash(w, c) for c in chosen):
                continue
            chosen.append(w)
    return chosen[:k]


def explanation(word: Word) -> str:
    return f"{word.text} means '{word.gloss}'."


def _options(item_id: str, correct: str, others: Sequence[str]) -> dict[str, Any]:
    options = [correct, *others]
    random.Random(item_id).shuffle(options)
    return {"options": options, "correct": options.index(correct)}


def choose_meaning(item_id: str, word: Word, distractors: Sequence[Word]) -> dict[str, Any]:
    prompt: dict[str, Any] = {"text": word.text}
    if word.has_audio:
        prompt["audio"] = True
    return {
        "id": item_id,
        "type": "choose_meaning",
        "lexemes": [word.id],
        "prompt": prompt,
        "answer": _options(item_id, word.gloss, [d.gloss for d in distractors]),
        "explanation": explanation(word),
    }


def choose_target(item_id: str, word: Word, distractors: Sequence[Word]) -> dict[str, Any]:
    return {
        "id": item_id,
        "type": "choose_target",
        "lexemes": [word.id],
        "prompt": {"text_en": word.gloss},
        "answer": _options(item_id, word.text, [d.text for d in distractors]),
        "explanation": explanation(word),
    }


def listen_type(item_id: str, word: Word) -> dict[str, Any]:
    return {
        "id": item_id,
        "type": "listen_type",
        "lexemes": [word.id],
        "prompt": {"audio": True, "hint_en": word.gloss},
        "answer": {"accepted": [word.text], "strict_diacritics": False},
        "explanation": explanation(word),
    }


def match_pairs(item_id: str, words: Sequence[Word]) -> dict[str, Any]:
    return {
        "id": item_id,
        "type": "match_pairs",
        "lexemes": [w.id for w in words],
        "prompt": {"instruction": "Match the pairs"},
        "answer": {"pairs": [[w.text, w.gloss] for w in words]},
    }


def pair_words(
    core: Sequence[Word], review: Sequence[Sequence[Word]], *, seed: str, low: int, high: int
) -> list[Word]:
    """Words for a match_pairs item: the lesson's own words first, then review words tier by
    tier (seeded order inside a tier), no two clashing; [] when fewer than `low` fit."""
    chosen: list[Word] = []
    own = {c.id for c in core}
    ordered = [w for tier in review for w in _order(seed, [r for r in tier if r.id not in own])]
    for w in [*core, *ordered]:
        if len(chosen) >= high:
            break
        if not any(clash(w, c) for c in chosen):
            chosen.append(w)
    return chosen if len(chosen) >= low else []
