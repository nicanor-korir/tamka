"""Runtime configuration, read from the environment (and `.env` in dev). See `.env.example`."""

import hashlib
import hmac
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[4]
DEV_SESSION_SECRET = "dev-only-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_REPO_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["local", "test", "staging", "production"] = "local"
    log_level: str = "INFO"
    # The deployed git sha. The deploy writes `TAG=<sha>` into the server's `.env` (docs/11 → 8.
    # Deploy), which the API container reads; the admin console shows it (`/v1/admin/status`).
    # Empty locally.
    tag: str = ""

    database_url: str = "postgresql+psycopg://tamka:tamka@localhost:5432/tamka"

    # Comma-separated list of allowed web origins for CORS.
    web_origins: str = "http://localhost:3000"

    # Product rule 1: only verified items are served unless this is on (dev only).
    serve_pending_content: bool = False

    session_secret: str = Field(default="dev-only-change-me", min_length=16)  # DEV_SESSION_SECRET

    # Email for magic links (M3-06). "console" logs (and optionally writes to an outbox dir for
    # e2e); "resend" sends through Resend's HTTP API (owner decision 2026-11-22).
    email_provider: Literal["console", "resend"] = "console"
    email_from: str = "Tamka <no-reply@localhost>"
    resend_api_key: str | None = None
    email_outbox_dir: str | None = None
    web_base_url: str = "http://localhost:3000"

    # Behind the Next proxy (and a host's load balancer), request.client is the proxy. Set this to
    # the number of trusted proxies that append to X-Forwarded-For; 0 = don't trust the header.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)
    # docs/05 → Rate limits: 5 sign-in links per hour per IP and per email. e2e raises it, because
    # every browser in a test run shares 127.0.0.1.
    magic_link_per_hour: int = Field(default=5, ge=1, le=1000)
    # P7 reviewer sign-up (docs/05 → Reviewer interest): forms per day per learner, IP and email.
    # e2e raises it, as for magic links.
    reviewer_interest_per_day: int = Field(default=5, ge=1, le=1000)
    # M8-03 "Download my data": exports per hour per learner. e2e raises it.
    data_export_per_hour: int = Field(default=5, ge=1, le=1000)
    # S-01 (docs/05 → Rate limits): new guest sessions per hour per IP (a guest is a database
    # row, and free guests would otherwise multiply every per-learner limit), answers per hour per
    # learner, and reports per day per IP (on top of 20 per learner). e2e raises the IP ones,
    # because every e2e browser shares 127.0.0.1.
    guest_sessions_per_hour: int = Field(default=120, ge=1, le=100_000)
    attempts_per_hour: int = Field(default=600, ge=1, le=100_000)
    reports_per_day_per_ip: int = Field(default=60, ge=1, le=100_000)
    # M8-03, owner 2026-11-24 ("no user is ever permanently deleted"): what the daily job does to
    # an account 30 days after "Delete account" (tamka.account.deletion; docs/09 → User rights).
    # `retain` (default): the account stays deactivated and everything is kept, email included;
    # its voice recordings are never served or used. `anonymise`: the email and other direct
    # identifiers are removed and the recordings deleted (an erasure, e.g. Kenya DPA s. 40).
    account_deletion_final_action: Literal["retain", "anonymise"] = "retain"
    # Who hears about a new reviewer sign-up: comma-separated addresses (the owner, leads). Empty =
    # nobody is emailed; the sign-up still shows on /reviewer/applications.
    reviewer_signup_notify: str = ""
    # A3 (C-01): a new sign-up also emails that language's lead reviewers (masked applicant email
    # for leads who aren't admins). false = only REVIEWER_SIGNUP_NOTIFY.
    reviewer_signup_notify_leads: bool = True
    # The address /privacy and /terms give for questions and requests (C-01). Empty: the address
    # in EMAIL_FROM.
    contact_email: str = ""

    # M7-03 product analytics (docs/09 → Product analytics): first-party events in Postgres,
    # keyed by a pseudonymous actor key = HMAC(ANALYTICS_SECRET, learner) that changes every
    # ANALYTICS_KEY_ROTATION_DAYS days (0 = never), so events can't be joined back to an account.
    # ANALYTICS_SECRET empty = derived from SESSION_SECRET (set its own in staging/production).
    analytics_enabled: bool = True
    analytics_secret: str = ""
    analytics_key_rotation_days: int = Field(default=30, ge=0, le=400)
    # M7-03 error tracking (docs/11 → Observability). Errors are always logged (JSON, scrubbed) and
    # kept first-party for /admin/errors. ERROR_TRACKING_DSN empty = no vendor; a Sentry or
    # GlitchTip adapter plugs in at `tamka.observability.errors.reporter_for` (owner decision).
    error_tracking_dsn: str = ""
    # Browser error reports (POST /v1/client-errors) per IP per hour; e2e uses the default.
    client_errors_per_hour: int = Field(default=20, ge=1, le=1000)
    # GET /metrics (Prometheus text): only from inside the Docker network (a direct, unproxied
    # request from a private address), and with this bearer token when it is set.
    metrics_token: str = ""

    # M8-05 phone sign-in (docs/05 → Phone sign-in): off while SMS_PROVIDER is empty, the default
    # until the owner has a provider account. "console" logs each text and, with SMS_OUTBOX_DIR,
    # writes it as JSON (dev, e2e; refused in staging/production); "africastalking" and "twilio"
    # send for real (docs/13 → Phone sign-in). Credentials are checked at startup.
    sms_provider: Literal["", "console", "africastalking", "twilio"] = ""
    sms_outbox_dir: str | None = None
    africastalking_username: str = ""
    africastalking_api_key: str = ""
    # A sender ID or short code registered with Africa's Talking; empty = their shared one.
    africastalking_sender_id: str = ""
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    # A Twilio number (+…) or a Messaging Service SID (MG…).
    twilio_from: str = ""
    # Which numbers can get a code: comma-separated country calling codes. Kenya only by default:
    # every code costs money, and SMS pumping (codes requested to premium numbers abroad) is the
    # usual abuse of a sign-in form.
    phone_countries: str = "254"
    # Codes asked for per IP per hour (six code tries per IP for each); per number it is 5 an hour
    # and 10 a day, fixed (tamka.auth.phone). e2e raises it, as for magic links.
    phone_codes_per_hour_per_ip: int = Field(default=10, ge=1, le=100_000)

    # FSRS (ADR 0003). Fuzzing spreads due dates; tests turn it off for determinism.
    fsrs_desired_retention: float = Field(default=0.9, gt=0.5, lt=1.0)
    fsrs_fuzzing: bool = True

    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_bucket: str = "tamka-local"
    s3_access_key_id: str = "tamka"
    s3_secret_access_key: str = "tamka-local-secret"
    s3_region: str = "auto"
    # Where browsers fetch audio from, if it differs from S3_ENDPOINT_URL (staging on one server:
    # the API reaches storage at http://storage:9000, browsers at https://media.<host>). Signed
    # URLs are made with this endpoint; SigV4 signs the host, so the proxy must keep the Host.
    s3_public_endpoint_url: str | None = None

    # R-10 word review: the content/ tree to read the facts about words the database doesn't
    # hold (topics, a source's short forms; tamka.content.meta). Empty = the repository's
    # content/ (/srv/content in the API image, the tree the release step loaded).
    content_dir: str | None = None

    @model_validator(mode="after")
    def _safe_outside_dev(self) -> "Settings":
        """Fail at startup instead of leaking tokens or accepting forged cookies in prod."""
        if self.env in ("staging", "production"):
            if self.email_provider == "console":
                raise ValueError(
                    "EMAIL_PROVIDER=console logs live sign-in links; use resend outside local/test"
                )
            if self.session_secret == DEV_SESSION_SECRET:
                raise ValueError("SESSION_SECRET must be set to a random value outside local/test")
            if self.serve_pending_content and self.env == "production":
                raise ValueError("SERVE_PENDING_CONTENT must be false in production (rule 1)")
            if self.sms_provider == "console":
                raise ValueError(
                    "SMS_PROVIDER=console logs live sign-in codes; use a real provider or leave "
                    "it empty outside local/test"
                )
        if self.sms_provider == "africastalking" and not (
            self.africastalking_username and self.africastalking_api_key
        ):
            raise ValueError(
                "SMS_PROVIDER=africastalking needs AFRICASTALKING_USERNAME and "
                "AFRICASTALKING_API_KEY"
            )
        if self.sms_provider == "twilio" and not (
            self.twilio_account_sid and self.twilio_auth_token and self.twilio_from
        ):
            raise ValueError(
                "SMS_PROVIDER=twilio needs TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM"
            )
        if self.sms_provider and not self.phone_country_codes:
            raise ValueError("PHONE_COUNTRIES needs at least one country calling code, e.g. 254")
        return self

    @property
    def phone_enabled(self) -> bool:
        """M8-05: phone sign-in is on (a provider is configured)."""
        return bool(self.sms_provider)

    @property
    def phone_country_codes(self) -> list[str]:
        """PHONE_COUNTRIES as a list of calling codes (`+` and spaces ignored)."""
        parts = self.phone_countries.replace(",", " ").replace("+", " ").split()
        return list(dict.fromkeys(p for p in parts if p.isdigit() and len(p) <= 3))

    @property
    def phone_key(self) -> bytes:
        """The HMAC key for phone numbers and sign-in codes in `phone_codes` (M8-05), derived from
        SESSION_SECRET: a stolen database alone can't test codes or numbers against it."""
        return hmac.new(self.session_secret.encode(), b"tamka.phone.v1", hashlib.sha256).digest()

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.web_origins.split(",") if o.strip()]

    @property
    def analytics_key(self) -> bytes:
        """The HMAC key for actor keys: ANALYTICS_SECRET, else one derived from SESSION_SECRET
        (so changing the session secret also rotates actor keys)."""
        if self.analytics_secret:
            return self.analytics_secret.encode()
        return hmac.new(
            self.session_secret.encode(), b"tamka.analytics-secret.v1", hashlib.sha256
        ).digest()

    @property
    def contact_address(self) -> str | None:
        """Where /privacy and /terms send questions and requests (C-01): CONTACT_EMAIL, else the
        address in EMAIL_FROM ("Tamka <hello@example.org>" → hello@example.org). None when that
        is a placeholder (localhost)."""
        raw = self.contact_email.strip() or self.email_from
        match = re.search(r"<([^<>@\s]+@[^<>@\s]+)>", raw) or re.fullmatch(
            r"\s*([^<>@\s]+@[^<>@\s]+)\s*", raw
        )
        if match is None:
            return None
        address = match.group(1).lower()
        return None if address.endswith(("@localhost", ".localhost")) else address

    @property
    def reviewer_signup_notify_list(self) -> list[str]:
        """REVIEWER_SIGNUP_NOTIFY as a list (commas or spaces between addresses)."""
        parts = self.reviewer_signup_notify.replace(",", " ").split()
        return list(dict.fromkeys(p.strip().lower() for p in parts if "@" in p))


@lru_cache
def get_settings() -> Settings:
    return Settings()
