"""Silver layer for NPPA ceiling-price notifications.

Converts extracted PDF table rows into typed `SilverCeiling` records using the
pure domain parsers. Any row the parsers cannot read with certainty goes to
`QueuedRow` with the exact reason — nothing is guessed and nothing is dropped.
Ratio rules cited in `data/curation/ceiling_ratio_rules.csv` expand into
additional `derived_ceilings` referencing their note code.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

from dawacheck.domain.forms import FormReading, parse_dosage_form
from dawacheck.domain.formulation import Component, Formulation, normalise_name
from dawacheck.domain.pack import Pack, PackUnit, parse_pack
from dawacheck.domain.quantity import parse_strengths
from dawacheck.domain.results import NotRecognised
from dawacheck.ingest.curation import CeilingRatioRuleEntry
from dawacheck.ingest.gates import QueuedRow, SilverBatch, SilverCeiling
from dawacheck.ingest.manifest import ManifestEntry
from dawacheck.ingest.nppa.extract import RawNppaRow, SchemaContractError

_FOUR_PLACES = Decimal("0.0001")
_COMPONENT_LABEL = re.compile(r"\(\s*[A-Za-z]\s*\)")
_TRAILING_FOOTNOTE = re.compile(r"\s*\*+\s*$")
_PACK_QUALIFIER_IN_STRENGTH = re.compile(
    r"\(\s*(?:pack\s+of|less\s+than|\d+(?:\.\d+)?\s*(?:ml|mL|g|gm)\b)[^)]*\)+",
    re.IGNORECASE,
)
_GLASS_PACK_UNIT = re.compile(r"\b(?:glass|non-?\s*glass|each\s+pack|per\s+\d+)\b", re.IGNORECASE)


def build_silver_batch(
    raw_rows: tuple[RawNppaRow, ...],
    entry: ManifestEntry,
    ratio_rules: tuple[CeilingRatioRuleEntry, ...] = (),
) -> SilverBatch:
    """Parse every raw NPPA row into either a direct `SilverCeiling` or a `QueuedRow`."""
    direct: list[SilverCeiling] = []
    queued: list[QueuedRow] = []
    raw_by_serial = {row.serial: row for row in raw_rows}

    for row in raw_rows:
        outcome = _parse_row(row, entry)
        if isinstance(outcome, SilverCeiling):
            direct.append(outcome)
        else:
            queued.append(outcome)

    derived = _apply_ratio_rules(raw_by_serial, entry, ratio_rules)
    return SilverBatch(
        series=entry.series,
        notification_ref=entry.notification_ref,
        rows_in=len(raw_rows),
        direct_ceilings=tuple(direct),
        derived_ceilings=tuple(derived),
        queued=tuple(queued),
    )


def _parse_row(row: RawNppaRow, entry: ManifestEntry) -> SilverCeiling | QueuedRow:
    row_ref = f"serial:{row.serial}"
    form_text, strength_text = _split_form_and_strength(row.dosage_form_and_strength)

    # Detect pack-specific ceilings (e.g. "4mg/mL (Pack of 10ML)", "1000ml Glass"):
    # these depend on fill size or container material and must never receive a single
    # universal per-unit ceiling (R1 excludes separately priced formulations).
    if _is_pack_specific(strength_text, row.unit):
        base_key = _try_base_formulation_key(row.medicine, form_text, strength_text)
        return QueuedRow(
            row_ref=row_ref,
            raw_text=row.raw_text,
            raw_fields=row.raw_fields,
            reason="pack-specific ceiling (separately priced)",
            separately_priced_formulation_key=base_key,
        )

    problems: list[str] = []
    form = parse_dosage_form(form_text)
    if isinstance(form, NotRecognised):
        problems.append(f"form: {form.reason}: {form_text!r}")

    strengths = (
        parse_strengths(strength_text)
        if strength_text
        else NotRecognised("", "no strength in the row")
    )
    if isinstance(strengths, NotRecognised):
        problems.append(f"strength: {strengths.reason}: {strength_text!r}")

    pack = parse_pack(row.unit)
    unit: PackUnit | None = None
    if isinstance(pack, NotRecognised):
        problems.append(f"unit: {pack.reason}: {row.unit!r}")
    else:
        unit, pack_problem = _single_ceiling_unit(pack, row.unit)
        if pack_problem is not None:
            problems.append(pack_problem)

    if problems or not isinstance(form, FormReading) or isinstance(strengths, NotRecognised):
        return QueuedRow(
            row_ref=row_ref,
            raw_text=row.raw_text,
            raw_fields=row.raw_fields,
            reason=" | ".join(problems),
        )
    if unit is None:
        return QueuedRow(
            row_ref=row_ref,
            raw_text=row.raw_text,
            raw_fields=row.raw_fields,
            reason="unit: could not determine single pricing unit",
        )

    ingredient_names = _split_ingredients(row.medicine)
    if len(ingredient_names) != len(strengths) or any(not name for name in ingredient_names):
        return QueuedRow(
            row_ref=row_ref,
            raw_text=row.raw_text,
            raw_fields=row.raw_fields,
            reason=(
                f"ingredients: expected {len(strengths)} ingredient(s), "
                f"got {len(ingredient_names)} from {row.medicine!r}"
            ),
        )

    try:
        components = tuple(
            Component(ingredient=name, strength=strength)
            for name, strength in zip(ingredient_names, strengths, strict=True)
        )
        formulation = Formulation(
            components=components,
            form=form.form,
            route=form.route,
            release=form.release,
        )
    except ValueError as error:
        return QueuedRow(
            row_ref=row_ref,
            raw_text=row.raw_text,
            raw_fields=row.raw_fields,
            reason=f"formulation: {error}: {row.medicine!r}",
        )

    display_names = {
        normalise_name(raw_name): " ".join(raw_name.split()) for raw_name in ingredient_names
    }
    return SilverCeiling(
        serial=row.serial,
        formulation=formulation,
        ingredient_display_names=display_names,
        unit=unit,
        unit_price_ex_gst=row.ceiling_price.quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP),
        notification_ref=entry.notification_ref,
        notified_on=entry.notified_on,
        valid_from=entry.effective_from,
        nlem_ref=entry.nlem_ref,
        derived_from_note=None,
    )


def _apply_ratio_rules(
    raw_by_serial: dict[int, RawNppaRow],
    entry: ManifestEntry,
    ratio_rules: tuple[CeilingRatioRuleEntry, ...],
) -> list[SilverCeiling]:
    derived: list[SilverCeiling] = []
    for rule in ratio_rules:
        if rule.source_notification_ref != entry.notification_ref:
            continue
        source_row = raw_by_serial.get(rule.source_serial)
        if source_row is None:
            raise SchemaContractError(
                f"ratio rule note ({rule.note}) references serial {rule.source_serial}, "
                f"which does not exist in {entry.notification_ref}"
            )
        price = (source_row.ceiling_price * rule.price_multiplier).quantize(
            _FOUR_PLACES, rounding=ROUND_HALF_UP
        )
        ingredient_key = rule.formulation.components[0].ingredient
        derived.append(
            SilverCeiling(
                serial=rule.source_serial,
                formulation=rule.formulation,
                ingredient_display_names={ingredient_key: rule.ingredient_display_name},
                unit=rule.unit,
                unit_price_ex_gst=price,
                notification_ref=entry.notification_ref,
                notified_on=entry.notified_on,
                valid_from=entry.effective_from,
                nlem_ref=entry.nlem_ref,
                derived_from_note=rule.note,
            )
        )
    return derived


def _split_form_and_strength(text: str) -> tuple[str, str]:
    match = re.search(r"\d", text)
    if match is None:
        return text.strip(), ""
    return text[: match.start()].strip(), text[match.start() :].strip()


def _split_ingredients(medicine: str) -> list[str]:
    cleaned = _TRAILING_FOOTNOTE.sub("", medicine).strip()
    parts = cleaned.split("+")
    return [" ".join(_COMPONENT_LABEL.sub(" ", part).split()) for part in parts]


def _single_ceiling_unit(pack: Pack, raw_unit: str) -> tuple[PackUnit | None, str | None]:
    if pack.count is not None and pack.measure is not None:
        return (
            None,
            f"unit: pack specifies both count and fill size ({raw_unit!r}); separately priced",
        )
    if pack.count is not None and pack.count_unit is not None:
        if pack.count != Decimal(1):
            return None, f"unit: expected price per 1 unit, got {pack.count} ({raw_unit!r})"
        return pack.count_unit, None
    if pack.measure is not None and pack.measure_unit is not None:
        if pack.measure != Decimal(1):
            return None, f"unit: expected price per 1 unit, got {pack.measure} ({raw_unit!r})"
        return pack.measure_unit, None
    return None, f"unit: unrecognised pack {raw_unit!r}"


def _is_pack_specific(strength_text: str, unit_text: str) -> bool:
    return bool(
        _PACK_QUALIFIER_IN_STRENGTH.search(strength_text) or _GLASS_PACK_UNIT.search(unit_text)
    )


def _try_base_formulation_key(medicine: str, form_text: str, strength_text: str) -> str | None:
    stripped_strength = _PACK_QUALIFIER_IN_STRENGTH.sub("", strength_text).strip()
    form = parse_dosage_form(form_text)
    if not isinstance(form, FormReading) or not stripped_strength:
        return None
    strengths = parse_strengths(stripped_strength)
    if isinstance(strengths, NotRecognised):
        return None
    ingredients = _split_ingredients(medicine)
    if len(ingredients) != len(strengths) or any(not name for name in ingredients):
        return None
    try:
        formulation = Formulation(
            components=tuple(
                Component(name, strength)
                for name, strength in zip(ingredients, strengths, strict=True)
            ),
            form=form.form,
            route=form.route,
            release=form.release,
        )
    except ValueError:
        return None
    return formulation.key
