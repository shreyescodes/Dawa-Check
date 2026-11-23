"""Freshness summary per data source and series.

Used by `dawacheck pipeline status` now and `/v1/meta/freshness` in Phase 4.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dawacheck.db.models import (
    CeilingPriceRow,
    FormulationRow,
    IngestRun,
    MatchReviewQueueRow,
    RawArtifact,
    Source,
)


@dataclass(frozen=True, slots=True)
class SeriesFreshness:
    source_slug: str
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
class FreshnessSummary:
    series: tuple[SeriesFreshness, ...]
    active_ceiling_prices: int
    total_formulations: int
    pending_review_items: int


async def read_freshness(
    session_factory: async_sessionmaker[AsyncSession],
) -> FreshnessSummary:
    """Return current freshness metrics across every ingested source and series."""
    async with session_factory() as session:
        runs = (
            await session.execute(
                select(IngestRun, Source.slug, RawArtifact.sha256)
                .join(Source, Source.id == IngestRun.source_id)
                .outerjoin(RawArtifact, RawArtifact.id == IngestRun.raw_artifact_id)
                .order_by(IngestRun.finished_at.desc(), IngestRun.id.desc())
            )
        ).all()

        latest_run: dict[tuple[str, str], tuple[IngestRun, str | None]] = {}
        latest_promoted: dict[tuple[str, str], tuple[IngestRun, str | None]] = {}
        for run, slug, sha in runs:
            key = (slug, run.series)
            latest_run.setdefault(key, (run, sha))
            if run.status == "promoted":
                latest_promoted.setdefault(key, (run, sha))

        series_items: list[SeriesFreshness] = []
        for (slug, series), (last, _last_sha) in sorted(latest_run.items()):
            promoted_pair = latest_promoted.get((slug, series))
            promoted = promoted_pair[0] if promoted_pair else None
            promoted_sha = promoted_pair[1] if promoted_pair else None
            series_items.append(
                SeriesFreshness(
                    source_slug=slug,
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

        active_ceilings = (
            await session.scalar(
                select(func.count(CeilingPriceRow.id)).where(CeilingPriceRow.valid_to.is_(None))
            )
            or 0
        )
        total_formulations = await session.scalar(select(func.count(FormulationRow.id))) or 0
        pending_review = (
            await session.scalar(
                select(func.count(MatchReviewQueueRow.id)).where(
                    MatchReviewQueueRow.status == "pending"
                )
            )
            or 0
        )

    return FreshnessSummary(
        series=tuple(series_items),
        active_ceiling_prices=int(active_ceilings),
        total_formulations=int(total_formulations),
        pending_review_items=int(pending_review),
    )
