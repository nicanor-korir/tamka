"""What needs audio, what it says, and which (licensed) TTS model may speak it. No I/O here."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from tamka.text import nfc

TargetKind = Literal["item", "lexeme"]


@dataclass(frozen=True)
class TtsModel:
    """A TTS model allowed by the licence register (docs/06-ML-AND-EVALS.md → Licence register)."""

    repo_id: str
    revision: str  # pinned Hugging Face commit, so re-runs are reproducible
    licence: str
    # Letters the tokenizer knows (its vocab.json). Anything else would be silently dropped.
    alphabet: frozenset[str]

    @property
    def speaker(self) -> str:
        """`audio_assets.speaker` for synthetic audio: `mms-tts-{code}@{revision}` (docs/06 §5)."""
        return f"{self.repo_id.split('/')[-1]}@{self.revision}"


_LATIN = "abcdefghijklmnopqrstuvwxyz"

# CC BY-NC 4.0: non-commercial only (CLAUDE.md rule 6), and the UI must label output
# "Synthetic voice". Alphabets copied from each model's vocab.json at the pinned revision.
LICENSED_TTS_MODELS: dict[str, TtsModel] = {
    "facebook/mms-tts-swh": TtsModel(
        repo_id="facebook/mms-tts-swh",
        revision="c66a113bf598cd86fe1dfd3c0b5b56d4caa4e6f5",
        licence="CC BY-NC 4.0",
        alphabet=frozenset(_LATIN),
    ),
    "facebook/mms-tts-kik": TtsModel(
        repo_id="facebook/mms-tts-kik",
        revision="063336ad2feb161690834f94d3a2b53ccdb06c91",
        licence="CC BY-NC 4.0",
        alphabet=frozenset(_LATIN + "ĩũ"),
    ),
}


class AudioTextError(ValueError):
    """Text the model can't speak faithfully. We fail rather than guess (CLAUDE.md)."""


def tts_models_by_lang(languages: Iterable[Mapping[str, Any]]) -> dict[str, TtsModel]:
    """`content/languages.json` → {lang: model}. Languages with `tts: null` (Nandi) get none.

    A model that isn't in the licence register is an error, not a silent skip.
    """
    out: dict[str, TtsModel] = {}
    for lang in languages:
        repo = lang.get("tts")
        if repo is None:
            continue
        if repo not in LICENSED_TTS_MODELS:
            raise ValueError(f"{lang['code']}: TTS model {repo!r} has no licence-register entry")
        out[str(lang["code"])] = LICENSED_TTS_MODELS[repo]
    return out


def needs_audio(item_type: str, prompt: Mapping[str, Any]) -> bool:
    return bool(prompt.get("audio")) or item_type == "listen_type"


def item_audio_text(
    item_type: str, prompt: Mapping[str, Any], answer: Mapping[str, Any]
) -> str | None:
    """The words the item's audio speaks (NFC), or None if it needs no audio.

    listen_type: the first accepted answer (that's what the learner hears and types).
    Anything else with `prompt.audio`: the prompt text (choose_meaning, speak_compare).
    """
    if not needs_audio(item_type, prompt):
        return None
    if item_type == "listen_type":
        accepted = answer.get("accepted") or []
        text = accepted[0] if accepted else None
    else:
        text = prompt.get("text")
    if not isinstance(text, str) or not nfc(text).strip():
        raise AudioTextError(f"{item_type} item needs audio but has no text to speak")
    return str(nfc(text)).strip()


_DIGIT = re.compile(r"\d")


def check_speakable(text: str, model: TtsModel) -> None:
    """Every letter must be in the model's alphabet (the VITS tokenizer drops unknown ones,
    which would e.g. turn ĩ into nothing). Digits must be spelled out by content authors."""
    if _DIGIT.search(text):
        raise AudioTextError(f"{text!r}: spell numerals out in the content (docs/06 §5)")
    unknown = {c for c in text.lower() if c.isalpha() and c not in model.alphabet}
    if unknown:
        raise AudioTextError(f"{text!r}: {model.repo_id} can't say {sorted(unknown)}")


def text_sha256(text: str) -> str:
    return hashlib.sha256(nfc(text).encode("utf-8")).hexdigest()


def synth_key(text: str, model: TtsModel) -> str:
    """Identifies one synthesis (text and model revision); the WAV file name in the work dir."""
    return hashlib.sha256(f"{model.speaker}\n{nfc(text)}".encode()).hexdigest()[:24]


@dataclass(frozen=True)
class AudioTarget:
    """An item or lexeme that may need audio."""

    kind: TargetKind
    id: str
    lang: str
    text: str | None  # what the audio says; None if it needs none (or has no usable text)
    needs_audio: bool = True
    trust: str = "verified"


@dataclass(frozen=True)
class AssetInfo:
    source: Literal["native", "synthetic"]
    storage_key: str
    speaker: str | None
    sha256: str


@dataclass(frozen=True)
class SynthJob:
    kind: TargetKind
    target_id: str
    lang: str
    text: str
    text_sha256: str
    model: str
    revision: str
    synth_key: str

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, line: str) -> SynthJob:
        return cls(**json.loads(line))


@dataclass
class Plan:
    jobs: list[SynthJob] = field(default_factory=list)
    up_to_date: int = 0
    native: int = 0
    no_tts: list[AudioTarget] = field(default_factory=list)  # e.g. Nandi without a recording
    errors: list[str] = field(default_factory=list)


MetadataLookup = Callable[[str], Mapping[str, str] | None]


def plan_synthesis(
    targets: Iterable[AudioTarget],
    assets: Mapping[tuple[TargetKind, str], list[AssetInfo]],
    models: Mapping[str, TtsModel],
    head_metadata: MetadataLookup,
) -> Plan:
    """Decide which targets need a new synthetic clip.

    Skips: targets needing no audio; targets with a native recording (native always wins);
    languages with no TTS model (Nandi: native only); targets whose current synthetic clip was
    made from the same text by the same model revision (checked via the object's metadata).
    """
    plan = Plan()
    for t in targets:
        if t.text is None or t.trust == "rejected":
            continue
        existing = assets.get((t.kind, t.id), [])
        if any(a.source == "native" for a in existing):
            plan.native += 1
            continue
        model = models.get(t.lang)
        if model is None:
            plan.no_tts.append(t)
            continue
        try:
            check_speakable(t.text, model)
        except AudioTextError as exc:
            plan.errors.append(f"{t.kind} {t.id}: {exc}")
            continue
        want = text_sha256(t.text)
        current = [
            a
            for a in existing
            if a.source == "synthetic"
            and a.speaker == model.speaker
            and (head_metadata(a.storage_key) or {}).get("text-sha256") == want
        ]
        if current:
            plan.up_to_date += 1
            continue
        plan.jobs.append(
            SynthJob(
                kind=t.kind,
                target_id=t.id,
                lang=t.lang,
                text=t.text,
                text_sha256=want,
                model=model.repo_id,
                revision=model.revision,
                synth_key=synth_key(t.text, model),
            )
        )
    return plan


def item_audio_status(target: AudioTarget, has_asset: bool) -> str:
    """`items.audio_status`: not_needed | missing | ready (docs/04)."""
    if not target.needs_audio:
        return "not_needed"
    return "ready" if has_asset else "missing"
