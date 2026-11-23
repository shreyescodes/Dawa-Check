"""End-to-end NPPA ceiling-price pipeline: manifest -> bronze -> silver -> gates -> gold."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dawacheck.core.config import Settings
from dawacheck.core.logging import get_logger
from dawacheck.db.engine import create_engine
from dawacheck.ingest.bronze import FileRawStore, RawStore
from dawacheck.ingest.curation import CurationBundle, load_curation
from dawacheck.ingest.http import Fetcher, FetchError, FetchStatus
from dawacheck.ingest.manifest import ManifestEntry, load_nppa_manifest
from dawacheck.ingest.nppa.extract import SchemaContractError, extract_nppa_pdf
from dawacheck.ingest.nppa.silver import build_silver_batch
from dawacheck.ingest.promote import (
    NPPA_SOURCE,
    ArtifactSpec,
    PromotionOutcome,
    last_artifact_headers,
    promote_silver_batch,
    record_bronze,
    record_run,
)


async def run_nppa_pipeline(
    settings: Settings,
    *,
    manifest_path: Path,
    curation_dir: Path,
    bronze_dir: Path,
    repo_root: Path,
    offline: bool = False,
    accept_delta: bool = False,
    fetcher: Fetcher | None = None,
    raw_store: RawStore | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> tuple[PromotionOutcome, ...]:
    """Run the NPPA pipeline for every entry in `manifest_path`, in chronological order."""
    entries = load_nppa_manifest(manifest_path)
    curation = load_curation(curation_dir)
    store = raw_store or FileRawStore(bronze_dir)
    own_fetcher = fetcher is None and not offline
    http_fetcher = fetcher if fetcher is not None else (None if offline else Fetcher())

    engine = create_engine(settings)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    log = get_logger(__name__)
    outcomes: list[PromotionOutcome] = []
    curation_synced = False
    try:
        for entry in entries:
            outcome = await _run_one_entry(
                session_factory=session_factory,
                entry=entry,
                curation=curation,
                sync_curation=not curation_synced,
                store=store,
                repo_root=repo_root,
                offline=offline,
                accept_delta=accept_delta,
                fetcher=http_fetcher,
                now=now,
            )
            if outcome.status == "promoted":
                curation_synced = True
            outcomes.append(outcome)
            log.info(
                "pipeline.nppa.entry",
                series=outcome.series,
                notification_ref=outcome.notification_ref,
                status=outcome.status,
                rows_in=outcome.rows_in,
                rows_out=outcome.rows_out,
                rows_queued=outcome.rows_queued,
                rows_derived=outcome.rows_derived,
                error=outcome.error_message,
            )
    finally:
        if own_fetcher and http_fetcher is not None:
            http_fetcher.close()
        await engine.dispose()
    return tuple(outcomes)


async def _run_one_entry(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    entry: ManifestEntry,
    curation: CurationBundle,
    sync_curation: bool,
    store: RawStore,
    repo_root: Path,
    offline: bool,
    accept_delta: bool,
    fetcher: Fetcher | None,
    now: Callable[[], datetime],
) -> PromotionOutcome:
    started_at = now()
    pdf_bytes, retrieved_at, etag, last_modified, content_type, early_outcome = await _acquire_pdf(
        session_factory=session_factory,
        entry=entry,
        repo_root=repo_root,
        offline=offline,
        fetcher=fetcher,
        started_at=started_at,
        now=now,
    )
    if early_outcome is not None:
        return early_outcome
    if pdf_bytes is None:
        raise RuntimeError("unreachable: acquired PDF bytes missing")

    sha256 = store.put(pdf_bytes)
    artifact = ArtifactSpec(
        series=entry.series,
        notification_ref=entry.notification_ref,
        url=entry.url,
        sha256=sha256,
        size_bytes=len(pdf_bytes),
        retrieved_at=retrieved_at,
        http_etag=etag,
        http_last_modified=last_modified,
        http_content_type=content_type,
    )

    try:
        raw_rows = extract_nppa_pdf(pdf_bytes, expected_so_ref=entry.notification_ref)
        batch = build_silver_batch(raw_rows, entry, curation.ratio_rules)
    except SchemaContractError as error:
        _source_id, artifact_id = await record_bronze(
            session_factory, NPPA_SOURCE, artifact, now=now
        )
        return await record_run(
            session_factory,
            NPPA_SOURCE,
            status="failed",
            raw_artifact_id=artifact_id,
            series=entry.series,
            notification_ref=entry.notification_ref,
            started_at=started_at,
            finished_at=now(),
            error_message=f"schema contract failed: {error}",
        )

    return await promote_silver_batch(
        session_factory,
        NPPA_SOURCE,
        artifact,
        batch,
        expected_rows=entry.expected_rows,
        accept_delta=accept_delta,
        curation_bundle=curation if sync_curation else None,
        now=now,
    )


async def _acquire_pdf(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    entry: ManifestEntry,
    repo_root: Path,
    offline: bool,
    fetcher: Fetcher | None,
    started_at: datetime,
    now: Callable[[], datetime],
) -> tuple[
    bytes | None,
    datetime,
    str | None,
    str | None,
    str | None,
    PromotionOutcome | None,
]:
    if offline:
        if entry.fixture_path is None:
            outcome = await record_run(
                session_factory,
                NPPA_SOURCE,
                status="failed",
                raw_artifact_id=None,
                series=entry.series,
                notification_ref=entry.notification_ref,
                started_at=started_at,
                finished_at=now(),
                error_message="offline run requested but manifest entry has no fixture_path",
            )
            return None, now(), None, None, None, outcome
        fixture = repo_root / entry.fixture_path
        if not fixture.is_file():
            outcome = await record_run(
                session_factory,
                NPPA_SOURCE,
                status="failed",
                raw_artifact_id=None,
                series=entry.series,
                notification_ref=entry.notification_ref,
                started_at=started_at,
                finished_at=now(),
                error_message=f"fixture file not found: {entry.fixture_path}",
            )
            return None, now(), None, None, None, outcome
        return fixture.read_bytes(), now(), None, None, "application/pdf", None

    if fetcher is None:
        raise RuntimeError("online pipeline run requires a Fetcher")
    prev_etag, prev_last_modified = await last_artifact_headers(
        session_factory, NPPA_SOURCE.slug, entry.url
    )
    try:
        result = fetcher.fetch(entry.url, etag=prev_etag, last_modified=prev_last_modified)
    except FetchError as error:
        outcome = await record_run(
            session_factory,
            NPPA_SOURCE,
            status="failed",
            raw_artifact_id=None,
            series=entry.series,
            notification_ref=entry.notification_ref,
            started_at=started_at,
            finished_at=now(),
            error_message=f"fetch failed: {error}",
        )
        return None, now(), None, None, None, outcome

    if result.status is FetchStatus.NOT_MODIFIED:
        outcome = await record_run(
            session_factory,
            NPPA_SOURCE,
            status="no_op",
            raw_artifact_id=None,
            series=entry.series,
            notification_ref=entry.notification_ref,
            started_at=started_at,
            finished_at=now(),
            error_message="HTTP 304 Not Modified",
        )
        return None, result.retrieved_at, result.etag, result.last_modified, None, outcome

    return (
        result.content,
        result.retrieved_at,
        result.etag,
        result.last_modified,
        result.content_type,
        None,
    )
