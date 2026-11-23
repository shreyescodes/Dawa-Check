"""Source manifest for NPPA ceiling-price notifications (ADR-015).

Notifications are listed explicitly in `data/sources/nppa.csv` rather than
discovered by crawling NPPA's listing pages. The pipeline processes entries in
chronological order (`effective_from`, `notified_on`) so later amendment orders
override earlier annual revisions via SCD2.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MANIFEST_COLUMNS: tuple[str, ...] = (
    "series",
    "notification_ref",
    "notified_on",
    "effective_from",
    "url",
    "fixture_path",
    "expected_rows",
    "nlem_ref",
    "notes",
)


class ManifestError(ValueError):
    """The source manifest is missing, malformed or inconsistent."""


class ManifestEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    series: str = Field(min_length=1)
    notification_ref: str = Field(min_length=1)
    notified_on: date
    effective_from: date
    url: str = Field(min_length=1)
    fixture_path: str | None = None
    expected_rows: int | None = Field(default=None, gt=0)
    nlem_ref: str | None = None
    notes: str = ""

    @field_validator("series", "notification_ref", "url", mode="before")
    @classmethod
    def _strip_required(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("fixture_path", "nlem_ref", mode="before")
    @classmethod
    def _empty_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    @field_validator("expected_rows", mode="before")
    @classmethod
    def _empty_int_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return int(stripped) if stripped else None
        return value

    @field_validator("url")
    @classmethod
    def _must_be_https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError(f"manifest URL must use https://: {value!r}")
        return value

    @model_validator(mode="after")
    def _effective_not_before_notified(self) -> ManifestEntry:
        if self.effective_from < self.notified_on:
            raise ValueError(
                f"{self.notification_ref}: effective_from ({self.effective_from}) "
                f"precedes notified_on ({self.notified_on})"
            )
        return self


def load_nppa_manifest(path: Path) -> tuple[ManifestEntry, ...]:
    """Read, validate and chronologically sort the NPPA notification manifest."""
    if not path.is_file():
        raise ManifestError(f"manifest not found: {path}")
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != MANIFEST_COLUMNS:
            raise ManifestError(
                f"{path.name}: expected columns {list(MANIFEST_COLUMNS)}, got {reader.fieldnames}"
            )
        entries: list[ManifestEntry] = []
        seen_keys: set[tuple[str, str]] = set()
        seen_urls: set[str] = set()
        for line_no, raw in enumerate(reader, start=2):
            if None in raw:
                raise ManifestError(f"{path.name} line {line_no}: extra columns found")
            try:
                entry = ManifestEntry.model_validate(raw)
            except Exception as error:
                raise ManifestError(f"{path.name} line {line_no}: {error}") from error
            key = (entry.series, entry.notification_ref)
            if key in seen_keys:
                raise ManifestError(
                    f"{path.name} line {line_no}: duplicate (series, notification_ref) {key}"
                )
            if entry.url in seen_urls:
                raise ManifestError(f"{path.name} line {line_no}: duplicate URL {entry.url}")
            seen_keys.add(key)
            seen_urls.add(entry.url)
            entries.append(entry)
    if not entries:
        raise ManifestError(f"{path.name}: manifest contains no notifications")
    entries.sort(key=lambda e: (e.effective_from, e.notified_on, e.series, e.notification_ref))
    return tuple(entries)
