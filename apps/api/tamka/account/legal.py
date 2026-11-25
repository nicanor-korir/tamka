"""GET /v1/legal (C-01): what the privacy notice and terms (`/privacy`, `/terms`) need from the
server. Public, no session: the contact address for questions and data requests (CONTACT_EMAIL,
else the address in EMAIL_FROM; docs/09 → Privacy notice and terms) and the deletion policy the
pages describe (the grace period and what happens after it).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from tamka.account.deletion import GRACE
from tamka.auth.session import AppSettings

router = APIRouter(prefix="/v1", tags=["account"])


class LegalOut(BaseModel):
    contact_email: str | None  # None: not configured (the pages say to use /settings instead)
    deletion_grace_days: int
    deletion_final_action: Literal["retain", "anonymise"]


@router.get("/legal", response_model=LegalOut)
def legal(settings: AppSettings) -> LegalOut:
    return LegalOut(
        contact_email=settings.contact_address,
        deletion_grace_days=GRACE.days,
        deletion_final_action=settings.account_deletion_final_action,
    )
