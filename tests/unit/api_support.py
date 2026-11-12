"""Helpers for API unit tests: fake readiness checks and a client factory."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter
from fastapi.testclient import TestClient

from dawacheck.api.app import create_app
from dawacheck.core.config import Settings


class ReadyCheck:
    """A dependency that is up."""

    def __init__(self) -> None:
        self.calls = 0

    async def check(self) -> None:
        self.calls += 1


class FailingCheck:
    """A dependency that is down. The message must never reach a client."""

    async def check(self) -> None:
        raise ConnectionError("boom-secret-internal-hostname")


class SlowCheck:
    """A dependency that hangs longer than the readiness timeout."""

    async def check(self) -> None:
        await asyncio.sleep(5)


probe_router = APIRouter()


@probe_router.get("/_probe/items/{item_id}")
async def _read_item(item_id: int) -> dict[str, int]:
    return {"item_id": item_id}


@probe_router.get("/_probe/boom")
async def _boom() -> None:
    raise RuntimeError("secret-internal-detail")


def make_client(
    settings: Settings,
    readiness: ReadyCheck | FailingCheck | SlowCheck | None = None,
    *,
    with_probe_routes: bool = False,
) -> TestClient:
    app = create_app(settings, readiness=readiness or ReadyCheck())
    if with_probe_routes:
        app.include_router(probe_router)
    # Server errors must come back as responses, exactly as a real client would see them.
    return TestClient(app, raise_server_exceptions=False)
