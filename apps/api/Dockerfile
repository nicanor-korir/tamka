# Tamka API image (M7-04). Build from the repo root:
#   docker build -f apps/api/Dockerfile -t tamka-api .
# The image carries the content and eval results it loads at release time (deploy/staging/compose.yml
# → `release`), so a deploy is reproducible from one git sha.
FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.9.13 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /srv/apps/api
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY apps/api/ ./
RUN uv sync --frozen --no-dev

FROM python:3.12-slim-bookworm
# ffmpeg (P2): reviewer recordings are transcoded to Ogg Opus 24 kbps on upload (tamka.voice.transcode).
# Debian's package (a system tool, not a model or dataset); roughly 200 MB uncompressed.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*
RUN useradd --system --uid 10001 --home /srv tamka
WORKDIR /srv/apps/api
COPY --from=build /srv/apps/api /srv/apps/api
COPY content /srv/content
COPY evals/results /srv/evals/results
COPY ml/reports /srv/ml/reports
ENV PATH=/srv/apps/api/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER tamka
EXPOSE 8000
# Behind Next's proxy only (not published to the host); TRUSTED_PROXY_HOPS covers client IPs.
CMD ["uvicorn", "tamka.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
