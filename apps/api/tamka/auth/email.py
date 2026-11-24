"""Outgoing email (M3-06 magic links). Providers sit behind `EmailSender`.

- `ConsoleSender` (dev, CI): logs the message; with EMAIL_OUTBOX_DIR set, also writes it as JSON
  so e2e tests can read the link.
- `ResendSender` (production): Resend HTTP API. The learner's email address goes to Resend as a
  processor (docs/09-DATA-ETHICS-PRIVACY.md); nothing else about the learner does.
"""

from __future__ import annotations

import itertools
import json
import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

import httpx

from tamka.core.settings import Settings

log = logging.getLogger("tamka.email")
RESEND_URL = "https://api.resend.com/emails"
_counter = itertools.count()


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    text: str
    html: str
    link: str | None = None


class EmailError(Exception):
    pass


class EmailSender(Protocol):
    def send(self, email: Email) -> None: ...


class ConsoleSender:
    def __init__(self, outbox_dir: str | None = None) -> None:
        self.outbox = Path(outbox_dir) if outbox_dir else None

    def send(self, email: Email) -> None:
        # The address is PII: log only that a message went out, never to whom.
        log.info("email (console)", extra={"subject": email.subject, "link": email.link})
        if self.outbox is not None:
            self.outbox.mkdir(parents=True, exist_ok=True)
            name = f"{time.time_ns()}-{next(_counter)}.json"
            (self.outbox / name).write_text(json.dumps(asdict(email)), encoding="utf-8")


RESEND_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class ResendSender:
    def __init__(self, api_key: str, sender: str, client: httpx.Client | None = None) -> None:
        self.api_key = api_key
        self.sender = sender
        self.client = client

    def send(self, email: Email) -> None:
        """Raises EmailError for any failure, a network one included (S-01: a timeout or a
        refused connection used to escape as a 500 instead of 503 email_unavailable)."""
        try:
            if self.client is not None:
                res = self._post(self.client, email)
            else:
                with httpx.Client(timeout=RESEND_TIMEOUT) as client:  # closed after each send
                    res = self._post(client, email)
        except httpx.HTTPError as exc:
            # The exception names Resend's URL, never the recipient.
            raise EmailError(f"Resend unreachable: {type(exc).__name__}") from exc
        if res.status_code >= 400:
            raise EmailError(f"Resend returned {res.status_code}")

    def _post(self, client: httpx.Client, email: Email) -> httpx.Response:
        return client.post(
            RESEND_URL,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "from": self.sender,
                "to": [email.to],
                "subject": email.subject,
                "text": email.text,
                "html": email.html,
            },
        )


def get_email_sender(settings: Settings) -> EmailSender:
    if settings.email_provider == "resend":
        if not settings.resend_api_key:
            raise EmailError("EMAIL_PROVIDER=resend needs RESEND_API_KEY")
        return ResendSender(settings.resend_api_key, settings.email_from)
    return ConsoleSender(settings.email_outbox_dir)


def magic_link_email(to: str, link: str) -> Email:
    text = (
        "Here's your Tamka sign-in link. It works once and expires in 15 minutes.\n\n"
        f"{link}\n\nIf you didn't ask for this, you can ignore this email."
    )
    html = (
        "<p>Here's your Tamka sign-in link. It works once and expires in 15 minutes.</p>"
        f'<p><a href="{link}">Save my progress</a></p>'
        "<p>If you didn't ask for this, you can ignore this email.</p>"
    )
    return Email(to=to, subject="Your Tamka sign-in link", text=text, html=html, link=link)
