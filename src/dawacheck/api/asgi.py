"""Server entry point: `uvicorn dawacheck.api.asgi:build --factory --no-access-log`."""

from __future__ import annotations

from fastapi import FastAPI

from dawacheck.api.app import create_app
from dawacheck.core.config import Settings
from dawacheck.core.logging import configure_logging


def build() -> FastAPI:
    settings = Settings()
    configure_logging(settings)
    return create_app(settings)
