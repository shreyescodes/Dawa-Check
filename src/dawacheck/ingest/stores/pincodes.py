"""Pincode directory bronze → silver → quality gates → gold ingestion (SPEC §4.3 & §8)."""

from __future__ import annotations

import asyncio
import csv
import io
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dawacheck.db.models import IngestRun, MatchReviewQueueRow, PincodeRow, RawArtifact, Source
from dawacheck.domain.geo import (
    build_pincode_search_text,
    is_in_india,
    parse_coordinates,
    validate_pincode,
)
from dawacheck.domain.results import NotRecognised
from dawacheck.ingest.bronze import RawStore, sha256_hex
from dawacheck.ingest.gates import GateReport, GateResult, QueuedRow
from dawacheck.ingest.promote import SourceSpec

REQUIRED_PINCODE_COLUMNS = frozenset({"pincode", "lat", "lng", "district", "state", "source_ref"})
MIN_VALID_RATIO = Decimal("0.80")
MAX_DELTA_FRACTION = Decimal("0.10")

PINCODE_SOURCE = SourceSpec(
    slug="pincodes",
    name="India Pincode Directory",
    homepage_url="https://data.gov.in/",
    licence_note="Operator-supplied permitted CSV; live data.gov.in fetch awaits gate G4.",
)


class StoreSchemaError(ValueError):
    """Input CSV does not match the expected pincode/store schema contract."""


@dataclass(frozen=True, slots=True)
class SilverPincode:
    row_number: int
    pincode: str
    lat: Decimal
    lng: Decimal
    city: str | None
    district: str
    state: str
    search_text: str
    source_ref: str


@dataclass(frozen=True, slots=True)
class PincodeSilverBatch:
    series: str
    notification_ref: str
    rows_in: int
    valid: tuple[SilverPincode, ...]
    queued: tuple[QueuedRow, ...]


@dataclass(frozen=True, slots=True)
class StoreIngestOutcome:
    status: str  # "promoted" | "no_op" | "failed"
    series: str
    artifact_sha256: str
    rows_in: int
    rows_out: int
    rows_queued: int
    gate_report: GateReport | None = None
    error_message: str | None = None


def parse_pincodes_csv(
    raw_bytes: bytes, *, series: str = "india_pincodes", ref: str = "manual-csv"
) -> PincodeSilverBatch:
    """Parse a pincode CSV into valid rows and queued anomalies; never silently drops a row."""
    if not raw_bytes.strip():
        raise StoreSchemaError("pincode CSV is empty")
    text = raw_bytes.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise StoreSchemaError("pincode CSV has no header row")
    present = {name.strip() for name in reader.fieldnames if name}
    missing = sorted(REQUIRED_PINCODE_COLUMNS - present)
    if missing:
        raise StoreSchemaError(f"pincode CSV missing required columns: {', '.join(missing)}")

    valid: list[SilverPincode] = []
    queued: list[QueuedRow] = []
    rows_in = 0

    for row_num, raw_row in enumerate(reader, start=2):
        cleaned = {k.strip(): (v or "").strip() for k, v in raw_row.items() if k is not None}
        if not any(cleaned.values()):
            continue
        rows_in += 1
        row_ref = f"row:{row_num}"
        raw_text = " | ".join(f"{k}={v}" for k, v in cleaned.items())

        pin = validate_pincode(cleaned["pincode"])
        if isinstance(pin, NotRecognised):
            queued.append(
                QueuedRow(
                    row_ref=row_ref,
                    raw_text=raw_text,
                    raw_fields=cleaned,
                    reason=f"pincode: {pin.reason}",
                )
            )
            continue

        coords = parse_coordinates(cleaned["lat"], cleaned["lng"])
        if isinstance(coords, NotRecognised):
            queued.append(
                QueuedRow(
                    row_ref=row_ref,
                    raw_text=raw_text,
                    raw_fields=cleaned,
                    reason=f"coordinates: {coords.reason}",
                )
            )
            continue

        district = cleaned["district"]
        state = cleaned["state"]
        source_ref = cleaned["source_ref"]
        if not district or not state or not source_ref:
            queued.append(
                QueuedRow(
                    row_ref=row_ref,
                    raw_text=raw_text,
                    raw_fields=cleaned,
                    reason="missing required district, state or source_ref",
                )
            )
            continue

        city = cleaned.get("city") or None
        valid.append(
            SilverPincode(
                row_number=row_num,
                pincode=pin,
                lat=coords.lat,
                lng=coords.lng,
                city=city,
                district=district,
                state=state,
                search_text=build_pincode_search_text(
                    pincode=pin, city=city, district=district, state=state
                ),
                source_ref=source_ref,
            )
        )

    return PincodeSilverBatch(
        series=series,
        notification_ref=ref,
        rows_in=rows_in,
        valid=tuple(valid),
        queued=tuple(queued),
    )


