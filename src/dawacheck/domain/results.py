"""The result of reading free text: either a value, or a plain reason it was not read.

Parsers in this package never guess. Text they cannot fully explain comes back
as `NotRecognised`, so callers can route it to human review instead of
silently dropping or misreading it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NotRecognised:
    text: str
    reason: str


type Parsed[T] = T | NotRecognised
