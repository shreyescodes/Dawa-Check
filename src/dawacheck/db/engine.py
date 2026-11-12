"""Async database engine and the readiness check built on it."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from dawacheck.core.config import Settings

# A query that runs longer than this is a bug or an attack, not a feature (SPEC §9).
_STATEMENT_TIMEOUT_MS = "5000"


def create_engine(settings: Settings) -> AsyncEngine:
    """Create the engine. No connection is opened until it is first used."""
    return create_async_engine(
        settings.async_database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args={
            "server_settings": {
                "application_name": "dawacheck",
                "statement_timeout": _STATEMENT_TIMEOUT_MS,
            },
        },
    )


class DatabaseReadiness:
    """Ready means the database accepts a connection and answers a query."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def check(self) -> None:
        async with self._engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
