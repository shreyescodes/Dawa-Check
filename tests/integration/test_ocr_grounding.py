"""Integration tests for Phase 6 prescription OCR grounding against real PostgreSQL 16."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker

from dawacheck.api.app import create_app
from dawacheck.core.config import Settings
from dawacheck.core.logging import configure_logging
from dawacheck.db import migrate
from dawacheck.db.engine import create_engine
from dawacheck.ingest.nppa.pipeline import run_nppa_pipeline
from dawacheck.ocr.grounding import PrescriptionGrounder
from dawacheck.ocr.schemas import (
    ExtractedLine,
    ExtractedMedicine,
    ExtractionOutput,
    VisionResult,
    VisionUsage,
)
from dawacheck.services.search import PostgresSearchProvider

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "data/sources/nppa.csv"
CURATION = REPO / "data/curation"

_WRITE_PREFIXES = ("INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "TRUNCATE")


def _jpeg_with_exif() -> bytes:
    img = Image.new("RGB", (900, 600), (255, 255, 255))
    exif = Image.Exif()
    exif[0x010E] = "EXIF_SECRET_PATIENT_GPS_12.9716"
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=85, exif=exif.tobytes())
    return buf.getvalue()


class _StubExtractor:
    def __init__(self, lines: list[ExtractedLine]) -> None:
        self._lines = lines
        self.received_bytes: list[bytes] = []

    async def extract(
        self,
        image_bytes: bytes,
        *,
        media_type: str = "image/jpeg",
        prompt_version: str = "ocr_v1",
    ) -> VisionResult:
        self.received_bytes.append(image_bytes)
        return VisionResult(
            extraction=ExtractionOutput(is_prescription=True, lines=self._lines),
            stop_reason="end_turn",
            refused=False,
            model="integration-stub-vision",
            prompt_version=prompt_version,
            latency_ms=12,
            usage=VisionUsage(input_tokens=1800, output_tokens=220, cost_usd=Decimal("0.005800")),
        )


def _ensure_nppa_loaded(db_settings: Settings, bronze_dir: Path) -> None:
    migrate.upgrade(db_settings, "head")
    asyncio.run(
        run_nppa_pipeline(
            db_settings,
            manifest_path=MANIFEST,
            curation_dir=CURATION,
            bronze_dir=bronze_dir,
            repo_root=REPO,
            offline=True,
            accept_delta=True,
        )
    )


def test_grounder_matches_real_nppa_formulations_and_abstains_on_illegible(
    db_settings: Settings, tmp_path: Path
) -> None:
    _ensure_nppa_loaded(db_settings, tmp_path / "bronze")

    async def _run() -> None:
        engine = create_engine(db_settings)
        try:
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            grounder = PrescriptionGrounder(PostgresSearchProvider(session_factory))

            metformin = await grounder.ground_line(
                ExtractedLine(
                    raw_text="Tab Metformin 500mg BD",
                    extracted=ExtractedMedicine(
                        name="Tab Metformin", strength="500mg", form="tablet"
                    ),
                    confidence=Decimal("0.940"),
                    legibility="clear",
                )
            )
            assert metformin.requires_confirmation is True
            assert len(metformin.candidates) >= 1
            assert "metformin" in metformin.candidates[0].formulation_key
            assert "500mg" in metformin.candidates[0].formulation_key
            assert metformin.candidates[0].ceiling_unit_price_ex_gst is not None

            # Misspelt Indian transcription still resolves to Paracetamol 500mg.
            paracetmol = await grounder.ground_line(
                ExtractedLine(
                    raw_text="Tab Paracetmol 500mg SOS",
                    extracted=ExtractedMedicine(name="Paracetmol", strength="500mg", form="tablet"),
                    confidence=Decimal("0.910"),
                    legibility="clear",
                )
            )
            assert len(paracetmol.candidates) >= 1
            assert "paracetamol" in paracetmol.candidates[0].formulation_key
            assert "500mg" in paracetmol.candidates[0].formulation_key

            # Partially illegible line returns candidates for user review but strictly abstains.
            illegible = await grounder.ground_line(
                ExtractedLine(
                    raw_text="Tab Metformin [illegible]",
                    extracted=ExtractedMedicine(name="Metformin", strength=None, form="tablet"),
                    confidence=Decimal("0.880"),
                    legibility="partially_illegible",
                )
            )
            assert len(illegible.candidates) >= 1
            assert illegible.abstained is True
            assert illegible.suggested_candidate_index is None
            assert illegible.abstention_reason == "illegible_line"
        finally:
            await engine.dispose()

    asyncio.run(_run())


def test_prescriptions_parse_e2e_zero_db_writes_exif_stripped_and_zero_phi_logged(
    db_settings: Settings, tmp_path: Path
) -> None:
    _ensure_nppa_loaded(db_settings, tmp_path / "bronze")

    stream = StringIO()
    configure_logging(db_settings, stream=stream)

    stub = _StubExtractor(
        lines=[
            ExtractedLine(
                raw_text="Tab Amlodipine 5mg OD SentinelText123",
                extracted=ExtractedMedicine(
                    name="Amlodipine", strength="5mg", form="tablet", frequency="OD"
                ),
                confidence=Decimal("0.950"),
                legibility="clear",
            ),
            ExtractedLine(
                raw_text="Tab Atorvastatin 10mg HS",
                extracted=ExtractedMedicine(
                    name="Atorvastatin", strength="10mg", form="tablet", frequency="HS"
                ),
                confidence=Decimal("0.930"),
                legibility="clear",
            ),
        ]
    )

    app = create_app(db_settings, vision_extractor=stub)
    executed_sql: list[str] = []

    with TestClient(app, raise_server_exceptions=False) as client:

        def _capture_sql(
            conn: object,
            cursor: object,
            statement: str,
            parameters: object,
            context: object,
            executemany: bool,
        ) -> None:
            executed_sql.append(statement.strip())

        event.listen(app.state.engine.sync_engine, "before_cursor_execute", _capture_sql)
        try:
            resp = client.post(
                "/v1/prescriptions/parse",
                files={
                    "image": (
                        "patient-private-rx-photo.jpg",
                        _jpeg_with_exif(),
                        "image/jpeg",
                    )
                },
                data={"turnstile_token": "dev-token"},
            )
        finally:
            event.remove(app.state.engine.sync_engine, "before_cursor_execute", _capture_sql)

    assert resp.status_code == 200, resp.text
    assert resp.headers["cache-control"] == "no-store"
    body = resp.json()
    assert body["is_prescription"] is True
    assert len(body["lines"]) == 2
    assert "amlodipine" in body["lines"][0]["candidates"][0]["formulation_key"]
    assert "atorvastatin" in body["lines"][1]["candidates"][0]["formulation_key"]
    assert all(line["requires_confirmation"] is True for line in body["lines"])

    # Hardening stripped EXIF before bytes reached the VisionExtractor.
    assert len(stub.received_bytes) == 1
    assert b"EXIF_SECRET_PATIENT_GPS" not in stub.received_bytes[0]
    assert b"Exif" not in stub.received_bytes[0]

    # Ephemeral contract: zero database write statements executed.
    assert len(executed_sql) > 0
    writes = [sql for sql in executed_sql if sql.lstrip().upper().startswith(_WRITE_PREFIXES)]
    assert writes == []

    # Log-scrubbing proof: no filename, no EXIF text, no extracted medicine text.
    logged = stream.getvalue()
    assert "patient-private-rx-photo" not in logged
    assert "EXIF_SECRET_PATIENT_GPS" not in logged
    assert "SentinelText123" not in logged
    assert "Amlodipine" not in logged


def test_kill_switch_on_live_db_app_preserves_search(db_settings: Settings, tmp_path: Path) -> None:
    _ensure_nppa_loaded(db_settings, tmp_path / "bronze")
    disabled_settings = Settings(
        _env_file=None,
        app_env=db_settings.app_env,
        database_url=db_settings.database_url.get_secret_value(),
        ocr_enabled=False,
    )
    app = create_app(disabled_settings, vision_extractor=_StubExtractor([]))
    with TestClient(app, raise_server_exceptions=False) as client:
        ocr_resp = client.post(
            "/v1/prescriptions/parse",
            files={"image": ("rx.jpg", _jpeg_with_exif(), "image/jpeg")},
            data={"turnstile_token": "tok"},
        )
        assert ocr_resp.status_code == 503
        assert int(ocr_resp.headers["retry-after"]) >= 60

        search_resp = client.get("/v1/search?q=metformin")
        assert search_resp.status_code == 200
        assert len(search_resp.json()["items"]) >= 1
