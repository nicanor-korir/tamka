"""Text → WAV with MMS-TTS (VITS). Needs the `tts` extra (torch + transformers).

    uv run --extra tts python -m tamka_ml.tts.synth
        --jobs .cache/tts/jobs.jsonl --out .cache/tts/wav

Reads the jobs written by `tamka_ml.tts.batch plan`, synthesises each distinct (text, model)
once and writes `<out>/<synth_key>.wav` (16-bit mono, the model's native 16 kHz). Existing WAVs
are kept, so re-runs only do new work. No database or bucket access: this step runs inside a
Linux container (no PyTorch wheels for macOS x86_64), the rest of the pipeline on the host.

Models: facebook/mms-tts-swh and facebook/mms-tts-kik, CC BY-NC 4.0 (non-commercial; the UI
labels the output "Synthetic voice"). Revisions are pinned in `targets.LICENSED_TTS_MODELS`.
"""

from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path
from typing import Any

from tamka_ml.tts.targets import LICENSED_TTS_MODELS, SynthJob, check_speakable

PEAK = 0.9  # normalise each clip's peak so loudness is consistent across items


def _seed_for(key: str) -> int:
    return int(key[:8], 16)


def synthesise(jobs: list[SynthJob], out_dir: Path) -> int:
    import torch
    from transformers import AutoTokenizer, VitsModel

    out_dir.mkdir(parents=True, exist_ok=True)
    todo: dict[str, SynthJob] = {}
    for job in jobs:
        if not (out_dir / f"{job.synth_key}.wav").exists():
            todo.setdefault(job.synth_key, job)
    loaded: dict[str, tuple[Any, Any]] = {}
    written = 0
    for key, job in todo.items():
        model_info = LICENSED_TTS_MODELS[job.model]
        if job.revision != model_info.revision:
            raise ValueError(f"{key}: revision {job.revision} isn't the pinned one")
        check_speakable(job.text, model_info)
        if job.model not in loaded:
            tok = AutoTokenizer.from_pretrained(job.model, revision=job.revision)
            model = VitsModel.from_pretrained(job.model, revision=job.revision).eval()
            loaded[job.model] = (tok, model)
        tok, model = loaded[job.model]
        torch.manual_seed(_seed_for(key))  # VITS samples noise; a fixed seed makes it repeatable
        inputs = tok(job.text, return_tensors="pt")
        with torch.no_grad():
            wav = model(**inputs).waveform[0]
        peak = float(wav.abs().max())
        if peak > 0:
            wav = wav * (PEAK / peak)
        pcm = (wav.clamp(-1, 1) * 32767).to(torch.int16).numpy().tobytes()
        tmp = out_dir / f"{key}.wav.part"
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(int(model.config.sampling_rate))
            w.writeframes(pcm)
        tmp.rename(out_dir / f"{key}.wav")
        written += 1
        print(f"synth {job.lang} {job.target_id}: {job.text!r} → {key}.wav", flush=True)
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--jobs", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    lines = args.jobs.read_text(encoding="utf-8").splitlines()
    jobs = [SynthJob.from_json(line) for line in lines if line.strip()]
    written = synthesise(jobs, args.out)
    print(f"{len(jobs)} jobs, {written} new WAVs in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
