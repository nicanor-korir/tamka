"""Own voices research (docs/12-OWN-VOICES.md): stock TTS on verified lesson text, checked by ASR.

Standard library only at import time. Model code (`backends`) needs the `gpu` extra.
"""

from pathlib import Path

VOICES_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = VOICES_DIR.parent.parent
DEFAULT_LOCK = VOICES_DIR / "models.lock"
DEFAULT_OUT = VOICES_DIR / "out"
DEFAULT_CONTENT = REPO_ROOT / "content"
SAMPLE_RATE = 24_000  # every stock clip is written at 24 kHz mono (the brief; Kakara's native rate)
