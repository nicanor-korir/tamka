"""Helpers for the studio tests: a tmp studio, synthetic takes, requests without a socket.

Script texts here are fixture strings or words already verified in content/ ("Habari",
"Asante sana"); the tests write no new Kiswahili or Nandi text.
"""

from __future__ import annotations

import array
import json
import math
import random
from pathlib import Path
from typing import Any

from tamka_voices.studio import STATIC_DIR, StudioPaths
from tamka_voices.studio.server import Response, StudioApp
from tamka_voices.studio.wavcheck import encode_wav

PORT = 8765
HOST_HEADERS = {"host": f"127.0.0.1:{PORT}", "origin": f"http://127.0.0.1:{PORT}"}
RATE = 48_000

SW_SCRIPT = (
    "id\ttext\tgloss_en\tsource\n"
    "sw-a\tHabari\thello\tsw.habari\n"
    "sw-b\tAsante sana\tthank you very much\tsw.asante_sana\n"
    "sw-c\tChamgei\thello (fixture: same text as the eval set line)\towner\n"
)


def make_paths(tmp_path: Path, scripts: dict[str, str] | None = None) -> StudioPaths:
    paths = StudioPaths(
        scripts=tmp_path / "scripts",
        recordings=tmp_path / "recordings",
        static=STATIC_DIR,
        evals=tmp_path / "evals",
    )
    for lang, body in (scripts or {"sw": SW_SCRIPT}).items():
        (paths.scripts / lang).mkdir(parents=True, exist_ok=True)
        (paths.scripts / lang / "00-test.tsv").write_text(body, "utf-8")
    return paths


def write_clean_eval(paths: StudioPaths, refs: list[str]) -> Path:
    path = paths.evals / "sw-kln-nandi" / "clean.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {"id": f"sw-kln-nandi.clean.{n:04d}", "src": "Fixture source", "refs": [ref]}
        for n, ref in enumerate(refs, 1)
    ]
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    return path


def sine(seconds: float, amp: float, freq: float = 220.0, rate: int = RATE) -> list[float]:
    return [amp * math.sin(2 * math.pi * freq * i / rate) for i in range(int(seconds * rate))]


def noise(seconds: float, amp: float, rate: int = RATE, seed: int = 1) -> list[float]:
    rng = random.Random(seed)
    return [amp * (2 * rng.random() - 1) for _ in range(int(seconds * rate))]


def to_int16(signal: list[float]) -> array.array[int]:
    return array.array("h", (round(max(-1.0, min(1.0, s)) * 32767) for s in signal))


def take_wav(
    lead: float = 0.3, speech: float = 1.0, tail: float = 0.3, amp: float = 0.3, rate: int = RATE
) -> bytes:
    """A clean synthetic take: near-silence, a tone, near-silence."""
    signal = (
        noise(lead, 0.0002, rate) + sine(speech, amp, rate=rate) + noise(tail, 0.0002, rate, seed=2)
    )
    return encode_wav(to_int16(signal), rate)


def get(app: StudioApp, path: str, headers: dict[str, str] | None = None) -> Response:
    return app.handle("GET", path, headers if headers is not None else HOST_HEADERS)


def post_json(
    app: StudioApp, path: str, data: Any, headers: dict[str, str] | None = None
) -> Response:
    h = {**HOST_HEADERS, "content-type": "application/json", **(headers or {})}
    return app.handle("POST", path, h, json.dumps(data).encode())


def post_take(app: StudioApp, query: str, wav: bytes, ctype: str = "audio/wav") -> Response:
    return app.handle("POST", f"/api/take?{query}", {**HOST_HEADERS, "content-type": ctype}, wav)


def consent(app: StudioApp, speaker: str = "owner") -> Response:
    return post_json(
        app, "/api/consent", {"speaker": speaker, "answers": {"adult": True, "train_tts": True}}
    )
