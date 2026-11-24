"""M1-03 TTS batch: synthetic audio for sw and ki items and lexemes that have no native recording.

    uv run python -m tamka_ml.tts.batch plan   [--content ../content] [--work .cache/tts]
    (container) uv run --extra tts python -m tamka_ml.tts.synth --jobs ... --out ...
    uv run python -m tamka_ml.tts.batch apply  [--work .cache/tts]
    uv run --extra tts python -m tamka_ml.tts.batch run  # plan + synth + apply (Linux only)
    uv run python -m tamka_ml.tts.batch status # recompute items.audio_status and print a report

`plan` reads the database and the bucket and writes `<work>/jobs.jsonl`: one line per target
whose audio is missing or stale. `apply` encodes each WAV to Opus (24 kbps mono, ≤ 40 KB; any
oversize clip aborts the run before anything is uploaded), uploads it to
`audio/{lang}/{id}/synthetic-{sha[:12]}.opus`, records an `audio_assets` row
(`source='synthetic'`, `speaker='mms-tts-{code}@{revision}'`) and refreshes `items.audio_status`.

Nandi (and any language with `tts: null` in content/languages.json) is never synthesised: its
items get audio only from native recordings (`tamka_ml.tts.native`), otherwise `missing`.
Re-running is a no-op: a target is skipped when its synthetic clip came from the same text and
model revision (recorded in the object's metadata), or when it has a native recording.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from tamka.models import AudioAsset, Item, Lesson, Lexeme, Unit
from tamka.storage import AUDIO_CONTENT_TYPE, IMMUTABLE_CACHE_CONTROL, ObjectStore, audio_key
from tamka_ml.tts.encode import EncodedAudio, to_opus
from tamka_ml.tts.registry import (
    load_assets,
    load_targets,
    missing_by_lang,
    refresh_audio_status,
    register_asset,
)
from tamka_ml.tts.targets import (
    LICENSED_TTS_MODELS,
    Plan,
    SynthJob,
    TtsModel,
    plan_synthesis,
    tts_models_by_lang,
)

ML_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CONTENT = ML_DIR.parent / "content"
DEFAULT_WORK = ML_DIR / ".cache" / "tts"

Encoder = Callable[[Path], EncodedAudio]


def load_models(content_dir: Path) -> dict[str, TtsModel]:
    langs = json.loads((content_dir / "languages.json").read_text(encoding="utf-8"))
    return tts_models_by_lang(langs)


def plan_from_db(
    session: Session, store: ObjectStore, models: dict[str, TtsModel], langs: set[str] | None
) -> tuple[Plan, list[str]]:
    targets = load_targets(session, langs)
    plan = plan_synthesis(targets.all, load_assets(session), models, store.head_metadata)
    return plan, targets.errors


def write_jobs(jobs: Iterable[SynthJob], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(j.to_json() + "\n" for j in jobs), encoding="utf-8")


def read_jobs(path: Path) -> list[SynthJob]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [SynthJob.from_json(line) for line in lines if line.strip()]


@dataclass
class ApplyResult:
    uploaded: int = 0
    registered: int = 0
    skipped: int = 0
    sizes: list[int] = field(default_factory=list)
    status_changed: int = 0


def apply_jobs(
    session: Session,
    store: ObjectStore,
    jobs: list[SynthJob],
    wav_dir: Path,
    *,
    encoder: Encoder = to_opus,
) -> ApplyResult:
    """Encode → size check (all clips, before any upload) → upload → register → audio_status."""
    encoded: dict[str, EncodedAudio] = {}
    for job in jobs:
        if job.synth_key not in encoded:
            wav = wav_dir / f"{job.synth_key}.wav"
            if not wav.exists():
                raise FileNotFoundError(f"{wav} missing: run tamka_ml.tts.synth first")
            encoded[job.synth_key] = encoder(wav)  # raises AudioTooLargeError over 40 KB
    result = ApplyResult()
    for job in jobs:
        audio = encoded[job.synth_key]
        model = LICENSED_TTS_MODELS[job.model]
        key = audio_key(job.lang, job.target_id, "synthetic", audio.sha256)
        if store.head_metadata(key) is None:
            store.put(
                key,
                audio.data,
                content_type=AUDIO_CONTENT_TYPE,
                cache_control=IMMUTABLE_CACHE_CONTROL,
                metadata={
                    "source": "synthetic",
                    "text-sha256": job.text_sha256,
                    "model": job.model,
                    "model-revision": job.revision,
                    "licence": model.licence.replace(" ", "-"),
                },
            )
            result.uploaded += 1
        result.sizes.append(len(audio.data))
        if register_asset(
            session,
            kind=job.kind,
            target_id=job.target_id,
            source="synthetic",
            storage_key=key,
            sha256=audio.sha256,
            duration_ms=audio.duration_ms,
            speaker=model.speaker,
            # Owner, 2026-11-24: Kiswahili is native-only and MMS-TTS is non-commercial, so MMS
            # clips are kept for research and never served (docs/12).
            listen_status="retired",
        ):
            result.registered += 1
        else:
            result.skipped += 1
    result.status_changed = refresh_audio_status(session, load_targets(session).items)["changed"]
    return result


def report(session: Session) -> dict[str, object]:
    by_source: Counter[str] = Counter()
    for lang, source, n in session.execute(
        select(Lexeme.lang, AudioAsset.source, func.count())
        .select_from(AudioAsset)
        .join(Lexeme, AudioAsset.lexeme_id == Lexeme.id)
        .group_by(Lexeme.lang, AudioAsset.source)
    ):
        by_source[f"lexeme/{lang}/{source.value}"] += n
    for lang, source, n in session.execute(
        select(Unit.lang, AudioAsset.source, func.count())
        .select_from(AudioAsset)
        .join(Item, AudioAsset.item_id == Item.id)
        .join(Lesson, Item.lesson_id == Lesson.id)
        .join(Unit, Lesson.unit_id == Unit.id)
        .group_by(Unit.lang, AudioAsset.source)
    ):
        by_source[f"item/{lang}/{source.value}"] += n
    return {
        "assets": dict(sorted(by_source.items())),
        "items_missing_audio": missing_by_lang(session),
        "verified_items_missing_audio": missing_by_lang(session, verified_only=True),
    }


def _session() -> Session:
    from tamka.core.db import get_engine

    return sessionmaker(bind=get_engine(), expire_on_commit=False)()


def _store() -> ObjectStore:
    from tamka.storage import get_object_store

    return get_object_store()


def _print_plan(plan: Plan, errors: list[str]) -> None:
    by_lang = Counter(j.lang for j in plan.jobs)
    no_tts = Counter(t.lang for t in plan.no_tts)
    print(
        f"plan: {len(plan.jobs)} to synthesise {dict(by_lang)}, {plan.up_to_date} up to date, "
        f"{plan.native} native, no TTS (native only) {dict(no_tts)}"
    )
    for e in [*errors, *plan.errors]:
        print(f"error: {e}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("command", choices=["plan", "apply", "run", "status"])
    ap.add_argument("--content", type=Path, default=DEFAULT_CONTENT)
    ap.add_argument("--work", type=Path, default=DEFAULT_WORK, help="jobs.jsonl and wav/ live here")
    ap.add_argument("--lang", action="append", help="limit to these languages (repeatable)")
    args = ap.parse_args(argv)
    jobs_path, wav_dir = args.work / "jobs.jsonl", args.work / "wav"
    langs = set(args.lang) if args.lang else None
    failed = False

    with _session() as session:
        if args.command in {"plan", "run"}:
            plan, errors = plan_from_db(session, _store(), load_models(args.content), langs)
            _print_plan(plan, errors)
            write_jobs(plan.jobs, jobs_path)
            print(f"wrote {jobs_path}")
            failed = bool(errors or plan.errors)
        if args.command == "run":
            from tamka_ml.tts.synth import synthesise

            synthesise(read_jobs(jobs_path), wav_dir)
        if args.command in {"apply", "run"}:
            result = apply_jobs(session, _store(), read_jobs(jobs_path), wav_dir)
            session.commit()
            biggest = max(result.sizes, default=0)
            print(
                f"apply: {result.uploaded} uploaded, {result.registered} registered, "
                f"{result.skipped} already registered, max {biggest} bytes, "
                f"{result.status_changed} audio_status changes"
            )
        if args.command == "status":
            changed = refresh_audio_status(session, load_targets(session).items)["changed"]
            session.commit()
            print(f"status: {changed} audio_status changes")
        print(json.dumps(report(session), indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
