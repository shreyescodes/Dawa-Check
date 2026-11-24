"""Opaque cursor encoding for paginated public endpoints."""

from __future__ import annotations

import base64
import json

_MAX_CURSOR_CHARS = 128
_MAX_OFFSET = 100_000


class InvalidCursorError(ValueError):
    """The supplied pagination cursor is malformed or out of bounds."""


def encode_cursor(offset: int) -> str:
    if offset < 0 or offset > _MAX_OFFSET:
        raise InvalidCursorError("offset out of bounds")
    payload = json.dumps({"o": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    if not cursor or len(cursor) > _MAX_CURSOR_CHARS:
        raise InvalidCursorError("invalid pagination cursor")
    padding = "=" * (-len(cursor) % 4)
    try:
        raw = base64.urlsafe_b64decode(cursor + padding)
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise InvalidCursorError("invalid pagination cursor") from error
    if not isinstance(data, dict) or set(data) != {"o"}:
        raise InvalidCursorError("invalid pagination cursor")
    offset = data["o"]
    if type(offset) is not int or offset < 0 or offset > _MAX_OFFSET:
        raise InvalidCursorError("invalid pagination cursor")
    return offset
