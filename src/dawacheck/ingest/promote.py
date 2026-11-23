"""Atomic promotion of a gated silver batch into gold PostgreSQL tables (ADR-007).

Transaction boundaries are deliberate:
1. Bronze (`source` + `raw_artifact`) is committed in its own transaction so
   even a rejected file's SHA-256 and metadata remain auditable.
2. Gold promotion (ingredients, formulations, components, SCD2 ceilings,
   review queue, optional curation sync, and `ingest_run(status='promoted')`)
   runs inside ONE transaction. If any gate fails or any database error occurs,
   gold is completely unchanged.
3. Failed and no-op `ingest_run` rows are written in their own transaction so
   every run is visible in freshness checks and alerts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dawacheck.db.models import (
    CeilingPriceRow,
    FormulationComponentRow,
    FormulationRow,
    IngestRun,
    Ingredient,
    MatchReviewQueueRow,
    RawArtifact,
    Source,
)
from dawacheck.domain.quantity import strength_key
from dawacheck.domain.search import build_formulation_search_text
from dawacheck.ingest.curation import CurationBundle, sync_curation_to_db
from dawacheck.ingest.gates import GateReport, SilverBatch, evaluate_gates
from dawacheck.ingest.scd2 import Scd2Error, Scd2Record, Scd2Update, plan_scd2_transition

RunStatus = Literal["promoted", "no_op", "failed"]


@dataclass(frozen=True, slots=True)
class SourceSpec:
    slug: str
    name: str
    homepage_url: str
    licence_note: str


NPPA_SOURCE = SourceSpec(
    slug="nppa",
    name="National Pharmaceutical Pricing Authority (NPPA)",
    homepage_url="https://www.nppa.gov.in/",
    licence_note=(
        "Reproduced free of charge with prominent attribution under NPPA's copyright policy "
        "(https://www.nppa.gov.in/en/copyrightpolicy). Not a statement of law; the Gazette of "
        "India is authoritative."
    ),
)


@dataclass(frozen=True, slots=True)
class ArtifactSpec:
    series: str
    notification_ref: str
    url: str
    sha256: str
    size_bytes: int
    retrieved_at: datetime
    http_etag: str | None = None
    http_last_modified: str | None = None
    http_content_type: str | None = None


@dataclass(frozen=True, slots=True)
class PromotionOutcome:
    status: RunStatus
    run_id: int
    artifact_id: int | None
    series: str
    notification_ref: str
    rows_in: int
    rows_out: int
    rows_queued: int
    rows_derived: int
    gate_report: GateReport | None = None
    error_message: str | None = None


async def ensure_source(session: AsyncSession, spec: SourceSpec, now: datetime) -> Source:
    existing = await session.scalar(select(Source).where(Source.slug == spec.slug))
    if existing is not None:
        return existing
    source = Source(
        slug=spec.slug,
        name=spec.name,
        homepage_url=spec.homepage_url,
        licence_note=spec.licence_note,
        created_at=now,
    )
    session.add(source)
    await session.flush()
    return source


async def record_bronze(
    session_factory: async_sessionmaker[AsyncSession],
    source_spec: SourceSpec,
    artifact_spec: ArtifactSpec,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> tuple[int, int]:
    """Commit `source` and `raw_artifact` in their own bronze transaction."""
    async with session_factory() as session, session.begin():
        source = await ensure_source(session, source_spec, now())
        existing = await session.scalar(
            select(RawArtifact).where(
                RawArtifact.source_id == source.id,
                RawArtifact.sha256 == artifact_spec.sha256,
            )
        )
        if existing is not None:
            return source.id, existing.id
        artifact = RawArtifact(
            source_id=source.id,
            series=artifact_spec.series,
            notification_ref=artifact_spec.notification_ref,
            url=artifact_spec.url,
            sha256=artifact_spec.sha256,
            size_bytes=artifact_spec.size_bytes,
            retrieved_at=artifact_spec.retrieved_at,
            http_etag=artifact_spec.http_etag,
            http_last_modified=artifact_spec.http_last_modified,
            http_content_type=artifact_spec.http_content_type,
        )
        session.add(artifact)
        await session.flush()
        return source.id, artifact.id


async def last_artifact_headers(
    session_factory: async_sessionmaker[AsyncSession],
    source_slug: str,
    url: str,
) -> tuple[str | None, str | None]:
    """Return the `(etag, last_modified)` of the most recent artifact fetched from `url`."""
    async with session_factory() as session:
        stmt = (
            select(RawArtifact.http_etag, RawArtifact.http_last_modified)
            .join(Source, Source.id == RawArtifact.source_id)
            .where(Source.slug == source_slug, RawArtifact.url == url)
            .order_by(RawArtifact.retrieved_at.desc(), RawArtifact.id.desc())
            .limit(1)
        )
        row = (await session.execute(stmt)).first()
        if row is None:
            return None, None
        return row[0], row[1]


async def record_run(
    session_factory: async_sessionmaker[AsyncSession],
    source_spec: SourceSpec,
    *,
    status: RunStatus,
    raw_artifact_id: int | None,
    series: str,
    notification_ref: str,
    started_at: datetime,
    finished_at: datetime,
    rows_in: int = 0,
    rows_out: int = 0,
    rows_queued: int = 0,
    rows_derived: int = 0,
    gate_report: GateReport | None = None,
    error_message: str | None = None,
) -> PromotionOutcome:
    """Write a standalone `ingest_run` row (used for failed and no-op runs)."""
    async with session_factory() as session, session.begin():
        source = await ensure_source(session, source_spec, finished_at)
        run = IngestRun(
            source_id=source.id,
            raw_artifact_id=raw_artifact_id,
            series=series,
            notification_ref=notification_ref,
            status=status,
            started_at=started_at,
            finished_at=finished_at,
            rows_in=rows_in,
            rows_out=rows_out,
            rows_queued=rows_queued,
            rows_derived=rows_derived,
            gate_results_json=gate_report.to_list() if gate_report is not None else [],
            error_message=error_message,
        )
        session.add(run)
        await session.flush()
        run_id = run.id
    return PromotionOutcome(
        status=status,
        run_id=run_id,
        artifact_id=raw_artifact_id,
        series=series,
        notification_ref=notification_ref,
        rows_in=rows_in,
        rows_out=rows_out,
        rows_queued=rows_queued,
        rows_derived=rows_derived,
        gate_report=gate_report,
        error_message=error_message,
    )


async def promote_silver_batch(
    session_factory: async_sessionmaker[AsyncSession],
    source_spec: SourceSpec,
    artifact_spec: ArtifactSpec,
    batch: SilverBatch,
    *,
    expected_rows: int | None = None,
    accept_delta: bool = False,
    curation_bundle: CurationBundle | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> PromotionOutcome:
    """Gate and atomically promote `batch` into gold, or record a failure without touching gold."""
    started_at = now()
    source_id, artifact_id = await record_bronze(
        session_factory, source_spec, artifact_spec, now=now
    )

    # Idempotence: if this exact artifact was already promoted for this series, do nothing.
    async with session_factory() as session:
        already = await session.scalar(
            select(IngestRun.id)
            .where(
                IngestRun.source_id == source_id,
                IngestRun.raw_artifact_id == artifact_id,
                IngestRun.series == batch.series,
                IngestRun.status == "promoted",
            )
            .limit(1)
        )
        previous_rows_in = await session.scalar(
            select(IngestRun.rows_in)
            .where(
                IngestRun.source_id == source_id,
                IngestRun.series == batch.series,
                IngestRun.status == "promoted",
            )
            .order_by(IngestRun.finished_at.desc(), IngestRun.id.desc())
            .limit(1)
        )

    if already is not None:
        return await record_run(
            session_factory,
            source_spec,
            status="no_op",
            raw_artifact_id=artifact_id,
            series=batch.series,
            notification_ref=batch.notification_ref,
            started_at=started_at,
            finished_at=now(),
            rows_in=batch.rows_in,
            rows_out=0,
            rows_queued=0,
            rows_derived=0,
            error_message="artifact already promoted",
        )

    gate_report = evaluate_gates(
        batch,
        expected_rows=expected_rows,
        previous_rows_in=previous_rows_in,
        accept_delta=accept_delta,
    )
    if not gate_report.passed:
        summary = "; ".join(f"{f.gate}: {f.detail}" for f in gate_report.failures)
        return await record_run(
            session_factory,
            source_spec,
            status="failed",
            raw_artifact_id=artifact_id,
            series=batch.series,
            notification_ref=batch.notification_ref,
            started_at=started_at,
            finished_at=now(),
            rows_in=batch.rows_in,
            rows_out=0,
            rows_queued=len(batch.queued),
            rows_derived=len(batch.derived_ceilings),
            gate_report=gate_report,
            error_message=summary,
        )

    # Atomic promotion transaction: load -> SCD2 -> queue -> curation -> ingest_run -> commit.
    try:
        async with session_factory() as session, session.begin():
            rows_out = await _write_gold(
                session,
                source_id=source_id,
                artifact_id=artifact_id,
                batch=batch,
                created_at=now(),
            )
            if curation_bundle is not None:
                await sync_curation_to_db(session, curation_bundle)
            run = IngestRun(
                source_id=source_id,
                raw_artifact_id=artifact_id,
                series=batch.series,
                notification_ref=batch.notification_ref,
                status="promoted",
                started_at=started_at,
                finished_at=now(),
                rows_in=batch.rows_in,
                rows_out=rows_out,
                rows_queued=len(batch.queued),
                rows_derived=len(batch.derived_ceilings),
                gate_results_json=gate_report.to_list(),
                error_message=None,
            )
            session.add(run)
            await session.flush()
            run_id = run.id
    except (Scd2Error, Exception) as error:
        return await record_run(
            session_factory,
            source_spec,
            status="failed",
            raw_artifact_id=artifact_id,
            series=batch.series,
            notification_ref=batch.notification_ref,
            started_at=started_at,
            finished_at=now(),
            rows_in=batch.rows_in,
            rows_out=0,
            rows_queued=len(batch.queued),
            rows_derived=len(batch.derived_ceilings),
            gate_report=gate_report,
            error_message=f"promotion rolled back: {error}",
        )

    return PromotionOutcome(
        status="promoted",
        run_id=run_id,
        artifact_id=artifact_id,
        series=batch.series,
        notification_ref=batch.notification_ref,
        rows_in=batch.rows_in,
        rows_out=rows_out,
        rows_queued=len(batch.queued),
        rows_derived=len(batch.derived_ceilings),
        gate_report=gate_report,
        error_message=None,
    )


async def _write_gold(
    session: AsyncSession,
    *,
    source_id: int,
    artifact_id: int,
    batch: SilverBatch,
    created_at: datetime,
) -> int:
    # 1. Upsert ingredients.
    needed_ingredients: dict[str, str] = {}
    for ceiling in batch.all_ceilings:
        for inn_name, display_name in ceiling.ingredient_display_names.items():
            needed_ingredients.setdefault(inn_name, display_name)

    ingredient_ids: dict[str, int] = {}
    if needed_ingredients:
        existing_ings = (
            await session.scalars(
                select(Ingredient).where(Ingredient.inn_name.in_(needed_ingredients))
            )
        ).all()
        for ing in existing_ings:
            ingredient_ids[ing.inn_name] = ing.id
        for inn_name, display_name in sorted(needed_ingredients.items()):
            if inn_name not in ingredient_ids:
                ing = Ingredient(inn_name=inn_name, display_name=display_name, synonyms=[])
                session.add(ing)
                await session.flush()
                ingredient_ids[inn_name] = ing.id

    # 2. Upsert formulations and their components.
    separately_priced_keys = {
        row.separately_priced_formulation_key
        for row in batch.queued
        if row.separately_priced_formulation_key is not None
    }
    all_formulation_keys = {c.formulation.key for c in batch.all_ceilings} | separately_priced_keys
    formulation_rows: dict[str, FormulationRow] = {}
    if all_formulation_keys:
        existing_forms = (
            await session.scalars(
                select(FormulationRow).where(FormulationRow.key.in_(all_formulation_keys))
            )
        ).all()
        for frow in existing_forms:
            formulation_rows[frow.key] = frow

    for ceiling in batch.all_ceilings:
        form = ceiling.formulation
        computed_search = build_formulation_search_text(form, ceiling.ingredient_display_names)
        if form.key not in formulation_rows:
            frow = FormulationRow(
                key=form.key,
                dosage_form=form.form.value,
                release_type=form.release.value,
                route=form.route.value,
                is_scheduled=True,
                separately_priced=form.key in separately_priced_keys,
                nlem_ref=ceiling.nlem_ref,
                search_text=computed_search,
            )
            session.add(frow)
            await session.flush()
            for comp in form.components:
                session.add(
                    FormulationComponentRow(
                        formulation_id=frow.id,
                        ingredient_id=ingredient_ids[comp.ingredient],
                        salt_form=comp.salt_form,
                        strength_value=comp.strength.amount,
                        strength_unit=comp.strength.unit.value,
                        per_value=comp.strength.per_amount,
                        per_unit=(
                            comp.strength.per_unit.value
                            if comp.strength.per_unit is not None
                            else None
                        ),
                        strength_key=strength_key(comp.strength),
                    )
                )
            formulation_rows[form.key] = frow
        else:
            existing_form = formulation_rows[form.key]
            existing_form.is_scheduled = True
            if form.key in separately_priced_keys:
                existing_form.separately_priced = True
            if existing_form.nlem_ref is None and ceiling.nlem_ref is not None:
                existing_form.nlem_ref = ceiling.nlem_ref
            if not existing_form.search_text:
                existing_form.search_text = computed_search

    for key in separately_priced_keys:
        if key in formulation_rows:
            formulation_rows[key].separately_priced = True

    await session.flush()

    # 3. Apply SCD2 ceiling-price transitions.
    formulation_ids = [formulation_rows[c.formulation.key].id for c in batch.all_ceilings]
    active_by_pair: dict[tuple[int, str], CeilingPriceRow] = {}
    if formulation_ids:
        active_rows = (
            await session.scalars(
                select(CeilingPriceRow).where(
                    CeilingPriceRow.formulation_id.in_(set(formulation_ids)),
                    CeilingPriceRow.valid_to.is_(None),
                )
            )
        ).all()
        for active in active_rows:
            active_by_pair[(active.formulation_id, active.unit)] = active

    written = 0
    for ceiling in batch.all_ceilings:
        fid = formulation_rows[ceiling.formulation.key].id
        unit_val = ceiling.unit.value
        current_row = active_by_pair.get((fid, unit_val))
        current_rec = (
            Scd2Record(
                valid_from=current_row.valid_from,
                valid_to=current_row.valid_to,
                unit_price_ex_gst=current_row.unit_price_ex_gst,
                notification_ref=current_row.notification_ref,
                notified_on=current_row.notified_on,
                derived_from_note=current_row.derived_from_note,
            )
            if current_row is not None
            else None
        )
        update = Scd2Update(
            valid_from=ceiling.valid_from,
            unit_price_ex_gst=ceiling.unit_price_ex_gst,
            notification_ref=ceiling.notification_ref,
            notified_on=ceiling.notified_on,
            derived_from_note=ceiling.derived_from_note,
        )
        action = plan_scd2_transition(current_rec, update)
        if action.close_previous_valid_to is not None and current_row is not None:
            current_row.valid_to = action.close_previous_valid_to
            await session.flush()
        if action.insert_new is not None:
            new_row = CeilingPriceRow(
                formulation_id=fid,
                unit_price_ex_gst=action.insert_new.unit_price_ex_gst,
                unit=unit_val,
                notification_ref=action.insert_new.notification_ref,
                notified_on=action.insert_new.notified_on,
                valid_from=action.insert_new.valid_from,
                valid_to=None,
                derived_from_note=action.insert_new.derived_from_note,
                raw_artifact_id=artifact_id,
            )
            session.add(new_row)
            active_by_pair[(fid, unit_val)] = new_row
            written += 1

    # 4. Record unread rows in match_review_queue (idempotent per artifact + row_ref).
    if batch.queued:
        existing_refs = set(
            (
                await session.scalars(
                    select(MatchReviewQueueRow.row_ref).where(
                        MatchReviewQueueRow.raw_artifact_id == artifact_id
                    )
                )
            ).all()
        )
        for item in batch.queued:
            if item.row_ref in existing_refs:
                continue
            session.add(
                MatchReviewQueueRow(
                    source_id=source_id,
                    raw_artifact_id=artifact_id,
                    notification_ref=batch.notification_ref,
                    row_ref=item.row_ref,
                    raw_text=item.raw_text,
                    raw_fields_json=item.raw_fields,
                    reason=item.reason,
                    status="pending",
                    created_at=created_at,
                )
            )

    await session.flush()
    return written
