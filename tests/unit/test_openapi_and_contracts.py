"""OpenAPI snapshot contract and Schemathesis property-based API conformance tests."""

from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path
from typing import Any

import schemathesis
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image
from schemathesis.checks import positive_data_acceptance

from dawacheck.api.app import create_app
from dawacheck.api.openapi import export_openapi_json
from dawacheck.core.config import Environment, Settings
from dawacheck.services.analysis import AnalysisService
from dawacheck.services.cursor import encode_cursor
from dawacheck.services.memory import InMemoryRateLimiter
from tests.unit.api_support import (
    FakeCatalog,
    FakeSearchProvider,
    FakeStoreService,
    FakeVisionExtractor,
    ReadyCheck,
)

REPO = Path(__file__).resolve().parents[2]
OPENAPI_GOLDEN = REPO / "tests/golden/openapi.json"

schemathesis.openapi.format(
    "dawacheck-cursor",
    st.builds(encode_cursor, st.integers(min_value=0, max_value=100)),
)


def test_openapi_schema_matches_committed_snapshot() -> None:
    rendered = export_openapi_json()
    if os.environ.get("UPDATE_GOLDEN") == "1":
        OPENAPI_GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        OPENAPI_GOLDEN.write_text(rendered, encoding="utf-8")
    assert OPENAPI_GOLDEN.is_file(), (
        "tests/golden/openapi.json is missing; run UPDATE_GOLDEN=1 pytest "
        "tests/unit/test_openapi_and_contracts.py"
    )
    assert OPENAPI_GOLDEN.read_text(encoding="utf-8") == rendered


def _schemathesis_app() -> object:
    cfg = Settings(
        _env_file=None,
        app_env=Environment.LOCAL,
        rate_limit_requests=10_000,
        rate_limit_window_seconds=60,
        ocr_client_limit_hourly=10_000,
        ocr_client_limit_daily=10_000,
    )
    catalog = FakeCatalog()
    return create_app(
        cfg,
        readiness=ReadyCheck(),
        search_provider=FakeSearchProvider(),
        catalog=catalog,
        analysis_service=AnalysisService(catalog),
        store_service=FakeStoreService(),
        vision_extractor=FakeVisionExtractor(),
        rate_limiter=InMemoryRateLimiter(),
    )


schema = schemathesis.openapi.from_asgi("/openapi.json", _schemathesis_app())


@schema.parametrize()
@settings(
    max_examples=15,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
)
def test_api_conforms_to_openapi_contract(case: Any) -> None:
    response = case.call()
    # POST /v1/analysis enforces cross-field invariants that JSON Schema cannot
    # express; POST /v1/prescriptions/parse validates real JPEG/PNG/WebP magic
    # bytes (arbitrary fuzzed bytes rightly return 422 problem+json). All other
    # checks (response schema, media type, status codes, no 5xx) stay enforced.
    excluded = (
        [positive_data_acceptance]
        if case.operation.path in {"/v1/analysis", "/v1/prescriptions/parse"}
        else []
    )
    case.validate_response(response, excluded_checks=excluded)
    assert response.status_code < 500


@st.composite
def _valid_analysis_item(draw: st.DrawFn) -> dict[str, Any]:
    use_product = draw(st.booleans())
    item: dict[str, Any] = (
        {"product_id": draw(st.sampled_from([101, 102]))}
        if use_product
        else {"formulation_id": draw(st.sampled_from([1, 2]))}
    )
    if draw(st.booleans()):
        item["user_mrp_pack"] = str(draw(st.integers(min_value=5, max_value=500)))
        if draw(st.booleans()):
            item["user_pack_qty"] = str(draw(st.sampled_from([10, 15, 30])))
            item["user_pack_unit"] = "tablet"
        else:
            item["user_pack_desc"] = draw(
                st.sampled_from(["strip of 10", "10 tablets", "15 tablets"])
            )
        item["pack_confirmed"] = draw(st.booleans())
    if draw(st.booleans()):
        item["quantity_needed"] = str(draw(st.sampled_from([10, 20, 30])))
    return item


@given(items=st.lists(_valid_analysis_item(), min_size=1, max_size=5))
@settings(max_examples=20, deadline=None)
def test_analysis_valid_payloads_conform_to_openapi_response_schema(
    items: list[Any],
) -> None:
    operation = schema["/v1/analysis"]["POST"]
    body: Any = {"items": items}
    case = operation.Case(body=body)
    response = case.call()
    assert response.status_code == 200
    assert response.headers["cache-control"] == ["no-store"]
    case.validate_response(response)


@given(
    width=st.integers(min_value=40, max_value=400),
    height=st.integers(min_value=40, max_value=400),
    token=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-_", min_size=1, max_size=32),
)
@settings(max_examples=10, deadline=None)
def test_prescriptions_parse_valid_uploads_conform_to_openapi_response_schema(
    width: int, height: int, token: str
) -> None:
    img = Image.new("RGB", (width, height), (255, 255, 255))
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=80)

    operation = schema["/v1/prescriptions/parse"]["POST"]
    body: Any = {"image": buf.getvalue(), "turnstile_token": token}
    case = operation.Case(body=body, media_type="multipart/form-data")
    response = case.call()
    assert response.status_code == 200
    assert response.headers["cache-control"] == ["no-store"]
    case.validate_response(response)
