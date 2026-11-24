"""Error tracking without a vendor (M7-03; docs/11 → Observability).

Every unhandled API exception and every browser error report becomes an `ErrorReport`:
scrubbed (`tamka.core.scrub`: no email, token, IP address, id or query string), with a route
template, the release and a fingerprint. Then, in this order, each step best-effort:

1. a JSON log line with the request id (`tamka.errors`; API exceptions carry the traceback,
   scrubbed by the log formatter);
2. a row in `error_events`, for /admin/errors (grouped by fingerprint, kept 30 days);
3. the `ErrorReporter`: a vendor adapter, or `NoopReporter` (the default).

**Plugging in a vendor later** (owner decision: Sentry's free tier or a self-hosted GlitchTip,
which speaks Sentry's protocol): write an adapter class with `name` and `report(report, exc)`,
and return it from `reporter_for` when ERROR_TRACKING_DSN is set. For Sentry or GlitchTip:
`sentry_sdk.init(dsn, send_default_pii=False, traces_sample_rate=0, before_send=<drop the
request and user, run scrub() over the message and exception values>)`, then
`sentry_sdk.capture_exception(exc)` (API) or `capture_message(report.message)` (web). Add the SDK
to pyproject and its licence to docs/06 → Licence register first. With a DSN and no adapter,
Tamka logs a warning at the first error and stays first-party.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.requests import Request

from tamka.core.db import get_session
from tamka.core.scrub import fingerprint, route_template, scrub_message
from tamka.core.settings import Settings, get_settings
from tamka.models import ErrorEvent

log = logging.getLogger("tamka.errors")

Source = Literal["api", "web"]
_RELEASE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


@dataclass(frozen=True)
class ErrorReport:
    source: Source
    kind: str  # the exception class (API), or error / unhandledrejection / render (web)
    message: str  # scrubbed
    route: str | None  # a template: /v1/lessons/{lesson_id}, /lesson/:id
    status: int | None
    release: str | None
    request_id: str | None
    fingerprint: str


def make_report(
    source: Source,
    kind: str,
    message: str,
    route: str | None,
    *,
    status: int | None = None,
    release: str | None = None,
    request_id: str | None = None,
) -> ErrorReport:
    kind = re.sub(r"[^A-Za-z0-9_.]", "", kind)[:64] or "Error"
    message = scrub_message(message) or "(no message)"
    route = route[:200] if route else None
    release = release if release and _RELEASE.match(release) else None
    rid = request_id[:32] if request_id and request_id != "-" else None
    return ErrorReport(
        source=source,
        kind=kind,
        message=message,
        route=route,
        status=status,
        release=release,
        request_id=rid,
        fingerprint=fingerprint(source, kind, message, route),
    )


# ───────────── vendors ─────────────


class ErrorReporter(Protocol):
    """Where errors go besides Tamka's own log and table: a vendor adapter (module doc)."""

    name: str

    def report(self, report: ErrorReport, exc: BaseException | None) -> None: ...


class NoopReporter:
    """The default: no vendor. Errors stay in the log and /admin/errors."""

    name = "none"

    def report(self, report: ErrorReport, exc: BaseException | None) -> None:
        return None


@cache
def reporter_for(dsn: str) -> ErrorReporter:
    """The vendor reporter for ERROR_TRACKING_DSN ("" = none). Adapters go here (module doc)."""
    if not dsn.strip():
        return NoopReporter()
    log.warning(
        "ERROR_TRACKING_DSN is set but no error-tracking adapter is installed; errors stay "
        "first-party (docs/11 → Observability)"
    )
    return NoopReporter()


# ───────────── capture ─────────────


def store(db: Session, report: ErrorReport) -> None:
    db.add(
        ErrorEvent(
            source=report.source,
            fingerprint=report.fingerprint,
            kind=report.kind,
            message=report.message,
            route=report.route,
            status=report.status,
            release=report.release,
            request_id=report.request_id,
        )
    )


SessionFactory = Callable[[], Iterator[Session]]


def store_safely(sessions: SessionFactory, report: ErrorReport) -> bool:
    """Store with a fresh session (the failed request's may be broken); never raises."""
    gen = sessions()
    try:
        db = next(gen)
        store(db, report)
        db.commit()
        return True
    except Exception:
        log.warning("error not stored", extra={"fingerprint": report.fingerprint})
        return False
    finally:
        if isinstance(gen, Generator):
            gen.close()


