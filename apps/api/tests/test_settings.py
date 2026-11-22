"""Settings refuse dev-only values outside local/test (fail at startup, not on first use)."""

from typing import Any

import pytest
from pydantic import ValidationError

from tamka.core.settings import Settings

PROD_OK: dict[str, Any] = {
    "email_provider": "resend",
    "resend_api_key": "re_x",
    "session_secret": "s" * 32,
}


def make(**overrides: Any) -> Settings:
    return Settings.model_validate({**PROD_OK, **overrides})


@pytest.mark.parametrize("env", ["staging", "production"])
def test_console_email_is_refused_outside_dev(env: str) -> None:
    with pytest.raises(ValidationError, match="EMAIL_PROVIDER=console"):
        make(env=env, email_provider="console")


@pytest.mark.parametrize("env", ["staging", "production"])
def test_dev_session_secret_is_refused_outside_dev(env: str) -> None:
    with pytest.raises(ValidationError, match="SESSION_SECRET"):
        make(env=env, session_secret="dev-only-change-me")


def test_pending_content_is_refused_in_production_only() -> None:
    with pytest.raises(ValidationError, match="SERVE_PENDING_CONTENT"):
        make(env="production", serve_pending_content=True)
    assert make(env="staging", serve_pending_content=True).serve_pending_content


@pytest.mark.parametrize("env", ["local", "test"])
def test_dev_defaults_are_fine_locally(env: str) -> None:
    s = make(env=env, email_provider="console", session_secret="dev-only-change-me")
    assert s.email_provider == "console"
