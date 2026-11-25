"""Phone numbers for SMS sign-in (M8-05): E.164, with Kenya (+254) as the default country.

No phone library: the forms Kenyans type are few, and every other country needs its own `+`
code. Accepted:

- international: `+254 712 345 678`, `00254712345678`, `+254 0712 345 678` (the trunk 0 kept
  after the country code is dropped), and any other `+<country><number>` of 8 to 15 digits;
- Kenyan local: `0712 345 678`, `0112 345 678`, `712345678`, `254712345678`.

Spaces, hyphens, dots, slashes and brackets are ignored; full-width digits are folded (NFKC).
A Kenyan number must be a mobile one (`+2547…` or `+2541…`, 9 digits after 254): landlines can't
receive a text. Other countries are only checked for E.164's shape; `country_allowed` decides
which may get a code (PHONE_COUNTRIES, Kenya only by default: docs/05 → Phone sign-in).
"""

from __future__ import annotations

import re
import unicodedata

KENYA = "254"
_SEPARATORS = re.compile(r"[\s\-./()\u00a0\u2010-\u2015]")  # spaces, NBSP, dashes
_E164 = re.compile(r"\+[1-9]\d{7,14}")
_KENYA_MOBILE = re.compile(r"\+254[17]\d{8}")
MASK = "•"


class PhoneError(ValueError):
    """Not a phone number Tamka can text. The message is safe to show."""


def normalise_phone(raw: str) -> str:
    """The number in E.164 (`+254712345678`), or PhoneError."""
    text = _SEPARATORS.sub("", unicodedata.normalize("NFKC", raw).strip())
    if text.startswith("+"):
        digits, international = text[1:], True
    elif text.startswith("00"):
        digits, international = text[2:], True
    else:
        digits, international = text, False
    if not digits or not (digits.isascii() and digits.isdigit()):
        raise PhoneError("Enter a phone number using digits, like 0712 345 678.")
    if international:
        if digits.startswith(KENYA + "0"):
            digits = KENYA + digits[len(KENYA) + 1 :]
    elif len(digits) == 10 and digits.startswith("0"):
        digits = KENYA + digits[1:]
    elif len(digits) == 9:
        digits = KENYA + digits
    elif not (len(digits) == 12 and digits.startswith(KENYA)):
        raise PhoneError(
            "Enter a Kenyan mobile number like 0712 345 678, or a number with its country "
            "code, like +254 712 345 678."
        )
    e164 = "+" + digits
    if not _E164.fullmatch(e164):
        raise PhoneError("That doesn't look like a phone number. Check it and try again.")
    if e164.startswith("+" + KENYA) and not _KENYA_MOBILE.fullmatch(e164):
        raise PhoneError("Enter a Kenyan mobile number, like 0712 345 678.")
    return e164


def country_allowed(e164: str, countries: list[str]) -> bool:
    """Whether a code may be texted to this number: its country calling code is listed."""
    return any(e164.startswith("+" + c) for c in countries if c)


def mask_phone(e164: str) -> str:
    """What /settings shows: `+254 7•• ••• 678` (Kenya), `+44•••••••123` otherwise."""
    digits = e164.lstrip("+")
    if digits.startswith(KENYA) and len(digits) == 12:
        national = digits[len(KENYA) :]
        return f"+{KENYA} {national[0]}{MASK * 2} {MASK * 3} {national[-3:]}"
    return f"+{digits[:2]}{MASK * max(len(digits) - 5, 1)}{digits[-3:]}"


def format_phone(e164: str) -> str:
    """For people to read: `+254 712 345 678` (Kenya); other numbers as they are."""
    digits = e164.lstrip("+")
    if digits.startswith(KENYA) and len(digits) == 12:
        n = digits[len(KENYA) :]
        return f"+{KENYA} {n[:3]} {n[3:6]} {n[6:]}"
    return e164
