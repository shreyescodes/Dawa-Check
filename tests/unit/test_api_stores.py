"""Unit tests for `/v1/stores/*` endpoints, bounds validation, caching and coordinate privacy."""

from __future__ import annotations

from dawacheck.api.problem import PROBLEM_JSON
from dawacheck.core.config import Settings
from tests.conftest import LogCapture
from tests.unit.api_support import make_client


def test_stores_nearby_returns_ordered_hits_no_store_and_truncates_coords_in_logs(
    settings: Settings, logs: LogCapture
) -> None:
    with make_client(settings) as client:
        resp = client.get(
            "/v1/stores/nearby",
            params={"lat": 12.971599, "lng": 77.594563, "radius_km": 10, "limit": 1},
        )
        assert resp.status_code == 200
        assert resp.headers["Cache-Control"] == "no-store"
        body = resp.json()
        assert body["radius_km"] == "10.00"
        assert "call before visiting" in body["hours_note"].lower()
        assert "Informational only" in body["disclaimer"]
        assert len(body["items"]) == 1
        first = body["items"][0]
        assert first["kendra_code"] == "PMBJK-TEST-001"
        assert first["distance_km"] == "1.38"
        assert "google.com/maps" in first["directions_url"]
        assert "janaushadhi.gov.in" not in first["directions_url"]
        assert body["next_cursor"] is not None

        page2 = client.get(
            "/v1/stores/nearby",
            params={
                "lat": 12.971599,
                "lng": 77.594563,
                "radius_km": 10,
                "limit": 1,
                "cursor": body["next_cursor"],
            },
        )
        assert page2.status_code == 200
        assert page2.json()["items"][0]["kendra_code"] == "PMBJK-TEST-002"
        assert page2.json()["next_cursor"] is None

    # Privacy checks (SPEC §6 & §8): raw 6-decimal GPS coordinates never appear in logs;
    # only 2-decimal truncated approximations appear in `stores.nearby_query`.
    assert "12.971599" not in logs.text
    assert "77.594563" not in logs.text
    nearby_events = logs.events("stores.nearby_query")
    assert len(nearby_events) == 2
    assert nearby_events[0]["lat_approx"] == "12.97"
    assert nearby_events[0]["lng_approx"] == "77.59"
    req_events = logs.events("http_request")
    assert all(r["route"] == "/stores/nearby" for r in req_events)


def test_stores_nearby_rejects_out_of_india_coords_and_unbounded_radius(
    settings: Settings,
) -> None:
    with make_client(settings) as client:
        london = client.get("/v1/stores/nearby", params={"lat": 51.5074, "lng": -0.1278})
        assert london.status_code == 422
        assert london.headers["content-type"] == PROBLEM_JSON
        assert "51.5074" not in london.text

        zero = client.get("/v1/stores/nearby", params={"lat": 0.0, "lng": 0.0})
        assert zero.status_code == 422

        too_wide = client.get(
            "/v1/stores/nearby",
            params={"lat": 12.9716, "lng": 77.5946, "radius_km": 100},
        )
        assert too_wide.status_code == 422

        too_small = client.get(
            "/v1/stores/nearby",
            params={"lat": 12.9716, "lng": 77.5946, "radius_km": 0.1},
        )
        assert too_small.status_code == 422


def test_stores_by_pincode_and_search_caching_and_errors(settings: Settings) -> None:
    with make_client(settings) as client:
        ok = client.get("/v1/stores/by-pincode/560001", params={"radius_km": 10})
        assert ok.status_code == 200
        assert "ETag" in ok.headers
        assert "s-maxage=300" in ok.headers["Cache-Control"]
        data = ok.json()
        assert data["pincode"] == "560001"
        assert data["items"][0]["exact_pincode_match"] is True
        assert len(data["items"]) == 2

        cached = client.get(
            "/v1/stores/by-pincode/560001",
            params={"radius_km": 10},
            headers={"If-None-Match": ok.headers["ETag"]},
        )
        assert cached.status_code == 304

        missing = client.get("/v1/stores/by-pincode/999999")
        assert missing.status_code == 404
        assert missing.headers["content-type"] == PROBLEM_JSON

        bad_pin = client.get("/v1/stores/by-pincode/011001")
        assert bad_pin.status_code == 422
        assert "011001" not in bad_pin.text

        search = client.get("/v1/stores/search", params={"q": "Bengaluru"})
        assert search.status_code == 200
        assert len(search.json()["items"]) == 2
        assert "ETag" in search.headers

        bad_q = client.get("/v1/stores/search", params={"q": "secret\x00city"})
        assert bad_q.status_code == 422
        assert "secret" not in bad_q.text
