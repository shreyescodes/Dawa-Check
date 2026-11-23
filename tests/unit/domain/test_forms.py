"""Dosage forms, release types and routes: read conservatively, never guessed."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dawacheck.domain.forms import (
    DosageForm,
    FormReading,
    ReleaseType,
    Route,
    form_phrases,
    parse_dosage_form,
    release_phrases,
)
from dawacheck.domain.results import NotRecognised


@pytest.mark.parametrize(
    ("text", "form", "release", "route"),
    [
        ("Tablet", DosageForm.TABLET, ReleaseType.IR, Route.ORAL),
        ("Tab.", DosageForm.TABLET, ReleaseType.IR, Route.ORAL),
        ("tabs", DosageForm.TABLET, ReleaseType.IR, Route.ORAL),
        ("Capsule", DosageForm.CAPSULE, ReleaseType.IR, Route.ORAL),
        ("Cap", DosageForm.CAPSULE, ReleaseType.IR, Route.ORAL),
        ("Syp", DosageForm.SYRUP, ReleaseType.IR, Route.ORAL),
        ("Oral liquid", DosageForm.ORAL_LIQUID, ReleaseType.IR, Route.ORAL),
        ("Injection", DosageForm.INJECTION, ReleaseType.IR, Route.PARENTERAL),
        ("Inj.", DosageForm.INJECTION, ReleaseType.IR, Route.PARENTERAL),
        ("Powder for Injection", DosageForm.POWDER_FOR_INJECTION, ReleaseType.IR, Route.PARENTERAL),
        ("Oint", DosageForm.OINTMENT, ReleaseType.IR, Route.TOPICAL),
        ("Eye ointment", DosageForm.OINTMENT, ReleaseType.IR, Route.OPHTHALMIC),
        ("Eye drops", DosageForm.DROPS, ReleaseType.IR, Route.OPHTHALMIC),
        ("Drops", DosageForm.DROPS, ReleaseType.IR, Route.UNSPECIFIED),
        ("Suppository", DosageForm.SUPPOSITORY, ReleaseType.IR, Route.RECTAL),
        ("Chewable Tablet", DosageForm.CHEWABLE_TABLET, ReleaseType.IR, Route.ORAL),
        ("Dispersible Tablet", DosageForm.DISPERSIBLE_TABLET, ReleaseType.IR, Route.ORAL),
        ("ODT", DosageForm.ORALLY_DISINTEGRATING_TABLET, ReleaseType.IR, Route.ORAL),
        ("Tablet (Sub -lingual)", DosageForm.SUBLINGUAL_TABLET, ReleaseType.IR, Route.SUBLINGUAL),
        ("Tablet SR", DosageForm.TABLET, ReleaseType.SR, Route.ORAL),
        ("Extended release tablet", DosageForm.TABLET, ReleaseType.ER, Route.ORAL),
        ("Tablet (Modified release)", DosageForm.TABLET, ReleaseType.MR, Route.ORAL),
        ("Enteric coated tablet", DosageForm.TABLET, ReleaseType.EC, Route.ORAL),
        ("Capsule (Delayed release)", DosageForm.CAPSULE, ReleaseType.DR, Route.ORAL),
        ("Tablet IP", DosageForm.TABLET, ReleaseType.IR, Route.ORAL),
        ("Eye drop", DosageForm.DROPS, ReleaseType.IR, Route.OPHTHALMIC),
        ("Nasal Spray", DosageForm.NASAL_SPRAY, ReleaseType.IR, Route.NASAL),
        ("Gum", DosageForm.CHEWING_GUM, ReleaseType.IR, Route.ORAL),
        ("Solution for infusion", DosageForm.INFUSION, ReleaseType.IR, Route.PARENTERAL),
        ("Injection (as per IP) -", DosageForm.INJECTION, ReleaseType.IR, Route.PARENTERAL),
        (
            "Respirator Solution (Solution for Nebulizer",
            DosageForm.INHALATION_SOLUTION,
            ReleaseType.IR,
            Route.INHALED,
        ),
        ("Inhalation (MDI)", DosageForm.METERED_DOSE_INHALER, ReleaseType.IR, Route.INHALED),
        ("Inhalation (DPI)", DosageForm.DRY_POWDER_INHALER, ReleaseType.IR, Route.INHALED),
        (
            "Respirator solution for use in nebulizer",
            DosageForm.INHALATION_SOLUTION,
            ReleaseType.IR,
            Route.INHALED,
        ),
    ],
)
def test_forms_are_read(text: str, form: DosageForm, release: ReleaseType, route: Route) -> None:
    assert parse_dosage_form(text) == FormReading(form, release, route)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("", "no dosage form"),
        ("Long acting tablet", "not understood"),  # an unknown qualifier is not ignored
        ("Film coated tablet", "not understood"),
        ("Tablet capsule", "more than one dosage form"),
        ("Inhalation (MDI/DPI)", "more than one dosage form"),
        ("Tablet SR ER", "more than one release type"),
        ("Solution", "no dosage form"),  # oral, injectable or topical? not guessed
        ("Retention Enema (Foam)", "not understood"),
        ("Injection (Long acting)", "not understood"),
        ("Injection (Regular:NPH) Injection", "not understood"),
    ],
)
def test_unclear_forms_are_refused(text: str, reason: str) -> None:
    result = parse_dosage_form(text)
    assert isinstance(result, NotRecognised)
    assert reason in result.reason


def test_release_labels_are_never_merged() -> None:
    """SR and ER may describe similar products, but that judgement is not made by a parser."""
    sr = parse_dosage_form("Tablet SR")
    er = parse_dosage_form("Tablet ER")
    assert isinstance(sr, FormReading)
    assert isinstance(er, FormReading)
    assert sr.release != er.release


def test_every_known_phrase_is_read_on_its_own() -> None:
    for phrase in form_phrases():
        assert isinstance(parse_dosage_form(phrase), FormReading), phrase


def test_every_release_phrase_combines_with_tablet() -> None:
    for phrase in release_phrases():
        reading = parse_dosage_form(f"Tablet {phrase}")
        assert isinstance(reading, FormReading), phrase
        assert reading.release != ReleaseType.IR


def test_mdi_and_dpi_are_distinct_dosage_forms() -> None:
    mdi = parse_dosage_form("Inhalation (MDI)")
    dpi = parse_dosage_form("Inhalation (DPI)")
    assert isinstance(mdi, FormReading)
    assert isinstance(dpi, FormReading)
    assert mdi.form != dpi.form


@given(st.sampled_from(form_phrases()), st.sampled_from(["", " ", "  "]))
def test_case_and_spacing_do_not_matter(phrase: str, pad: str) -> None:
    assert parse_dosage_form(f"{pad}{phrase.upper()}{pad}") == parse_dosage_form(phrase)
