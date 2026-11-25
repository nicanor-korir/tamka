"""The voice recording studio: the owner records their own voice for a future TTS fine-tune.

Local only (docs/12-OWN-VOICES.md → Recording studio, research/voices/studio/README.md):

- a standard-library HTTP server bound to 127.0.0.1 (never 0.0.0.0) serves one page and takes
  WAV uploads into the git-ignored `research/voices/studio/recordings/` folder;
- the script is verified lesson text (`build_script`) plus the owner's own lines;
- nothing is uploaded anywhere, no model is downloaded, nothing here needs a GPU.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tamka_voices import REPO_ROOT, VOICES_DIR

STUDIO_DIR = VOICES_DIR / "studio"
SCRIPTS_DIR = STUDIO_DIR / "scripts"
RECORDINGS_DIR = STUDIO_DIR / "recordings"
STATIC_DIR = STUDIO_DIR / "static"
EVALS_DIR = REPO_ROOT / "evals" / "sets"
LEXICON_DIR = REPO_ROOT / "content" / "lexicon"

# Studio languages, in the order the page offers them (owner, 2026-11-24: Kiswahili first).
LANGS: dict[str, dict[str, str]] = {
    "sw": {"name": "Kiswahili", "html_lang": "sw"},
    # BCP 47 has no "kln-nandi"; Nandi's own ISO 639-3 code is "niq".
    "kln-nandi": {"name": "Nandi (Kalenjin)", "html_lang": "niq"},
}


@dataclass(frozen=True)
class StudioPaths:
    """Every folder the studio reads or writes; tests point these at a tmp dir."""

    scripts: Path = SCRIPTS_DIR
    recordings: Path = RECORDINGS_DIR
    static: Path = STATIC_DIR
    evals: Path = EVALS_DIR
    lexicon: Path = LEXICON_DIR  # content/lexicon/<lang>.jsonl (export-clips maps lines to words)
