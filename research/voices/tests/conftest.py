"""Fakes for the model calls, so every test runs on a laptop without PyTorch or a GPU."""

from __future__ import annotations

import json
import math
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from tamka_voices import DEFAULT_LOCK, SAMPLE_RATE
from tamka_voices.lock import Lock, load_lock


def write_content(root: Path) -> Path:
    """A tiny content/ tree: verified, pending, unsigned and rejected entries in sw and Nandi."""
    (root / "lexicon").mkdir(parents=True)
    (root / "sw").mkdir()
    (root / "kln-nandi").mkdir()
    sw_lex = [
        {
            "id": "sw.habari",
            "lang": "sw",
            "text": "Habari",
            "trust": "verified",
            "reviewed_by": ["owner"],
        },
        {"id": "sw.pending", "lang": "sw", "text": "Pending word", "trust": "pending_review"},
        {"id": "sw.unsigned", "lang": "sw", "text": "Unsigned word", "trust": "verified"},
    ]
    kln_lex = [
        {
            "id": "kln-nandi.chamgei",
            "lang": "kln-nandi",
            "text": "Chamgei",
            "trust": "verified",
            "reviewed_by": ["owner"],
        },
    ]
    for name, rows in (("sw", sw_lex), ("kln-nandi", kln_lex)):
        lines = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        (root / "lexicon" / f"{name}.jsonl").write_text(lines, "utf-8")
    sw_unit = {
        "id": "sw.u01",
        "lang": "sw",
        "lessons": [
            {
                "id": "sw.u01.l01",
                "items": [
                    {
                        "id": "sw.i1",
                        "type": "choose_meaning",
                        "prompt": {"text": "Habari", "audio": True},
                        "answer": {},
                        "trust": "verified",
                        "reviewed_by": ["owner"],
                    },
                    {
                        "id": "sw.i2",
                        "type": "listen_type",
                        "prompt": {"text": "Listen"},
                        "answer": {"accepted": ["Habari yako?", "Habari yako"]},
                        "trust": "verified",
                        "reviewed_by": ["owner"],
                    },
                    {
                        "id": "sw.i3",
                        "type": "choose_target",
                        "prompt": {"text": "Thank you"},
                        "answer": {},
                        "trust": "verified",
                        "reviewed_by": ["owner"],
                    },
                    {
                        "id": "sw.i4",
                        "type": "listen_type",
                        "prompt": {},
                        "answer": {"accepted": ["Rejected text"]},
                        "trust": "rejected",
                        "reviewed_by": ["owner"],
                    },
                ],
            }
        ],
    }
    kln_unit = {
        "id": "kln-nandi.u01",
        "lang": "kln-nandi",
        "lessons": [
            {
                "id": "kln-nandi.u01.l01",
                "items": [
                    # NFD on purpose: the reader must NFC it.
                    {
                        "id": "kln.i1",
                        "type": "choose_meaning",
                        "prompt": {"text": "Fixture i\u0303?", "audio": True},
                        "answer": {},
                        "trust": "verified",
                        "reviewed_by": ["owner"],
                    },
                ],
            }
        ],
    }
    (root / "sw" / "unit-01.json").write_text(json.dumps(sw_unit, ensure_ascii=False), "utf-8")
    (root / "kln-nandi" / "unit-01.json").write_text(
        json.dumps(kln_unit, ensure_ascii=False), "utf-8"
    )
    return root


@pytest.fixture
def content_dir(tmp_path: Path) -> Path:
    return write_content(tmp_path / "content")


@pytest.fixture
def lock(tmp_path: Path) -> Lock:
    """A copy of the real models.lock, so tests see the real statuses (sauti-asr blocked)."""
    path = tmp_path / "models.lock"
    shutil.copy(DEFAULT_LOCK, path)
    return load_lock(path)


def tone(seconds: float, rate: int = SAMPLE_RATE) -> list[float]:
    return [0.5 * math.sin(2 * math.pi * 220 * i / rate) for i in range(int(seconds * rate))]


class FakeTts:
    def __init__(self, voices: Sequence[str], rate: int = SAMPLE_RATE) -> None:
        self.voices = tuple(voices)
        self.rate = rate
        self.calls: list[tuple[str, str, int]] = []

    def synthesize(
        self, text: str, voice: str, seed: int
    ) -> tuple[Sequence[float], int, dict[str, Any]]:
        self.calls.append((text, voice, seed))
        return tone(0.25), self.rate, {"fake": True}


class FakeAsr:
    def __init__(self, heard: dict[str, str]) -> None:
        self.heard = heard
        self.calls: list[tuple[Path, str]] = []

    def transcribe(self, wav: Path, language: str) -> str:
        self.calls.append((wav, language))
        return self.heard.get(wav.stem, "")
