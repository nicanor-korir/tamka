"""ASGI entrypoint: `uvicorn tamka.main:app`."""

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from tamka import __version__
from tamka.core import db

app = FastAPI(title="Tamka API", version=__version__)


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
