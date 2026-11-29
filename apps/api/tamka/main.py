"""ASGI entrypoint: `uvicorn tamka.main:app`."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from tamka import __version__
from tamka.account.api import router as account_router
from tamka.account.legal import router as legal_router
from tamka.admin.api import router as admin_router
from tamka.admin.observability import router as admin_observability_router
from tamka.auth.magic import router as auth_router
from tamka.auth.phone import router as phone_router
from tamka.auth.session import router as session_router
from tamka.core import db
from tamka.core.bodylimit import BodyLimitMiddleware
from tamka.core.errors import install_error_handlers
from tamka.core.logging import configure_logging, request_context_middleware
from tamka.core.settings import get_settings
from tamka.courses.api import router as courses_router
from tamka.evals.api import router as evals_router
from tamka.lessons.api import router as lessons_router
from tamka.lessons.demo import router as demo_router
from tamka.lexicon.api import router as lexicon_router
from tamka.listening.api import admin_router as listening_admin_router
from tamka.listening.api import listen_router
from tamka.observability.api import router as observability_router
from tamka.progress.api import router as progress_router
from tamka.reviews.api import router as reviews_router
from tamka.trust.api import router as trust_router
from tamka.trust.applications import router as applications_router
from tamka.trust.interest import router as interest_router
from tamka.voice.api import router as voice_router


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Tamka API",
        version=__version__,
        description="Lessons, attempts, FSRS reviews and the trust loop. Contract: docs/05-API.md.",
    )
    install_error_handlers(app)
    # Order (outermost first): CORS, so even error responses carry CORS headers; the request
    # context (request id, access log); the body cap (S-01), so its 413 has a request id.
    app.add_middleware(BodyLimitMiddleware)
    app.middleware("http")(request_context_middleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        """Liveness: the process is up. Never touches dependencies."""
        return {"status": "ok", "version": __version__}

    @app.get("/health/ready", tags=["meta"], response_model=None)
    def ready() -> dict[str, object] | JSONResponse:
        """Readiness: dependencies (the database) are reachable."""
        try:
            db.ping()
        except SQLAlchemyError:
            return JSONResponse(
                status_code=503, content={"status": "unavailable", "checks": {"db": "error"}}
            )
        return {"status": "ok", "checks": {"db": "ok"}}

    app.include_router(session_router)
    app.include_router(auth_router)
    app.include_router(phone_router)  # M8-05: off until SMS_PROVIDER is set
    app.include_router(courses_router)
    app.include_router(account_router)
    app.include_router(legal_router)  # C-01: /v1/legal (the contact for /privacy and /terms)
    app.include_router(lessons_router)
    app.include_router(demo_router)
    app.include_router(lexicon_router)
    app.include_router(reviews_router)
    app.include_router(progress_router)
    app.include_router(trust_router)
    app.include_router(interest_router)
    app.include_router(applications_router)
    app.include_router(voice_router)
    app.include_router(evals_router)
    app.include_router(admin_router)
    app.include_router(admin_observability_router)
    app.include_router(listening_admin_router)  # R-13: blind A/B listening tests
    app.include_router(listen_router)  # R-13: listener invite links (no account)
    app.include_router(observability_router)  # M7-03: /metrics (internal), /v1/client-errors

    return app


configure_logging(get_settings().log_level)
app = create_app()
