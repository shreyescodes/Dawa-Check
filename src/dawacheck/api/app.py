"""Application factory. Everything the app depends on is passed in, so tests use fakes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from dawacheck import __version__
from dawacheck.api.health import ReadinessCheck
from dawacheck.api.health import router as health_router
from dawacheck.api.middleware import RequestContextMiddleware
from dawacheck.api.problem import register_exception_handlers
from dawacheck.api.v1 import router as v1_router
from dawacheck.core.config import Settings
from dawacheck.db.engine import DatabaseReadiness, create_engine


def create_app(settings: Settings, readiness: ReadinessCheck | None = None) -> FastAPI:
    """Build the API. Pass `readiness` to replace the database check in tests."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if readiness is not None:
            yield
            return
        engine = create_engine(settings)
        app.state.readiness = DatabaseReadiness(engine)
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(
        title="DawaCheck API",
        version=__version__,
        summary="Neutral medicine-price information. Informational only; not medical advice.",
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    if readiness is not None:
        app.state.readiness = readiness

    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(v1_router)
    return app
