"""Stateless prescription/medicine analysis service (SPEC §2 R1/R3 & §6).

Computes unit prices, Rule R1 ceiling checks (using `MrpSource.USER_ENTERED`
so user-typed prices always receive the softer wording), Tier A/B alternatives,
potential savings and medical cautions. User-entered MRPs are never stored or
logged.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from dawacheck.domain.ceiling import (
    CeilingCheck,
    CeilingPrice,
    CeilingReason,
    CeilingStatus,
    MrpObservation,
    MrpSource,
    check_ceiling,
)
from dawacheck.domain.gst import GstTable
from dawacheck.domain.matching import Relation
from dawacheck.domain.pack import COUNTABLE, MEASURED, Pack, PackUnit, parse_pack
from dawacheck.domain.pricing import for_display, potential_saving, unit_price
from dawacheck.domain.results import NotRecognised
from dawacheck.services.catalog import (
    AlternativeItemDTO,
    CatalogProtocol,
    CautionDTO,
    CeilingPriceDTO,
    FormulationDetailDTO,
)

DISCLAIMER_EN = (
    "Informational only — not medical advice. Talk to your doctor or pharmacist "
    "before changing any medicine."
)
SAVINGS_NOTE_EN = (
    "Compares the MRP you entered with the listed alternative MRP. "
    "Pharmacies may charge less than MRP."
)
ABOVE_CEILING_USER_ENTERED_COPY = (
    "The price you entered is higher than the NPPA ceiling price plus GST for this "
    "formulation. Please re-check the pack size and MRP, then verify on Pharma Sahi Daam."
)
PHARMA_JAN_SAMADHAN_NOTE = (
    "If the price on your pack still looks higher, NPPA takes reports through "
    "Pharma Jan Samadhan (helpline 1800 111 255)."
)


class AnalysisItemNotFoundError(LookupError):
    """One of the requested formulations or products does not exist."""


class AnalysisValidationError(ValueError):
    """An analysis item has an invalid or inconsistent pack/price combination."""


@dataclass(frozen=True, slots=True)
class AnalysisItemInput:
    formulation_id: int | None = None
    product_id: int | None = None
    user_mrp_pack: Decimal | None = None
    user_pack_qty: Decimal | None = None
    user_pack_unit: PackUnit | None = None
    user_pack_desc: str | None = None
    user_mrp_date: date | None = None
    pack_confirmed: bool = False
    quantity_needed: Decimal | None = None


@dataclass(frozen=True, slots=True)
class CeilingCheckDTO:
    status: CeilingStatus
    reason: CeilingReason
    allowed_unit_price: Decimal | None
    gst_rate: Decimal | None
    notice: str | None
    escalation_notice: str | None


@dataclass(frozen=True, slots=True)
class AlternativeSavingDTO:
    alternative: AlternativeItemDTO
    per_unit_saving: Decimal | None
    potential_saving: Decimal | None
    potential_saving_display: Decimal | None


@dataclass(frozen=True, slots=True)
class AnalysisItemResultDTO:
    formulation: FormulationDetailDTO
    matched_product_id: int | None
    user_unit_price: Decimal | None
    user_unit: PackUnit | None
    quantity_needed: Decimal | None
    active_ceiling: CeilingPriceDTO | None
    ceiling_check: CeilingCheckDTO | None
    alternatives: tuple[AlternativeSavingDTO, ...]
    best_tier_a_saving: Decimal | None
    cautions: tuple[CautionDTO, ...]
    suppress_cheaper_prompt: bool


@dataclass(frozen=True, slots=True)
class AnalysisResultDTO:
    items: tuple[AnalysisItemResultDTO, ...]
    total_potential_saving: Decimal | None
    total_potential_saving_display: Decimal | None
    savings_note: str
    disclaimer: str
    methodology_url: str = "/methodology"


class AnalysisService:
    """Stateless use case combining `CatalogProtocol` with the pure domain rules."""

    def __init__(
        self,
        catalog: CatalogProtocol,
        *,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self._catalog = catalog
        self._today = today

    async def analyse(self, items: tuple[AnalysisItemInput, ...]) -> AnalysisResultDTO:
        gst_table = await self._catalog.get_gst_table()
        today = self._today()

        results: list[AnalysisItemResultDTO] = []
        running_total = Decimal("0")
        has_any_total_saving = False

        for idx, item in enumerate(items):
            if (item.formulation_id is None) == (item.product_id is None):
                raise AnalysisValidationError(
                    f"item {idx}: supply exactly one of formulation_id or product_id"
                )

            formulation: FormulationDetailDTO
            alts: tuple[AlternativeItemDTO, ...]
            matched_product_id: int | None = None

            if item.product_id is not None:
                alt_page = await self._catalog.get_product_alternatives(item.product_id, limit=50)
                if alt_page is None:
                    raise AnalysisItemNotFoundError(f"item {idx}: product not found")
                formulation = alt_page.formulation
                alts = alt_page.items
                matched_product_id = item.product_id
            elif item.formulation_id is not None:
                loaded = await self._catalog.get_formulation_alternatives(
                    item.formulation_id, limit=50
                )
                if loaded is None:
                    raise AnalysisItemNotFoundError(f"item {idx}: formulation not found")
                formulation, alts = loaded
            else:
                raise AnalysisValidationError(
                    f"item {idx}: supply exactly one of formulation_id or product_id"
                )

            user_unit_price, user_unit = self._resolve_user_unit_price(idx, item, formulation)
            ceiling_check_dto = self._evaluate_ceiling(
                formulation=formulation,
                user_unit_price=user_unit_price,
                user_unit=user_unit,
                user_mrp_date=item.user_mrp_date,
                pack_confirmed=item.pack_confirmed,
                gst_table=gst_table,
                today=today,
            )

            alt_savings: list[AlternativeSavingDTO] = []
            best_saving: Decimal | None = None
            for alt in alts:
                per_unit_sav: Decimal | None = None
                total_sav: Decimal | None = None
                total_sav_display: Decimal | None = None
                if (
                    alt.relation is Relation.TIER_A
                    and user_unit_price is not None
                    and user_unit is not None
                    and alt.unit_price is not None
                    and alt.product.active_price is not None
                    and alt.product.active_price.unit == user_unit.value
                ):
                    computed = potential_saving(
                        user_unit_price,
                        alt.unit_price,
                        quantity=item.quantity_needed,
                    )
                    if computed is not None:
                        per_unit_sav = computed.per_unit
                        if computed.total is not None:
                            total_sav = computed.total
                            total_sav_display = for_display(computed.total)
                            if (
                                not formulation.suppress_cheaper_prompt
                                and computed.total > 0
                                and (best_saving is None or computed.total > best_saving)
                            ):
                                best_saving = computed.total
                alt_savings.append(
                    AlternativeSavingDTO(
                        alternative=alt,
                        per_unit_saving=per_unit_sav,
                        potential_saving=total_sav,
                        potential_saving_display=total_sav_display,
                    )
                )

            if best_saving is not None:
                running_total += best_saving
                has_any_total_saving = True

            results.append(
                AnalysisItemResultDTO(
                    formulation=formulation,
                    matched_product_id=matched_product_id,
                    user_unit_price=user_unit_price,
                    user_unit=user_unit,
                    quantity_needed=item.quantity_needed,
                    active_ceiling=formulation.active_ceiling,
                    ceiling_check=ceiling_check_dto,
                    alternatives=tuple(alt_savings),
                    best_tier_a_saving=best_saving,
                    cautions=formulation.cautions,
                    suppress_cheaper_prompt=formulation.suppress_cheaper_prompt,
                )
            )

        total_saving = running_total if has_any_total_saving else None
        total_display = for_display(total_saving) if total_saving is not None else None
        return AnalysisResultDTO(
            items=tuple(results),
            total_potential_saving=total_saving,
            total_potential_saving_display=total_display,
            savings_note=SAVINGS_NOTE_EN,
            disclaimer=DISCLAIMER_EN,
        )

    @staticmethod
    def _resolve_user_unit_price(
        idx: int, item: AnalysisItemInput, formulation: FormulationDetailDTO
    ) -> tuple[Decimal | None, PackUnit | None]:
        if item.user_mrp_pack is None:
            return None, None
        if not item.user_mrp_pack.is_finite() or item.user_mrp_pack <= 0:
            raise AnalysisValidationError(f"item {idx}: user_mrp_pack must be positive")

        pack: Pack
        target_unit: PackUnit
        if item.user_pack_qty is not None and item.user_pack_unit is not None:
            target_unit = item.user_pack_unit
            try:
                if target_unit in MEASURED:
                    pack = Pack(measure=item.user_pack_qty, measure_unit=target_unit)
                elif target_unit in COUNTABLE:
                    pack = Pack(count=item.user_pack_qty, count_unit=target_unit)
                else:
                    raise AnalysisValidationError(f"item {idx}: unsupported pack unit")
            except ValueError as error:
                raise AnalysisValidationError(f"item {idx}: {error}") from error
        elif item.user_pack_desc:
            parsed = parse_pack(item.user_pack_desc, form=formulation.domain_formulation.form)
            if isinstance(parsed, NotRecognised):
                raise AnalysisValidationError(f"item {idx}: could not parse user_pack_desc")
            pack = parsed
            chosen = pack.count_unit or pack.measure_unit
            if chosen is None:
                raise AnalysisValidationError(f"item {idx}: pack has no comparable unit")
            target_unit = chosen
        else:
            raise AnalysisValidationError(
                f"item {idx}: user_mrp_pack requires user_pack_qty + user_pack_unit "
                "or user_pack_desc"
            )

        computed = unit_price(item.user_mrp_pack, pack, target_unit)
        if computed is None:
            raise AnalysisValidationError(f"item {idx}: could not compute unit price for pack")
        return computed, target_unit

    @staticmethod
    def _evaluate_ceiling(
        *,
        formulation: FormulationDetailDTO,
        user_unit_price: Decimal | None,
        user_unit: PackUnit | None,
        user_mrp_date: date | None,
        pack_confirmed: bool,
        gst_table: GstTable | None,
        today: date,
    ) -> CeilingCheckDTO | None:
        if user_unit_price is None or user_unit is None:
            return None
        if gst_table is None:
            return CeilingCheckDTO(
                status=CeilingStatus.NOT_APPLICABLE,
                reason=CeilingReason.NO_CEILING,
                allowed_unit_price=None,
                gst_rate=None,
                notice=None,
                escalation_notice=None,
            )

        active = formulation.active_ceiling
        domain_ceiling = (
            CeilingPrice(
                formulation_key=formulation.key,
                unit_price_ex_gst=active.unit_price_ex_gst,
                unit=PackUnit(active.unit),
                notified_on=active.notified_on,
                valid_from=active.valid_from,
                valid_to=active.valid_to,
                notification_ref=active.notification_ref,
            )
            if active is not None
            else None
        )
        mrp = MrpObservation(
            unit_price=user_unit_price,
            unit=user_unit,
            on=user_mrp_date,
            source=MrpSource.USER_ENTERED,
        )
        result: CeilingCheck = check_ceiling(
            formulation=formulation.domain_formulation,
            scheduled=formulation.is_scheduled,
            separately_priced=formulation.separately_priced,
            ceiling=domain_ceiling,
            mrp=mrp,
            gst=gst_table,
            today=today,
        )
        notice: str | None = None
        escalation: str | None = None
        if result.status is CeilingStatus.ABOVE_USER_ENTERED:
            notice = ABOVE_CEILING_USER_ENTERED_COPY
            if pack_confirmed:
                escalation = PHARMA_JAN_SAMADHAN_NOTE
        return CeilingCheckDTO(
            status=result.status,
            reason=result.reason,
            allowed_unit_price=result.allowed_unit_price,
            gst_rate=result.gst_rate,
            notice=notice,
            escalation_notice=escalation,
        )
