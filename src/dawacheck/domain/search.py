"""Pure text normalization and query parsing for medicine search (SPEC §7).

Both the database search index (`formulation.search_text`, `product.search_text`)
and incoming search queries pass through `normalize_search_text`, so casing,
accents, hyphens and missing spaces ("metformin500", "5-Fluorouracil") agree
without relying on superuser PostgreSQL function definitions.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from dawacheck.domain.forms import DosageForm, ReleaseType
from dawacheck.domain.formulation import Formulation
from dawacheck.domain.quantity import format_strength, strength_key

_LETTER_DIGIT_BOUNDARY = re.compile(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])")
_NON_WORD = re.compile(r"[^a-z0-9.]+")
_STRENGTH_UNITS = frozenset(
    {"mg", "mcg", "ug", "g", "gm", "ml", "l", "iu", "units", "unit", "mmol", "meq"}
)
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")
_MAX_TOKENS = 10

_RELEASE_SEARCH_ALIASES: dict[ReleaseType, str] = {
    ReleaseType.IR: "",
    ReleaseType.SR: "sr sustained release",
    ReleaseType.ER: "er extended release",
    ReleaseType.XR: "xr extended release",
    ReleaseType.CR: "cr controlled release",
    ReleaseType.MR: "mr modified release",
    ReleaseType.DR: "dr delayed release",
    ReleaseType.EC: "ec enteric coated",
    ReleaseType.PR: "pr prolonged release",
    ReleaseType.GR: "gr gastro resistant",
}

_FORM_SEARCH_ALIASES: dict[DosageForm, str] = {
    DosageForm.METERED_DOSE_INHALER: "metered dose inhaler mdi inhaler",
    DosageForm.DRY_POWDER_INHALER: "dry powder inhaler dpi inhaler",
    DosageForm.ORALLY_DISINTEGRATING_TABLET: "orally disintegrating tablet odt",
    DosageForm.INHALATION_SOLUTION: "inhalation solution respirator solution nebulizer respules",
}


@dataclass(frozen=True, slots=True)
class ParsedQuery:
    raw: str
    normalized: str
    name_part: str
    tokens: tuple[str, ...]
    strength_tokens: tuple[str, ...]


def normalize_search_text(text: str) -> str:
    """Fold accents, lowercase, split letter/digit boundaries and collapse spaces."""
    folded = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(ch for ch in folded if not unicodedata.combining(ch))
    lowered = ascii_only.casefold()
    separated = _LETTER_DIGIT_BOUNDARY.sub(" ", lowered)
    cleaned = _NON_WORD.sub(" ", separated)
    # Strip stray dots not surrounded by digits (e.g. "tab." -> "tab", keep "0.5").
    tokens = [tok.strip(".") for tok in cleaned.split()]
    return " ".join(tok for tok in tokens if tok)


def parse_search_query(raw: str) -> ParsedQuery:
    """Split a user search string into normalized text, drug-name core and trailing strengths."""
    normalized = normalize_search_text(raw)
    all_tokens = tuple(normalized.split()[:_MAX_TOKENS])
    if not all_tokens:
        return ParsedQuery(raw=raw, normalized="", name_part="", tokens=(), strength_tokens=())

    # Peel trailing strength numbers and units ("metformin 500 mg" -> "metformin", ("500",))
    # while keeping leading numbers that are part of an INN ("5 fluorouracil", "6 mercaptopurine").
    end = len(all_tokens)
    strength_nums: list[str] = []
    while end > 1:
        tok = all_tokens[end - 1]
        if tok in _STRENGTH_UNITS:
            end -= 1
        elif _NUMBER.fullmatch(tok):
            strength_nums.append(tok)
            end -= 1
        else:
            break
    strength_nums.reverse()
    name_tokens = all_tokens[:end]
    return ParsedQuery(
        raw=raw,
        normalized=" ".join(all_tokens),
        name_part=" ".join(name_tokens),
        tokens=all_tokens,
        strength_tokens=tuple(strength_nums),
    )


def build_formulation_search_text(
    formulation: Formulation,
    display_names: dict[str, str] | None = None,
    synonyms: tuple[str, ...] = (),
) -> str:
    """Deterministic normalized search text stored on `formulation.search_text`."""
    parts: list[str] = []
    for comp in formulation.components:
        parts.append(comp.ingredient)
        if display_names and comp.ingredient in display_names:
            parts.append(display_names[comp.ingredient])
        if comp.salt_form:
            parts.append(comp.salt_form)
    for comp in formulation.components:
        parts.append(format_strength(comp.strength))
        parts.append(strength_key(comp.strength))
    parts.extend(synonyms)
    form_alias = _FORM_SEARCH_ALIASES.get(
        formulation.form, formulation.form.value.replace("_", " ")
    )
    parts.append(form_alias)
    release_alias = _RELEASE_SEARCH_ALIASES[formulation.release]
    if release_alias:
        parts.append(release_alias)
    parts.append(formulation.route.value)
    # Deduplicate consecutive/repeated tokens while preserving order for concise GIN indexes.
    seen: set[str] = set()
    ordered: list[str] = []
    for token in normalize_search_text(" ".join(parts)).split():
        if token not in seen:
            seen.add(token)
            ordered.append(token)
    return " ".join(ordered)


def build_product_search_text(
    brand_name: str,
    manufacturer: str | None,
    formulation_search_text: str | None = None,
) -> str:
    """Deterministic normalized search text stored on `product.search_text`."""
    parts = [brand_name]
    if manufacturer:
        parts.append(manufacturer)
    if formulation_search_text:
        parts.append(formulation_search_text)
    seen: set[str] = set()
    ordered: list[str] = []
    for token in normalize_search_text(" ".join(parts)).split():
        if token not in seen:
            seen.add(token)
            ordered.append(token)
    return " ".join(ordered)
