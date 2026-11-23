"""Dosage form, release type and route, read from a short description such as "Tablet SR".

The reader must explain every word. A description with a word it does not know
("film coated", "long acting", "foam") is refused rather than read as the plain
form, because an ignored word can change what the medicine is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from dawacheck.domain.results import NotRecognised, Parsed


class DosageForm(StrEnum):
    TABLET = "tablet"
    DISPERSIBLE_TABLET = "dispersible_tablet"
    CHEWABLE_TABLET = "chewable_tablet"
    ORALLY_DISINTEGRATING_TABLET = "orally_disintegrating_tablet"
    SUBLINGUAL_TABLET = "sublingual_tablet"
    EFFERVESCENT_TABLET = "effervescent_tablet"
    VAGINAL_TABLET = "vaginal_tablet"
    CAPSULE = "capsule"
    SYRUP = "syrup"
    SUSPENSION = "suspension"
    ORAL_SOLUTION = "oral_solution"
    ORAL_LIQUID = "oral_liquid"
    POWDER_FOR_ORAL_LIQUID = "powder_for_oral_liquid"
    DROPS = "drops"
    INJECTION = "injection"
    POWDER_FOR_INJECTION = "powder_for_injection"
    CREAM = "cream"
    OINTMENT = "ointment"
    GEL = "gel"
    LOTION = "lotion"
    SUPPOSITORY = "suppository"
    PESSARY = "pessary"
    ENEMA = "enema"
    LOZENGE = "lozenge"
    INHALER = "inhaler"
    METERED_DOSE_INHALER = "metered_dose_inhaler"
    DRY_POWDER_INHALER = "dry_powder_inhaler"
    INHALATION_SOLUTION = "inhalation_solution"
    INHALATION_LIQUID = "inhalation_liquid"
    NASAL_SPRAY = "nasal_spray"
    CHEWING_GUM = "chewing_gum"
    INFUSION = "infusion"


class ReleaseType(StrEnum):
    """Each label is its own type. Deciding that two labels are interchangeable is
    a pharmacist's judgement, recorded in curation, never made here."""

    IR = "ir"  # immediate release: the default when no label is given
    SR = "sr"
    ER = "er"
    XR = "xr"
    CR = "cr"
    MR = "mr"
    DR = "dr"
    EC = "ec"
    PR = "pr"
    GR = "gr"


class Route(StrEnum):
    ORAL = "oral"
    SUBLINGUAL = "sublingual"
    PARENTERAL = "parenteral"
    TOPICAL = "topical"
    OPHTHALMIC = "ophthalmic"
    OTIC = "otic"
    NASAL = "nasal"
    RECTAL = "rectal"
    VAGINAL = "vaginal"
    INHALED = "inhaled"
    UNSPECIFIED = "unspecified"  # e.g. plain "Drops": eye, ear or oral is not guessed


@dataclass(frozen=True, slots=True)
class FormReading:
    form: DosageForm
    release: ReleaseType
    route: Route


_FORMS: dict[tuple[str, ...], tuple[DosageForm, Route]] = {}


def _add(form: DosageForm, route: Route, *phrases: str) -> None:
    for phrase in phrases:
        _FORMS[tuple(phrase.split())] = (form, route)


