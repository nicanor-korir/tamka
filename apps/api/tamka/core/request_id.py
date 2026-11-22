"""Request ids: ULIDs, carried in a contextvar so logs and errors can include them."""

import os
import re
import time
from contextvars import ContextVar

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


def new_ulid() -> str:
    """48-bit ms timestamp + 80 random bits, Crockford base32 (26 chars)."""
    value = (int(time.time() * 1000) << 80) | int.from_bytes(os.urandom(10), "big")
    chars = []
    for _ in range(26):
        chars.append(_CROCKFORD[value & 31])
        value >>= 5
    return "".join(reversed(chars))


def accept_or_new(incoming: str | None) -> str:
    """Trust a client/proxy-supplied id only if it is a well-formed ULID."""
    if incoming and _ULID_RE.match(incoming.upper()):
        return incoming.upper()
    return new_ulid()
