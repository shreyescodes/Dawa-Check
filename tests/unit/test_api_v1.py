"""Unit tests for all `/v1` read & analysis endpoints, caching, rate limits and privacy."""

from __future__ import annotations

from dawacheck.api.problem import PROBLEM_JSON
from dawacheck.core.config import Environment, Settings
from dawacheck.services.memory import InMemoryRateLimiter
from tests.conftest import LogCapture
from tests.unit.api_support import make_client


def test_search_returns_hits_etag_304_and_rate_limit_headers(settings: Settings) -> None:
    with make_client(settings) as client:
        first = client.get("/v1/search", params={"q": "metformin", "limit": 10})
        assert first.status_code == 200
        body = first.json()
        assert body["query"] == "metformin"
        assert len(body["items"]) == 1
        assert body["items"][0]["ceiling_unit_price_ex_gst"] == "1.5000"
        assert "ETag" in first.headers
        assert "s-maxage=300" in first.headers["Cache-Control"]
        assert first.headers["RateLimit-Limit"] == str(settings.rate_limit_requests)

        cached = client.get(
            "/v1/search",
            params={"q": "metformin", "limit": 10},
            headers={"If-None-Match": first.headers["ETag"]},
        )
        assert cached.status_code == 304
        assert cached.content == b""


def test_search_rejects_control_chars_bad_limit_and_bad_cursor_without_echoing(
    settings: Settings,
) -> None:
    with make_client(settings) as client:
        bad_q = client.get("/v1/search", params={"q": "secret\x00drug"})
        assert bad_q.status_code == 422
        assert bad_q.headers["content-type"] == PROBLEM_JSON
        assert "secret" not in bad_q.text

        bad_cursor = client.get("/v1/search", params={"q": "metformin", "cursor": "not-valid"})
        assert bad_cursor.status_code == 422
        assert bad_cursor.headers["content-type"] == PROBLEM_JSON

        bad_limit = client.get("/v1/search", params={"q": "metformin", "limit": 51})
        assert bad_limit.status_code == 422


def test_formulation_detail_products_and_404(settings: Settings) -> None:
    with make_client(settings) as client:
        ok = client.get("/v1/formulations/1")
        assert ok.status_code == 200
        data = ok.json()
        assert data["key"] == "metformin|500mg|tablet|ir|oral"
        assert data["active_ceiling"]["unit_price_ex_gst"] == "1.5000"
        assert data["active_ceiling"]["notification_ref"] == "S.O. 1575(E)"
        assert data["methodology_url"] == "/methodology"
        assert "Informational only" in data["disclaimer"]

        prods = client.get("/v1/formulations/1/products", params={"limit": 1})
        assert prods.status_code == 200
        pdata = prods.json()
        assert len(pdata["items"]) == 1
        assert pdata["next_cursor"] is not None

        page2 = client.get(
            "/v1/formulations/1/products",
            params={"limit": 1, "cursor": pdata["next_cursor"]},
        )
        assert page2.status_code == 200
        assert len(page2.json()["items"]) == 1
        assert page2.json()["next_cursor"] is None

        missing = client.get("/v1/formulations/9999")
        assert missing.status_code == 404
        assert missing.headers["content-type"] == PROBLEM_JSON

        overflow = client.get("/v1/formulations/99999999999")
        assert overflow.status_code == 422


def test_product_detail_and_alternatives_tier_a_and_tier_b(settings: Settings) -> None:
    with make_client(settings) as client:
        detail = client.get("/v1/products/101")
        assert detail.status_code == 200
        assert detail.json()["product"]["channel"] == "jan_aushadhi"
        assert len(detail.json()["price_history"]) == 1

        alts = client.get("/v1/products/102/alternatives")
        assert alts.status_code == 200
        items = alts.json()["items"]
        assert items[0]["relation"] == "tier_a"
        assert items[0]["product"]["id"] == 101
        assert items[1]["relation"] == "tier_b"
        assert items[1]["differences"] == ["release"]

        missing = client.get("/v1/products/9999")
        assert missing.status_code == 404
        missing_alt = client.get("/v1/products/9999/alternatives")
        assert missing_alt.status_code == 404


