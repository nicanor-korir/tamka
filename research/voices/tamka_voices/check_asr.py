"""Transcribe each stock clip with ASR and score Kiswahili clips by character error rate.

Runs on the GPU machine after synth_stock.py:

    uv run --extra gpu python -m tamka_voices.check_asr

Kiswahili clips: whisper-large-v3 and sauti-asr, each with a CER against the text the clip was
meant to say. Nandi clips: whisper-large-v3's transcript only. Whisper has no Kalenjin, so it
decodes with the Swahili token (as the Kalenjin Whisper fine-tunes do, docs/06 §8.3); the result
is recorded with the note "not reliable - no Kalenjin recogniser yet" and **no number**.

A checker the lock doesn't allow (sauti-asr is `blocked`: licence unresolved) is recorded per
clip as `status: blocked` with the reason, and never downloaded or run.

Writes `out/asr.jsonl`, one row per (clip, checker). Existing rows for the same model revision
are kept unless --force.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tamka_voices import DEFAULT_LOCK, DEFAULT_OUT
from tamka_voices.backends import AsrBackend
from tamka_voices.cer import cer
from tamka_voices.lock import Lock, LockError, ModelPin, load_lock
from tamka_voices.synth_stock import read_jsonl, write_jsonl

CHECKERS: dict[str, tuple[str, ...]] = {
    "sw": ("whisper-large-v3", "sauti-asr"),
    "kln-nandi": ("whisper-large-v3",),
}
# Whisper's `language` argument. Kalenjin has no Whisper token: Swahili is the stand-in.
LANGUAGE_TOKEN: dict[str, str] = {"sw": "swahili", "kln-nandi": "swahili"}
SCORED_LANGS = frozenset({"sw"})
NANDI_NOTE = "not reliable - no Kalenjin recogniser yet"

AsrFactory = Callable[[ModelPin, Path], AsrBackend]


def _key(row: dict[str, Any]) -> tuple[str, str]:
    return row["clip_id"], row["checker"]


def run(
    out_dir: Path,
    lock: Lock,
    make_backend: AsrFactory,
    force: bool = False,
    log: Callable[[str], None] = print,
) -> list[dict[str, Any]]:
    clips = read_jsonl(out_dir / "manifest.jsonl")
    if not clips:
        raise FileNotFoundError(f"no clips in {out_dir / 'manifest.jsonl'}: run synth_stock first")
    asr_path = out_dir / "asr.jsonl"
    rows = {_key(r): r for r in read_jsonl(asr_path)}
    backends: dict[str, AsrBackend] = {}
    for clip in clips:
        lang = clip["language"]
        for checker in CHECKERS.get(lang, ()):
            key = (clip["id"], checker)
            base: dict[str, Any] = {
                "clip_id": clip["id"],
                "checker": checker,
                "language": lang,
                "text": clip["text"],
            }
            try:
                pin = lock.model(checker)
            except LockError as exc:
                entry = lock.models.get(checker)
                rows[key] = {
                    **base,
                    "repo_id": entry.repo_id if entry else None,
                    "revision": entry.revision if entry else None,
                    "status": entry.status if entry else "unknown",
                    "transcript": None,
                    "cer": None,
                    "note": str(exc),
                }
                continue
            old = rows.get(key)
            done = old and old.get("revision") == pin.revision and old["status"] != "blocked"
            if done and not force:
                continue
            if checker not in backends:
                backends[checker] = make_backend(pin, out_dir / "models" / pin.name)
            token = LANGUAGE_TOKEN[lang]
            transcript = backends[checker].transcribe(out_dir / clip["file"], token)
            scored = lang in SCORED_LANGS
            rows[key] = {
                **base,
                "repo_id": pin.repo_id,
                "revision": pin.revision,
                "language_token": token,
                "transcript": transcript,
                "status": "scored" if scored else "not_reliable",
                # An empty transcript scores 1.0 (every character missed).
                "cer": round(cer(clip["text"], transcript), 4) if scored else None,
                "note": "" if scored else NANDI_NOTE,
            }
            write_jsonl(asr_path, list(rows.values()))
            shown = f"CER {rows[key]['cer']:.3f}" if rows[key]["cer"] is not None else NANDI_NOTE
            log(f"{clip['id']} [{checker}]: {transcript!r} ({shown})")
    write_jsonl(asr_path, list(rows.values()))
    log(summary(list(rows.values()), clips))
    return list(rows.values())


def summary(rows: list[dict[str, Any]], clips: list[dict[str, Any]]) -> str:
    """Mean CER per (model, voice, checker) over scored clips only. Nandi never gets a number."""
    by_clip = {c["id"]: c for c in clips}
    groups: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for r in rows:
        if r["cer"] is not None and r["clip_id"] in by_clip:
            clip = by_clip[r["clip_id"]]
            groups[(clip["model"], clip["voice"], r["checker"])].append(r["cer"])
    lines = ["mean CER (Kiswahili clips only):"]
    for (model, voice, checker), values in sorted(groups.items()):
        mean = sum(values) / len(values)
        lines.append(f"  {model}/{voice} by {checker}: {mean:.3f} (n={len(values)})")
    if any(c["language"] == "kln-nandi" for c in clips):
        lines.append(f"  Nandi: transcripts only, {NANDI_NOTE}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    from tamka_voices.backends import make_asr

    lock = load_lock(args.lock)
    run(args.out, lock, lambda pin, model_dir: make_asr(lock, pin, model_dir), force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
