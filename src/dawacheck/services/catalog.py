"""Read-only catalog service & repositories for formulations, products, alternatives and meta.

ORM models (`dawacheck.db.models`) never leave this module: every method
returns immutable DTO dataclasses. Queries are batched (`IN` clauses) to avoid
N+1 round-trips, and only products with `mapping_source` in
`{'official_list', 'curated_csv'}` are ever exposed or compared (CLAUDE.md).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dawacheck.db.models import (
    CautionFlagRow,
    CeilingNoteRow,
    CeilingPriceRow,
    FormulationComponentRow,
    FormulationRow,
    GstRateRow,
    IngestRun,
    Ingredient,
    MatchReviewQueueRow,
    PincodeRow,
    PriceRow,
    ProductRow,
    RawArtifact,
    SaltFormEquivalenceRow,
    Source,
    StoreRow,
)
from dawacheck.domain.caution import (
    CautionFlag,
    CautionKind,
    resolve_cautions,
    suppress_cheaper_prompt,
)
from dawacheck.domain.forms import DosageForm, ReleaseType, Route
from dawacheck.domain.formulation import Component, Formulation
from dawacheck.domain.gst import GstRate, GstTable
from dawacheck.domain.matching import (
    TRUSTED_SOURCES,
    Channel,
    Difference,
    MappingSource,
    Product,
    Relation,
    SaltEquivalences,
    alternatives,
)
from dawacheck.domain.quantity import Strength, Unit, format_strength
from dawacheck.services.cursor import decode_cursor, encode_cursor

_TRUSTED_SOURCE_VALUES = tuple(src.value for src in TRUSTED_SOURCES)

_AUTO_CAUTION_COPY: dict[CautionKind, tuple[str, str, str]] = {
    CautionKind.MODIFIED_RELEASE: (
        "Modified-release medicine: talk to your doctor or pharmacist before switching, "
        "as release mechanisms can differ across brands.",
        "मॉडिफाइड-रिलीज़ दवा: बदलने से पहले अपने डॉक्टर या फार्मासिस्ट से सलाह लें, "
        "क्योंकि विभिन्न ब्रांडों में दवा के असर करने की गति अलग हो सकती है।",
        "DawaCheck methodology (SPEC §3, CAUT-1)",
    ),
    CautionKind.DEVICE: (
        "Inhalation device: talk to your doctor or pharmacist before switching, "
        "as the delivery device matters as much as the medicine.",
        "इनहेलेशन डिवाइस: बदलने से पहले अपने डॉक्टर या फार्मासिस्ट से सलाह लें, "
        "क्योंकि दवा के साथ-साथ डिवाइस का तरीका भी उतना ही महत्वपूर्ण है।",
        "DawaCheck methodology (SPEC §3, CAUT-2)",
    ),
}


@dataclass(frozen=True, slots=True)
class ComponentDTO:
    ingredient_id: int
    inn_name: str
    display_name: str
    salt_form: str | None
    strength_text: str
    strength_key: str


@dataclass(frozen=True, slots=True)
class CeilingPriceDTO:
    unit_price_ex_gst: Decimal
    unit: str
    notification_ref: str
    notified_on: date
    valid_from: date
    valid_to: date | None
    derived_from_note: str | None
    source_name: str
    source_url: str
    retrieved_at: datetime
    artifact_sha256: str


@dataclass(frozen=True, slots=True)
class CeilingNoteDTO:
    note_code: str
    kind: str
    ingredient_name: str
    detail: str
    source_ref: str


@dataclass(frozen=True, slots=True)
class CautionDTO:
    kind: str
    text_en: str
    text_hi: str
    source_ref: str


@dataclass(frozen=True, slots=True)
class FormulationDetailDTO:
    id: int
    key: str
    display_title: str
    dosage_form: str
    release_type: str
    route: str
    is_scheduled: bool
    separately_priced: bool
    nlem_ref: str | None
    components: tuple[ComponentDTO, ...]
    active_ceiling: CeilingPriceDTO | None
    ceiling_history: tuple[CeilingPriceDTO, ...]
    ceiling_notes: tuple[CeilingNoteDTO, ...]
    cautions: tuple[CautionDTO, ...]
    suppress_cheaper_prompt: bool
    domain_formulation: Formulation


@dataclass(frozen=True, slots=True)
class OfficialPriceDTO:
    mrp_pack: Decimal
    mrp_unit: Decimal
    unit: str
    valid_from: date
    valid_to: date | None
    retrieved_at: datetime
    source_ref: str


@dataclass(frozen=True, slots=True)
class ProductSummaryDTO:
    id: int
    formulation_id: int
    formulation_key: str
    brand_name: str
    manufacturer: str | None
    channel: str
    pack_qty: Decimal
    pack_unit: str
    pack_desc: str
    mapping_source: str
    source_ref: str
    active_price: OfficialPriceDTO | None


@dataclass(frozen=True, slots=True)
class ProductDetailDTO:
    product: ProductSummaryDTO
    formulation: FormulationDetailDTO
    price_history: tuple[OfficialPriceDTO, ...]


@dataclass(frozen=True, slots=True)
class ProductsPageDTO:
    formulation_id: int
    items: tuple[ProductSummaryDTO, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class AlternativeItemDTO:
    product: ProductSummaryDTO
    relation: Relation
    differences: tuple[Difference, ...]
    unit_price: Decimal | None


@dataclass(frozen=True, slots=True)
class AlternativesPageDTO:
    product: ProductSummaryDTO
    formulation: FormulationDetailDTO
    items: tuple[AlternativeItemDTO, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class FreshnessSeriesDTO:
    source_slug: str
    source_name: str
    licence_note: str
    series: str
    last_promoted_at: datetime | None
    last_notification_ref: str | None
    last_artifact_sha256: str | None
    last_run_status: str
    last_run_at: datetime
    rows_in: int
    rows_out: int
    rows_queued: int
    rows_derived: int


@dataclass(frozen=True, slots=True)
class FreshnessDTO:
    series: tuple[FreshnessSeriesDTO, ...]
    total_formulations: int
    active_ceiling_prices: int
    total_products: int
    pending_review_items: int
    total_stores: int = 0
    total_pincodes: int = 0


class CatalogProtocol(Protocol):
    async def get_formulation(self, formulation_id: int) -> FormulationDetailDTO | None: ...

    async def get_formulation_products(
        self, formulation_id: int, *, limit: int = 20, cursor: str | None = None
    ) -> ProductsPageDTO | None: ...

    async def get_product(self, product_id: int) -> ProductDetailDTO | None: ...

    async def get_product_alternatives(
        self, product_id: int, *, limit: int = 20, cursor: str | None = None
    ) -> AlternativesPageDTO | None: ...

    async def get_formulation_alternatives(
        self, formulation_id: int, *, limit: int = 50
    ) -> tuple[FormulationDetailDTO, tuple[AlternativeItemDTO, ...]] | None: ...

    async def get_gst_table(self) -> GstTable | None: ...

    async def get_freshness(self) -> FreshnessDTO: ...


def _to_domain_formulation(
    frow: FormulationRow,
    comp_rows: list[tuple[FormulationComponentRow, Ingredient]],
) -> tuple[Formulation, tuple[ComponentDTO, ...], str]:
    domain_comps: list[Component] = []
    comp_dtos: list[ComponentDTO] = []
    title_parts: list[str] = []
    for fc, ing in sorted(comp_rows, key=lambda pair: (pair[1].inn_name, pair[0].salt_form or "")):
        strength = Strength(
            amount=fc.strength_value,
            unit=Unit(fc.strength_unit),
            per_amount=fc.per_value,
            per_unit=Unit(fc.per_unit) if fc.per_unit is not None else None,
        )
        domain_comps.append(Component(ing.inn_name, strength, salt_form=fc.salt_form))
        formatted = format_strength(strength)
        comp_dtos.append(
            ComponentDTO(
                ingredient_id=ing.id,
                inn_name=ing.inn_name,
                display_name=ing.display_name,
                salt_form=fc.salt_form,
                strength_text=formatted,
                strength_key=fc.strength_key,
            )
        )
        title_parts.append(f"{ing.display_name} {formatted}")

    formulation = Formulation(
        components=tuple(domain_comps),
        form=DosageForm(frow.dosage_form),
        route=Route(frow.route),
        release=ReleaseType(frow.release_type),
    )
    form_label = frow.dosage_form.replace("_", " ").title()
    release_label = "" if frow.release_type == "ir" else f" ({frow.release_type.upper()})"
    display_title = f"{' + '.join(title_parts)} {form_label}{release_label}"
    return formulation, tuple(comp_dtos), display_title


def _resolve_caution_dtos(
    formulation: Formulation,
    db_flags: Sequence[tuple[CautionFlagRow, str | None]],
) -> tuple[tuple[CautionDTO, ...], bool]:
    domain_flags: list[CautionFlag] = []
    by_kind: dict[CautionKind, list[CautionDTO]] = defaultdict(list)
    for row, ingredient_inn in db_flags:
        kind = CautionKind(row.kind)
        domain_flags.append(
            CautionFlag(
                kind=kind,
                source=row.source_ref,
                ingredient=ingredient_inn if row.ingredient_id is not None else None,
                formulation_key=formulation.key if row.formulation_id is not None else None,
            )
        )
        by_kind[kind].append(
            CautionDTO(
                kind=row.kind,
                text_en=row.text_en,
                text_hi=row.text_hi,
                source_ref=row.source_ref,
            )
        )

    kinds = resolve_cautions(formulation, domain_flags)
    dtos: list[CautionDTO] = []
    for kind in sorted(kinds, key=lambda k: k.value):
        if kind in by_kind:
            dtos.extend(by_kind[kind])
        elif kind in _AUTO_CAUTION_COPY:
            text_en, text_hi, source_ref = _AUTO_CAUTION_COPY[kind]
            dtos.append(CautionDTO(kind.value, text_en, text_hi, source_ref))
    return tuple(dtos), suppress_cheaper_prompt(kinds)


class PostgresCatalogService:
    """Async PostgreSQL implementation of `CatalogProtocol` with batched queries."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get_formulation(self, formulation_id: int) -> FormulationDetailDTO | None:
        async with self._session_factory() as session:
            return await self._load_formulation_detail(session, formulation_id)

    async def get_formulation_products(
        self, formulation_id: int, *, limit: int = 20, cursor: str | None = None
    ) -> ProductsPageDTO | None:
        offset = decode_cursor(cursor)
        async with self._session_factory() as session:
            frow = await session.get(FormulationRow, formulation_id)
            if frow is None:
                return None
            stmt = (
                select(ProductRow, PriceRow)
                .outerjoin(
                    PriceRow,
                    (PriceRow.product_id == ProductRow.id) & (PriceRow.valid_to.is_(None)),
                )
                .where(
                    ProductRow.formulation_id == formulation_id,
                    ProductRow.mapping_source.in_(_TRUSTED_SOURCE_VALUES),
                )
                .order_by(PriceRow.mrp_unit.asc().nulls_last(), ProductRow.id.asc())
                .limit(limit + 1)
                .offset(offset)
            )
            rows = (await session.execute(stmt)).all()

        has_more = len(rows) > limit
        items = tuple(
            self._to_product_summary(prod, frow.key, price) for prod, price in rows[:limit]
        )
        next_cursor = encode_cursor(offset + limit) if has_more else None
        return ProductsPageDTO(formulation_id=formulation_id, items=items, next_cursor=next_cursor)

    async def get_product(self, product_id: int) -> ProductDetailDTO | None:
        async with self._session_factory() as session:
            prod = await session.scalar(
                select(ProductRow).where(
                    ProductRow.id == product_id,
                    ProductRow.mapping_source.in_(_TRUSTED_SOURCE_VALUES),
                    ProductRow.formulation_id.is_not(None),
                )
            )
            if prod is None or prod.formulation_id is None:
                return None
            formulation = await self._load_formulation_detail(session, prod.formulation_id)
            if formulation is None:
                return None
            prices = (
                await session.scalars(
                    select(PriceRow)
                    .where(PriceRow.product_id == prod.id)
                    .order_by(PriceRow.valid_from.desc())
                )
            ).all()

        history = tuple(self._to_price_dto(p) for p in prices)
        active = next((p for p in history if p.valid_to is None), None)
        summary = ProductSummaryDTO(
            id=prod.id,
            formulation_id=formulation.id,
            formulation_key=formulation.key,
            brand_name=prod.brand_name,
            manufacturer=prod.manufacturer,
            channel=prod.channel,
            pack_qty=prod.pack_qty,
            pack_unit=prod.pack_unit,
            pack_desc=prod.pack_desc,
            mapping_source=prod.mapping_source,
            source_ref=prod.source_ref,
            active_price=active,
        )
        return ProductDetailDTO(product=summary, formulation=formulation, price_history=history)

    async def get_product_alternatives(
        self, product_id: int, *, limit: int = 20, cursor: str | None = None
    ) -> AlternativesPageDTO | None:
        offset = decode_cursor(cursor)
        async with self._session_factory() as session:
            prod = await session.scalar(
                select(ProductRow).where(
                    ProductRow.id == product_id,
                    ProductRow.mapping_source.in_(_TRUSTED_SOURCE_VALUES),
                    ProductRow.formulation_id.is_not(None),
                )
            )
            if prod is None or prod.formulation_id is None:
                return None
            formulation = await self._load_formulation_detail(session, prod.formulation_id)
            if formulation is None:
                return None
            active_price_row = await session.scalar(
                select(PriceRow).where(PriceRow.product_id == prod.id, PriceRow.valid_to.is_(None))
            )
            target_summary = self._to_product_summary(prod, formulation.key, active_price_row)
            target_domain = Product(
                id=str(prod.id),
                formulation=formulation.domain_formulation,
                mapping_source=MappingSource(prod.mapping_source),
                channel=Channel(prod.channel),
            )
            ranked = await self._compute_alternatives(session, target_domain, formulation)

        page_items = ranked[offset : offset + limit]
        next_cursor = encode_cursor(offset + limit) if offset + limit < len(ranked) else None
        return AlternativesPageDTO(
            product=target_summary,
            formulation=formulation,
            items=tuple(page_items),
            next_cursor=next_cursor,
        )

    async def get_formulation_alternatives(
        self, formulation_id: int, *, limit: int = 50
    ) -> tuple[FormulationDetailDTO, tuple[AlternativeItemDTO, ...]] | None:
        async with self._session_factory() as session:
            formulation = await self._load_formulation_detail(session, formulation_id)
            if formulation is None:
                return None
            synthetic_target = Product(
                id=f"formulation:{formulation.id}",
                formulation=formulation.domain_formulation,
                mapping_source=MappingSource.OFFICIAL_LIST,
                channel=Channel.GENERIC,
            )
            ranked = await self._compute_alternatives(session, synthetic_target, formulation)
        return formulation, tuple(ranked[:limit])

    async def get_gst_table(self) -> GstTable | None:
        async with self._session_factory() as session:
            rows = (
                await session.scalars(
                    select(GstRateRow)
                    .where(GstRateRow.scope == "medicines")
                    .order_by(GstRateRow.valid_from.asc())
                )
            ).all()
        if not rows:
            return None
        return GstTable(
            GstRate(
                rate=row.rate,
                valid_from=row.valid_from,
                valid_to=row.valid_to,
                source=row.source_ref,
            )
            for row in rows
        )

    async def get_freshness(self) -> FreshnessDTO:
        async with self._session_factory() as session:
            runs = (
                await session.execute(
                    select(IngestRun, Source, RawArtifact.sha256)
                    .join(Source, Source.id == IngestRun.source_id)
                    .outerjoin(RawArtifact, RawArtifact.id == IngestRun.raw_artifact_id)
                    .order_by(IngestRun.finished_at.desc(), IngestRun.id.desc())
                )
            ).all()

            latest_run: dict[tuple[str, str], tuple[IngestRun, Source, str | None]] = {}
            latest_promoted: dict[tuple[str, str], tuple[IngestRun, str | None]] = {}
            for run, src, sha in runs:
                key = (src.slug, run.series)
                latest_run.setdefault(key, (run, src, sha))
                if run.status == "promoted":
                    latest_promoted.setdefault(key, (run, sha))

            series_items: list[FreshnessSeriesDTO] = []
            for (slug, series), (last, src, _sha) in sorted(latest_run.items()):
                promoted_pair = latest_promoted.get((slug, series))
                promoted = promoted_pair[0] if promoted_pair else None
                promoted_sha = promoted_pair[1] if promoted_pair else None
                series_items.append(
                    FreshnessSeriesDTO(
                        source_slug=slug,
                        source_name=src.name,
                        licence_note=src.licence_note,
                        series=series,
                        last_promoted_at=promoted.finished_at if promoted else None,
                        last_notification_ref=promoted.notification_ref if promoted else None,
                        last_artifact_sha256=promoted_sha,
                        last_run_status=last.status,
                        last_run_at=last.finished_at,
                        rows_in=promoted.rows_in if promoted else last.rows_in,
                        rows_out=promoted.rows_out if promoted else last.rows_out,
                        rows_queued=promoted.rows_queued if promoted else last.rows_queued,
                        rows_derived=promoted.rows_derived if promoted else last.rows_derived,
                    )
                )

            total_formulations = await session.scalar(select(func.count(FormulationRow.id))) or 0
            active_ceilings = (
                await session.scalar(
                    select(func.count(CeilingPriceRow.id)).where(CeilingPriceRow.valid_to.is_(None))
                )
                or 0
            )
            total_products = (
                await session.scalar(
                    select(func.count(ProductRow.id)).where(
                        ProductRow.mapping_source.in_(_TRUSTED_SOURCE_VALUES)
                    )
                )
                or 0
            )
            pending_review = (
                await session.scalar(
                    select(func.count(MatchReviewQueueRow.id)).where(
                        MatchReviewQueueRow.status == "pending"
                    )
                )
                or 0
            )
            total_stores = (
                await session.scalar(
                    select(func.count(StoreRow.id)).where(StoreRow.is_active.is_(True))
                )
                or 0
            )
            total_pincodes = await session.scalar(select(func.count(PincodeRow.pincode))) or 0

        return FreshnessDTO(
            series=tuple(series_items),
            total_formulations=int(total_formulations),
            active_ceiling_prices=int(active_ceilings),
            total_products=int(total_products),
            pending_review_items=int(pending_review),
            total_stores=int(total_stores),
            total_pincodes=int(total_pincodes),
        )

    async def _load_formulation_detail(
        self, session: AsyncSession, formulation_id: int
    ) -> FormulationDetailDTO | None:
        frow = await session.get(FormulationRow, formulation_id)
        if frow is None:
            return None

        comp_rows = [
            (fc, ing)
            for fc, ing in (
                await session.execute(
                    select(FormulationComponentRow, Ingredient)
                    .join(Ingredient, Ingredient.id == FormulationComponentRow.ingredient_id)
                    .where(FormulationComponentRow.formulation_id == formulation_id)
                )
            ).all()
        ]
        if not comp_rows:
            return None

        domain_form, comp_dtos, display_title = _to_domain_formulation(frow, comp_rows)
        ingredient_ids = [ing.id for _, ing in comp_rows]
        ingredient_inns = [ing.inn_name for _, ing in comp_rows]

        ceiling_rows = (
            await session.execute(
                select(CeilingPriceRow, RawArtifact, Source)
                .join(RawArtifact, RawArtifact.id == CeilingPriceRow.raw_artifact_id)
                .join(Source, Source.id == RawArtifact.source_id)
                .where(CeilingPriceRow.formulation_id == formulation_id)
                .order_by(CeilingPriceRow.valid_from.desc(), CeilingPriceRow.id.desc())
            )
        ).all()
        ceiling_history = tuple(
            CeilingPriceDTO(
                unit_price_ex_gst=cp.unit_price_ex_gst,
                unit=cp.unit,
                notification_ref=cp.notification_ref,
                notified_on=cp.notified_on,
                valid_from=cp.valid_from,
                valid_to=cp.valid_to,
                derived_from_note=cp.derived_from_note,
                source_name=src.name,
                source_url=art.url,
                retrieved_at=art.retrieved_at,
                artifact_sha256=art.sha256,
            )
            for cp, art, src in ceiling_rows
        )
        active_ceiling = next((c for c in ceiling_history if c.valid_to is None), None)

        note_rows = (
            await session.scalars(
                select(CeilingNoteRow)
                .where(CeilingNoteRow.ingredient_name.in_(ingredient_inns))
                .order_by(CeilingNoteRow.note_code.asc())
            )
        ).all()
        ceiling_notes = tuple(
            CeilingNoteDTO(
                note_code=n.note_code,
                kind=n.kind,
                ingredient_name=n.ingredient_name,
                detail=n.detail,
                source_ref=n.source_ref,
            )
            for n in note_rows
        )

        flag_rows = [
            (flag, ing_inn)
            for flag, ing_inn in (
                await session.execute(
                    select(CautionFlagRow, Ingredient.inn_name)
                    .outerjoin(Ingredient, Ingredient.id == CautionFlagRow.ingredient_id)
                    .where(
                        (CautionFlagRow.formulation_id == formulation_id)
                        | (CautionFlagRow.ingredient_id.in_(ingredient_ids))
                    )
                )
            ).all()
        ]
        cautions, suppress = _resolve_caution_dtos(domain_form, flag_rows)

        return FormulationDetailDTO(
            id=frow.id,
            key=frow.key,
            display_title=display_title,
            dosage_form=frow.dosage_form,
            release_type=frow.release_type,
            route=frow.route,
            is_scheduled=frow.is_scheduled,
            separately_priced=frow.separately_priced,
            nlem_ref=frow.nlem_ref,
            components=comp_dtos,
            active_ceiling=active_ceiling,
            ceiling_history=ceiling_history,
            ceiling_notes=ceiling_notes,
            cautions=cautions,
            suppress_cheaper_prompt=suppress,
            domain_formulation=domain_form,
        )

    async def _compute_alternatives(
        self,
        session: AsyncSession,
        target: Product,
        formulation: FormulationDetailDTO,
    ) -> list[AlternativeItemDTO]:
        ingredient_ids = [c.ingredient_id for c in formulation.components]
        target_count = len(ingredient_ids)

        # Find all formulations that have the EXACT same ingredient set (single query, zero N+1).
        same_ing_fids = list(
            (
                await session.scalars(
                    select(FormulationComponentRow.formulation_id)
                    .group_by(FormulationComponentRow.formulation_id)
                    .having(
                        (func.count(FormulationComponentRow.ingredient_id) == target_count)
                        & (
                            func.count(FormulationComponentRow.ingredient_id).filter(
                                FormulationComponentRow.ingredient_id.in_(ingredient_ids)
                            )
                            == target_count
                        )
                    )
                )
            ).all()
        )
        if not same_ing_fids:
            return []

        # Batch-load candidate formulations, their components, trusted products and active prices.
        frows = {
            f.id: f
            for f in (
                await session.scalars(
                    select(FormulationRow).where(FormulationRow.id.in_(same_ing_fids))
                )
            ).all()
        }
        comps_by_fid: dict[int, list[tuple[FormulationComponentRow, Ingredient]]] = defaultdict(
            list
        )
        for fc, ing in (
            await session.execute(
                select(FormulationComponentRow, Ingredient)
                .join(Ingredient, Ingredient.id == FormulationComponentRow.ingredient_id)
                .where(FormulationComponentRow.formulation_id.in_(same_ing_fids))
            )
        ).all():
            comps_by_fid[fc.formulation_id].append((fc, ing))

        domain_by_fid: dict[int, Formulation] = {}
        for fid, frow in frows.items():
            if comps_by_fid[fid]:
                dform, _, _ = _to_domain_formulation(frow, comps_by_fid[fid])
                domain_by_fid[fid] = dform

        prod_rows = (
            await session.execute(
                select(ProductRow, PriceRow)
                .outerjoin(
                    PriceRow,
                    (PriceRow.product_id == ProductRow.id) & (PriceRow.valid_to.is_(None)),
                )
                .where(
                    ProductRow.formulation_id.in_(same_ing_fids),
                    ProductRow.mapping_source.in_(_TRUSTED_SOURCE_VALUES),
                )
            )
        ).all()
        if not prod_rows:
            return []

        salt_rows = (
            await session.scalars(
                select(SaltFormEquivalenceRow).where(
                    SaltFormEquivalenceRow.ingredient_name.in_(
                        [c.inn_name for c in formulation.components]
                    )
                )
            )
        ).all()
        salts = SaltEquivalences(
            (s.ingredient_name, s.salt_form_a, s.salt_form_b) for s in salt_rows
        )

        candidates: list[Product] = []
        summary_by_id: dict[str, ProductSummaryDTO] = {}
        unit_prices: dict[str, Decimal | None] = {}
        for prod, price in prod_rows:
            if prod.formulation_id is None or prod.formulation_id not in domain_by_fid:
                continue
            pid = str(prod.id)
            summary = self._to_product_summary(prod, frows[prod.formulation_id].key, price)
            summary_by_id[pid] = summary
            unit_prices[pid] = price.mrp_unit if price is not None else None
            candidates.append(
                Product(
                    id=pid,
                    formulation=domain_by_fid[prod.formulation_id],
                    mapping_source=MappingSource(prod.mapping_source),
                    channel=Channel(prod.channel),
                )
            )

        ranked = alternatives(target, candidates, salts, unit_prices)
        return [
            AlternativeItemDTO(
                product=summary_by_id[alt.product.id],
                relation=alt.relation,
                differences=alt.differences,
                unit_price=alt.unit_price,
            )
            for alt in ranked
        ]

    @staticmethod
    def _to_price_dto(price: PriceRow) -> OfficialPriceDTO:
        return OfficialPriceDTO(
            mrp_pack=price.mrp_pack,
            mrp_unit=price.mrp_unit,
            unit=price.unit,
            valid_from=price.valid_from,
            valid_to=price.valid_to,
            retrieved_at=price.retrieved_at,
            source_ref=price.source_ref,
        )

    @classmethod
    def _to_product_summary(
        cls, prod: ProductRow, formulation_key: str, price: PriceRow | None
    ) -> ProductSummaryDTO:
        return ProductSummaryDTO(
            id=prod.id,
            formulation_id=prod.formulation_id or 0,
            formulation_key=formulation_key,
            brand_name=prod.brand_name,
            manufacturer=prod.manufacturer,
            channel=prod.channel,
            pack_qty=prod.pack_qty,
            pack_unit=prod.pack_unit,
            pack_desc=prod.pack_desc,
            mapping_source=prod.mapping_source,
            source_ref=prod.source_ref,
            active_price=cls._to_price_dto(price) if price is not None else None,
        )
