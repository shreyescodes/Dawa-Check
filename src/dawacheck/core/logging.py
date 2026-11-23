"""Structured logging: one JSON object per line, UTC timestamps, request context.

Privacy rules this module enforces (CLAUDE.md rule 5):
- tracebacks never include local variables, which could hold extracted
  prescription text or image bytes;
- the web server's own access log is switched off, because it records client
  addresses and full URLs. `api.middleware` writes a reduced request log instead;
- third-party libraries may only log warnings and errors. At INFO, HTTP client
  libraries log every URL they call, query string included. A short allow-list
  keeps the start-up and migration messages operators need.
"""

from __future__ import annotations

import logging
import sys
from typing import TextIO, cast

import structlog
from structlog.tracebacks import ExceptionDictTransformer
from structlog.typing import FilteringBoundLogger, Processor

from dawacheck.core.config import Environment, Settings

_HANDLER_NAME = "dawacheck"

# Library loggers allowed below WARNING. Neither logs request or user data:
# uvicorn.error reports server start-up and shutdown; alembic reports revisions.
_LIBRARIES_ALLOWED_AT_CONFIGURED_LEVEL = ("uvicorn.error", "alembic")


def configure_logging(settings: Settings, stream: TextIO | None = None) -> None:
    """Configure structlog and route standard-library logs through the same format.

    `stream` exists so tests can read exactly what production would write.
    """
    level = logging.getLevelNamesMapping()[settings.log_level]
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    render: list[Processor]
    if settings.log_format == "json":
        render = [
            structlog.processors.ExceptionRenderer(ExceptionDictTransformer(show_locals=False)),
            structlog.processors.JSONRenderer(),
        ]
    else:
        render = [structlog.dev.ConsoleRenderer(exception_formatter=structlog.dev.plain_traceback)]

    structlog.configure(
        processors=[*shared, *render],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.WriteLoggerFactory(file=stream),
        cache_logger_on_first_use=(stream is None and settings.app_env is not Environment.TEST),
    )

    # Libraries (uvicorn, SQLAlchemy, Alembic) use the standard library logger.
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared,
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *render],
        )
    )
    root = logging.getLogger()
    for existing in [h for h in root.handlers if h.get_name() == _HANDLER_NAME]:
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(max(level, logging.WARNING))
    for name in _LIBRARIES_ALLOWED_AT_CONFIGURED_LEVEL:
        logging.getLogger(name).setLevel(level)

    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
    access.disabled = True


def get_logger(name: str) -> FilteringBoundLogger:
    return cast(FilteringBoundLogger, structlog.get_logger(name))