_add(DosageForm.TABLET, Route.ORAL, "tablet", "tablets", "tab", "tabs")
_add(DosageForm.DISPERSIBLE_TABLET, Route.ORAL, "dispersible tablet", "tablet dispersible")
_add(DosageForm.CHEWABLE_TABLET, Route.ORAL, "chewable tablet", "tablet chewable")
_add(
    DosageForm.ORALLY_DISINTEGRATING_TABLET,
    Route.ORAL,
    "orally disintegrating tablet",
    "mouth dissolving tablet",
    "odt",
)
_add(
    DosageForm.SUBLINGUAL_TABLET,
    Route.SUBLINGUAL,
    "sublingual tablet",
    "tablet sublingual",
    "tablet sub lingual",
    "sub lingual tablet",
)
_add(DosageForm.EFFERVESCENT_TABLET, Route.ORAL, "effervescent tablet")
_add(DosageForm.VAGINAL_TABLET, Route.VAGINAL, "vaginal tablet")
_add(DosageForm.CAPSULE, Route.ORAL, "capsule", "capsules", "cap", "caps")
_add(DosageForm.SYRUP, Route.ORAL, "syrup", "syp")
_add(DosageForm.SUSPENSION, Route.ORAL, "suspension", "susp", "oral suspension")
_add(DosageForm.ORAL_SOLUTION, Route.ORAL, "oral solution")
_add(DosageForm.ORAL_LIQUID, Route.ORAL, "oral liquid")
_add(
    DosageForm.POWDER_FOR_ORAL_LIQUID,
    Route.ORAL,
    "powder for oral liquid",
    "powder for oral suspension",
    "dry syrup",
)
_add(DosageForm.DROPS, Route.UNSPECIFIED, "drops")
_add(DosageForm.DROPS, Route.OPHTHALMIC, "eye drops", "eye drop", "ophthalmic drops")
_add(DosageForm.DROPS, Route.OTIC, "ear drops")
_add(DosageForm.DROPS, Route.NASAL, "nasal drops")
_add(DosageForm.DROPS, Route.ORAL, "oral drops")
_add(DosageForm.INJECTION, Route.PARENTERAL, "injection", "inj")
_add(
    DosageForm.POWDER_FOR_INJECTION,
    Route.PARENTERAL,
    "powder for injection",
    "lyophilized powder for injection",
    "lyophilised powder for injection",
)
_add(DosageForm.CREAM, Route.TOPICAL, "cream")
_add(DosageForm.OINTMENT, Route.TOPICAL, "ointment", "oint")
_add(DosageForm.OINTMENT, Route.OPHTHALMIC, "eye ointment", "ophthalmic ointment")
_add(DosageForm.GEL, Route.TOPICAL, "gel")
_add(DosageForm.LOTION, Route.TOPICAL, "lotion")
_add(DosageForm.SUPPOSITORY, Route.RECTAL, "suppository", "suppositories")
_add(DosageForm.PESSARY, Route.VAGINAL, "pessary", "pessaries")
_add(DosageForm.ENEMA, Route.RECTAL, "enema", "retention enema")
_add(DosageForm.LOZENGE, Route.ORAL, "lozenge", "lozenges")
_add(DosageForm.INHALER, Route.INHALED, "inhaler")
_add(
    DosageForm.METERED_DOSE_INHALER,
    Route.INHALED,
    "metered dose inhaler",
    "inhalation mdi",
    "mdi",
)
_add(
    DosageForm.DRY_POWDER_INHALER,
    Route.INHALED,
    "dry powder inhaler",
    "inhalation dpi",
    "dpi",
)
_add(
    DosageForm.INHALATION_SOLUTION,
    Route.INHALED,
    "respirator solution",
    "respirator solution for use in nebulizer",
    "nebulizer solution",
    "nebuliser solution",
    "respules",
    "solution for nebulizer",
    "solution for nebuliser",
)
_add(DosageForm.INHALATION_LIQUID, Route.INHALED, "liquid for inhalation")
_add(DosageForm.NASAL_SPRAY, Route.NASAL, "nasal spray")
_add(DosageForm.CHEWING_GUM, Route.ORAL, "gum", "chewing gum")
_add(DosageForm.INFUSION, Route.PARENTERAL, "solution for infusion", "infusion")

_RELEASES: dict[tuple[str, ...], ReleaseType] = {
    ("sustained", "release"): ReleaseType.SR,
    ("sr",): ReleaseType.SR,
    ("extended", "release"): ReleaseType.ER,
    ("er",): ReleaseType.ER,
    ("xr",): ReleaseType.XR,
    ("controlled", "release"): ReleaseType.CR,
    ("cr",): ReleaseType.CR,
    ("modified", "release"): ReleaseType.MR,
    ("mr",): ReleaseType.MR,
    ("delayed", "release"): ReleaseType.DR,
    ("dr",): ReleaseType.DR,
    ("enteric", "coated"): ReleaseType.EC,
    ("ec",): ReleaseType.EC,
    ("prolonged", "release"): ReleaseType.PR,
    ("gastro", "resistant"): ReleaseType.GR,
}

# Pharmacopoeia marks: they say which standard the product meets, not what it is.
_IGNORED = frozenset({("ip",), ("bp",), ("usp",), ("as", "per", "ip"), ("as", "per", "bp")})

_LONGEST_PHRASE = max(len(p) for p in [*_FORMS, *_RELEASES, *_IGNORED])


def form_phrases() -> tuple[str, ...]:
    """Every dosage-form phrase the reader knows, for locating a form inside longer text."""
    return tuple(" ".join(tokens) for tokens in _FORMS)


def release_phrases() -> tuple[str, ...]:
    """Every release-type phrase the reader knows ("sustained release", "sr", ...)."""
    return tuple(" ".join(tokens) for tokens in _RELEASES)


def parse_dosage_form(text: str) -> Parsed[FormReading]:
    tokens = re.sub(r"[^0-9a-z]+", " ", text.lower()).split()
    forms: list[tuple[DosageForm, Route]] = []
    releases: list[ReleaseType] = []
    unknown: list[str] = []
    position = 0
    while position < len(tokens):
        for length in range(min(_LONGEST_PHRASE, len(tokens) - position), 0, -1):
            window = tuple(tokens[position : position + length])
            if window in _FORMS:
                forms.append(_FORMS[window])
                break
            if window in _RELEASES:
                releases.append(_RELEASES[window])
                break
            if window in _IGNORED:
                break
        else:
            length = 1
            unknown.append(tokens[position])
        position += length

    if not forms:
        return NotRecognised(text, "no dosage form found")
    if len(set(forms)) > 1:
        return NotRecognised(text, "more than one dosage form")
    if unknown:
        return NotRecognised(text, f"words not understood: {' '.join(unknown)}")
    if len(set(releases)) > 1:
        return NotRecognised(text, "more than one release type")
    form, route = forms[0]
    return FormReading(form, releases[0] if releases else ReleaseType.IR, route)
