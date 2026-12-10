# syntax=docker/dockerfile:1
# API image. Two stages: the first installs dependencies with uv, the second
# copies only the finished virtual environment and runs as a non-root user.
# Build from the repository root:  docker build -f infra/docker/api.Dockerfile .

FROM python:3.13-slim AS build
# uv comes from PyPI, the same registry as every other dependency, so the build
# needs no second registry. Keep the version in step with UV_VERSION in ci.yml.
RUN pip install --no-cache-dir uv==0.13.7
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first: this layer is reused until pyproject.toml or uv.lock changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev --no-editable


FROM python:3.13-slim AS runtime
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY --from=build --chown=app:app /app/.venv /app/.venv
USER app
EXPOSE 8000

# Liveness only: a database outage must not make the platform restart this container.
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]

# --no-access-log: uvicorn's access log records client addresses and full URLs.
CMD ["uvicorn", "dawacheck.api.asgi:build", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