def test_analysis_stateless_savings_r1_softer_wording_and_privacy(
    settings: Settings, logs: LogCapture
) -> None:
    with make_client(settings) as client:
        # 1. Without user MRP: no subtraction, ceiling still shown.
        no_mrp = client.post("/v1/analysis", json={"items": [{"formulation_id": 1}]})
        assert no_mrp.status_code == 200
        assert no_mrp.headers["Cache-Control"] == "no-store"
        body0 = no_mrp.json()
        assert body0["total_potential_saving"] is None
        assert body0["items"][0]["ceiling_check"] is None
        assert body0["items"][0]["alternatives"][0]["potential_saving"] is None

        # 2. With user MRP above ceiling (Rs 50 for strip of 10 = Rs 5.00/tab vs Rs 1.50 ceiling)
        #    and pack_confirmed=False -> softer notice, NO helpline yet.
        above = client.post(
            "/v1/analysis",
            json={
                "items": [
                    {
                        "formulation_id": 1,
                        "user_mrp_pack": "50.00",
                        "user_pack_desc": "strip of 10",
                        "user_mrp_date": "2026-10-01",
                        "quantity_needed": "30",
                        "pack_confirmed": False,
                    }
                ]
            },
        )
        assert above.status_code == 200
        item = above.json()["items"][0]
        assert item["user_unit_price"] == "5.0000"
        assert item["ceiling_check"]["status"] == "above_user_entered"
        assert "price you entered" in item["ceiling_check"]["notice"].lower()
        assert "overcharg" not in item["ceiling_check"]["notice"].lower()
        assert item["ceiling_check"]["escalation_notice"] is None
        # (5.00 - 0.80) * 30 = 126.00
        assert above.json()["total_potential_saving"] == "126.0000"
        assert above.json()["total_potential_saving_display"] == "126.00"

        # 3. With pack_confirmed=True -> Pharma Jan Samadhan helpline added.
        confirmed = client.post(
            "/v1/analysis",
            json={
                "items": [
                    {
                        "product_id": 102,
                        "user_mrp_pack": "50.00",
                        "user_pack_qty": "10",
                        "user_pack_unit": "tablet",
                        "user_mrp_date": "2026-10-01",
                        "pack_confirmed": True,
                    }
                ]
            },
        )
        assert confirmed.status_code == 200
        c_item = confirmed.json()["items"][0]
        assert "1800 111 255" in c_item["ceiling_check"]["escalation_notice"]

        # 4. Modified-release formulation suppresses cheaper prompt.
        mr = client.post("/v1/analysis", json={"items": [{"formulation_id": 2}]})
        assert mr.status_code == 200
        assert mr.json()["items"][0]["suppress_cheaper_prompt"] is True

        # 5. Error cases: missing pack info when MRP given -> 422; missing formulation -> 404.
        no_pack = client.post(
            "/v1/analysis",
            json={"items": [{"formulation_id": 1, "user_mrp_pack": "50.00"}]},
        )
        assert no_pack.status_code == 422
        assert no_pack.headers["content-type"] == PROBLEM_JSON

        not_found = client.post("/v1/analysis", json={"items": [{"formulation_id": 9999}]})
        assert not_found.status_code == 404

    # Privacy check: user MRP and medicine names never appear in structured logs.
    assert "50.00" not in logs.text
    assert "metformin" not in logs.text.lower()


def test_freshness_and_rate_limiting_returns_429_while_healthz_stays_200() -> None:
    tight = Settings(
        _env_file=None,
        app_env=Environment.TEST,
        rate_limit_requests=2,
        rate_limit_window_seconds=60,
    )
    with make_client(tight, rate_limiter=InMemoryRateLimiter()) as client:
        r1 = client.get("/v1/meta/freshness")
        r2 = client.get("/v1/meta/freshness")
        r3 = client.get("/v1/meta/freshness")
        assert r1.status_code == 200
        assert r1.json()["total_formulations"] == 2
        assert r2.status_code == 200
        assert r3.status_code == 429
        assert r3.headers["content-type"] == PROBLEM_JSON
        assert int(r3.headers["Retry-After"]) >= 1
        assert r3.headers["RateLimit-Remaining"] == "0"

        # Health endpoints are never blocked by public API rate limiting.
        assert client.get("/healthz").status_code == 200
