"""Jan Aushadhi Kendra directory bronze → silver → geo gates → gold ingestion (SPEC §8)."""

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

from dawacheck.db.models import IngestRun, MatchReviewQueueRow, RawArtifact, StoreRow
from dawacheck.domain.geo import (
    GeocodeSource,
    build_store_search_text,
    is_in_india,
    parse_coordinates,
    validate_pincode,
)
from dawacheck.domain.results import NotRecognised
from dawacheck.ingest.bronze import RawStore, sha256_hex
from dawacheck.ingest.gates import GateReport, GateResult, QueuedRow
from dawacheck.ingest.promote import SourceSpec
from dawacheck.ingest.stores.pincodes import (
    MAX_DELTA_FRACTION,
    MIN_VALID_RATIO,
    StoreIngestOutcome,
    StoreSchemaError,
    _ensure_source,
    _read_csv_with_url,
)

REQUIRED_KENDRA_COLUMNS = frozenset(
    {"kendra_code", "name", "address", "district", "state", "pincode", "source_ref"}
)

KENDRA_SOURCE = SourceSpec(
    slug="jan_aushadhi_kendras",
    name="Jan Aushadhi Kendra Directory",
    homepage_url="https://janaushadhi.gov.in/",
    licence_note=(
        "Operator-supplied permitted CSV; live PMBI ingestion and hyperlinks await gate G1."
    ),
)


@dataclass(frozen=True, slots=True)
class SilverKendra:
    row_number: int
    kendra_code: str
    name: str
    address: str
    city: str | None
    district: str
    state: str
    pincode: str
    phone: str | None
    lat: Decimal | None
    lng: Decimal | None
    geocode_confidence: Decimal
    geocode_source: GeocodeSource
    search_text: str
    source_ref: str


@dataclass(frozen=True, slots=True)
class KendraSilverBatch:
    series: str
    notification_ref: str
    rows_in: int
    valid: tuple[SilverKendra, ...]
    queued: tuple[QueuedRow, ...]


def parse_kendras_csv(
    raw_bytes: bytes, *, series: str = "kendra_directory", ref: str = "manual-csv"
) -> KendraSilverBatch:
    """Parse Kendra rows; rows with invalid pincodes or out-of-India coordinates are queued."""
    if not raw_bytes.strip():
        raise StoreSchemaError("Kendra CSV is empty")
    text = raw_bytes.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise StoreSchemaError("Kendra CSV has no header row")
    present = {name.strip() for name in reader.fieldnames if name}
    missing = sorted(REQUIRED_KENDRA_COLUMNS - present)
    if missing:
        raise StoreSchemaError(f"Kendra CSV missing required columns: {', '.join(missing)}")

    valid: list[SilverKendra] = []
    queued: list[QueuedRow] = []
    rows_in = 0

    for row_num, raw_row in enumerate(reader, start=2):
        cleaned = {k.strip(): (v or "").strip() for k, v in raw_row.items() if k is not None}
        if not any(cleaned.values()):
            continue
        rows_in += 1
        row_ref = f"row:{row_num}"
        raw_text = " | ".join(f"{k}={v}" for k, v in cleaned.items())

        code = cleaned["kendra_code"]
        name = cleaned["name"]
        address = cleaned["address"]
        district = cleaned["district"]
        state = cleaned["state"]
        source_ref = cleaned["source_ref"]
        if not all((code, name, address, district, state, source_ref)):
            queued.append(
                QueuedRow(
                    row_ref=row_ref,
                    raw_text=raw_text,
                    raw_fields=cleaned,
                    reason="missing required store fields",
                )
            )
            continue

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

        lat_str = cleaned.get("lat", "")
        lng_str = cleaned.get("lng", "")
        lat_val: Decimal | None = None
        lng_val: Decimal | None = None
        geo_conf = Decimal("0.000")
        geo_src = GeocodeSource.UNGEOCODED

        if lat_str or lng_str:
            if not (lat_str and lng_str):
                queued.append(
                    QueuedRow(
                        row_ref=row_ref,
                        raw_text=raw_text,
                        raw_fields=cleaned,
                        reason="incomplete coordinate pair (only one of lat/lng provided)",
                    )
                )
                continue
            coords = parse_coordinates(lat_str, lng_str)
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
            lat_val = coords.lat
            lng_val = coords.lng
            geo_conf = Decimal("1.000")
            geo_src = GeocodeSource.SOURCE_PROVIDED

        city = cleaned.get("city") or None
        phone = cleaned.get("phone") or None
        valid.append(
            SilverKendra(
                row_number=row_num,
                kendra_code=code,
                name=name,
                address=address,
                city=city,
                district=district,
                state=state,
                pincode=pin,
                phone=phone,
                lat=lat_val,
                lng=lng_val,
                geocode_confidence=geo_conf,
                geocode_source=geo_src,
                search_text=build_store_search_text(
                    name=name,
                    address=address,
                    city=city,
                    district=district,
                    state=state,
                    pincode=pin,
                ),
                source_ref=source_ref,
            )
        )

    return KendraSilverBatch(
        series=series,
        notification_ref=ref,
        rows_in=rows_in,
        valid=tuple(valid),
        queued=tuple(queued),
    )


