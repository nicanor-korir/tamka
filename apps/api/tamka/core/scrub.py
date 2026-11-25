"""Scrubbing personal data and credentials out of text (M7-03; CLAUDE.md rule 5).

- `scrub`: for log lines. The JSON log formatter runs it on every string it writes: email
  addresses, phone numbers in E.164 (M8-05), credentials (bearer tokens, `token=`/`password=`/S3
  signatures, Tamka's cookies), signed tokens (itsdangerous sessions, JWTs) and public IP
  addresses are replaced with a placeholder. Ids stay (a request id or an account-deletion hash
  is how an operator follows a log), and so do loopback and private (RFC 1918) addresses: the
  server's own Docker network.
- `scrub_message`: stricter, for error messages Tamka keeps (`error_events`, /admin/errors) and
  messages browsers send: also query strings, UUIDs, long hex and long numbers, so the stored
  text carries no identifier and the same error groups together. At most 300 characters.
- `fingerprint`: groups errors: a hash of the source, the kind, the message with digits and
  quoted values folded, and the route.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re

MESSAGE_MAX = 300

_EMAIL = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)+")
_AUTH = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
_SECRET_PARAM = re.compile(
    r"(?i)\b(token|access_token|refresh_token|id_token|api_key|apikey|secret|password|passwd"
    r"|signature|x-amz-signature|x-amz-credential|x-amz-security-token|tamka_session|tamka_csrf"
    r"|csrf_token|x-csrf-token)(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s&,;\"')]+)"
)
# itsdangerous (sessions, lesson tokens; a leading "." when zlib-compressed) and JWTs: base64
# JSON ("ey…", or "eJ…" compressed), then two more dot-separated parts.
_SIGNED = re.compile(r"\.?\be[yJ][A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{8,}")
# M8-05: a phone number in E.164 (how `users.phone` holds it), e.g. inside a database error.
_PHONE = re.compile(r"(?<![\w+])\+[1-9]\d{7,14}\b")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6 = re.compile(r"\b(?:[0-9A-Fa-f]{1,4}:){4,7}[0-9A-Fa-f]{1,4}\b")
_INTERNAL = tuple(
    ipaddress.ip_network(n)
    for n in ("0.0.0.0/32", "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)

_QUERY = re.compile(r"(https?://[^\s?#\"']+|/[\w./-]*)\?[^\s#\"']*")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")
_HEX = re.compile(r"\b[0-9a-fA-F]{16,}\b")
_LONG_NUMBER = re.compile(r"\+?\d{6,}")
_SPACES = re.compile(r"\s+")

_DIGITS = re.compile(r"\d+")
_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")


def _ipv4(match: re.Match[str]) -> str:
    try:
        ip = ipaddress.ip_address(match.group(0))
    except ValueError:  # e.g. 999.1.1.1: not an address
        return match.group(0)
    return match.group(0) if any(ip in net for net in _INTERNAL) else "[ip]"


def scrub(text: str) -> str:
    """Emails, phone numbers, credentials, signed tokens and public IPs replaced (log lines)."""
    text = _AUTH.sub(lambda m: f"{m.group(1)} [redacted]", text)
    text = _SECRET_PARAM.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", text)
    text = _SIGNED.sub("[token]", text)
    text = _EMAIL.sub("[email]", text)
    text = _PHONE.sub("[phone]", text)
    text = _IPV6.sub("[ip]", text)
    return _IPV4.sub(_ipv4, text)


def scrub_message(text: str, limit: int = MESSAGE_MAX) -> str:
    """`scrub`, then query strings, UUIDs, long hex and long numbers; one line, ≤ `limit`."""
    text = scrub(text)
    text = _QUERY.sub(lambda m: f"{m.group(1)}?[query]", text)
    text = _UUID.sub("[id]", text)
    text = _HEX.sub("[hex]", text)
    text = _LONG_NUMBER.sub("[n]", text)
    text = _SPACES.sub(" ", text).strip()
    return text[:limit]


def route_template(path: str) -> str:
    """A browser path as a route: no query or fragment, and segments that look like ids (a digit,
    or longer than 24 characters) as `:id`, so `/lesson/sw.u01.l01?x=1` → `/lesson/:id`."""
    path = path.split("?", 1)[0].split("#", 1)[0]
    parts = []
    for seg in path.split("/"):
        if seg and (any(c.isdigit() for c in seg) or len(seg) > 24 or "@" in seg):
            parts.append(":id")
        else:
            parts.append(seg)
    return ("/".join(parts) or "/")[:200]


def fingerprint(source: str, kind: str, message: str, route: str | None) -> str:
    """16 hex characters; the same error (digits and quoted values aside) on the same route."""
    folded = _QUOTED.sub("?", _DIGITS.sub("0", message))
    raw = f"{source}|{kind}|{folded}|{route or ''}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]
