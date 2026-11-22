"""Text rules shared by the loader, search and grading (CLAUDE.md rule 3: NFC everywhere).

`nfc` is applied on input and before storage. `fold` maps ĩ→i, ũ→u etc. for accent-insensitive
search and diacritic-tolerant comparison; it is never applied to stored display text.
"""

import re
import unicodedata
from typing import Any

_SPACES = re.compile(r"\s+")


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def nfc_deep(value: Any) -> Any:
    """NFC-normalise every string (keys and values) in a JSON-like structure."""
    if isinstance(value, str):
        return nfc(value)
    if isinstance(value, list):
        return [nfc_deep(v) for v in value]
    if isinstance(value, dict):
        return {nfc(k): nfc_deep(v) for k, v in value.items()}
    return value


def fold(s: str) -> str:
    """Casefold, strip combining marks (NFD → drop combining marks → NFC), collapse spaces."""
    decomposed = unicodedata.normalize("NFD", s)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _SPACES.sub(" ", unicodedata.normalize("NFC", stripped)).strip().casefold()
