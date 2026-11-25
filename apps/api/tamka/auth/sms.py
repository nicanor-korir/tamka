"""Outgoing text messages (M8-05 phone sign-in codes). Providers sit behind `SmsProvider`,
chosen by SMS_PROVIDER; empty (the default) = phone sign-in is off.

- `ConsoleSms` (dev, CI, e2e): logs the message (the code included, never the number); with
  SMS_OUTBOX_DIR set, also writes it as JSON so e2e tests can read the code. Refused outside
  local/test (it would log live codes).
- `AfricasTalkingSms`: Africa's Talking's SMS API (`AFRICASTALKING_USERNAME`, `…_API_KEY`,
  optional `…_SENDER_ID`). The username `sandbox` uses their sandbox.
- `TwilioSms`: Twilio's Messages API (`TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM`: a
  number, or a Messaging Service SID `MG…`).

Both HTTP adapters use plain httpx (no SDK), time out after 5 s connecting and 10 s in all, and
raise SmsError for any failure; its message names the provider and its status, never the number.
The phone number goes to the provider as a processor (docs/09-DATA-ETHICS-PRIVACY.md); nothing else
about the learner does. Tests mock the HTTP; CI never calls a provider.
"""

from __future__ import annotations

import itertools
import json
import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from tamka.core.settings import Settings

log = logging.getLogger("tamka.sms")
_counter = itertools.count()

AFRICASTALKING_URL = "https://api.africastalking.com/version1/messaging"
AFRICASTALKING_SANDBOX_URL = "https://api.sandbox.africastalking.com/version1/messaging"
# Processed, Sent, Queued (Africa's Talking's per-recipient status codes); anything else failed.
AFRICASTALKING_OK = frozenset({100, 101, 102})
TWILIO_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
SMS_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


@dataclass(frozen=True)
class Sms:
    to: str  # E.164
    text: str
    code: str | None = None  # the console outbox only (e2e reads it)


class SmsError(Exception):
    pass


class SmsProvider(Protocol):
    name: str

    def send(self, sms: Sms) -> None: ...


class ConsoleSms:
    name = "console"

    def __init__(self, outbox_dir: str | None = None) -> None:
        self.outbox = Path(outbox_dir) if outbox_dir else None

    def send(self, sms: Sms) -> None:
        # The number is personal data: log the text (dev only), never the recipient.
        log.info("sms (console)", extra={"text": sms.text})
        if self.outbox is not None:
            self.outbox.mkdir(parents=True, exist_ok=True)
            name = f"{time.time_ns()}-{next(_counter)}.json"
            (self.outbox / name).write_text(json.dumps(asdict(sms)), encoding="utf-8")


class _HttpSms:
    name = "http"

    def __init__(self, client: httpx.Client | None) -> None:
        self.client = client

    def _post(self, **kwargs: Any) -> httpx.Response:
        try:
            if self.client is not None:
                return self.client.post(**kwargs)
            with httpx.Client(timeout=SMS_TIMEOUT) as client:  # closed after each send
                return client.post(**kwargs)
        except httpx.HTTPError as exc:
            raise SmsError(f"{self.name} unreachable: {type(exc).__name__}") from exc


def _json(res: httpx.Response) -> dict[str, Any]:
    try:
        body = res.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


class AfricasTalkingSms(_HttpSms):
    name = "africastalking"

    def __init__(
        self,
        username: str,
        api_key: str,
        sender_id: str = "",
        client: httpx.Client | None = None,
    ) -> None:
        super().__init__(client)
        self.username = username
        self.api_key = api_key
        self.sender_id = sender_id
        self.url = AFRICASTALKING_SANDBOX_URL if username == "sandbox" else AFRICASTALKING_URL

    def send(self, sms: Sms) -> None:
        data = {"username": self.username, "to": sms.to, "message": sms.text}
        if self.sender_id:
            data["from"] = self.sender_id
        res = self._post(
            url=self.url,
            headers={"apiKey": self.api_key, "Accept": "application/json"},
            data=data,
        )
        if res.status_code >= 400:
            raise SmsError(f"africastalking returned {res.status_code}")
        recipients = _json(res).get("SMSMessageData", {}).get("Recipients") or []
        first = recipients[0] if recipients and isinstance(recipients[0], dict) else {}
        if first.get("statusCode") not in AFRICASTALKING_OK:
            # e.g. InvalidPhoneNumber, InsufficientBalance, InvalidSenderId (no number in it).
            status = str(first.get("status") or "no recipient")[:40]
            raise SmsError(f"africastalking refused the message: {status}")


class TwilioSms(_HttpSms):
    name = "twilio"

    def __init__(
        self,
        account_sid: str,
        auth_token: str,
        sender: str,
        client: httpx.Client | None = None,
    ) -> None:
        super().__init__(client)
        self.account_sid = account_sid
        self.auth_token = auth_token
        self.sender = sender

    def send(self, sms: Sms) -> None:
        data = {"To": sms.to, "Body": sms.text}
        if self.sender.startswith("MG"):
            data["MessagingServiceSid"] = self.sender
        else:
            data["From"] = self.sender
        res = self._post(
            url=TWILIO_URL.format(sid=self.account_sid),
            auth=(self.account_sid, self.auth_token),
            headers={"Accept": "application/json"},
            data=data,
        )
        if res.status_code >= 400:
            code = _json(res).get("code")
            suffix = f" (error {code})" if isinstance(code, int) else ""
            raise SmsError(f"twilio returned {res.status_code}{suffix}")


def get_sms_provider(settings: Settings) -> SmsProvider | None:
    """The configured provider; None when phone sign-in is off (SMS_PROVIDER empty). Settings
    has already checked the credentials (tamka.core.settings)."""
    if settings.sms_provider == "console":
        return ConsoleSms(settings.sms_outbox_dir)
    if settings.sms_provider == "africastalking":
        return AfricasTalkingSms(
            settings.africastalking_username,
            settings.africastalking_api_key,
            settings.africastalking_sender_id,
        )
    if settings.sms_provider == "twilio":
        return TwilioSms(
            settings.twilio_account_sid, settings.twilio_auth_token, settings.twilio_from
        )
    return None


def code_text(code: str, web_base_url: str) -> str:
    """The text with the code. Its last line is the origin-bound format (`@host #code`) Android
    Chrome's WebOTP reads, so the code can fill in by itself; iOS offers it from the keyboard."""
    host = urlsplit(web_base_url).hostname
    text = f"Your Tamka code is {code}. It expires in 10 minutes. Never share it with anyone."
    return f"{text}\n\n@{host} #{code}" if host else text
