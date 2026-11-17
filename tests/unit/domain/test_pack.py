"""Pack sizes: read only from recognised patterns, never guessed."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dawacheck.domain.forms import DosageForm
from dawacheck.domain.pack import CONTAINERS, COUNTABLE, Pack, PackUnit, format_pack, parse_pack
from dawacheck.domain.results import NotRecognised

D = Decimal


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("10 tabs", Pack(count=D(10), count_unit=PackUnit.TABLET)),
        ("10 Tablets", Pack(count=D(10), count_unit=PackUnit.TABLET)),
        ("1 Tablet", Pack(count=D(1), count_unit=PackUnit.TABLET)),
        ("1 Capsule", Pack(count=D(1), count_unit=PackUnit.CAPSULE)),
        ("1 Vial", Pack(count=D(1), count_unit=PackUnit.VIAL)),
        ("1 Metered Dose", Pack(count=D(1), count_unit=PackUnit.DOSE)),
        ("1 Lozenges", Pack(count=D(1), count_unit=PackUnit.LOZENGE)),
        ("100 ml", Pack(measure=D(100), measure_unit=PackUnit.ML)),
        ("1 ML", Pack(measure=D(1), measure_unit=PackUnit.ML)),
        ("1 GM", Pack(measure=D(1), measure_unit=PackUnit.G)),
        (
            "15 g tube",
            Pack(count=D(1), count_unit=PackUnit.TUBE, measure=D(15), measure_unit=PackUnit.G),
        ),
        (
            "1 vial of 2 ml",
            Pack(count=D(1), count_unit=PackUnit.VIAL, measure=D(2), measure_unit=PackUnit.ML),
        ),
        (
            "5 ampoules of 2 ml",
            Pack(count=D(5), count_unit=PackUnit.AMPOULE, measure=D(10), measure_unit=PackUnit.ML),
        ),
        (
            "1 Vial (0.5ML)",
            Pack(count=D(1), count_unit=PackUnit.VIAL, measure=D("0.5"), measure_unit=PackUnit.ML),
        ),
        ("1 Capusle", Pack(count=D(1), count_unit=PackUnit.CAPSULE)),  # NPPA's own spelling
        ("3 x 10 tablets", Pack(count=D(30), count_unit=PackUnit.TABLET)),
        ("3 strips of 10 capsules", Pack(count=D(30), count_unit=PackUnit.CAPSULE)),
    ],
)
def test_packs_are_read(text: str, expected: Pack) -> None:
    assert parse_pack(text) == expected


def test_a_strip_needs_the_dosage_form_to_know_what_it_holds() -> None:
    assert isinstance(parse_pack("strip of 15"), NotRecognised)
    assert parse_pack("strip of 15", form=DosageForm.TABLET) == Pack(
        count=D(15), count_unit=PackUnit.TABLET
    )
    assert parse_pack("strip of 15", form=DosageForm.CAPSULE) == Pack(
        count=D(15), count_unit=PackUnit.CAPSULE
    )
    # A strip of syrup makes no sense, so nothing is assumed.
    assert isinstance(parse_pack("strip of 15", form=DosageForm.SYRUP), NotRecognised)


@pytest.mark.parametrize("text", ["1 Combi Pack", "Kit of 3", "1 tablet + 1 capsule", "co-pack"])
def test_kits_and_co_packs_are_excluded(text: str) -> None:
    result = parse_pack(text)
    assert isinstance(result, NotRecognised)
    assert "kit" in result.reason


@pytest.mark.parametrize(
    "text",
    [
        "",
        "10's",
        "1 Cubic Meter",
        "a few tablets",
        "0 tablets",
        "10 ml 5 ml",
        "2.5 tablets",
    ],
)
def test_anything_else_is_refused(text: str) -> None:
    assert isinstance(parse_pack(text), NotRecognised)


def test_quantity_is_given_only_in_units_the_pack_has() -> None:
    vial = parse_pack("1 vial of 2 ml")
    assert isinstance(vial, Pack)
    assert vial.quantity(PackUnit.VIAL) == D(1)
    assert vial.quantity(PackUnit.ML) == D(2)
    assert vial.quantity(PackUnit.TABLET) is None


def test_packs_cannot_be_built_invalid() -> None:
    with pytest.raises(ValueError, match="nothing"):
        Pack()
    with pytest.raises(ValueError, match="whole number"):
        Pack(count=D("2.5"), count_unit=PackUnit.TABLET)
    with pytest.raises(ValueError, match="container"):
        Pack(count=D(10), count_unit=PackUnit.TABLET, measure=D(5), measure_unit=PackUnit.ML)
    with pytest.raises(ValueError, match="ml or g"):
        Pack(measure=D(5), measure_unit=PackUnit.TABLET)
    with pytest.raises(ValueError, match="positive"):
        Pack(measure=D(0), measure_unit=PackUnit.ML)


# --- properties --------------------------------------------------------------

counts = st.integers(min_value=1, max_value=1000).map(Decimal)
measures = st.decimals(min_value=D("0.1"), max_value=D("5000"), places=1)


@st.composite
def packs(draw: st.DrawFn) -> Pack:
    shape = draw(st.sampled_from(["count", "measure", "container"]))
    if shape == "count":
        return Pack(count=draw(counts), count_unit=draw(st.sampled_from(sorted(COUNTABLE))))
    measure_unit = draw(st.sampled_from([PackUnit.ML, PackUnit.G]))
    if shape == "measure":
        return Pack(measure=draw(measures), measure_unit=measure_unit)
    count = draw(counts)
    return Pack(
        count=count,
        count_unit=draw(st.sampled_from(sorted(CONTAINERS))),
        measure=count * draw(measures),
        measure_unit=measure_unit,
    )


@given(packs())
def test_format_then_parse_gives_back_the_same_pack(pack: Pack) -> None:
    assert parse_pack(format_pack(pack)) == pack


def test_the_multiplication_sign_is_read_like_x() -> None:
    assert parse_pack("3 × 10 tablets") == parse_pack("3 x 10 tablets")
