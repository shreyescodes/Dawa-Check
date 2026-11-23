"""Validated loaders for hand-maintained CSV files under `data/curation/`.

Every row must carry a source citation. `salt_form_equivalence.csv` additionally
requires a named clinical reviewer (`reviewed_by`). Ratio rules in
`ceiling_ratio_rules.csv` are parsed through the exact domain parsers so an
invalid strength, form or unit fails validation before touching the database.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from dawacheck.db.models import CeilingNoteRow, GstRateRow, SaltFormEquivalenceRow
from dawacheck.domain.forms import FormReading, parse_dosage_form
from dawacheck.domain.formulation import Component, Formulation, normalise_name
from dawacheck.domain.gst import GstRate, GstTable
from dawacheck.domain.matching import SaltEquivalences
from dawacheck.domain.pack import PackUnit
from dawacheck.domain.quantity import parse_strengths
from dawacheck.domain.results import NotRecognised

_GST_COLUMNS = ("rate", "valid_from", "valid_to", "source", "notes")
_SALT_COLUMNS = ("ingredient", "salt_form_a", "salt_form_b", "source", "reviewed_by")
_NOTE_COLUMNS = ("note", "kind", "ingredient", "detail", "source")
_RATIO_COLUMNS = (
    "note",
    "source_notification_ref",
    "source_serial",
    "ingredient",
    "dosage_form",
    "strength",
    "unit",
    "price_multiplier",
    "source",
)
_VALID_NOTE_KINDS = frozenset({"same_formulation_for_pricing", "ratio_rule"})


class CurationError(ValueError):
    """A curation CSV is missing, malformed, uncited or fails domain validation."""


@dataclass(frozen=True, slots=True)
class GstRateEntry:
    rate: Decimal
    valid_from: date
    valid_to: date | None
    source: str
    notes: str


@dataclass(frozen=True, slots=True)
class SaltEquivalenceEntry:
    ingredient: str
    salt_form_a: str
    salt_form_b: str
    source: str
    reviewed_by: str


@dataclass(frozen=True, slots=True)
class CeilingNoteEntry:
    note: str
    kind: str
    ingredient: str
    detail: str
    source: str


@dataclass(frozen=True, slots=True)
class CeilingRatioRuleEntry:
    note: str
    source_notification_ref: str
    source_serial: int
    ingredient_display_name: str
    formulation: Formulation
    unit: PackUnit
    price_multiplier: Decimal
    source: str


@dataclass(frozen=True, slots=True)
class CurationBundle:
    gst_rates: tuple[GstRateEntry, ...]
    salt_equivalences: tuple[SaltEquivalenceEntry, ...]
    ceiling_notes: tuple[CeilingNoteEntry, ...]
    ratio_rules: tuple[CeilingRatioRuleEntry, ...]


@dataclass(frozen=True, slots=True)
class CurationSyncSummary:
    gst_rates: int
    salt_equivalences: int
    ceiling_notes: int


def _read_csv(path: Path, expected_columns: tuple[str, ...]) -> list[tuple[int, dict[str, str]]]:
    if not path.is_file():
        raise CurationError(f"curation file not found: {path}")
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != expected_columns:
            raise CurationError(
                f"{path.name}: expected columns {list(expected_columns)}, got {reader.fieldnames}"
            )
        rows: list[tuple[int, dict[str, str]]] = []
        for line_no, raw in enumerate(reader, start=2):
            if None in raw or any(value is None for value in raw.values()):
                raise CurationError(f"{path.name} line {line_no}: wrong number of columns")
            rows.append((line_no, raw))
        return rows


def _require(row: dict[str, str], field: str, filename: str, line_no: int) -> str:
    value = row[field].strip()
    if not value:
        raise CurationError(f"{filename} line {line_no}: {field!r} cannot be blank")
    return value


def load_gst_rates(path: Path) -> tuple[GstRateEntry, ...]:
    entries: list[GstRateEntry] = []
    domain_rates: list[GstRate] = []
    for line_no, row in _read_csv(path, _GST_COLUMNS):
        try:
            rate = Decimal(_require(row, "rate", path.name, line_no))
            valid_from = date.fromisoformat(_require(row, "valid_from", path.name, line_no))
            raw_to = row["valid_to"].strip()
            valid_to = date.fromisoformat(raw_to) if raw_to else None
            source = _require(row, "source", path.name, line_no)
            domain_rates.append(GstRate(rate, valid_from, valid_to, source))
        except (InvalidOperation, ValueError) as error:
            raise CurationError(f"{path.name} line {line_no}: {error}") from error
        entries.append(GstRateEntry(rate, valid_from, valid_to, source, row["notes"].strip()))
    try:
        GstTable(domain_rates)
    except ValueError as error:
        raise CurationError(f"{path.name}: {error}") from error
    return tuple(entries)


def load_salt_equivalences(path: Path) -> tuple[SaltEquivalenceEntry, ...]:
    entries: list[SaltEquivalenceEntry] = []
    seen: set[tuple[str, str, str]] = set()
    for line_no, row in _read_csv(path, _SALT_COLUMNS):
        try:
            ingredient = normalise_name(_require(row, "ingredient", path.name, line_no))
            salt_a = normalise_name(_require(row, "salt_form_a", path.name, line_no))
            salt_b = normalise_name(_require(row, "salt_form_b", path.name, line_no))
        except ValueError as error:
            raise CurationError(f"{path.name} line {line_no}: {error}") from error
        if salt_a == salt_b:
            raise CurationError(f"{path.name} line {line_no}: salt_form_a and salt_form_b match")
        source = _require(row, "source", path.name, line_no)
        reviewed_by = _require(row, "reviewed_by", path.name, line_no)
        pair = (ingredient, min(salt_a, salt_b), max(salt_a, salt_b))
        if pair in seen:
            raise CurationError(f"{path.name} line {line_no}: duplicate salt equivalence {pair}")
        seen.add(pair)
        entries.append(SaltEquivalenceEntry(ingredient, salt_a, salt_b, source, reviewed_by))
    SaltEquivalences((e.ingredient, e.salt_form_a, e.salt_form_b) for e in entries)
    return tuple(entries)


def load_ceiling_notes(path: Path) -> tuple[CeilingNoteEntry, ...]:
    entries: list[CeilingNoteEntry] = []
    seen: set[tuple[str, str, str]] = set()
    for line_no, row in _read_csv(path, _NOTE_COLUMNS):
        note = _require(row, "note", path.name, line_no)
        kind = _require(row, "kind", path.name, line_no)
        if kind not in _VALID_NOTE_KINDS:
            raise CurationError(
                f"{path.name} line {line_no}: unknown note kind {kind!r}; "
                f"expected one of {sorted(_VALID_NOTE_KINDS)}"
            )
        try:
            ingredient = normalise_name(_require(row, "ingredient", path.name, line_no))
        except ValueError as error:
            raise CurationError(f"{path.name} line {line_no}: {error}") from error
        detail = _require(row, "detail", path.name, line_no)
        source = _require(row, "source", path.name, line_no)
        key = (note, ingredient, source)
        if key in seen:
            raise CurationError(f"{path.name} line {line_no}: duplicate ceiling note {key}")
        seen.add(key)
        entries.append(CeilingNoteEntry(note, kind, ingredient, detail, source))
    return tuple(entries)


def load_ceiling_ratio_rules(
    path: Path, notes: tuple[CeilingNoteEntry, ...]
) -> tuple[CeilingRatioRuleEntry, ...]:
    known_notes = {n.note for n in notes}
    entries: list[CeilingRatioRuleEntry] = []
    seen: set[tuple[str, str, PackUnit]] = set()
    for line_no, row in _read_csv(path, _RATIO_COLUMNS):
        note = _require(row, "note", path.name, line_no)
        if note not in known_notes:
            raise CurationError(
                f"{path.name} line {line_no}: note {note!r} is not listed in ceiling_notes.csv"
            )
        notification_ref = _require(row, "source_notification_ref", path.name, line_no)
        raw_serial = _require(row, "source_serial", path.name, line_no)
        try:
            serial = int(raw_serial)
        except ValueError as error:
            raise CurationError(
                f"{path.name} line {line_no}: invalid source_serial {raw_serial!r}"
            ) from error
        if serial <= 0:
            raise CurationError(f"{path.name} line {line_no}: source_serial must be positive")
        ingredient_display = _require(row, "ingredient", path.name, line_no)
        form_text = _require(row, "dosage_form", path.name, line_no)
        strength_text = _require(row, "strength", path.name, line_no)
        unit_text = _require(row, "unit", path.name, line_no)
        source = _require(row, "source", path.name, line_no)

        form = parse_dosage_form(form_text)
        if not isinstance(form, FormReading):
            raise CurationError(
                f"{path.name} line {line_no}: dosage_form {form_text!r} rejected ({form.reason})"
            )
        strengths = parse_strengths(strength_text)
        if isinstance(strengths, NotRecognised):
            raise CurationError(
                f"{path.name} line {line_no}: strength {strength_text!r} rejected "
                f"({strengths.reason})"
            )
        if len(strengths) != 1:
            raise CurationError(
                f"{path.name} line {line_no}: ratio rule expects a single strength, "
                f"got {len(strengths)}"
            )
        try:
            unit = PackUnit(unit_text)
        except ValueError as error:
            raise CurationError(
                f"{path.name} line {line_no}: unknown unit {unit_text!r}"
            ) from error
        try:
            multiplier = Decimal(_require(row, "price_multiplier", path.name, line_no))
        except InvalidOperation as error:
            raise CurationError(f"{path.name} line {line_no}: invalid price_multiplier") from error
        if not multiplier.is_finite() or multiplier <= 0:
            raise CurationError(f"{path.name} line {line_no}: price_multiplier must be positive")
        try:
            formulation = Formulation(
                components=(Component(ingredient_display, strengths[0]),),
                form=form.form,
                route=form.route,
                release=form.release,
            )
        except ValueError as error:
            raise CurationError(f"{path.name} line {line_no}: {error}") from error
        dedup_key = (notification_ref, formulation.key, unit)
        if dedup_key in seen:
            raise CurationError(f"{path.name} line {line_no}: duplicate ratio rule for {dedup_key}")
        seen.add(dedup_key)
        entries.append(
            CeilingRatioRuleEntry(
                note=note,
                source_notification_ref=notification_ref,
                source_serial=serial,
                ingredient_display_name=ingredient_display,
                formulation=formulation,
                unit=unit,
                price_multiplier=multiplier,
                source=source,
            )
        )
    return tuple(entries)


def load_curation(curation_dir: Path) -> CurationBundle:
    """Load and validate every curation CSV in `curation_dir`."""
    gst_rates = load_gst_rates(curation_dir / "gst_rates.csv")
    salt_equivalences = load_salt_equivalences(curation_dir / "salt_form_equivalence.csv")
    ceiling_notes = load_ceiling_notes(curation_dir / "ceiling_notes.csv")
    ratio_rules = load_ceiling_ratio_rules(curation_dir / "ceiling_ratio_rules.csv", ceiling_notes)
    return CurationBundle(
        gst_rates=gst_rates,
        salt_equivalences=salt_equivalences,
        ceiling_notes=ceiling_notes,
        ratio_rules=ratio_rules,
    )


async def sync_curation_to_db(session: AsyncSession, bundle: CurationBundle) -> CurationSyncSummary:
    """Replace the curated reference tables inside the caller's transaction.

    The CSV files in git are the single source of truth for these tables, so
    replacing them inside one transaction keeps the database in exact sync with
    the reviewed files and is idempotent on repeat runs.
    """
    await session.execute(delete(GstRateRow))
    for rate in bundle.gst_rates:
        session.add(
            GstRateRow(
                scope="medicines",
                rate=rate.rate,
                valid_from=rate.valid_from,
                valid_to=rate.valid_to,
                source_ref=rate.source,
                notes=rate.notes,
            )
        )

    await session.execute(delete(SaltFormEquivalenceRow))
    for salt in bundle.salt_equivalences:
        session.add(
            SaltFormEquivalenceRow(
                ingredient_name=salt.ingredient,
                salt_form_a=salt.salt_form_a,
                salt_form_b=salt.salt_form_b,
                source_ref=salt.source,
                reviewed_by=salt.reviewed_by,
            )
        )

    await session.execute(delete(CeilingNoteRow))
    for note in bundle.ceiling_notes:
        session.add(
            CeilingNoteRow(
                note_code=note.note,
                kind=note.kind,
                ingredient_name=note.ingredient,
                detail=note.detail,
                source_ref=note.source,
            )
        )

    await session.flush()
    return CurationSyncSummary(
        gst_rates=len(bundle.gst_rates),
        salt_equivalences=len(bundle.salt_equivalences),
        ceiling_notes=len(bundle.ceiling_notes),
    )
