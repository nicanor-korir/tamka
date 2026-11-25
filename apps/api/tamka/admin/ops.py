"""Ops heartbeats (A8, C-01): the server's nightly jobs report each run, `/admin` shows them.

The jobs run outside the API (`deploy/staging/backup.sh nightly` from cron, the review export from
GitHub Actions over SSH), so they write a row with the admin CLI inside the API container:

    python -m tamka.admin heartbeat backup ok "database + audio snapshot; check skipped"
    python -m tamka.admin heartbeat export failed "failed at: Export on staging"

`/v1/admin/status` returns the newest report per job, the newest successful one, and `stale` when
there was no successful run in the last 36 hours (two missed nights, with slack for a late
GitHub schedule): the overview shows that in red. The detail is a short summary for the owner,
scrubbed (`tamka.core.scrub`: no email, token or public IP address) and cut to 200 characters.
Rows older than 90 days are pruned when a job reports, so the table stays tiny.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal, cast

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from tamka.core.scrub import scrub
from tamka.models import OPS_JOBS, OpsHeartbeat

from .schemas import JobHeartbeat

Job = Literal["backup", "export"]
STALE_AFTER = timedelta(hours=36)
KEEP = timedelta(days=90)
DETAIL_MAX = 200


def clean_detail(detail: str | None) -> str | None:
    """One line, scrubbed, at most 200 characters; empty → None."""
    if detail is None:
        return None
    text = " ".join(scrub(detail).split())
    if len(text) > DETAIL_MAX:
        text = text[: DETAIL_MAX - 1].rstrip() + "…"
    return text or None


def record(
    db: Session, job: str, ok: bool, detail: str | None, *, at: datetime | None = None
) -> OpsHeartbeat:
    """Write one report (the caller commits) and prune that job's reports older than 90 days."""
    if job not in OPS_JOBS:
        raise ValueError(f"job must be one of {', '.join(OPS_JOBS)}")
    when = at or datetime.now(UTC)
    row = OpsHeartbeat(job=job, ok=ok, detail=clean_detail(detail), finished_at=when)
    db.add(row)
    db.execute(
        delete(OpsHeartbeat).where(OpsHeartbeat.job == job, OpsHeartbeat.finished_at < when - KEEP)
    )
    db.flush()
    return row


def heartbeats(db: Session, now: datetime | None = None) -> list[JobHeartbeat]:
    """Per job (backup, export): the newest report and the newest successful one. Two small
    queries whatever the table holds."""
    now = now or datetime.now(UTC)
    newest = {
        row.job: row
        for row in db.scalars(
            select(OpsHeartbeat)
            .distinct(OpsHeartbeat.job)
            .order_by(OpsHeartbeat.job, OpsHeartbeat.finished_at.desc(), OpsHeartbeat.id.desc())
        )
    }
    last_ok: dict[str, datetime] = dict(
        db.execute(
            select(OpsHeartbeat.job, func.max(OpsHeartbeat.finished_at))
            .where(OpsHeartbeat.ok.is_(True))
            .group_by(OpsHeartbeat.job)
        ).all()
    )
    out: list[JobHeartbeat] = []
    for job in OPS_JOBS:
        run = newest.get(job)
        ok_at = last_ok.get(job)
        out.append(
            JobHeartbeat(
                job=cast(Job, job),
                last_run_at=run.finished_at if run else None,
                last_ok=run.ok if run else None,
                detail=run.detail if run else None,
                last_ok_at=ok_at,
                hours_since_ok=max(0, int((now - ok_at).total_seconds() // 3600))
                if ok_at
                else None,
                stale=ok_at is None or now - ok_at > STALE_AFTER,
            )
        )
    return out
