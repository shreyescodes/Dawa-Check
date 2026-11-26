"""Helpers for API unit tests: fake readiness, search, catalog and a client factory."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import APIRouter
from fastapi.testclient import TestClient

from dawacheck.api.app import create_app
from dawacheck.core.config import Settings
from dawacheck.core.logging import get_logger
from dawacheck.domain.forms import DosageForm, ReleaseType, Route
from dawacheck.domain.formulation import Component, Formulation
from dawacheck.domain.geo import GeocodeSource, truncate_coords_for_log
from dawacheck.domain.gst import GstRate, GstTable
from dawacheck.domain.matching import Difference, Relation
from dawacheck.domain.quantity import Strength, Unit
from dawacheck.ocr.controls import OcrBudgetTracker, OcrClientLimiter, TurnstileVerifier
from dawacheck.ocr.schemas import (
    ExtractedLine,
    ExtractedMedicine,
    ExtractionOutput,
    VisionExtractor,
    VisionResult,
    VisionUsage,
)
from dawacheck.ocr.service import OcrServiceProtocol
from dawacheck.services.analysis import AnalysisService
from dawacheck.services.catalog import (
    AlternativeItemDTO,
    AlternativesPageDTO,
    CautionDTO,
    CeilingNoteDTO,
    CeilingPriceDTO,
    ComponentDTO,
    FormulationDetailDTO,
    FreshnessDTO,
    FreshnessSeriesDTO,
    OfficialPriceDTO,
    ProductDetailDTO,
    ProductsPageDTO,
    ProductSummaryDTO,
)
from dawacheck.services.cursor import decode_cursor, encode_cursor
from dawacheck.services.ports import RateLimiter, SearchHit, SearchPage
from dawacheck.services.stores import (
    PincodeStoresDTO,
    StoreDTO,
    StoreServiceProtocol,
    StoresPageDTO,
)


class ReadyCheck:
    """A dependency that is up."""

    def __init__(self) -> None:
        self.calls = 0

    async def check(self) -> None:
        self.calls += 1


class FailingCheck:
    """A dependency that is down. The message must never reach a client."""

    async def check(self) -> None:
        raise ConnectionError("boom-secret-internal-hostname")


class SlowCheck:
    """A dependency that hangs longer than the readiness timeout."""

    async def check(self) -> None:
        await asyncio.sleep(5)


def sample_formulation_detail(*, modified_release: bool = False) -> FormulationDetailDTO:
    release = ReleaseType.SR if modified_release else ReleaseType.IR
    fid = 2 if modified_release else 1
    domain_form = Formulation(
        components=(Component("metformin", Strength(Decimal("500"), Unit.MG)),),
        form=DosageForm.TABLET,
        route=Route.ORAL,
        release=release,
    )
    ceiling = CeilingPriceDTO(
        unit_price_ex_gst=Decimal("1.5000"),
        unit="tablet",
        notification_ref="S.O. 1575(E)",
        notified_on=date(2026, 3, 25),
        valid_from=date(2026, 4, 1),
        valid_to=None,
        derived_from_note=None,
        source_name="National Pharmaceutical Pricing Authority (NPPA)",
        source_url="https://www.nppa.gov.in/sample.pdf",
        retrieved_at=datetime(2026, 11, 11, 0, 0, tzinfo=UTC),
        artifact_sha256="8c974127f5518cf2a31eb1a7ea69fefa4fbb161ea3a58823e9a5d2587bf7897c",
    )
    cautions = (
        (
            CautionDTO(
                kind="modified_release",
                text_en="Modified-release medicine: talk to your doctor before switching.",
                text_hi="मॉडिफाइड-रिलीज़ दवा: बदलने से पहले डॉक्टर से सलाह लें।",
                source_ref="DawaCheck methodology (SPEC §3, CAUT-1)",
            ),
        )
        if modified_release
        else ()
    )
    return FormulationDetailDTO(
        id=fid,
        key=domain_form.key,
        display_title=f"Metformin 500mg Tablet{' (SR)' if modified_release else ''}",
        dosage_form=DosageForm.TABLET.value,
        release_type=release.value,
        route=Route.ORAL.value,
        is_scheduled=True,
        separately_priced=False,
        nlem_ref="NLEM 2022",
        components=(
            ComponentDTO(
                ingredient_id=10,
                inn_name="metformin",
                display_name="Metformin",
                salt_form=None,
                strength_text="500mg",
                strength_key="500mg",
            ),
        ),
        active_ceiling=ceiling,
        ceiling_history=(ceiling,),
        ceiling_notes=(
            CeilingNoteDTO(
                note_code="g",
                kind="same_formulation_for_pricing",
                ingredient_name="metformin",
                detail="Illustrative pricing note.",
                source_ref="NPPA S.O. 1575(E)",
            ),
        ),
        cautions=cautions,
        suppress_cheaper_prompt=modified_release,
        domain_formulation=domain_form,
    )


def sample_products(formulation: FormulationDetailDTO) -> tuple[ProductSummaryDTO, ...]:
    ja_price = OfficialPriceDTO(
        mrp_pack=Decimal("8.0000"),
        mrp_unit=Decimal("0.8000"),
        unit="tablet",
        valid_from=date(2026, 4, 1),
        valid_to=None,
        retrieved_at=datetime(2026, 11, 11, 0, 0, tzinfo=UTC),
        source_ref="PMBI Jan Aushadhi test fixture",
    )
    return (
        ProductSummaryDTO(
            id=101,
            formulation_id=formulation.id,
            formulation_key=formulation.key,
            brand_name="Jan Aushadhi Metformin 500",
            manufacturer="PMBI",
            channel="jan_aushadhi",
            pack_qty=Decimal("10.0000"),
            pack_unit="tablet",
            pack_desc="10 tablets",
            mapping_source="curated_csv",
            source_ref="curated test fixture",
            active_price=ja_price,
        ),
        ProductSummaryDTO(
            id=102,
            formulation_id=formulation.id,
            formulation_key=formulation.key,
            brand_name="Glycomet 500",
            manufacturer="USV",
            channel="brand",
            pack_qty=Decimal("10.0000"),
            pack_unit="tablet",
            pack_desc="10 tablets",
            mapping_source="curated_csv",
            source_ref="curated test fixture",
            active_price=None,
        ),
    )


class FakeSearchProvider:
    def __init__(self, hits: tuple[SearchHit, ...] | None = None) -> None:
        self._hits = (
            hits
            if hits is not None
            else (
                SearchHit(
                    kind="formulation",
                    id=1,
                    title="Metformin 500mg",
                    subtitle="tablet · oral",
                    formulation_id=1,
                    formulation_key="metformin|500mg|tablet|ir|oral",
                    is_scheduled=True,
                    ceiling_unit_price_ex_gst=Decimal("1.5000"),
                    ceiling_unit="tablet",
                    score=Decimal("140.000"),
                ),
            )
        )

    async def search(self, query: str, *, limit: int = 20, cursor: str | None = None) -> SearchPage:
        offset = decode_cursor(cursor)
        q = query.casefold().strip()
        matched = [h for h in self._hits if q in h.title.casefold() or q in h.formulation_key]
        page = matched[offset : offset + limit]
        next_cur = encode_cursor(offset + limit) if offset + limit < len(matched) else None
        return SearchPage(items=tuple(page), next_cursor=next_cur)


class FakeCatalog:
    def __init__(self) -> None:
        f_ir = sample_formulation_detail(modified_release=False)
        f_sr = sample_formulation_detail(modified_release=True)
        self.formulations: dict[int, FormulationDetailDTO] = {1: f_ir, 2: f_sr}
        self.products_by_fid: dict[int, tuple[ProductSummaryDTO, ...]] = {
            1: sample_products(f_ir),
            2: (),
        }
        self.products: dict[int, ProductSummaryDTO] = {
            p.id: p for prods in self.products_by_fid.values() for p in prods
        }
        self.gst_table = GstTable(
            [
                GstRate(Decimal("0.12"), date(2017, 7, 1), date(2025, 9, 21), "Pre-Sep 2025"),
                GstRate(Decimal("0.05"), date(2025, 9, 22), None, "Notification 9/2025"),
            ]
        )

    async def get_formulation(self, formulation_id: int) -> FormulationDetailDTO | None:
        return self.formulations.get(formulation_id)

    async def get_formulation_products(
        self, formulation_id: int, *, limit: int = 20, cursor: str | None = None
    ) -> ProductsPageDTO | None:
        offset = decode_cursor(cursor)
        if formulation_id not in self.formulations:
            return None
        items = self.products_by_fid.get(formulation_id, ())
        page = items[offset : offset + limit]
        next_cur = encode_cursor(offset + limit) if offset + limit < len(items) else None
        return ProductsPageDTO(formulation_id=formulation_id, items=page, next_cursor=next_cur)

    async def get_product(self, product_id: int) -> ProductDetailDTO | None:
        prod = self.products.get(product_id)
        if prod is None:
            return None
        form = self.formulations[prod.formulation_id]
        history = (prod.active_price,) if prod.active_price is not None else ()
        return ProductDetailDTO(product=prod, formulation=form, price_history=history)

    async def get_product_alternatives(
        self, product_id: int, *, limit: int = 20, cursor: str | None = None
    ) -> AlternativesPageDTO | None:
        offset = decode_cursor(cursor)
        prod = self.products.get(product_id)
        if prod is None:
            return None
        form = self.formulations[prod.formulation_id]
        others = [
            AlternativeItemDTO(
                product=p,
                relation=Relation.TIER_A,
                differences=(),
                unit_price=p.active_price.mrp_unit if p.active_price else None,
            )
            for p in self.products_by_fid.get(prod.formulation_id, ())
            if p.id != product_id
        ]
        # Include a Tier B example (modified-release)
        sr_form = self.formulations[2]
        others.append(
            AlternativeItemDTO(
                product=ProductSummaryDTO(
                    id=201,
                    formulation_id=sr_form.id,
                    formulation_key=sr_form.key,
                    brand_name="Metformin SR 500",
                    manufacturer="Generic Co",
                    channel="generic",
                    pack_qty=Decimal("10.0000"),
                    pack_unit="tablet",
                    pack_desc="10 tablets",
                    mapping_source="curated_csv",
                    source_ref="curated test fixture",
                    active_price=None,
                ),
                relation=Relation.TIER_B,
                differences=(Difference.RELEASE,),
                unit_price=None,
            )
        )
        page = others[offset : offset + limit]
        next_cur = encode_cursor(offset + limit) if offset + limit < len(others) else None
        return AlternativesPageDTO(
            product=prod, formulation=form, items=tuple(page), next_cursor=next_cur
        )

    async def get_formulation_alternatives(
        self, formulation_id: int, *, limit: int = 50
    ) -> tuple[FormulationDetailDTO, tuple[AlternativeItemDTO, ...]] | None:
        form = self.formulations.get(formulation_id)
        if form is None:
            return None
        alts = tuple(
            AlternativeItemDTO(
                product=p,
                relation=Relation.TIER_A,
                differences=(),
                unit_price=p.active_price.mrp_unit if p.active_price else None,
            )
            for p in self.products_by_fid.get(formulation_id, ())
        )
        return form, alts[:limit]

    async def get_gst_table(self) -> GstTable | None:
        return self.gst_table

    async def get_freshness(self) -> FreshnessDTO:
        return FreshnessDTO(
            series=(
                FreshnessSeriesDTO(
                    source_slug="nppa",
                    source_name="National Pharmaceutical Pricing Authority (NPPA)",
                    licence_note="Reproduced with attribution.",
                    series="nlem2022",
                    last_promoted_at=datetime(2026, 11, 23, 0, 0, tzinfo=UTC),
                    last_notification_ref="S.O. 1575(E)",
                    last_artifact_sha256="8c974127f5518cf2a31eb1a7ea69fefa4fbb161ea3a58823e9a5d2587bf7897c",
                    last_run_status="promoted",
                    last_run_at=datetime(2026, 11, 23, 0, 0, tzinfo=UTC),
                    rows_in=767,
                    rows_out=671,
                    rows_queued=102,
                    rows_derived=6,
                ),
            ),
            total_formulations=2,
            active_ceiling_prices=2,
            total_products=2,
            pending_review_items=102,
            total_stores=2,
            total_pincodes=2,
        )


class FakeStoreService:
    def __init__(self) -> None:
        now = datetime(2026, 11, 24, 0, 0, tzinfo=UTC)
        self._stores: tuple[StoreDTO, ...] = (
            StoreDTO(
                id=1,
                kendra_code="PMBJK-TEST-001",
                name="Test Kendra MG Road",
                address="14 Mahatma Gandhi Road",
                city="Bengaluru",
                district="Bengaluru Urban",
                state="Karnataka",
                pincode="560001",
                phone="+91-80-00000001",
                lat=Decimal("12.975600"),
                lng=Decimal("77.606600"),
                geocode_confidence=Decimal("1.000"),
                geocode_source=GeocodeSource.SOURCE_PROVIDED.value,
                last_seen_at=now,
                source_ref="Unit test fixture",
                distance_km=Decimal("1.38"),
                exact_pincode_match=True,
            ),
            StoreDTO(
                id=2,
                kendra_code="PMBJK-TEST-002",
                name="Test Kendra Koramangala",
                address="80 Feet Road Koramangala",
                city="Bengaluru",
                district="Bengaluru Urban",
                state="Karnataka",
                pincode="560034",
                phone="+91-80-00000002",
                lat=Decimal("12.935200"),
                lng=Decimal("77.624500"),
                geocode_confidence=Decimal("0.500"),
                geocode_source=GeocodeSource.PINCODE_CENTROID.value,
                last_seen_at=now,
                source_ref="Unit test fixture",
                distance_km=Decimal("5.19"),
                exact_pincode_match=False,
            ),
        )

    async def find_nearby(
        self,
        *,
        lat: Decimal,
        lng: Decimal,
        radius_km: Decimal,
        limit: int = 20,
        cursor: str | None = None,
    ) -> StoresPageDTO:
        offset = decode_cursor(cursor)
        matched = [
            s for s in self._stores if s.distance_km is not None and s.distance_km <= radius_km
        ]
        page = matched[offset : offset + limit]
        next_cur = encode_cursor(offset + limit) if offset + limit < len(matched) else None
        lat_approx, lng_approx = truncate_coords_for_log(lat, lng)
        get_logger("dawacheck.services.stores").info(
            "stores.nearby_query",
            lat_approx=lat_approx,
            lng_approx=lng_approx,
            radius_km=format(radius_km, "f"),
            results=len(page),
        )
        return StoresPageDTO(items=tuple(page), next_cursor=next_cur)

    async def find_by_pincode(
        self,
        pincode: str,
        *,
        radius_km: Decimal,
        limit: int = 20,
        cursor: str | None = None,
    ) -> PincodeStoresDTO | None:
        offset = decode_cursor(cursor)
        if pincode != "560001":
            return None
        matched = [
            s for s in self._stores if s.distance_km is not None and s.distance_km <= radius_km
        ]
        page = matched[offset : offset + limit]
        next_cur = encode_cursor(offset + limit) if offset + limit < len(matched) else None
        return PincodeStoresDTO(
            pincode="560001",
            city="Bengaluru",
            district="Bengaluru Urban",
            state="Karnataka",
            centroid_lat=Decimal("12.971599"),
            centroid_lng=Decimal("77.594563"),
            items=tuple(page),
            next_cursor=next_cur,
        )

    async def search_stores(
        self, query: str, *, limit: int = 20, cursor: str | None = None
    ) -> StoresPageDTO:
        offset = decode_cursor(cursor)
        q = query.casefold().strip()
        matched = [
            s
            for s in self._stores
            if q in s.name.casefold()
            or q in (s.city or "").casefold()
            or q in s.district.casefold()
            or q in s.pincode
        ]
        page = matched[offset : offset + limit]
        next_cur = encode_cursor(offset + limit) if offset + limit < len(matched) else None
        return StoresPageDTO(items=tuple(page), next_cursor=next_cur)


class FakeVisionExtractor:
    """Deterministic stub `VisionExtractor` for API and contract tests."""

    def __init__(
        self,
        *,
        result: VisionResult | None = None,
        cost_usd: Decimal = Decimal("0.005000"),
    ) -> None:
        self._result = result
        self._cost_usd = cost_usd
        self.calls = 0

    async def extract(
        self,
        image_bytes: bytes,
        *,
        media_type: str = "image/jpeg",
        prompt_version: str = "ocr_v1",
    ) -> VisionResult:
        self.calls += 1
        if self._result is not None:
            return self._result
        return VisionResult(
            extraction=ExtractionOutput(
                is_prescription=True,
                lines=[
                    ExtractedLine(
                        raw_text="Tab Metformin 500mg BD",
                        extracted=ExtractedMedicine(
                            name="Metformin",
                            strength="500mg",
                            form="tablet",
                            frequency="BD",
                            duration="30 days",
                        ),
                        confidence=Decimal("0.940"),
                        legibility="clear",
                    )
                ],
            ),
            stop_reason="end_turn",
            refused=False,
            model="fake-vision-model",
            prompt_version=prompt_version,
            latency_ms=15,
            usage=VisionUsage(
                input_tokens=2000,
                output_tokens=250,
                cost_usd=self._cost_usd,
            ),
        )


probe_router = APIRouter()


@probe_router.get("/_probe/items/{item_id}")
async def _read_item(item_id: int) -> dict[str, int]:
    return {"item_id": item_id}


@probe_router.get("/_probe/boom")
async def _boom() -> None:
    raise RuntimeError("secret-internal-detail")


def make_client(
    settings: Settings,
    readiness: ReadyCheck | FailingCheck | SlowCheck | None = None,
    *,
    with_probe_routes: bool = False,
    search_provider: FakeSearchProvider | None = None,
    catalog: FakeCatalog | None = None,
    store_service: StoreServiceProtocol | None = None,
    ocr_service: OcrServiceProtocol | None = None,
    vision_extractor: VisionExtractor | None = None,
    turnstile_verifier: TurnstileVerifier | None = None,
    ocr_client_limiter: OcrClientLimiter | None = None,
    ocr_budget_tracker: OcrBudgetTracker | None = None,
    rate_limiter: RateLimiter | None = None,
    today: date = date(2026, 11, 23),
) -> TestClient:
    fake_catalog = catalog or FakeCatalog()
    app = create_app(
        settings,
        readiness=readiness or ReadyCheck(),
        search_provider=search_provider or FakeSearchProvider(),
        catalog=fake_catalog,
        analysis_service=AnalysisService(fake_catalog, today=lambda: today),
        store_service=store_service or FakeStoreService(),
        ocr_service=ocr_service,
        vision_extractor=vision_extractor,
        turnstile_verifier=turnstile_verifier,
        ocr_client_limiter=ocr_client_limiter,
        ocr_budget_tracker=ocr_budget_tracker,
        rate_limiter=rate_limiter,
    )
    if with_probe_routes:
        app.include_router(probe_router)
    # Server errors must come back as responses, exactly as a real client would see them.
    return TestClient(app, raise_server_exceptions=False)
