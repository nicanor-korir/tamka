"""Stock audio for verified lesson text: Kiswahili with Sauti TTS, Nandi with Kakara.

Runs on the GPU machine after fetch_models.py:

    uv run --extra gpu python -m tamka_voices.synth_stock            # sw and kln-nandi

Reads the verified (signed) words and sentences in content/ (see `content.py`), synthesises each
with the stock model for its language, in every voice the model has, and writes
`out/clips/<lang>/<model>/<voice>/<target id>.wav` (16-bit mono, 24 kHz) plus
`out/manifest.jsonl`, one row per clip: id, text, language, model, revision, seconds and how it
was made. Existing clips are kept (re-runs only do new work) unless --force.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tamka_voices import DEFAULT_CONTENT, DEFAULT_LOCK, DEFAULT_OUT, SAMPLE_RATE
from tamka_voices.audio import write_wav
from tamka_voices.backends import TtsBackend
from tamka_voices.cer import cer
from tamka_voices.content import TextTarget, verified_targets
from tamka_voices.lock import Lock, LockError, ModelPin, load_lock

# The stock model per language (docs/12-OWN-VOICES.md). Sheng would use Sauti too, but content/
# has no verified Sheng yet.
STOCK_TTS: dict[str, str] = {"sw": "sauti-tts", "kln-nandi": "kakara"}
DEFAULT_LANGS = ("sw", "kln-nandi")

TtsFactory = Callable[[ModelPin, Path], TtsBackend]
# ASR gate (the Sauti card: "use the retry loop … one check-ASR pass is far cheaper than shipping
# bad audio"; its benchmark uses up to 4 attempts). Wav path → transcript.
Transcriber = Callable[[Path], str]
GATED_LANGS = frozenset({"sw"})  # Nandi has no Kalenjin recogniser, so it is never gated


@dataclass(frozen=True)
class Gate:
    transcribe: Transcriber
    checker: str  # the lock name of the ASR model, recorded in the manifest
    max_attempts: int = 4
    accept_cer: float = 0.1


def clip_seed(clip_id: str) -> int:
    return int(hashlib.sha256(clip_id.encode()).hexdigest()[:8], 16)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def write_jsonl(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    tmp.replace(path)


def _is_current(row: dict[str, Any] | None, target: TextTarget, pin: ModelPin, out: Path) -> bool:
    return (
        row is not None
        and row["text"] == target.text
        and row["revision"] == pin.revision
        and (out / row["file"]).exists()
    )


def run(
    content_dir: Path,
    out_dir: Path,
    lock: Lock,
    make_backend: TtsFactory,
    langs: Sequence[str] = DEFAULT_LANGS,
    force: bool = False,
    log: Callable[[str], None] = print,
    gate: Gate | None = None,
) -> list[dict[str, Any]]:
    """Synthesise every verified target; returns the manifest rows (also written to disk).

    With a `gate`, each Kiswahili clip is transcribed after synthesis; a take whose CER is above
    `accept_cer` is re-rolled with a new seed, up to `max_attempts`, and the lowest-CER take is
    kept. Every attempt's CER is recorded in the manifest (`params.gate`).
    """
    pins: dict[str, ModelPin] = {}
    for lang in langs:
        if lang not in STOCK_TTS:
            raise LockError(f"no stock TTS model for {lang!r} (have {sorted(STOCK_TTS)})")
        pin = lock.model(STOCK_TTS[lang])  # raises if blocked or pending
        if lang not in pin.langs:
            raise LockError(f"{pin.name} is not registered for {lang}")
        pins[lang] = pin

    manifest_path = out_dir / "manifest.jsonl"
    rows = {r["id"]: r for r in read_jsonl(manifest_path)}
    backends: dict[str, TtsBackend] = {}
    made = kept = 0
    for target in verified_targets(content_dir, langs):
        pin = pins[target.lang]
        if pin.name not in backends:
            backends[pin.name] = make_backend(pin, out_dir / "models" / pin.name)
        backend = backends[pin.name]
        for voice in backend.voices:
            clip_id = f"{target.id}.{pin.name}.{voice}"
            if not force and _is_current(rows.get(clip_id), target, pin, out_dir):
                kept += 1
                continue
            rel = Path("clips") / target.lang / pin.name / voice / f"{target.id}.wav"
            gated = gate is not None and target.lang in GATED_LANGS
            attempts = gate.max_attempts if gate is not None and gated else 1
            best: tuple[float, bytes, int, float, dict[str, Any]] | None = None
            cers: list[float] = []
            for attempt in range(attempts):
                seed = clip_seed(clip_id) + 1000 * attempt
                samples, rate, params = backend.synthesize(target.text, voice, seed)
                if rate != SAMPLE_RATE:
                    raise ValueError(
                        f"{pin.name} returned {rate} Hz; stock clips are {SAMPLE_RATE} Hz"
                    )
                seconds = write_wav(out_dir / rel, samples, rate)
                if gate is None or not gated:
                    break
                score = cer(target.text, gate.transcribe(out_dir / rel))
                cers.append(round(score, 4))
                if best is None or score < best[0]:
                    best = (score, (out_dir / rel).read_bytes(), seed, seconds, params)
                if score <= gate.accept_cer:
                    break
            if gate is not None and gated and best is not None:
                score, wav_bytes, seed, seconds, params = best
                (out_dir / rel).write_bytes(wav_bytes)
                params = {
                    **params,
                    "gate": {
                        "checker": gate.checker,
                        "max_attempts": gate.max_attempts,
                        "accept_cer": gate.accept_cer,
                        "cers": cers,
                        "kept_cer": round(score, 4),
                    },
                }
            rows[clip_id] = {
                "id": clip_id,
                "target_id": target.id,
                "text": target.text,
                "language": target.lang,
                "model": pin.name,
                "repo_id": pin.repo_id,
                "revision": pin.revision,
                "licence": pin.licence,
                "voice": voice,
                "seconds": round(seconds, 3),
                "sample_rate": rate,
                "file": rel.as_posix(),
                "sources": target.sources,
                "seed": seed,
                "params": params,
                "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            write_jsonl(manifest_path, list(rows.values()))  # after every clip: safe to resume
            made += 1
            log(f"{clip_id}: {target.text!r} → {rel} ({seconds:.2f} s)")
    log(f"done: {made} new clip(s), {kept} kept; manifest {manifest_path}")
    return list(rows.values())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--content", type=Path, default=DEFAULT_CONTENT)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    ap.add_argument("--langs", nargs="+", default=list(DEFAULT_LANGS))
    ap.add_argument("--force", action="store_true", help="re-synthesise clips that exist")
    ap.add_argument("--compile", action="store_true", help="torch.compile Dia (slow warm-up)")
    ap.add_argument(
        "--asr-gate",
        metavar="CHECKER",
        help="re-roll Kiswahili takes whose CER by this ASR model (e.g. whisper-large-v3) is high",
    )
    ap.add_argument("--gate-attempts", type=int, default=4)
    ap.add_argument("--gate-cer", type=float, default=0.1)
    args = ap.parse_args(argv)
    from tamka_voices.backends import make_asr, make_tts

    lock = load_lock(args.lock)
    try:
        gate = None
        if args.asr_gate:
            pin = lock.model(args.asr_gate)
            asr = make_asr(lock, pin, args.out / "models" / pin.name)
            gate = Gate(
                transcribe=lambda wav: asr.transcribe(wav, "swahili"),
                checker=pin.name,
                max_attempts=args.gate_attempts,
                accept_cer=args.gate_cer,
            )
        run(
            args.content,
            args.out,
            lock,
            lambda pin, model_dir: make_tts(lock, pin, model_dir, compile_model=args.compile),
            langs=args.langs,
            force=args.force,
            gate=gate,
        )
    except LockError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
