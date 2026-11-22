"""ASGI entrypoint: `uvicorn tamka.main:app`."""

from fastapi import FastAPI

from tamka import __version__

app = FastAPI(title="Tamka API", version=__version__)


@app.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}
