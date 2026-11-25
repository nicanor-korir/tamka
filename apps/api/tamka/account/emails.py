"""The account-deletion confirmation email (M8-03; docs/09 → User rights).

Sent when a deletion is scheduled, with the date it becomes final and how to restore the account
before then. It fails soft: a provider error is logged without the address and never undoes the
deletion request. No tracking, one link (the sign-in page; a sign-in link would expire long before
the date). `Email.link` is left empty for the same reason.
"""

from __future__ import annotations

import html
import logging
from datetime import UTC, datetime

import httpx

from tamka.auth.email import Email, EmailError, get_email_sender
from tamka.core.settings import Settings

log = logging.getLogger("tamka.email")


def long_date(at: datetime) -> str:
    """The date as in "24 December 2026", in UTC (the date the daily job finalises it)."""
    at = at.astimezone(UTC)
    return f"{at.day} {at:%B %Y}"


def deletion_scheduled(to: str, *, due_at: datetime, final_action: str, web: str) -> Email:
    date = long_date(due_at)
    link = f"{web.rstrip('/')}/save?intent=login"
    after = (
        "After that your email address is removed from the account and your voice recordings "
        "are deleted. Answers and reviews you gave stay, without your name, so the course and "
        "its numbers stay right."
        if final_action == "anonymise"
        else "After that you can't sign in to it or restore it. Tamka keeps what it holds about "
        "the account, including your email address, but never uses the account again. You can "
        "sign up again with the same email as a new learner."
    )
    paragraphs = [
        "You asked us to delete your Tamka account. It is closed now: you're signed out "
        f"everywhere. On {date} the deletion becomes final.",
        "Changed your mind? Until then you can restore it: sign in with this email address and "
        "choose Restore.",
        link,
        after,
        "If you didn't ask for this, sign in, restore your account and tell us.",
    ]
    text = "\n\n".join(paragraphs)
    escaped = html.escape(link, quote=True)
    body = "".join(
        f'<p><a href="{escaped}">{escaped}</a></p>' if p == link else f"<p>{html.escape(p)}</p>"
        for p in paragraphs
    )
    return Email(
        to=to,
        subject=f"Your Tamka account will be deleted on {date}",
        text=text,
        html=body,
        # Not a sign-in link: `link` stays empty so nothing mistakes the page for one.
        link=None,
    )


def send_soft(settings: Settings, email: Email) -> bool:
    try:
        get_email_sender(settings).send(email)
    except (EmailError, httpx.HTTPError, OSError) as exc:
        log.error("account email failed", extra={"kind": "deletion_scheduled", "error": str(exc)})
        return False
    return True
