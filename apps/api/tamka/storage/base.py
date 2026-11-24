"""The storage protocol and the audio key layout."""

import re
from dataclasses import dataclass, field
from typing import Literal, Protocol

SIGNED_URL_TTL_S = 3600
AUDIO_CONTENT_TYPE = "audio/ogg; codecs=opus"
# Keys are content-addressed (the hash is in the name), so an object never changes.
IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_HASH_RE = re.compile(r"^[0-9a-f]{12,64}$")


@dataclass(frozen=True)
class StoredObject:
    data: bytes
    content_type: str
    metadata: dict[str, str] = field(default_factory=dict)


class ObjectStore(Protocol):
    def put(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        metadata: dict[str, str] | None = None,
        cache_control: str | None = None,
    ) -> None: ...

    def head_metadata(self, key: str) -> dict[str, str] | None:
        """User metadata of `key`, or None if it doesn't exist."""
        ...

    def get(self, key: str) -> bytes | None:
        """The object's bytes, or None if it doesn't exist."""
        ...

    def presigned_get_url(self, key: str, expires_in: int = SIGNED_URL_TTL_S) -> str: ...

    def delete(self, key: str) -> None:
        """Remove `key`. Deleting a key that doesn't exist is not an error (idempotent)."""
        ...


# File extensions an audio key may end in: Opus (everything stored since P2: the TTS batch, the
# native uploader and transcoded reviewer recordings), and reviewer recordings stored as recorded
# before P2 (M7-08): WebM/Opus (Chrome, Firefox), Ogg/Opus, MP4/AAC (Safari). `python -m
# tamka.admin transcode-clips` turns those into Opus.
AUDIO_EXTENSIONS = frozenset({"opus", "webm", "ogg", "m4a"})


def audio_key(
    lang: str,
    target_id: str,
    source: Literal["native", "synthetic"],
    sha256: str,
    ext: str = "opus",
) -> str:
    """`audio/{lang}/{lexeme_or_item_id}/{source}-{sha[:12]}.{ext}` (docs/03 → Object storage)."""
    for part in (lang, target_id):
        if not _ID_RE.match(part):
            raise ValueError(f"unsafe key part: {part!r}")
    if not _HASH_RE.match(sha256):
        raise ValueError(f"not a hex sha256: {sha256!r}")
    if ext not in AUDIO_EXTENSIONS:
        raise ValueError(f"unknown audio extension: {ext!r}")
    return f"audio/{lang}/{target_id}/{source}-{sha256[:12]}.{ext}"
