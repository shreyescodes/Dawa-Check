"""Tests for deterministic prescription grounding and abstention thresholds (SPEC §5)."""

from __future__ import annotations

import asyncio
from decimal import Decimal

from dawacheck.ocr.grounding import PrescriptionGrounder
from dawacheck.ocr.schemas import ExtractedLine, ExtractedMedicine
from dawacheck.services.ports import SearchHit, SearchPage


class _StubSearch:
    def __init__(self, hits: tuple[SearchHit, ...]) -> None:
        self._hits = hits
        self.queries: list[str] = []

    async def search(self, query: str, *, limit: int = 20, cursor: str | None = None) -> SearchPage:
        self.queries.append(query)
        q_tokens = set(query.casefold().split())
        matched = [
            h
            for h in self._hits
            if any(
                tok in h.title.casefold() or tok in h.formulation_key.casefold()
                for tok in q_tokens
                if len(tok) >= 3
            )
        ]
        return SearchPage(items=tuple(matched[:limit]), next_cursor=None)


def _hit(
    *,
    hit_id: int,
    title: str,
    subtitle: str,
    formulation_key: str,
    score: str = "155.000",
    is_scheduled: bool = True,
) -> SearchHit:
    return SearchHit(
        kind="formulation",
        id=hit_id,
        title=title,
        subtitle=subtitle,
        formulation_id=hit_id,
        formulation_key=formulation_key,
        is_scheduled=is_scheduled,
        ceiling_unit_price_ex_gst=Decimal("1.5000"),
        ceiling_unit="tablet",
        score=Decimal(score),
    )


def test_grounding_suggests_clear_unambiguous_match_with_confirmation_required() -> None:
    search = _StubSearch(
        (
            _hit(
                hit_id=1,
                title="Metformin 500mg",
                subtitle="tablet · oral",
                formulation_key="metformin|500mg|tablet|ir|oral",
                score="165.000",
            ),
            _hit(
                hit_id=2,
                title="Metformin 1000mg",
                subtitle="tablet · oral",
                formulation_key="metformin|1000mg|tablet|ir|oral",
                score="130.000",
            ),
        )
    )
    grounder = PrescriptionGrounder(search)
    line = ExtractedLine(
        raw_text="Tab Metformin 500mg BD",
        extracted=ExtractedMedicine(name="Tab Metformin", strength="500mg", form="tablet"),
        confidence=Decimal("0.940"),
        legibility="clear",
    )

    grounded = asyncio.run(grounder.ground_line(line))

    assert grounded.requires_confirmation is True
    assert grounded.abstained is False
    assert grounded.abstention_reason is None
    assert grounded.suggested_candidate_index == 0
    assert grounded.candidates[0].formulation_id == 1
    # Strength mismatch penalty pushes 1000mg cleanly below 500mg by >= delta (0.120).
    assert grounded.candidates[0].score - grounded.candidates[1].score >= Decimal("0.120")
    # Rx prefix "Tab" stripped before querying search.
    assert search.queries[0] == "metformin 500mg"


def test_grounding_abstains_when_top_two_candidates_are_ambiguous() -> None:
    search = _StubSearch(
        (
            _hit(
                hit_id=1,
                title="Metformin 500mg",
                subtitle="tablet · oral",
                formulation_key="metformin|500mg|tablet|ir|oral",
                score="155.000",
            ),
            _hit(
                hit_id=2,
                title="Metformin 500mg",
                subtitle="tablet (SR) · oral",
                formulation_key="metformin|500mg|tablet|sr|oral",
                score="154.000",
            ),
        )
    )
    grounder = PrescriptionGrounder(search)
    line = ExtractedLine(
        raw_text="Tab Metformin 500mg",
        extracted=ExtractedMedicine(name="Metformin", strength="500mg", form="tablet"),
        confidence=Decimal("0.920"),
        legibility="clear",
    )

    grounded = asyncio.run(grounder.ground_line(line))

    assert grounded.abstained is True
    assert grounded.abstention_reason == "ambiguous_candidates"
    assert grounded.suggested_candidate_index is None
    assert grounded.requires_confirmation is True
    assert len(grounded.candidates) == 2


def test_grounding_abstains_on_low_confidence_or_illegible_marker() -> None:
    search = _StubSearch(
        (
            _hit(
                hit_id=1,
                title="Paracetamol 500mg",
                subtitle="tablet · oral",
                formulation_key="paracetamol|500mg|tablet|ir|oral",
                score="165.000",
            ),
        )
    )
    grounder = PrescriptionGrounder(search)

    low_conf = asyncio.run(
        grounder.ground_line(
            ExtractedLine(
                raw_text="Tab Paracetamol 500mg",
                extracted=ExtractedMedicine(name="Paracetamol", strength="500mg", form="tablet"),
                confidence=Decimal("0.600"),
                legibility="clear",
            )
        )
    )
    assert low_conf.abstained is True
    assert low_conf.abstention_reason == "low_ocr_confidence"
    assert low_conf.suggested_candidate_index is None

    illegible = asyncio.run(
        grounder.ground_line(
            ExtractedLine(
                raw_text="Tab Paracetamol [illegible]",
                extracted=ExtractedMedicine(name="Paracetamol", strength=None, form="tablet"),
                confidence=Decimal("0.900"),
                legibility="partially_illegible",
            )
        )
    )
    assert illegible.abstained is True
    assert illegible.abstention_reason == "illegible_line"
    assert illegible.suggested_candidate_index is None


def test_grounding_abstains_when_name_is_empty_or_only_illegible() -> None:
    search = _StubSearch(())
    grounder = PrescriptionGrounder(search)
    grounded = asyncio.run(
        grounder.ground_line(
            ExtractedLine(
                raw_text="[illegible]",
                extracted=ExtractedMedicine(name="[illegible]"),
                confidence=Decimal("0.200"),
                legibility="illegible",
            )
        )
    )
    assert grounded.abstained is True
    assert grounded.abstention_reason == "no_usable_medicine_name"
    assert grounded.candidates == ()
    assert search.queries == []


def test_grounding_caps_candidates_to_five_and_tolerates_phonetic_spelling() -> None:
    hits = tuple(
        _hit(
            hit_id=i,
            title=f"Amoxicillin {100 * i}mg",
            subtitle="capsule · oral",
            formulation_key=f"amoxicillin|{100 * i}mg|capsule|ir|oral",
            score="150.000",
        )
        for i in range(1, 9)
    )

    class _AllHitsSearch:
        async def search(
            self, query: str, *, limit: int = 20, cursor: str | None = None
        ) -> SearchPage:
            return SearchPage(items=hits[:limit], next_cursor=None)

    grounder = PrescriptionGrounder(_AllHitsSearch())
    grounded = asyncio.run(
        grounder.ground_line(
            ExtractedLine(
                raw_text="Cap Amoxycillin 500mg TDS",
                extracted=ExtractedMedicine(name="Amoxycillin", strength="500mg", form="capsule"),
                confidence=Decimal("0.910"),
                legibility="clear",
            )
        )
    )
    assert len(grounded.candidates) == 5
    assert grounded.candidates[0].title == "Amoxicillin 500mg"
    assert grounded.abstained is False
    assert grounded.suggested_candidate_index == 0