def evaluate_pincode_gates(
    batch: PincodeSilverBatch,
    *,
    previous_rows_out: int | None = None,
    accept_delta: bool = False,
) -> GateReport:
    """Run all geo and data-quality gates before promoting pincodes to gold."""
    results: list[GateResult] = []

    results.append(
        GateResult(
            gate="non_empty_input",
            passed=batch.rows_in > 0 and len(batch.valid) > 0,
            detail=f"rows_in={batch.rows_in}, valid={len(batch.valid)}",
        )
    )
    accounted = len(batch.valid) + len(batch.queued)
    results.append(
        GateResult(
            gate="accounting_complete",
            passed=accounted == batch.rows_in,
            detail=f"valid({len(batch.valid)}) + queued({len(batch.queued)}) == {batch.rows_in}",
        )
    )

    seen_pins: set[str] = set()
    dupes: list[str] = []
    for item in batch.valid:
        if item.pincode in seen_pins:
            dupes.append(item.pincode)
        seen_pins.add(item.pincode)
    results.append(
        GateResult(
            gate="no_duplicate_pincodes",
            passed=not dupes,
            detail="no duplicates" if not dupes else f"duplicate pincodes: {sorted(set(dupes))}",
        )
    )

    outside = [item.pincode for item in batch.valid if not is_in_india(item.lat, item.lng)]
    results.append(
        GateResult(
            gate="all_coords_in_india",
            passed=not outside,
            detail="all coordinates inside India bbox"
            if not outside
            else f"outside India bbox: {outside[:5]}",
        )
    )

    ratio = Decimal(len(batch.valid)) / Decimal(batch.rows_in) if batch.rows_in else Decimal("0")
    results.append(
        GateResult(
            gate="min_valid_ratio",
            passed=ratio >= MIN_VALID_RATIO,
            detail=f"valid_ratio={ratio:.3f} (min {MIN_VALID_RATIO})",
        )
    )

    if previous_rows_out is not None and previous_rows_out > 0:
        delta = abs(len(batch.valid) - previous_rows_out) / Decimal(previous_rows_out)
        delta_ok = accept_delta or delta <= MAX_DELTA_FRACTION
        results.append(
            GateResult(
                gate="row_count_delta",
                passed=delta_ok,
                detail=f"prev={previous_rows_out}, curr={len(batch.valid)}, delta={delta:.3f}",
            )
        )

    return GateReport(results=tuple(results))


async def _ensure_source(session: AsyncSession, spec: SourceSpec, now: datetime) -> Source:
    existing = await session.scalar(select(Source).where(Source.slug == spec.slug))
    if existing is not None:
        return existing
    src = Source(
        slug=spec.slug,
        name=spec.name,
        homepage_url=spec.homepage_url,
        licence_note=spec.licence_note,
        created_at=now,
    )
    session.add(src)
    await session.flush()
    return src


def _read_csv_with_url(csv_path: Path) -> tuple[bytes, str]:
    return csv_path.read_bytes(), f"file://{csv_path.resolve()}"


