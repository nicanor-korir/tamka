"""Reviewer sign-up emails (P7; docs/09 → Reviewer interest).

- `offer_received`: to the applicant, "we got your offer". No links at all.
- `signup_notice`: to REVIEWER_SIGNUP_NOTIFY (the owner) and, since C-01 (A3), the language's
  leads: a new sign-up, with a link to /reviewer/applications. The applicant's email is in the
  body (masked for leads who aren't admins, as on the page), never in the subject.
- `invitation`: to an invited reviewer, with a one-time sign-in link that opens /reviewer.
- `role_granted`: to someone an admin granted a role in the console (A6, C-01): "You can now
  review <language>" (or "You're now an admin"), with the invitation's one-time sign-in link.
- `declined`: to a declined applicant (optional). No links.

Every send fails soft (`send_soft`): a provider error is logged without the address and never
loses a sign-up, an invitation or a decline.
"""

from __future__ import annotations

import html
import logging

import httpx

from tamka.auth.email import Email, EmailError, get_email_sender
from tamka.core.settings import Settings

log = logging.getLogger("tamka.email")

PROFICIENCY_LABEL = {"native": "native speaker", "fluent": "fluent, not native"}


def _html(paragraphs: list[str]) -> str:
    return "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in paragraphs)


def _email(to: str, subject: str, paragraphs: list[str], link: str | None = None) -> Email:
    text = "\n\n".join(paragraphs)
    body = _html(paragraphs)
    if link is not None:
        # The link is shown as itself, so the html and text bodies say the same thing.
        escaped = html.escape(link, quote=True)
        body = body.replace(html.escape(link), f'<a href="{escaped}">{escaped}</a>')
    return Email(to=to, subject=subject, text=text, html=body, link=link)


def offer_received(to: str, lang_name: str) -> Email:
    return _email(
        to,
        f"Thanks for offering to review {lang_name}",
        [
            f"Thank you for offering to help check {lang_name} on Tamka.",
            "Tamka only teaches what native speakers have checked. A lead reviewer for "
            f"{lang_name} will read your offer. If they invite you, you'll get another email "
            "with a link that signs you in to the reviewer desk.",
            "You don't need to do anything now. If this wasn't you, you can ignore this email.",
        ],
    )


def signup_notice(
    to: str,
    *,
    lang_name: str,
    applicant: str,
    proficiency: str | None,
    dialect: str | None,
    can_record: bool,
    note: str | None,
    link: str,
) -> Email:
    details = "\n".join(
        [
            f"Speaks it: {PROFICIENCY_LABEL.get(proficiency or '', 'not given')}",
            f"Dialect or area: {dialect or 'not given'}",
            f"Can record audio: {'yes' if can_record else 'no'}",
            f"Note: {note or 'none'}",
            f"Email: {applicant}",
        ]
    )
    return _email(
        to,
        f"New reviewer sign-up for {lang_name}",
        [
            f"Someone offered to review {lang_name} on Tamka.",
            details,
            f"Invite or decline them on the applications page (leads for {lang_name} and admins):",
            link,
        ],
        link=link,
    )


def invitation(to: str, *, lang_name: str, lead: bool, link: str, hours: int, web: str) -> Email:
    role = f"a lead reviewer for {lang_name}" if lead else f"a {lang_name} reviewer"
    return _email(
        to,
        f"You're invited to review {lang_name} on Tamka",
        [
            f"Thank you for offering to review {lang_name}. You're now {role} on Tamka.",
            "This link signs you in and opens the reviewer desk, with a short guide for new "
            f"reviewers. It works once, for {hours} hours:",
            link,
            f"If it has expired, sign in at {web}/save?intent=login with this email address, "
            f"then open {web}/reviewer.",
            "The rule that matters most: never approve something you're unsure of. Skip it, and "
            "another reviewer will see it.",
        ],
        link=link,
    )


def role_granted(
    to: str, *, role: str, lang_name: str | None, link: str, hours: int, web: str
) -> Email:
    """A6: an admin granted `role` (reviewer, lead or admin) on /admin/people. The link is the
    invitation's (one use, `hours` long) and opens the reviewer desk, or the console for admins."""
    if role == "admin":
        subject = "You're now an admin on Tamka"
        first = "You're now an admin on Tamka: you can run it from the admin console."
        opens = "the admin console"
        after = f"{web}/admin"
    else:
        subject = f"You can now review {lang_name} on Tamka"
        lead = (
            f" You're a lead reviewer for {lang_name}: your approval counts as two."
            if role == "lead"
            else ""
        )
        first = f"You can now review {lang_name} on Tamka.{lead}"
        opens = "the reviewer desk, with a short guide for new reviewers"
        after = f"{web}/reviewer"
    paragraphs = [
        first,
        f"This link signs you in and opens {opens}. It works once, for {hours} hours:",
        link,
        f"If it has expired, sign in at {web}/save?intent=login with this email address, "
        f"then open {after}.",
    ]
    if role != "admin":
        paragraphs.append(
            "The rule that matters most: never approve something you're unsure of. Skip it, and "
            "another reviewer will see it."
        )
    return _email(to, subject, paragraphs, link=link)


def declined(to: str, lang_name: str) -> Email:
    return _email(
        to,
        f"About reviewing {lang_name} on Tamka",
        [
            f"Thank you for offering to review {lang_name} on Tamka.",
            "We aren't adding reviewers from your offer right now, so we've deleted the details "
            "you sent us. You're welcome to offer again later, and to keep learning with Tamka.",
        ],
    )


def send_soft(settings: Settings, email: Email, kind: str) -> bool:
    """Send `email`; on any provider error log it (never the address) and return False."""
    try:
        get_email_sender(settings).send(email)
    except (EmailError, httpx.HTTPError, OSError) as exc:
        log.error("reviewer email failed", extra={"kind": kind, "error": str(exc)})
        return False
    return True