def evaluate_kendra_gates(
    batch: KendraSilverBatch,
    *,
    previous_rows_out: int | None = None,
    accept_delta: bool = False,
) -> GateReport:
    """Run all store quality & India bounding-box gates before gold promotion."""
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

    seen_codes: set[str] = set()
    dupes: list[str] = []
    for item in batch.valid:
        if item.kendra_code in seen_codes:
            dupes.append(item.kendra_code)
        seen_codes.add(item.kendra_code)
    results.append(
        GateResult(
            gate="no_duplicate_kendra_codes",
            passed=not dupes,
            detail="no duplicates" if not dupes else f"duplicate codes: {sorted(set(dupes))}",
        )
    )

    bad_coords = [
        item.kendra_code
        for item in batch.valid
        if item.lat is not None and item.lng is not None and not is_in_india(item.lat, item.lng)
    ]
    results.append(
        GateResult(
            gate="all_coords_in_india",
            passed=not bad_coords,
            detail="all geocoded stores inside India bbox"
            if not bad_coords
            else f"outside India bbox: {bad_coords[:5]}",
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


async def ingest_kendras_csv(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    csv_path: Path,
    bronze_store: RawStore,
    source_spec: SourceSpec = KENDRA_SOURCE,
    series: str = "kendra_directory",
    accept_delta: bool = False,
) -> StoreIngestOutcome:
    """Bronze → silver → geo gates → atomic gold promotion for a Kendra directory CSV."""
    started = datetime.now(UTC)
    raw_bytes, file_url = await asyncio.to_thread(_read_csv_with_url, csv_path)
    digest = sha256_hex(raw_bytes)
    bronze_store.put(raw_bytes)
    ref = csv_path.name[:64]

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
        previous_rows_out = await session.scalar(
            select(func.count(StoreRow.id)).where(StoreRow.is_active.is_(True))
        )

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
        batch = parse_kendras_csv(raw_bytes, series=series, ref=ref)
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
    report = evaluate_kendra_gates(batch, previous_rows_out=prev_count, accept_delta=accept_delta)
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

    finished = datetime.now(UTC)
    async with session_factory() as session, session.begin():
        for item in batch.valid:
            stmt = pg_insert(StoreRow).values(
                kendra_code=item.kendra_code,
                name=item.name,
                address=item.address,
                city=item.city,
                district=item.district,
                state=item.state,
                pincode=item.pincode,
                phone=item.phone,
                lat=item.lat,
                lng=item.lng,
                geocode_confidence=item.geocode_confidence,
                geocode_source=item.geocode_source.value,
                is_active=True,
                last_seen_at=finished,
                search_text=item.search_text,
                source_ref=item.source_ref,
                raw_artifact_id=artifact_id,
            )
            # If the incoming source lacks coordinates, preserve any existing offline geocode.
            update_cols: dict[str, object] = {
                "name": stmt.excluded.name,
                "address": stmt.excluded.address,
                "city": stmt.excluded.city,
                "district": stmt.excluded.district,
                "state": stmt.excluded.state,
                "pincode": stmt.excluded.pincode,
                "phone": stmt.excluded.phone,
                "is_active": True,
                "last_seen_at": stmt.excluded.last_seen_at,
                "search_text": stmt.excluded.search_text,
                "source_ref": stmt.excluded.source_ref,
                "raw_artifact_id": stmt.excluded.raw_artifact_id,
            }
            if item.lat is not None and item.lng is not None:
                update_cols["lat"] = stmt.excluded.lat
                update_cols["lng"] = stmt.excluded.lng
                update_cols["geocode_confidence"] = stmt.excluded.geocode_confidence
                update_cols["geocode_source"] = stmt.excluded.geocode_source

            stmt = stmt.on_conflict_do_update(
                index_elements=[StoreRow.kendra_code],
                set_=update_cols,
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