def forward(settings: Settings, report: ErrorReport, exc: BaseException | None) -> None:
    try:
        reporter_for(settings.error_tracking_dsn).report(report, exc)
    except Exception:
        log.warning("error reporter failed", extra={"fingerprint": report.fingerprint})


def app_settings(request: Request) -> Settings:
    """The app's settings, honouring test overrides (the middleware has no dependencies)."""
    factory = request.app.dependency_overrides.get(get_settings, get_settings)
    settings = factory()
    assert isinstance(settings, Settings)
    return settings


def app_sessions(request: Request) -> SessionFactory:
    factory: SessionFactory = request.app.dependency_overrides.get(get_session, get_session)
    return factory


def api_report(request: Request, exc: BaseException, request_id: str) -> ErrorReport:
    """An unhandled exception in a request, as a report (route = the matched route template)."""
    route = getattr(request.scope.get("route"), "path", None)
    tag = app_settings(request).tag.strip().lower()
    return make_report(
        "api",
        type(exc).__name__,
        str(exc) or type(exc).__name__,
        route or "unmatched",
        status=500,
        release=tag[:12] if re.fullmatch(r"[0-9a-f]{7,40}", tag) else None,
        request_id=request_id,
    )


# ───────────── browser reports: POST /v1/client-errors ─────────────


class ClientErrorIn(BaseModel):
    """What a browser sends (apps/web lib/observability): no stack, no URL query, no user data."""

    model_config = ConfigDict(extra="ignore")
    kind: Literal["error", "unhandledrejection", "render"] = "error"
    message: str = Field(default="", max_length=2000)
    route: str = Field(default="/", max_length=2000)
    release: str | None = Field(default=None, max_length=64)


def client_report(body: ClientErrorIn) -> ErrorReport:
    return make_report(
        "web", body.kind, body.message, route_template(body.route), release=body.release
    )


# ───────────── /admin/errors ─────────────


class ErrorGroup(BaseModel):
    fingerprint: str
    source: Source
    kind: str
    message: str  # the newest occurrence's
    route: str | None
    status: int | None
    count: int
    first_seen: datetime
    last_seen: datetime
    releases: list[str]
    last_request_id: str | None


class ErrorsPage(BaseModel):
    window_days: int
    source: Literal["", "api", "web"]
    events: int
    groups: list[ErrorGroup]
    limit: int
    reporter: str  # the vendor adapter in use ("none" = first-party only)
    retention_days: int


_GROUPS = """
SELECT fingerprint, source, kind,
       (array_agg(message ORDER BY created_at DESC, id DESC))[1] AS message,
       (array_agg(route ORDER BY created_at DESC, id DESC))[1] AS route,
       (array_agg(status ORDER BY created_at DESC, id DESC))[1] AS status,
       count(*) AS count,
       min(created_at) AS first_seen,
       max(created_at) AS last_seen,
       array_remove(array_agg(DISTINCT release), NULL) AS releases,
       (array_agg(request_id ORDER BY created_at DESC, id DESC))[1] AS last_request_id
FROM error_events
WHERE created_at >= :since AND (:source = '' OR source = :source)
GROUP BY fingerprint, source, kind
ORDER BY max(created_at) DESC, fingerprint
LIMIT :limit
"""


def error_groups(
    db: Session,
    settings: Settings,
    *,
    days: int,
    source: Literal["", "api", "web"] = "",
    limit: int = 50,
    now: datetime | None = None,
) -> ErrorsPage:
    since = (now or datetime.now(UTC)) - timedelta(days=days)
    params = {"since": since, "source": source, "limit": limit}
    rows = db.execute(text(_GROUPS), params).mappings().all()
    events = db.scalar(
        text(
            "SELECT count(*) FROM error_events "
            "WHERE created_at >= :since AND (:source = '' OR source = :source)"
        ),
        {"since": since, "source": source},
    )
    return ErrorsPage(
        window_days=days,
        source=source,
        events=int(events or 0),
        groups=[
            ErrorGroup(
                fingerprint=r["fingerprint"],
                source=r["source"],
                kind=r["kind"],
                message=r["message"],
                route=r["route"],
                status=r["status"],
                count=int(r["count"]),
                first_seen=r["first_seen"],
                last_seen=r["last_seen"],
                releases=sorted(r["releases"] or []),
                last_request_id=r["last_request_id"],
            )
            for r in rows
        ],
        limit=limit,
        reporter=reporter_for(settings.error_tracking_dsn).name,
        retention_days=30,
    )
