"""Pure DTO-to-Pydantic schema mappers for `/v1` responses."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from dawacheck.api.v1.schemas import (
    AlternativeItemSchema,
    AlternativeSavingSchema,
    AnalysisItemResponse,
    AnalysisResponse,
    CautionSchema,
    CeilingCheckSchema,
    CeilingNoteSchema,
    CeilingPriceSchema,
    ComponentSchema,
    ExtractedMedicineSchema,
    FormulationDetailResponse,
    FormulationProductsResponse,
    FreshnessResponse,
    FreshnessSeriesSchema,
    OfficialPriceSchema,
    PincodeStoresResponse,
    PrescriptionCandidateSchema,
    PrescriptionLineSchema,
    PrescriptionParseResponse,
    ProductAlternativesResponse,
    ProductDetailResponse,
    ProductSummarySchema,
    SearchHitSchema,
    SearchResponse,
    StoreItemSchema,
    StoresNearbyResponse,
    StoresSearchResponse,
    fmt_decimal,
    fmt_decimal_opt,
)
from dawacheck.domain.geo import HOURS_UNKNOWN_NOTE, maps_directions_url
from dawacheck.domain.matching import Relation
from dawacheck.ocr.service import PrescriptionParseDTO
from dawacheck.services.analysis import DISCLAIMER_EN, AnalysisResultDTO
from dawacheck.services.catalog import (
    AlternativeItemDTO,
    AlternativesPageDTO,
    CautionDTO,
    CeilingPriceDTO,
    FormulationDetailDTO,
    FreshnessDTO,
    OfficialPriceDTO,
    ProductDetailDTO,
    ProductsPageDTO,
    ProductSummaryDTO,
)
from dawacheck.services.ports import SearchPage
from dawacheck.services.stores import PincodeStoresDTO, StoreDTO, StoresPageDTO

_FOUR_PLACES = Decimal("0.0001")


def _quant4(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return fmt_decimal(value.quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP))


def _relation_literal(relation: Relation) -> Literal["tier_a", "tier_b"]:
    return "tier_a" if relation is Relation.TIER_A else "tier_b"


def map_search_page(query: str, page: SearchPage) -> SearchResponse:
    return SearchResponse(
        query=query,
        items=[
            SearchHitSchema(
                kind=hit.kind,
                id=hit.id,
                title=hit.title,
                subtitle=hit.subtitle,
                formulation_id=hit.formulation_id,
                formulation_key=hit.formulation_key,
                is_scheduled=hit.is_scheduled,
                channel=hit.channel,
                ceiling_unit_price_ex_gst=_quant4(hit.ceiling_unit_price_ex_gst),
                ceiling_unit=hit.ceiling_unit,
                mrp_unit=_quant4(hit.mrp_unit),
                pack_unit=hit.pack_unit,
                score=fmt_decimal(hit.score),
            )
            for hit in page.items
        ],
        next_cursor=page.next_cursor,
    )


def map_ceiling(dto: CeilingPriceDTO) -> CeilingPriceSchema:
    return CeilingPriceSchema(
        unit_price_ex_gst=fmt_decimal(dto.unit_price_ex_gst.quantize(_FOUR_PLACES, ROUND_HALF_UP)),
        unit=dto.unit,
        notification_ref=dto.notification_ref,
        notified_on=dto.notified_on,
        valid_from=dto.valid_from,
        valid_to=dto.valid_to,
        derived_from_note=dto.derived_from_note,
        source_name=dto.source_name,
        source_url=dto.source_url,
        retrieved_at=dto.retrieved_at,
        artifact_sha256=dto.artifact_sha256,
    )


def map_caution(dto: CautionDTO) -> CautionSchema:
    return CautionSchema(
        kind=dto.kind,
        text_en=dto.text_en,
        text_hi=dto.text_hi,
        source_ref=dto.source_ref,
    )


def map_formulation(dto: FormulationDetailDTO) -> FormulationDetailResponse:
    return FormulationDetailResponse(
        id=dto.id,
        key=dto.key,
        display_title=dto.display_title,
        dosage_form=dto.dosage_form,
        release_type=dto.release_type,
        route=dto.route,
        is_scheduled=dto.is_scheduled,
        separately_priced=dto.separately_priced,
        nlem_ref=dto.nlem_ref,
        components=[
            ComponentSchema(
                ingredient_id=c.ingredient_id,
                inn_name=c.inn_name,
                display_name=c.display_name,
                salt_form=c.salt_form,
                strength_text=c.strength_text,
                strength_key=c.strength_key,
            )
            for c in dto.components
        ],
        active_ceiling=map_ceiling(dto.active_ceiling) if dto.active_ceiling else None,
        ceiling_history=[map_ceiling(c) for c in dto.ceiling_history],
        ceiling_notes=[
            CeilingNoteSchema(
                note_code=n.note_code,
                kind=n.kind,
                ingredient_name=n.ingredient_name,
                detail=n.detail,
                source_ref=n.source_ref,
            )
            for n in dto.ceiling_notes
        ],
        cautions=[map_caution(c) for c in dto.cautions],
        suppress_cheaper_prompt=dto.suppress_cheaper_prompt,
        disclaimer=DISCLAIMER_EN,
    )


def map_official_price(dto: OfficialPriceDTO) -> OfficialPriceSchema:
    return OfficialPriceSchema(
        mrp_pack=fmt_decimal(dto.mrp_pack.quantize(_FOUR_PLACES, ROUND_HALF_UP)),
        mrp_unit=fmt_decimal(dto.mrp_unit.quantize(_FOUR_PLACES, ROUND_HALF_UP)),
        unit=dto.unit,
        valid_from=dto.valid_from,
        valid_to=dto.valid_to,
        retrieved_at=dto.retrieved_at,
        source_ref=dto.source_ref,
    )


def map_product_summary(dto: ProductSummaryDTO) -> ProductSummarySchema:
    return ProductSummarySchema(
        id=dto.id,
        formulation_id=dto.formulation_id,
        formulation_key=dto.formulation_key,
        brand_name=dto.brand_name,
        manufacturer=dto.manufacturer,
        channel=dto.channel,
        pack_qty=fmt_decimal(dto.pack_qty.quantize(_FOUR_PLACES, ROUND_HALF_UP)),
        pack_unit=dto.pack_unit,
        pack_desc=dto.pack_desc,
        mapping_source=dto.mapping_source,
        source_ref=dto.source_ref,
        active_price=map_official_price(dto.active_price) if dto.active_price else None,
    )


def map_formulation_products(page: ProductsPageDTO) -> FormulationProductsResponse:
    return FormulationProductsResponse(
        formulation_id=page.formulation_id,
        items=[map_product_summary(p) for p in page.items],
        next_cursor=page.next_cursor,
        disclaimer=DISCLAIMER_EN,
    )


def map_product_detail(dto: ProductDetailDTO) -> ProductDetailResponse:
    return ProductDetailResponse(
        product=map_product_summary(dto.product),
        formulation=map_formulation(dto.formulation),
        price_history=[map_official_price(p) for p in dto.price_history],
        disclaimer=DISCLAIMER_EN,
    )


def map_alternative_item(dto: AlternativeItemDTO) -> AlternativeItemSchema:
    return AlternativeItemSchema(
        product=map_product_summary(dto.product),
        relation=_relation_literal(dto.relation),
        differences=[d.value for d in dto.differences],
        unit_price=_quant4(dto.unit_price),
    )


def map_product_alternatives(page: AlternativesPageDTO) -> ProductAlternativesResponse:
    return ProductAlternativesResponse(
        product=map_product_summary(page.product),
        formulation=map_formulation(page.formulation),
        items=[map_alternative_item(item) for item in page.items],
        next_cursor=page.next_cursor,
        disclaimer=DISCLAIMER_EN,
    )


def map_analysis_result(dto: AnalysisResultDTO) -> AnalysisResponse:
    return AnalysisResponse(
        items=[
            AnalysisItemResponse(
                formulation_id=item.formulation.id,
                formulation_key=item.formulation.key,
                display_title=item.formulation.display_title,
                matched_product_id=item.matched_product_id,
                user_unit_price=_quant4(item.user_unit_price),
                user_unit=item.user_unit.value if item.user_unit else None,
                quantity_needed=_quant4(item.quantity_needed),
                active_ceiling=(map_ceiling(item.active_ceiling) if item.active_ceiling else None),
                ceiling_check=(
                    CeilingCheckSchema(
                        status=item.ceiling_check.status.value,
                        reason=item.ceiling_check.reason.value,
                        allowed_unit_price=_quant4(item.ceiling_check.allowed_unit_price),
                        gst_rate=_quant4(item.ceiling_check.gst_rate),
                        notice=item.ceiling_check.notice,
                        escalation_notice=item.ceiling_check.escalation_notice,
                    )
                    if item.ceiling_check
                    else None
                ),
                alternatives=[
                    AlternativeSavingSchema(
                        product=map_product_summary(alt.alternative.product),
                        relation=_relation_literal(alt.alternative.relation),
                        differences=[d.value for d in alt.alternative.differences],
                        unit_price=_quant4(alt.alternative.unit_price),
                        per_unit_saving=_quant4(alt.per_unit_saving),
                        potential_saving=_quant4(alt.potential_saving),
                        potential_saving_display=fmt_decimal_opt(alt.potential_saving_display),
                    )
                    for alt in item.alternatives
                ],
                best_tier_a_saving=_quant4(item.best_tier_a_saving),
                cautions=[map_caution(c) for c in item.cautions],
                suppress_cheaper_prompt=item.suppress_cheaper_prompt,
            )
            for item in dto.items
        ],
        total_potential_saving=_quant4(dto.total_potential_saving),
        total_potential_saving_display=fmt_decimal_opt(dto.total_potential_saving_display),
        savings_note=dto.savings_note,
        disclaimer=dto.disclaimer,
        methodology_url=dto.methodology_url,
    )


def map_freshness(dto: FreshnessDTO) -> FreshnessResponse:
    return FreshnessResponse(
        series=[
            FreshnessSeriesSchema(
                source_slug=s.source_slug,
                source_name=s.source_name,
                licence_note=s.licence_note,
                series=s.series,
                last_promoted_at=s.last_promoted_at,
                last_notification_ref=s.last_notification_ref,
                last_artifact_sha256=s.last_artifact_sha256,
                last_run_status=s.last_run_status,
                last_run_at=s.last_run_at,
                rows_in=s.rows_in,
                rows_out=s.rows_out,
                rows_queued=s.rows_queued,
                rows_derived=s.rows_derived,
            )
            for s in dto.series
        ],
        total_formulations=dto.total_formulations,
        active_ceiling_prices=dto.active_ceiling_prices,
        total_products=dto.total_products,
        pending_review_items=dto.pending_review_items,
        total_stores=dto.total_stores,
        total_pincodes=dto.total_pincodes,
    )


_SIX_PLACES = Decimal("0.000001")
_THREE_PLACES = Decimal("0.001")
_TWO_PLACES = Decimal("0.01")


def _quant_coord(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return fmt_decimal(value.quantize(_SIX_PLACES, rounding=ROUND_HALF_UP))


def _quant2(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return fmt_decimal(value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP))


def map_store_item(dto: StoreDTO) -> StoreItemSchema:
    directions = (
        maps_directions_url(dto.lat, dto.lng)
        if dto.lat is not None and dto.lng is not None
        else None
    )
    return StoreItemSchema(
        id=dto.id,
        kendra_code=dto.kendra_code,
        name=dto.name,
        address=dto.address,
        city=dto.city,
        district=dto.district,
        state=dto.state,
        pincode=dto.pincode,
        phone=dto.phone,
        lat=_quant_coord(dto.lat),
        lng=_quant_coord(dto.lng),
        geocode_confidence=fmt_decimal(
            dto.geocode_confidence.quantize(_THREE_PLACES, rounding=ROUND_HALF_UP)
        ),
        geocode_source=dto.geocode_source,
        distance_km=_quant2(dto.distance_km),
        exact_pincode_match=dto.exact_pincode_match,
        hours_note=HOURS_UNKNOWN_NOTE,
        directions_url=directions,
        last_seen_at=dto.last_seen_at,
        source_ref=dto.source_ref,
    )


def map_stores_nearby(radius_km: Decimal, page: StoresPageDTO) -> StoresNearbyResponse:
    return StoresNearbyResponse(
        radius_km=fmt_decimal(radius_km.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        items=[map_store_item(item) for item in page.items],
        next_cursor=page.next_cursor,
        hours_note=HOURS_UNKNOWN_NOTE,
        disclaimer=DISCLAIMER_EN,
    )


def map_pincode_stores(radius_km: Decimal, dto: PincodeStoresDTO) -> PincodeStoresResponse:
    return PincodeStoresResponse(
        pincode=dto.pincode,
        city=dto.city,
        district=dto.district,
        state=dto.state,
        centroid_lat=_quant_coord(dto.centroid_lat),
        centroid_lng=_quant_coord(dto.centroid_lng),
        radius_km=fmt_decimal(radius_km.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        items=[map_store_item(item) for item in dto.items],
        next_cursor=dto.next_cursor,
        hours_note=HOURS_UNKNOWN_NOTE,
        disclaimer=DISCLAIMER_EN,
    )


def map_stores_search(query: str, page: StoresPageDTO) -> StoresSearchResponse:
    return StoresSearchResponse(
        query=query,
        items=[map_store_item(item) for item in page.items],
        next_cursor=page.next_cursor,
        hours_note=HOURS_UNKNOWN_NOTE,
        disclaimer=DISCLAIMER_EN,
    )


def map_prescription_parse(dto: PrescriptionParseDTO) -> PrescriptionParseResponse:
    return PrescriptionParseResponse(
        status="completed",
        is_prescription=dto.is_prescription,
        refused=dto.refused,
        fallback_to_manual=dto.fallback_to_manual,
        lines=[
            PrescriptionLineSchema(
                raw_text=gl.line.raw_text,
                extracted=ExtractedMedicineSchema(
                    name=gl.line.extracted.name,
                    strength=gl.line.extracted.strength,
                    form=gl.line.extracted.form,
                    frequency=gl.line.extracted.frequency,
                    duration=gl.line.extracted.duration,
                ),
                confidence=fmt_decimal(
                    gl.line.confidence.quantize(_THREE_PLACES, rounding=ROUND_HALF_UP)
                ),
                legibility=gl.line.legibility,
                candidates=[
                    PrescriptionCandidateSchema(
                        kind=c.kind,
                        id=c.id,
                        title=c.title,
                        subtitle=c.subtitle,
                        formulation_id=c.formulation_id,
                        formulation_key=c.formulation_key,
                        is_scheduled=c.is_scheduled,
                        channel=c.channel,
                        ceiling_unit_price_ex_gst=_quant4(c.ceiling_unit_price_ex_gst),
                        ceiling_unit=c.ceiling_unit,
                        mrp_unit=_quant4(c.mrp_unit),
                        pack_unit=c.pack_unit,
                        score=fmt_decimal(c.score.quantize(_THREE_PLACES, rounding=ROUND_HALF_UP)),
                    )
                    for c in gl.candidates
                ],
                suggested_candidate_index=gl.suggested_candidate_index,
                abstained=gl.abstained,
                abstention_reason=gl.abstention_reason,
                requires_confirmation=gl.requires_confirmation,
            )
            for gl in dto.lines
        ],
        model=dto.model,
        prompt_version=dto.prompt_version,
        privacy_notice=dto.privacy_notice,
        disclaimer=DISCLAIMER_EN,
    )
