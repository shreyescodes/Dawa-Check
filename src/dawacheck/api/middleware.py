"""Request context: a request ID on every request, response and log line.

The request log records the route *template*, never the path or query string.
A real path can contain a shared-report token or, for a mistyped URL, anything
the user typed. Client addresses are never logged (CLAUDE.md rule 5).
"""

from __future__ import annotations

import re
import time
import uuid

import structlog
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from dawacheck.api.problem import REQUEST_ID_HEADER
from dawacheck.core.logging import get_logger

log = get_logger(__name__)

# An incoming ID is kept only if it is safe to put in a header and a log line.
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get(REQUEST_ID_HEADER, "")
        request_id = incoming if _SAFE_REQUEST_ID.fullmatch(incoming) else uuid.uuid4().hex
        # request.state is how exception handlers outside this middleware read the ID.
        scope.setdefault("state", {})["request_id"] = request_id

        status = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
                extra_headers = scope.get("state", {}).get("rate_limit_headers")
                if isinstance(extra_headers, dict):
                    for key, value in extra_headers.items():
                        headers.setdefault(key, value)
            await send(message)

        started = time.perf_counter()
        with structlog.contextvars.bound_contextvars(request_id=request_id):
            try:
                await self.app(scope, receive, send_with_request_id)
            except Exception:
                status = 500
                log.exception("unhandled_exception")
                raise
            finally:
                route = scope.get("route")
                log.info(
                    "http_request",
                    method=scope["method"],
                    route=getattr(route, "path", "unmatched"),
                    status=status,
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                )