async def ingest_pincodes_csv(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    csv_path: Path,
    bronze_store: RawStore,
    source_spec: SourceSpec = PINCODE_SOURCE,
    series: str = "india_pincodes",
    accept_delta: bool = False,
) -> StoreIngestOutcome:
    """Bronze → silver → gates → atomic gold promotion for a pincode CSV."""
    started = datetime.now(UTC)
    raw_bytes, file_url = await asyncio.to_thread(_read_csv_with_url, csv_path)
    digest = sha256_hex(raw_bytes)
    bronze_store.put(raw_bytes)
    ref = csv_path.name[:64]

    # 1. Commit bronze artifact independently so audit trail survives gate failures.
    async with session_factory() as session, session.begin():
        src = await _ensure_source(session, source_spec, started)
        artifact = await session.scalar(
            select(RawArtifact).where(RawArtifact.source_id == src.id, RawArtifact.sha256 == digest)
        )
        if artifact is None:
            artifact = RawArtifact(
                source_id=src.id,
                series=series,
                notification_ref=ref,
                url=file_url,
                sha256=digest,
                size_bytes=len(raw_bytes),
                retrieved_at=started,
                http_content_type="text/csv",
            )
            session.add(artifact)
            await session.flush()
        source_id = src.id
        artifact_id = artifact.id

        prior_same = await session.scalar(
            select(IngestRun.id).where(
                IngestRun.source_id == source_id,
                IngestRun.raw_artifact_id == artifact_id,
                IngestRun.series == series,
                IngestRun.status == "promoted",
            )
        )
        previous_rows_out = await session.scalar(select(func.count(PincodeRow.pincode)))

    if prior_same is not None:
        finished = datetime.now(UTC)
        async with session_factory() as session, session.begin():
            session.add(
                IngestRun(
                    source_id=source_id,
                    raw_artifact_id=artifact_id,
                    series=series,
                    notification_ref=ref,
                    status="no_op",
                    started_at=started,
                    finished_at=finished,
                    rows_in=0,
                    rows_out=0,
                    rows_queued=0,
                    rows_derived=0,
                    gate_results_json=[],
                    error_message="artifact sha256 already promoted",
                )
            )
        return StoreIngestOutcome(
            status="no_op",
            series=series,
            artifact_sha256=digest,
            rows_in=0,
            rows_out=0,
            rows_queued=0,
        )

    try:
        batch = parse_pincodes_csv(raw_bytes, series=series, ref=ref)
    except StoreSchemaError as error:
        finished = datetime.now(UTC)
        async with session_factory() as session, session.begin():
            session.add(
                IngestRun(
                    source_id=source_id,
                    raw_artifact_id=artifact_id,
                    series=series,
                    notification_ref=ref,
                    status="failed",
                    started_at=started,
                    finished_at=finished,
                    rows_in=0,
                    rows_out=0,
                    rows_queued=0,
                    rows_derived=0,
                    gate_results_json=[],
                    error_message=f"schema contract failed: {error}",
                )
            )
        return StoreIngestOutcome(
            status="failed",
            series=series,
            artifact_sha256=digest,
            rows_in=0,
            rows_out=0,
            rows_queued=0,
            error_message=f"schema contract failed: {error}",
        )

    prev_count = int(previous_rows_out) if previous_rows_out else None
    report = evaluate_pincode_gates(batch, previous_rows_out=prev_count, accept_delta=accept_delta)
    if not report.passed:
        finished = datetime.now(UTC)
        msg = "quality gates failed: " + "; ".join(f"{f.gate}: {f.detail}" for f in report.failures)
        async with session_factory() as session, session.begin():
            session.add(
                IngestRun(
                    source_id=source_id,
                    raw_artifact_id=artifact_id,
                    series=series,
                    notification_ref=ref,
                    status="failed",
                    started_at=started,
                    finished_at=finished,
                    rows_in=batch.rows_in,
                    rows_out=0,
                    rows_queued=len(batch.queued),
                    rows_derived=0,
                    gate_results_json=[r.to_dict() for r in report.results],
                    error_message=msg,
                )
            )
        return StoreIngestOutcome(
            status="failed",
            series=series,
            artifact_sha256=digest,
            rows_in=batch.rows_in,
            rows_out=0,
            rows_queued=len(batch.queued),
            gate_report=report,
            error_message=msg,
        )

    # 2. Single atomic transaction for gold pincode upserts + review queue + promoted run.
    finished = datetime.now(UTC)
    async with session_factory() as session, session.begin():
        for item in batch.valid:
            stmt = pg_insert(PincodeRow).values(
                pincode=item.pincode,
                lat=item.lat,
                lng=item.lng,
                city=item.city,
                district=item.district,
                state=item.state,
                search_text=item.search_text,
                source_ref=item.source_ref,
                raw_artifact_id=artifact_id,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=[PincodeRow.pincode],
                set_={
                    "lat": stmt.excluded.lat,
                    "lng": stmt.excluded.lng,
                    "city": stmt.excluded.city,
                    "district": stmt.excluded.district,
                    "state": stmt.excluded.state,
                    "search_text": stmt.excluded.search_text,
                    "source_ref": stmt.excluded.source_ref,
                    "raw_artifact_id": stmt.excluded.raw_artifact_id,
                },
            )
            await session.execute(stmt)

        for qrow in batch.queued:
            qstmt = (
                pg_insert(MatchReviewQueueRow)
                .values(
                    source_id=source_id,
                    raw_artifact_id=artifact_id,
                    notification_ref=ref,
                    row_ref=qrow.row_ref,
                    raw_text=qrow.raw_text,
                    raw_fields_json=qrow.raw_fields,
                    reason=qrow.reason,
                    status="pending",
                    created_at=finished,
                )
                .on_conflict_do_nothing(constraint="uq_review_queue_artifact_row")
            )
            await session.execute(qstmt)

        session.add(
            IngestRun(
                source_id=source_id,
                raw_artifact_id=artifact_id,
                series=series,
                notification_ref=ref,
                status="promoted",
                started_at=started,
                finished_at=finished,
                rows_in=batch.rows_in,
                rows_out=len(batch.valid),
                rows_queued=len(batch.queued),
                rows_derived=0,
                gate_results_json=[r.to_dict() for r in report.results],
            )
        )

    return StoreIngestOutcome(
        status="promoted",
        series=series,
        artifact_sha256=digest,
        rows_in=batch.rows_in,
        rows_out=len(batch.valid),
        rows_queued=len(batch.queued),
        gate_report=report,
    )
