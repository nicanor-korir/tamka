"""M8-05: phone number + SMS code sign-in. Phone numbers, the SMS providers (mocked HTTP; CI never
calls a provider), and the API: off by default, codes, limits, brute force, expiry, reuse, no
account enumeration, the S-01 takeover property, adding and removing a phone, deletion."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from tamka.account import deletion
from tamka.auth import phone as phone_api
from tamka.auth.phone_number import (
    PhoneError,
    country_allowed,
    format_phone,
    mask_phone,
    normalise_phone,
)
from tamka.auth.session import Learner, encode_session
from tamka.auth.sms import (
    AFRICASTALKING_SANDBOX_URL,
    AFRICASTALKING_URL,
    AfricasTalkingSms,
    ConsoleSms,
    Sms,
    SmsError,
    TwilioSms,
    code_text,
    get_sms_provider,
)
from tamka.core.db import get_session
from tamka.core.scrub import scrub
from tamka.core.settings import Settings, get_settings
from tamka.main import create_app
from tamka.models import Guest, PhoneCode, User
from tamka.storage import InMemoryObjectStore, get_object_store
from tests.dbutil import FIXTURE_CONTENT, loaded_template, scratch_database
from tests.test_lessons_api import SECRET

KE = "+254712345678"
T0 = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)

# ───────────── phone numbers ─────────────


@pytest.mark.parametrize(
    "raw",
    [
        "0712345678",
        "0712 345 678",
        "0712-345-678",
        "(0712) 345.678",
        "712345678",
        "254712345678",
        "+254712345678",
        "+254 712 345 678",
        "+254 0712 345 678",  # the trunk 0 kept after the country code
        "00254712345678",
        "\uff10\uff17\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18",  # full-width digits
        " 0712\u00a0345\u2011678 ",  # a no-break space and a non-breaking hyphen
    ],
)
def test_kenyan_forms_normalise_to_e164(raw: str) -> None:
    assert normalise_phone(raw) == KE


def test_safaricom_01_numbers_and_other_countries() -> None:
    assert normalise_phone("0112 345 678") == "+254112345678"
    assert normalise_phone("+1 (415) 555-2671") == "+14155552671"
    assert normalise_phone("+44 7700 900123") == "+447700900123"


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "07123456",  # too short
        "071234567890",  # too long for a local number
        "0201234567",  # a Nairobi landline: can't receive a text
        "+254 20 1234567",
        "+2547123456789",  # a digit too many
        "+0712345678",  # no country code starts with 0
        "+1234567",  # under E.164's 8 digits
        "+1234567890123456",  # over 15
        "0712 345 67a",
        "\u0660\u0667\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668",  # Arabic-Indic digits
        "07123456781; DROP TABLE users",
    ],
)
def test_invalid_numbers_are_refused(raw: str) -> None:
    with pytest.raises(PhoneError):
        normalise_phone(raw)


def test_masking_formatting_and_countries() -> None:
    assert mask_phone(KE) == "+254 7•• ••• 678"
    assert mask_phone("+447700900123") == "+44•••••••123"
    assert format_phone(KE) == "+254 712 345 678"
    assert format_phone("+447700900123") == "+447700900123"
    assert country_allowed(KE, ["254"])
    assert not country_allowed("+14155552671", ["254"])
    assert country_allowed("+14155552671", ["254", "1"])
    assert not country_allowed(KE, [""])


# ───────────── settings ─────────────


def test_phone_sign_in_is_off_by_default() -> None:
    s = Settings(session_secret=SECRET)
    assert s.sms_provider == "" and not s.phone_enabled
    assert get_sms_provider(s) is None
    assert s.phone_country_codes == ["254"]


def test_provider_credentials_are_checked_at_startup() -> None:
    with pytest.raises(ValidationError, match="AFRICASTALKING_API_KEY"):
        Settings(session_secret=SECRET, sms_provider="africastalking", africastalking_username="u")
    with pytest.raises(ValidationError, match="TWILIO_FROM"):
        Settings(
            session_secret=SECRET,
            sms_provider="twilio",
            twilio_account_sid="AC1",
            twilio_auth_token="t",
        )
    with pytest.raises(ValidationError, match="PHONE_COUNTRIES"):
        Settings(session_secret=SECRET, sms_provider="console", phone_countries="kenya")
    ok = Settings(
        session_secret=SECRET,
        sms_provider="africastalking",
        africastalking_username="tamka",
        africastalking_api_key="k",
        phone_countries="+254, 255 256",
    )
    assert ok.phone_enabled and ok.phone_country_codes == ["254", "255", "256"]
    assert isinstance(get_sms_provider(ok), AfricasTalkingSms)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_the_console_provider_is_refused_outside_dev(env: str) -> None:
    with pytest.raises(ValidationError, match="SMS_PROVIDER=console"):
        Settings(
            env=env,  # type: ignore[arg-type]
            session_secret="s" * 32,
            email_provider="resend",
            resend_api_key="re_x",
            sms_provider="console",
        )


def test_the_phone_key_is_derived_and_separate() -> None:
    a = Settings(session_secret="a" * 32).phone_key
    assert a == Settings(session_secret="a" * 32).phone_key
    assert a != Settings(session_secret="b" * 32).phone_key
    assert a != Settings(session_secret="a" * 32).analytics_key


# ───────────── providers (mocked HTTP) ─────────────


def mock_client(handler: Any) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def form(request: httpx.Request) -> dict[str, str]:
    return dict(httpx.QueryParams(request.content.decode()))


def test_africas_talking_posts_the_message() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            201,
            json={
                "SMSMessageData": {
                    "Message": "Sent to 1/1 Total Cost: KES 0.8000",
                    "Recipients": [{"statusCode": 101, "number": KE, "status": "Success"}],
                }
            },
        )

    AfricasTalkingSms("tamka", "atsk_key", "TAMKA", mock_client(handler)).send(
        Sms(to=KE, text="Your Tamka code is 123456.")
    )
    (req,) = seen
    assert str(req.url) == AFRICASTALKING_URL
    assert req.headers["apiKey"] == "atsk_key" and req.headers["Accept"] == "application/json"
    assert form(req) == {
        "username": "tamka",
        "to": KE,
        "message": "Your Tamka code is 123456.",
        "from": "TAMKA",
    }


def test_africas_talking_sandbox_and_no_sender_id() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            201, json={"SMSMessageData": {"Recipients": [{"statusCode": 102, "status": "Queued"}]}}
        )

    AfricasTalkingSms("sandbox", "k", client=mock_client(handler)).send(Sms(to=KE, text="x"))
    assert str(seen[0].url) == AFRICASTALKING_SANDBOX_URL and "from" not in form(seen[0])


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, text="The supplied authentication is invalid"),
        httpx.Response(
            201,
            json={
                "SMSMessageData": {
                    "Recipients": [
                        {"statusCode": 403, "number": KE, "status": "InvalidPhoneNumber"}
                    ]
                }
            },
        ),
        httpx.Response(201, json={"SMSMessageData": {"Message": "InvalidSenderId"}}),
        httpx.Response(201, text="not json"),
    ],
    ids=["unauthorised", "refused", "no-recipients", "not-json"],
)
def test_africas_talking_failures_are_sms_errors(response: httpx.Response) -> None:
    sender = AfricasTalkingSms("tamka", "k", client=mock_client(lambda _: response))
    with pytest.raises(SmsError) as caught:
        sender.send(Sms(to=KE, text="x"))
    assert "712345678" not in str(caught.value)


def test_twilio_posts_the_message() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"sid": "SM1", "status": "queued"})

    TwilioSms("AC123", "tok", "+15005550006", mock_client(handler)).send(Sms(to=KE, text="hi"))
    TwilioSms("AC123", "tok", "MG999", mock_client(handler)).send(Sms(to=KE, text="hi"))
    first, second = seen
    assert str(first.url) == "https://api.twilio.com/2010-04-01/Accounts/AC123/Messages.json"
    assert first.headers["Authorization"] == httpx.BasicAuth("AC123", "tok")._auth_header
    assert form(first) == {"To": KE, "Body": "hi", "From": "+15005550006"}
    assert form(second) == {"To": KE, "Body": "hi", "MessagingServiceSid": "MG999"}


def test_twilio_failures_are_sms_errors() -> None:
    bad = httpx.Response(400, json={"code": 21211, "message": f"The 'To' number {KE} is not valid"})
    with pytest.raises(SmsError, match="twilio returned 400 \\(error 21211\\)") as caught:
        TwilioSms("AC1", "t", "+1500", mock_client(lambda _: bad)).send(Sms(to=KE, text="x"))
    assert "712345678" not in str(caught.value)


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")], ids=["down", "slow"]
)
def test_provider_network_errors_are_sms_errors(error: httpx.HTTPError) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise error

    for sender in (
        AfricasTalkingSms("tamka", "k", client=mock_client(handler)),
        TwilioSms("AC1", "t", "+1500", mock_client(handler)),
    ):
        with pytest.raises(SmsError, match="unreachable"):
            sender.send(Sms(to=KE, text="x"))


def test_console_provider_writes_the_outbox(tmp_path: Path) -> None:
    ConsoleSms(str(tmp_path)).send(Sms(to=KE, text="Your Tamka code is 123456.", code="123456"))
    (file,) = tmp_path.glob("*.json")
    assert json.loads(file.read_text()) == {
        "to": KE,
        "text": "Your Tamka code is 123456.",
        "code": "123456",
    }


def test_the_text_carries_the_code_and_the_web_otp_line() -> None:
    text = code_text("042137", "https://tamka.example.org")
    assert "Your Tamka code is 042137." in text
    assert text.splitlines()[-1] == "@tamka.example.org #042137"
    assert len(text) <= 160  # one SMS


def test_logs_never_carry_a_phone_number() -> None:
    line = scrub(f"duplicate key: Key (phone)=({KE}) already exists; call +1 415 555 2671")
    assert "712345678" not in line and "[phone]" in line
    assert scrub("request 01JABCDEF took 1234567890 ms") == "request 01JABCDEF took 1234567890 ms"


# ───────────── the API ─────────────

db_only = pytest.mark.usefixtures("require_db")


@pytest.fixture(scope="module")
def template() -> Iterator[str]:
    with loaded_template("tamka_test_phone_tpl", FIXTURE_CONTENT) as url:
        yield url


@pytest.fixture
def engine(template: str) -> Iterator[Engine]:
    with scratch_database("tamka_test_phone", template=template) as url:
        eng = create_engine(url)
        yield eng
        eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session


@pytest.fixture
def outbox(tmp_path: Path) -> Path:
    return tmp_path / "sms"


@pytest.fixture(autouse=True)
def _fresh_limits() -> None:
    phone_api.code_ip_limiter.reset()
    phone_api.verify_ip_limiter.reset()


class Clock:
    """Moves `tamka.auth.phone.utcnow` (codes, limits) and the deletion clock together."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, at: datetime = T0) -> None:
        self.now = at
        monkeypatch.setattr(phone_api, "utcnow", lambda: self.now)
        monkeypatch.setattr(deletion, "utcnow", lambda: self.now)

    def tick(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    return Clock(monkeypatch)


class Api:
    """Browsers against one database, with phone sign-in on (console provider) unless told."""

    def __init__(self, engine: Engine, outbox: Path) -> None:
        self.engine = engine
        self.outbox = outbox

    def browser(self, *, guest: bool = True, **settings: Any) -> TestClient:
        app = create_app()

        def session() -> Iterator[Session]:
            with Session(self.engine, expire_on_commit=False) as s:
                yield s

        conf = Settings(
            session_secret=SECRET,
            fsrs_fuzzing=False,
            email_provider="console",
            web_base_url="http://web.test",
            **{
                "sms_provider": "console",
                "sms_outbox_dir": str(self.outbox),
                # The per-number limits are what most tests check; S-01's per-IP one has its own.
                "phone_codes_per_hour_per_ip": 1000,
                **settings,
            },
        )
        app.dependency_overrides[get_session] = session
        app.dependency_overrides[get_settings] = lambda: conf
        app.dependency_overrides[get_object_store] = InMemoryObjectStore
        client = TestClient(app)
        if guest:
            assert client.post("/v1/session/guest").status_code == 200
            client.headers["X-CSRF-Token"] = client.cookies["tamka_csrf"]
        return client

    def texts(self) -> list[dict[str, str]]:
        files = sorted(self.outbox.glob("*.json")) if self.outbox.exists() else []
        return [json.loads(f.read_text()) for f in files]

    def last_code(self, to: str = KE) -> str:
        mine = [t for t in self.texts() if t["to"] == to]
        assert mine, "no text in the outbox"
        return mine[-1]["code"]


@pytest.fixture
def api(engine: Engine, outbox: Path) -> Api:
    return Api(engine, outbox)


def ask(c: TestClient, phone: str = KE) -> Any:
    return c.post("/v1/auth/phone/code", json={"phone": phone})


def verify(c: TestClient, code: str, phone: str = KE) -> Any:
    return c.post("/v1/auth/phone/verify", json={"phone": phone, "code": code})


def error(res: Any) -> tuple[int, str]:
    return res.status_code, res.json()["error"]["code"]


def enrol(c: TestClient, lang: str = "sw") -> None:
    res = c.post(
        "/v1/enrolments", json={"lang": lang, "goal": "travel", "daily_min": 10, "level": "new"}
    )
    assert res.status_code == 200, res.text


def as_user(api: Api, user_id: uuid.UUID) -> TestClient:
    """A browser signed in to an existing account (an email one, say)."""
    c = api.browser(guest=False)
    c.cookies.set(
        "tamka_session", encode_session(Learner("user", user_id), Settings(session_secret=SECRET))
    )
    c.cookies.set("tamka_csrf", "csrf")
    c.headers["X-CSRF-Token"] = "csrf"
    return c


def sign_in_by_phone(api: Api, phone: str = KE) -> TestClient:
    c = api.browser()
    assert ask(c, phone).status_code == 200
    res = verify(c, api.last_code(phone), phone)
    assert res.status_code == 200, res.text
    c.headers["X-CSRF-Token"] = c.cookies["tamka_csrf"]
    return c


@db_only
def test_off_by_default_everything_answers_404(api: Api) -> None:
    c = api.browser(sms_provider="")
    assert c.get("/v1/auth/methods").json() == {"methods": ["email"]}
    assert error(ask(c)) == (404, "phone_sign_in_off")
    assert error(verify(c, "123456")) == (404, "phone_sign_in_off")
    assert api.texts() == []


@db_only
def test_methods_lists_phone_when_a_provider_is_set(api: Api) -> None:
    c = api.browser(guest=False)
    assert c.get("/v1/auth/methods").json() == {
        "methods": ["email", "phone"],
        "phone_countries": ["254"],
    }


@db_only
def test_a_code_is_texted_and_only_hashes_are_stored(api: Api, db: Session, clock: Clock) -> None:
    c = api.browser()
    res = ask(c, "0712 345 678")
    assert res.status_code == 200, res.text
    assert res.json() == {"phone": KE, "expires_in_s": 600, "resend_after_s": 60}
    (text,) = api.texts()
    code = text["code"]
    assert text["to"] == KE and len(code) == 6 and code.isdigit()
    assert f"Your Tamka code is {code}." in text["text"]
    assert text["text"].endswith(f"@web.test #{code}")
    row = db.scalar(select(PhoneCode))
    assert row is not None
    stored = " ".join(str(v) for v in (row.phone_hash, row.code_hash))
    assert "712345678" not in stored and code not in stored
    assert row.expires_at == T0 + timedelta(minutes=10) and row.attempts == 0
    assert row.guest_id == uuid.UUID(c.get("/v1/me").json()["id"]) and row.user_id is None
    assert db.scalar(select(User).where(User.phone == KE)) is None  # nothing made yet


@db_only
def test_bad_numbers_and_other_countries(api: Api) -> None:
    c = api.browser()
    assert error(ask(c, "0201234567")) == (400, "invalid_phone")
    assert error(ask(c, "hello")) == (400, "invalid_phone")
    res = ask(c, "+44 7700 900123")
    assert error(res) == (400, "phone_not_supported")
    assert "+254" in res.json()["error"]["message"]
    assert ask(api.browser(phone_countries="254,44"), "+44 7700 900123").status_code == 200


@db_only
def test_code_and_verify_need_a_session_and_csrf(api: Api) -> None:
    c = api.browser(guest=False)
    assert error(ask(c)) == (401, "auth_required")
    g = api.browser()
    del g.headers["X-CSRF-Token"]
    assert error(ask(g)) == (403, "csrf_failed")
    assert error(verify(g, "123456")) == (403, "csrf_failed")


@db_only
def test_a_guest_signs_in_and_its_progress_moves(api: Api, db: Session, clock: Clock) -> None:
    c = api.browser()
    enrol(c)
    guest_id = c.get("/v1/me").json()["id"]
    old_cookie = c.cookies["tamka_session"]
    assert ask(c).status_code == 200
    res = verify(c, f" {api.last_code()[:3]} {api.last_code()[3:]} ")  # spaces are fine
    assert res.status_code == 200, res.text
    user = res.json()["user"]
    assert user["phone_masked"] == "+254 7•• ••• 678" and "email" not in user

    c.headers["X-CSRF-Token"] = c.cookies["tamka_csrf"]
    me = c.get("/v1/me").json()
    assert (me["kind"], me["id"], me["phone_masked"]) == ("user", user["id"], "+254 7•• ••• 678")
    assert "email" not in me and [e["lang"] for e in me["enrolments"]] == ["sw"]
    db.expire_all()
    account = db.get(User, uuid.UUID(user["id"]))
    assert account is not None and account.phone == KE and account.email is None
    guest = db.get(Guest, uuid.UUID(guest_id))
    assert guest is not None and guest.merged_into == account.id

    # S-01: the guest's cookie (copied before) resolves to nobody; only the new session works.
    stale = api.browser(guest=False)
    stale.cookies.set("tamka_session", old_cookie)
    assert error(stale.get("/v1/me")) == (401, "auth_required")


@db_only
def test_signing_in_again_finds_the_same_account(api: Api, clock: Clock) -> None:
    first = sign_in_by_phone(api).get("/v1/me").json()["id"]
    clock.tick(seconds=61)
    second = api.browser()
    enrol(second, "ki")
    assert ask(second, "0712345678").status_code == 200
    res = verify(second, api.last_code())
    assert res.status_code == 200 and res.json()["user"]["id"] == first
    second.headers["X-CSRF-Token"] = second.cookies["tamka_csrf"]
    assert [e["lang"] for e in second.get("/v1/me").json()["enrolments"]] == ["ki"]


@db_only
def test_no_account_enumeration(api: Api, db: Session, clock: Clock) -> None:
    """Asking for a code says the same whether or not the number has an account, and looks
    nothing up; a wrong code is the same error either way."""
    sign_in_by_phone(api)
    clock.tick(minutes=5)
    known, unknown = api.browser(), api.browser()
    a, b = ask(known, KE), ask(unknown, "+254722000111")
    assert (a.status_code, b.status_code) == (200, 200)
    assert a.json().keys() == b.json().keys()
    assert {k: v for k, v in a.json().items() if k != "phone"} == {
        k: v for k, v in b.json().items() if k != "phone"
    }
    wrong_known = verify(known, "999999").json()["error"]
    wrong_unknown = verify(unknown, "999999", "+254722000111").json()["error"]
    assert (wrong_known["code"], wrong_known["message"]) == (
        wrong_unknown["code"],
        wrong_unknown["message"],
    )
    db.expire_all()
    assert db.scalar(select(User).where(User.phone == "+254722000111")) is None


@db_only
def test_brute_force_burns_the_code_after_five_wrong_tries(api: Api, clock: Clock) -> None:
    c = api.browser()
    assert ask(c).status_code == 200
    right = api.last_code()
    wrong = f"{(int(right) + 1) % 1_000_000:06d}"
    for _ in range(4):
        assert error(verify(c, wrong)) == (400, "invalid_code")
    assert error(verify(c, wrong)) == (429, "rate_limited")
    # Burned: even the right code doesn't work now.
    assert error(verify(c, right)) == (400, "invalid_code")
    assert c.get("/v1/me").json()["kind"] == "guest"


@db_only
def test_wrong_codes_are_capped_per_number_a_day(api: Api, clock: Clock) -> None:
    """Two burned codes (10 wrong tries) lock the number for a day, whichever session tries."""
    for _ in range(2):
        c = api.browser()
        assert ask(c).status_code == 200
        for _ in range(5):
            verify(c, "000000" if api.last_code() != "000000" else "111111")
        clock.tick(seconds=61)
    c = api.browser()
    assert ask(c).status_code == 200
    res = verify(c, api.last_code())
    assert error(res) == (429, "rate_limited")
    clock.tick(days=1, seconds=1)
    assert ask(c).status_code == 200
    assert verify(c, api.last_code()).status_code == 200


@db_only
def test_codes_expire_after_ten_minutes(api: Api, clock: Clock) -> None:
    c = api.browser()
    assert ask(c).status_code == 200
    clock.tick(minutes=10)
    assert error(verify(c, api.last_code())) == (400, "invalid_code")


@db_only
def test_a_code_works_once(api: Api, clock: Clock) -> None:
    c = api.browser()
    assert ask(c).status_code == 200
    code = api.last_code()
    assert verify(c, code).status_code == 200
    c.headers["X-CSRF-Token"] = c.cookies["tamka_csrf"]
    assert error(verify(c, code)) == (400, "invalid_code")


@db_only
def test_only_the_newest_code_works_and_resending_waits_a_minute(api: Api, clock: Clock) -> None:
    c = api.browser()
    assert ask(c).status_code == 200
    first = api.last_code()
    clock.tick(seconds=30)
    res = ask(c)
    assert error(res) == (429, "rate_limited")
    assert res.json()["error"]["retry_after_s"] == 31
    clock.tick(seconds=31)
    assert ask(c).status_code == 200
    second = api.last_code()
    if first != second:
        assert error(verify(c, first)) == (400, "invalid_code")
    assert verify(c, second).status_code == 200


@db_only
def test_codes_per_number_an_hour_and_a_day(api: Api, clock: Clock) -> None:
    c = api.browser()
    for _ in range(5):
        assert ask(c).status_code == 200
        clock.tick(seconds=61)
    assert error(ask(c)) == (429, "rate_limited")
    clock.tick(hours=1)
    for _ in range(5):
        assert ask(c).status_code == 200
        clock.tick(seconds=61)
    clock.tick(hours=1)
    assert error(ask(c)) == (429, "rate_limited")  # 10 in a day
    clock.tick(days=1)
    assert ask(c).status_code == 200


@db_only
def test_codes_per_ip(api: Api, clock: Clock) -> None:
    c = api.browser(phone_codes_per_hour_per_ip=2)
    assert ask(c, "+254711000001").status_code == 200
    assert ask(c, "+254711000002").status_code == 200
    assert error(ask(c, "+254711000003")) == (429, "rate_limited")


@db_only
def test_a_code_works_only_in_the_browser_that_asked(api: Api, db: Session, clock: Clock) -> None:
    """The takeover property: someone who asks for a code to another person's number can't use
    it (they never see it), and a code that reaches the number's owner can't be used from another
    browser; nobody but the browser that completes sign-in is signed in."""
    owner = sign_in_by_phone(api)
    owner_id = owner.get("/v1/me").json()["id"]
    clock.tick(minutes=2)

    attacker = api.browser()
    assert ask(attacker).status_code == 200  # the text goes to the owner's phone
    code = api.last_code()
    victim_browser = api.browser()
    assert error(verify(victim_browser, code)) == (400, "invalid_code")
    assert victim_browser.get("/v1/me").json()["kind"] == "guest"
    me = attacker.get("/v1/me").json()
    assert (me["kind"], me["id"]) != ("user", owner_id)
    db.expire_all()
    attacker_guest = db.get(Guest, uuid.UUID(me["id"]))
    assert attacker_guest is not None and attacker_guest.merged_into is None


@db_only
def test_a_failed_text_is_503_and_can_be_retried_at_once(
    api: Api, db: Session, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    working = ConsoleSms.send

    def broken(self: ConsoleSms, sms: Sms) -> None:
        raise SmsError("console unreachable: ConnectError")

    monkeypatch.setattr(ConsoleSms, "send", broken)
    c = api.browser()
    assert error(ask(c)) == (503, "sms_unavailable")
    assert db.scalar(select(PhoneCode)) is None
    monkeypatch.setattr(ConsoleSms, "send", working)
    assert ask(c).status_code == 200


@db_only
def test_an_account_adds_and_removes_a_phone(api: Api, db: Session, clock: Clock) -> None:
    user = User(email="wanjiku@example.com")
    db.add(user)
    db.commit()
    signed_in = as_user(api, user.id)
    assert ask(signed_in).status_code == 200
    res = verify(signed_in, api.last_code())
    assert res.status_code == 200, res.text
    assert res.json()["user"] == {
        "id": str(user.id),
        "email": "wanjiku@example.com",
        "phone_masked": "+254 7•• ••• 678",
    }
    assert signed_in.get("/v1/me").json()["phone_masked"] == "+254 7•• ••• 678"
    # The number now signs in to this account.
    clock.tick(minutes=2)
    assert sign_in_by_phone(api).get("/v1/me").json()["id"] == str(user.id)

    # Removing it keeps the email.
    assert signed_in.delete("/v1/me/phone").status_code == 204
    assert "phone_masked" not in signed_in.get("/v1/me").json()
    assert signed_in.delete("/v1/me/phone").status_code == 204  # idempotent
    db.expire_all()
    refreshed = db.get(User, user.id)
    assert refreshed is not None and refreshed.phone is None


@db_only
def test_a_phone_only_account_keeps_its_last_sign_in_method(api: Api, clock: Clock) -> None:
    c = sign_in_by_phone(api)
    assert error(c.delete("/v1/me/phone")) == (409, "last_sign_in_method")
    assert c.get("/v1/me").json()["phone_masked"]
    guest = api.browser()
    assert error(guest.delete("/v1/me/phone")) == (400, "account_required")


@db_only
def test_another_accounts_number_cant_be_added(api: Api, db: Session, clock: Clock) -> None:
    sign_in_by_phone(api)
    other = User(email="other@example.com")
    db.add(other)
    db.commit()
    c = as_user(api, other.id)
    clock.tick(minutes=2)
    assert ask(c).status_code == 200
    assert error(verify(c, api.last_code())) == (409, "phone_in_use")
    db.expire_all()
    refreshed = db.get(User, other.id)
    assert refreshed is not None and refreshed.phone is None


@db_only
def test_an_account_scheduled_for_deletion_is_offered_a_restore(
    api: Api, db: Session, clock: Clock
) -> None:
    c = sign_in_by_phone(api)
    uid = c.get("/v1/me").json()["id"]
    assert c.post("/v1/me/delete", json={"confirm": "delete"}).status_code == 200

    clock.tick(minutes=2)
    browser = api.browser()
    assert ask(browser).status_code == 200
    res = verify(browser, api.last_code())
    assert res.status_code == 200, res.text
    assert res.json()["user"]["id"] == uid
    assert res.json()["scheduled_deletion"]["due_at"]
    assert "tamka_restore" in browser.cookies
    assert browser.get("/v1/me").json()["kind"] == "guest"  # no session for the account
    browser.headers["X-CSRF-Token"] = browser.cookies["tamka_csrf"]
    restored = browser.post("/v1/me/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json()["user"] == {"id": uid, "phone_masked": "+254 7•• ••• 678"}


@db_only
def test_export_has_the_phone_and_anonymising_removes_it(
    api: Api, db: Session, clock: Clock
) -> None:
    c = sign_in_by_phone(api)
    uid = uuid.UUID(c.get("/v1/me").json()["id"])
    assert c.get("/v1/me/export").json()["account"]["phone"] == KE
    deletion.finalise_deletion(db, InMemoryObjectStore(), uid, action="anonymise")
    db.commit()
    db.expire_all()
    user = db.get(User, uid)
    assert user is not None and user.phone is None
    assert db.scalar(select(PhoneCode).where(PhoneCode.user_id == uid)) is None
    # The number can make a new, empty account.
    clock.tick(minutes=2)
    fresh = sign_in_by_phone(api).get("/v1/me").json()["id"]
    assert fresh != str(uid)


@db_only
def test_old_codes_are_deleted_after_two_days(api: Api, db: Session, clock: Clock) -> None:
    c = api.browser()
    assert ask(c).status_code == 200
    clock.tick(days=2, seconds=1)
    assert ask(c, "+254733000000").status_code == 200
    db.expire_all()
    assert len(db.scalars(select(PhoneCode)).all()) == 1
