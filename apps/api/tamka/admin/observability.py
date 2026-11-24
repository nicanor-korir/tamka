"""The admin console's Usage and Errors pages (M7-03; docs/05-API.md → Admin).

Admins only, like every `/v1/admin` route (401 without a session, 403 `forbidden_role` for anyone
else). Read-only.

- `GET /v1/admin/usage?days=7`: product analytics from `analytics_events` (the documented queries
  in `tamka/analytics/queries.sql`) and this API process's request metrics.
- `GET /v1/admin/errors?days=7&source=`: caught errors grouped by fingerprint, newest first.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from tamka.analytics.usage import Usage, usage
from tamka.auth.roles import CurrentAdmin
from tamka.auth.session import AppSettings, DbSession
from tamka.observability.errors import ErrorsPage, error_groups

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.get("/usage", response_model=Usage)
def admin_usage(
    _admin: CurrentAdmin,
    db: DbSession,
    settings: AppSettings,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
) -> Usage:
    return usage(db, settings, days=days)


@router.get("/errors", response_model=ErrorsPage)
def admin_errors(
    _admin: CurrentAdmin,
    db: DbSession,
    settings: AppSettings,
    days: Annotated[int, Query(ge=1, le=30)] = 7,
    source: Literal["", "api", "web"] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ErrorsPage:
    return error_groups(db, settings, days=days, source=source, limit=limit)
