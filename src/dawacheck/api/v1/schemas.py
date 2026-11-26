"""Pydantic v2 API schemas for `/v1` (OpenAPI contract).

All monetary and quantity values are serialized as exact decimal strings rather
than JSON numbers so neither Python nor JavaScript ever introduces floating-point
rounding error. Every response carrying pricing or medical information includes
provenance and the non-advice disclaimer (CLAUDE.md rules 3 and 6).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from dawacheck.domain.pack import PackUnit

MAX_PG_INT32 = 2_147_483_647
POSITIVE_INT32 = Annotated[int, Field(ge=1, le=MAX_PG_INT32)]
CursorQuery = Annotated[
    str | None,
    Query(
        max_length=128,
        description="Opaque pagination cursor returned by a previous page.",
        json_schema_extra={"format": "dawacheck-cursor"},
    ),
]
MONEY_PATTERN = r"^-?\d+(?:\.\d{1,4})?$"
MoneyStr = Annotated[str, Field(pattern=MONEY_PATTERN, examples=["8.1100"])]


def fmt_decimal(value: Decimal) -> str:
    return format(value, "f")


def fmt_decimal_opt(value: Decimal | None) -> str | None:
    return format(value, "f") if value is not None else None


class ProblemDetailSchema(BaseModel):
    """RFC 9457 Problem Details error response (`application/problem+json`)."""

    model_config = ConfigDict(extra="allow")

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    request_id: str | None = None


PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ProblemDetailSchema, "content": {"application/problem+json": {}}},
    404: {"model": ProblemDetailSchema, "content": {"application/problem+json": {}}},
    422: {"model": ProblemDetailSchema, "content": {"application/problem+json": {}}},
    429: {"model": ProblemDetailSchema, "content": {"application/problem+json": {}}},
}

OCR_PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    **PROBLEM_RESPONSES,
    403: {"model": ProblemDetailSchema, "content": {"application/problem+json": {}}},
    503: {"model": ProblemDetailSchema, "content": {"application/problem+json": {}}},
}


# --- Search ------------------------------------------------------------------


class SearchHitSchema(BaseModel):
    kind: Literal["formulation", "product"]
    id: int
    title: str
    subtitle: str
    formulation_id: int
    formulation_key: str
    is_scheduled: bool
    channel: str | None = None
    ceiling_unit_price_ex_gst: MoneyStr | None = None
    ceiling_unit: str | None = None
    mrp_unit: MoneyStr | None = None
    pack_unit: str | None = None
    score: str


class SearchResponse(BaseModel):
    query: str
    items: list[SearchHitSchema]
    next_cursor: str | None = None


# --- Formulations & Products -------------------------------------------------


class ComponentSchema(BaseModel):
    ingredient_id: int
    inn_name: str
    display_name: str
    salt_form: str | None = None
    strength_text: str
    strength_key: str


class CeilingPriceSchema(BaseModel):
    unit_price_ex_gst: MoneyStr
    unit: str
    notification_ref: str
    notified_on: date
    valid_from: date
    valid_to: date | None = None
    derived_from_note: str | None = None
    source_name: str
    source_url: str
    retrieved_at: datetime
    artifact_sha256: str


class CeilingNoteSchema(BaseModel):
    note_code: str
    kind: str
    ingredient_name: str
    detail: str
    source_ref: str


class CautionSchema(BaseModel):
    kind: str
    text_en: str
    text_hi: str
    source_ref: str


class FormulationDetailResponse(BaseModel):
    id: int
    key: str
    display_title: str
    dosage_form: str
    release_type: str
    route: str
    is_scheduled: bool
    separately_priced: bool
    nlem_ref: str | None = None
    components: list[ComponentSchema]
    active_ceiling: CeilingPriceSchema | None = None
    ceiling_history: list[CeilingPriceSchema]
    ceiling_notes: list[CeilingNoteSchema]
    cautions: list[CautionSchema]
    suppress_cheaper_prompt: bool
    disclaimer: str
    methodology_url: str = "/methodology"


class OfficialPriceSchema(BaseModel):
    mrp_pack: MoneyStr
    mrp_unit: MoneyStr
    unit: str
    valid_from: date
    valid_to: date | None = None
    retrieved_at: datetime
    source_ref: str


class ProductSummarySchema(BaseModel):
    id: int
    formulation_id: int
    formulation_key: str
    brand_name: str
    manufacturer: str | None = None
    channel: str
    pack_qty: MoneyStr
    pack_unit: str
    pack_desc: str
    mapping_source: str
    source_ref: str
    active_price: OfficialPriceSchema | None = None


class FormulationProductsResponse(BaseModel):
    formulation_id: int
    items: list[ProductSummarySchema]
    next_cursor: str | None = None
    disclaimer: str
    methodology_url: str = "/methodology"


class ProductDetailResponse(BaseModel):
    product: ProductSummarySchema
    formulation: FormulationDetailResponse
    price_history: list[OfficialPriceSchema]
    disclaimer: str
    methodology_url: str = "/methodology"


class AlternativeItemSchema(BaseModel):
    product: ProductSummarySchema
    relation: Literal["tier_a", "tier_b"]
    differences: list[str]
    unit_price: MoneyStr | None = None


class ProductAlternativesResponse(BaseModel):
    product: ProductSummarySchema
    formulation: FormulationDetailResponse
    items: list[AlternativeItemSchema]
    next_cursor: str | None = None
    disclaimer: str
    methodology_url: str = "/methodology"


# --- Analysis ----------------------------------------------------------------


class AnalysisItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    formulation_id: POSITIVE_INT32 | None = None
    product_id: POSITIVE_INT32 | None = None
    user_mrp_pack: Decimal | None = Field(
        default=None, gt=Decimal("0"), le=Decimal("1000000"), max_digits=12, decimal_places=4
    )
    user_pack_qty: Decimal | None = Field(
        default=None, gt=Decimal("0"), le=Decimal("10000"), max_digits=12, decimal_places=4
    )
    user_pack_unit: PackUnit | None = None
    user_pack_desc: str | None = Field(
        default=None, min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$"
    )
    user_mrp_date: date | None = None
    pack_confirmed: bool = False
    quantity_needed: Decimal | None = Field(
        default=None, gt=Decimal("0"), le=Decimal("10000"), max_digits=12, decimal_places=4
    )

    @field_validator("user_pack_desc")
    @classmethod
    def _reject_control_chars(cls, value: str | None) -> str | None:
        if value is not None and any(ord(ch) < 32 for ch in value):
            raise ValueError("pack description must not contain control characters")
        return value

    @model_validator(mode="after")
    def _exactly_one_target_and_consistent_pack(self) -> AnalysisItemRequest:
        if (self.formulation_id is None) == (self.product_id is None):
            raise ValueError("supply exactly one of formulation_id or product_id")
        if (self.user_pack_qty is None) != (self.user_pack_unit is None):
            raise ValueError("user_pack_qty and user_pack_unit must be supplied together")
        return self


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AnalysisItemRequest] = Field(min_length=1, max_length=25)


class CeilingCheckSchema(BaseModel):
    status: str
    reason: str
    allowed_unit_price: MoneyStr | None = None
    gst_rate: MoneyStr | None = None
    notice: str | None = None
    escalation_notice: str | None = None


class AlternativeSavingSchema(BaseModel):
    product: ProductSummarySchema
    relation: Literal["tier_a", "tier_b"]
    differences: list[str]
    unit_price: MoneyStr | None = None
    per_unit_saving: MoneyStr | None = None
    potential_saving: MoneyStr | None = None
    potential_saving_display: MoneyStr | None = None


class AnalysisItemResponse(BaseModel):
    formulation_id: int
    formulation_key: str
    display_title: str
    matched_product_id: int | None = None
    user_unit_price: MoneyStr | None = None
    user_unit: str | None = None
    quantity_needed: MoneyStr | None = None
    active_ceiling: CeilingPriceSchema | None = None
    ceiling_check: CeilingCheckSchema | None = None
    alternatives: list[AlternativeSavingSchema]
    best_tier_a_saving: MoneyStr | None = None
    cautions: list[CautionSchema]
    suppress_cheaper_prompt: bool


class AnalysisResponse(BaseModel):
    items: list[AnalysisItemResponse]
    total_potential_saving: MoneyStr | None = None
    total_potential_saving_display: MoneyStr | None = None
    savings_note: str
    disclaimer: str
    methodology_url: str = "/methodology"


# --- Freshness ---------------------------------------------------------------


class FreshnessSeriesSchema(BaseModel):
    source_slug: str
    source_name: str
    licence_note: str
    series: str
    last_promoted_at: datetime | None = None
    last_notification_ref: str | None = None
    last_artifact_sha256: str | None = None
    last_run_status: str
    last_run_at: datetime
    rows_in: int
    rows_out: int
    rows_queued: int
    rows_derived: int


class FreshnessResponse(BaseModel):
    series: list[FreshnessSeriesSchema]
    total_formulations: int
    active_ceiling_prices: int
    total_products: int
    pending_review_items: int
    total_stores: int = 0
    total_pincodes: int = 0
    methodology_url: str = "/methodology"


# --- Stores & Geo ------------------------------------------------------------

COORD_PATTERN = r"^-?\d+(?:\.\d{1,6})?$"
CoordStr = Annotated[str, Field(pattern=COORD_PATTERN, examples=["12.975600"])]


class StoreItemSchema(BaseModel):
    id: int
    kendra_code: str
    name: str
    address: str
    city: str | None = None
    district: str
    state: str
    pincode: str
    phone: str | None = None
    lat: CoordStr | None = None
    lng: CoordStr | None = None
    geocode_confidence: MoneyStr
    geocode_source: str
    distance_km: MoneyStr | None = None
    exact_pincode_match: bool = False
    hours_note: str
    directions_url: str | None = None
    last_seen_at: datetime
    source_ref: str


class StoresNearbyResponse(BaseModel):
    radius_km: MoneyStr
    items: list[StoreItemSchema]
    next_cursor: str | None = None
    hours_note: str
    disclaimer: str
    methodology_url: str = "/methodology"


class PincodeStoresResponse(BaseModel):
    pincode: str
    city: str | None = None
    district: str | None = None
    state: str | None = None
    centroid_lat: CoordStr | None = None
    centroid_lng: CoordStr | None = None
    radius_km: MoneyStr
    items: list[StoreItemSchema]
    next_cursor: str | None = None
    hours_note: str
    disclaimer: str
    methodology_url: str = "/methodology"


class StoresSearchResponse(BaseModel):
    query: str
    items: list[StoreItemSchema]
    next_cursor: str | None = None
    hours_note: str
    disclaimer: str
    methodology_url: str = "/methodology"


# --- Prescription OCR (Phase 6) ----------------------------------------------


class ExtractedMedicineSchema(BaseModel):
    name: str | None = None
    strength: str | None = None
    form: str | None = None
    frequency: str | None = None
    duration: str | None = None


class PrescriptionCandidateSchema(BaseModel):
    kind: Literal["formulation", "product"]
    id: int
    title: str
    subtitle: str
    formulation_id: int
    formulation_key: str
    is_scheduled: bool
    channel: str | None = None
    ceiling_unit_price_ex_gst: MoneyStr | None = None
    ceiling_unit: str | None = None
    mrp_unit: MoneyStr | None = None
    pack_unit: str | None = None
    score: MoneyStr


class PrescriptionLineSchema(BaseModel):
    raw_text: str
    extracted: ExtractedMedicineSchema
    confidence: MoneyStr
    legibility: Literal["clear", "partially_illegible", "illegible"]
    candidates: list[PrescriptionCandidateSchema]
    suggested_candidate_index: int | None = None
    abstained: bool
    abstention_reason: str | None = None
    requires_confirmation: bool = True


class PrescriptionParseResponse(BaseModel):
    status: Literal["completed"] = "completed"
    is_prescription: bool
    refused: bool
    fallback_to_manual: bool
    lines: list[PrescriptionLineSchema]
    model: str
    prompt_version: str
    privacy_notice: str
    disclaimer: str
    methodology_url: str = "/methodology"
