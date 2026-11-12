"""Liveness and readiness probes.

`/healthz` answers "is the process running?" and touches nothing else, so a
database outage never causes the platform to restart a healthy container.
`/readyz` answers "can this instance serve requests?" and checks dependencies,
so traffic is held back until they answer.
"""

from __future__ import annotations

import asyncio
from typing import Literal, Protocol

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from dawacheck.api.problem import problem
from dawacheck.core.logging import get_logger

log = get_logger(__name__)

_NO_STORE = {"Cache-Control": "no-store"}


class ReadinessCheck(Protocol):
    async def check(self) -> None:
        """Return if the dependency is usable; raise otherwise."""


class Liveness(BaseModel):
    status: Literal["ok"] = "ok"


class Readiness(BaseModel):
    status: Literal["ready"] = "ready"


router = APIRouter(tags=["health"])


@router.get("/healthz", summary="Liveness: the process is running")
async def healthz(response: Response) -> Liveness:
    response.headers.update(_NO_STORE)
    return Liveness()


@router.get(
    "/readyz",
    summary="Readiness: dependencies answer",
    response_model=Readiness,
    responses={503: {"description": "A required dependency is not available"}},
)
async def readyz(request: Request, response: Response) -> Readiness | JSONResponse:
    readiness: ReadinessCheck = request.app.state.readiness
    timeout: float = request.app.state.settings.readiness_timeout_seconds
    try:
        async with asyncio.timeout(timeout):
            await readiness.check()
    except Exception:
        # The cause is for operators. Clients get no hostnames or driver messages.
        log.warning("readiness_check_failed", exc_info=True)
        return problem(
            request, 503, detail="A required dependency is not available.", headers=_NO_STORE
        )
    response.headers.update(_NO_STORE)
    return Readiness()
