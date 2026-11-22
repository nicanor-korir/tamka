"""Upload native-speaker recordings. Native audio always takes priority over synthetic audio.

    uv run python -m tamka_ml.tts.native <dir> --speaker "A. Speaker"

Each file in <dir> is named after the item or lexeme it voices: `<id>.<wav|m4a|mp3|ogg|opus|
flac|webm>`, e.g. `kln-nandi.chamgei.wav` or `ki.u01.l01.i05.m4a`. Every file is encoded to
Opus (24 kbps mono, ≤ 40 KB) and checked before anything is uploaded; an unknown id or an
oversize clip aborts the run. Uploads go to `audio/{lang}/{id}/native-{sha[:12]}.opus` with
`source='native'` and `speaker` = the credit shown to learners.

A lexeme recording is also registered for every item linked to that lexeme whose audio says
exactly the lexeme's text (e.g. a choose_meaning prompt "Chamgei"), so one recording per word
covers its lesson items. Registering native audio removes the target's synthetic rows.

Only record people who agreed to it (docs/09-DATA-ETHICS-PRIVACY.md). Learner audio is never
uploaded through this tool.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from tamka.models import Item, ItemLexeme, Lesson, Lexeme, Unit
from tamka.storage import AUDIO_CONTENT_TYPE, IMMUTABLE_CACHE_CONTROL, ObjectStore, audio_key
from tamka.text import nfc
from tamka_ml.tts.batch import Encoder, report
from tamka_ml.tts.encode import EncodedAudio, to_opus
from tamka_ml.tts.registry import load_targets, refresh_audio_status, register_asset
from tamka_ml.tts.targets import AudioTextError, TargetKind, item_audio_text

AUDIO_SUFFIXES = {".wav", ".m4a", ".mp3", ".ogg", ".opus", ".flac", ".webm", ".aac"}


@dataclass
class NativeResult:
    uploaded: int = 0
    registered: int = 0
    fanned_out: int = 0
    sizes: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class _Resolved:
    path: Path
    kind: TargetKind
    target_id: str
    lang: str


def _resolve(session: Session, files: list[Path]) -> list[_Resolved]:
    out: list[_Resolved] = []
    unknown: list[str] = []
    for f in files:
        target_id = nfc(f.stem)
        lex = session.get(Lexeme, target_id)
        if lex is not None:
            out.append(_Resolved(f, "lexeme", target_id, lex.lang))
            continue
        row = session.execute(
            select(Unit.lang)
            .select_from(Item)
            .join(Lesson, Item.lesson_id == Lesson.id)
            .join(Unit, Lesson.unit_id == Unit.id)
            .where(Item.id == target_id)
        ).first()
        if row is None:
            unknown.append(f.name)
        else:
            out.append(_Resolved(f, "item", target_id, row[0]))
    if unknown:
        raise LookupError(f"no item or lexeme with these ids: {', '.join(sorted(unknown))}")
    return out


def _items_saying(session: Session, lexeme_id: str, text: str) -> list[str]:
    """Items linked to the lexeme whose audio text is the lexeme's text."""
    want = nfc(text).strip().casefold()
    out = []
    q = select(Item).join(ItemLexeme, ItemLexeme.item_id == Item.id)
    for item in session.scalars(q.where(ItemLexeme.lexeme_id == lexeme_id).order_by(Item.id)):
        try:
            said = item_audio_text(item.type.value, item.prompt, item.answer)
        except AudioTextError:
            continue
        if said is not None and said.casefold() == want:
            out.append(item.id)
    return out


def _register(
    session: Session, kind: TargetKind, target_id: str, key: str, audio: EncodedAudio, speaker: str
) -> int:
    return int(
        register_asset(
            session,
            kind=kind,
            target_id=target_id,
            source="native",
            storage_key=key,
            sha256=audio.sha256,
            duration_ms=audio.duration_ms,
            speaker=speaker.strip(),
        )
    )


def upload_native(
    session: Session,
    store: ObjectStore,
    files: list[Path],
    *,
    speaker: str,
    encoder: Encoder = to_opus,
) -> NativeResult:
    if not speaker.strip():
        raise ValueError("--speaker is required: native audio is credited to its speaker")
    resolved = _resolve(session, files)
    encoded: dict[Path, EncodedAudio] = {r.path: encoder(r.path) for r in resolved}  # checks size
    result = NativeResult()
    for r in resolved:
        audio = encoded[r.path]
        key = audio_key(r.lang, r.target_id, "native", audio.sha256)
        if store.head_metadata(key) is None:
            store.put(
                key,
                audio.data,
                content_type=AUDIO_CONTENT_TYPE,
                cache_control=IMMUTABLE_CACHE_CONTROL,
                metadata={"source": "native"},
            )
            result.uploaded += 1
        result.sizes.append(len(audio.data))

        result.registered += _register(session, r.kind, r.target_id, key, audio, speaker)
        if r.kind == "lexeme":
            lex = session.get(Lexeme, r.target_id)
            assert lex is not None
            for item_id in _items_saying(session, r.target_id, lex.text):
                result.fanned_out += _register(session, "item", item_id, key, audio, speaker)
    refresh_audio_status(session, load_targets(session).items)
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("dir", type=Path)
    ap.add_argument("--speaker", required=True, help="credit shown to learners, e.g. 'A. Speaker'")
    args = ap.parse_args(argv)
    files = sorted(p for p in args.dir.iterdir() if p.suffix.lower() in AUDIO_SUFFIXES)
    if not files:
        print(f"no audio files in {args.dir}", file=sys.stderr)
        return 1

    from tamka.core.db import get_engine
    from tamka.storage import get_object_store

    with sessionmaker(bind=get_engine())() as session:
        result = upload_native(session, get_object_store(), files, speaker=args.speaker)
        session.commit()
        print(
            f"native: {len(files)} files, {result.uploaded} uploaded, {result.registered} "
            f"registered, {result.fanned_out} item links, max {max(result.sizes)} bytes"
        )
        print(json.dumps(report(session), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
