"""Application factory. Everything the app depends on is passed in, so tests use fakes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker

from dawacheck import __version__
from dawacheck.api.health import ReadinessCheck
from dawacheck.api.health import router as health_router
from dawacheck.api.middleware import RequestContextMiddleware
from dawacheck.api.problem import register_exception_handlers
from dawacheck.api.v1 import router as v1_router
from dawacheck.core.config import Settings
from dawacheck.db.engine import DatabaseReadiness, create_engine
from dawacheck.ocr.anthropic_client import AnthropicVisionExtractor
from dawacheck.ocr.controls import (
    AllowAllTurnstileVerifier,
    CloudflareTurnstileVerifier,
    InMemoryOcrBudgetTracker,
    InMemoryOcrClientLimiter,
    OcrBudgetTracker,
    OcrClientLimiter,
    TurnstileVerifier,
)
from dawacheck.ocr.schemas import VisionExtractor
from dawacheck.ocr.service import OcrService, OcrServiceProtocol
from dawacheck.services.analysis import AnalysisService
from dawacheck.services.catalog import CatalogProtocol, PostgresCatalogService
from dawacheck.services.memory import InMemoryCache, InMemoryRateLimiter
from dawacheck.services.ports import Cache, RateLimiter, SearchProvider
from dawacheck.services.search import PostgresSearchProvider
from dawacheck.services.stores import PostgresStoreService, StoreServiceProtocol


def _build_default_ocr_service(
    settings: Settings,
    *,
    search_provider: SearchProvider,
    vision_extractor: VisionExtractor | None = None,
    turnstile_verifier: TurnstileVerifier | None = None,
    ocr_client_limiter: OcrClientLimiter | None = None,
    ocr_budget_tracker: OcrBudgetTracker | None = None,
) -> OcrService:
    extractor = vision_extractor
    if extractor is None and settings.anthropic_api_key is not None:
        extractor = AnthropicVisionExtractor(
            api_key=settings.anthropic_api_key.get_secret_value(),
            model=settings.ocr_model,
            base_url=settings.anthropic_base_url,
            api_version=settings.anthropic_api_version,
            timeout_seconds=settings.ocr_timeout_seconds,
            max_concurrency=settings.ocr_max_concurrency,
        )

    turnstile = turnstile_verifier
    if turnstile is None:
        if settings.turnstile_secret_key is not None:
            turnstile = CloudflareTurnstileVerifier(
                secret_key=settings.turnstile_secret_key.get_secret_value(),
                verify_url=settings.turnstile_verify_url,
                allowed_hostnames=settings.turnstile_hostname_allowlist,
            )
        else:
            turnstile = AllowAllTurnstileVerifier()

    return OcrService(
        settings,
        search_provider=search_provider,
        extractor=extractor,
        turnstile=turnstile,
        client_limiter=ocr_client_limiter or InMemoryOcrClientLimiter(),
        budget_tracker=ocr_budget_tracker or InMemoryOcrBudgetTracker(),
    )


def create_app(
    settings: Settings,
    readiness: ReadinessCheck | None = None,
    *,
    search_provider: SearchProvider | None = None,
    catalog: CatalogProtocol | None = None,
    analysis_service: AnalysisService | None = None,
    store_service: StoreServiceProtocol | None = None,
    ocr_service: OcrServiceProtocol | None = None,
    vision_extractor: VisionExtractor | None = None,
    turnstile_verifier: TurnstileVerifier | None = None,
    ocr_client_limiter: OcrClientLimiter | None = None,
    ocr_budget_tracker: OcrBudgetTracker | None = None,
    rate_limiter: RateLimiter | None = None,
    cache: Cache | None = None,
) -> FastAPI:
    """Build the API. Pass fake dependencies in tests to avoid opening a database."""
    needs_db = (
        readiness is None or search_provider is None or catalog is None or store_service is None
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not needs_db:
            yield
            return
        engine = create_engine(settings)
        app.state.engine = engine
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        if readiness is None:
            app.state.readiness = DatabaseReadiness(engine)
        if search_provider is None:
            pg_search = PostgresSearchProvider(session_factory)
            app.state.search_provider = pg_search
            if ocr_service is None:
                app.state.ocr_service = _build_default_ocr_service(
                    settings,
                    search_provider=pg_search,
                    vision_extractor=vision_extractor,
                    turnstile_verifier=turnstile_verifier,
                    ocr_client_limiter=ocr_client_limiter,
                    ocr_budget_tracker=ocr_budget_tracker,
                )
        if catalog is None:
            pg_catalog = PostgresCatalogService(session_factory)
            app.state.catalog = pg_catalog
            if analysis_service is None:
                app.state.analysis_service = AnalysisService(pg_catalog)
        if store_service is None:
            app.state.store_service = PostgresStoreService(session_factory)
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
    app.state.rate_limiter = rate_limiter if rate_limiter is not None else InMemoryRateLimiter()
    app.state.cache = cache if cache is not None else InMemoryCache()
    if readiness is not None:
        app.state.readiness = readiness
    if search_provider is not None:
        app.state.search_provider = search_provider
    if ocr_service is not None:
        app.state.ocr_service = ocr_service
    elif search_provider is not None:
        app.state.ocr_service = _build_default_ocr_service(
            settings,
            search_provider=search_provider,
            vision_extractor=vision_extractor,
            turnstile_verifier=turnstile_verifier,
            ocr_client_limiter=ocr_client_limiter,
            ocr_budget_tracker=ocr_budget_tracker,
        )
    if catalog is not None:
        app.state.catalog = catalog
        app.state.analysis_service = (
            analysis_service if analysis_service is not None else AnalysisService(catalog)
        )
    elif analysis_service is not None:
        app.state.analysis_service = analysis_service
    if store_service is not None:
        app.state.store_service = store_service

    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(v1_router)
    return app
