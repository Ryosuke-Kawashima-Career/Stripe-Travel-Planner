"""Offline unit tests for optional Expedia and Agoda property adapters."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

import pytest

from travel_planner.models import TripRequest
from travel_planner.protocols import ProviderError, TravelSearchProvider
from travel_planner.providers import (
    AgodaConfig,
    AgodaPropertyProvider,
    ExpediaConfig,
    ExpediaPropertyProvider,
    RemoteTravelSearchProvider,
    TravelSearchConfig,
    build_travel_search_provider,
    get_partner_provider_statuses,
)


class FakeHttpTransport:
    """In-memory fake HTTP JSON transport for partner provider unit tests."""

    def __init__(self, responses: dict[str, dict[str, Any] | Exception]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, str], dict[str, str], float]] = []

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, str],
        headers: dict[str, str],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        self.calls.append((url, params, headers, timeout_seconds))
        outcome = self.responses.get(url)
        if outcome is None:
            raise AssertionError(f"Unexpected URL: {url}")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _trip_request(**overrides: Any) -> TripRequest:
    data: dict[str, Any] = {
        "origin": "LAX",
        "destination": "Kyoto",
        "start_date": date(2026, 7, 10),
        "end_date": date(2026, 7, 13),
        "travelers": 2,
        "budget": 900.0,
        "currency": "USD",
    }
    data.update(overrides)
    return TripRequest(**data)


def test_expedia_provider_parses_properties_and_respects_budget() -> None:
    transport = FakeHttpTransport(
        {
            "https://api.expedia.example/properties": {
                "properties": [
                    {
                        "property_id": "exp_1",
                        "name": "Kyoto Riverside Inn",
                        "city": "Kyoto",
                        "country": "JP",
                        "latitude": 35.0116,
                        "longitude": 135.7681,
                        "price_per_night": 220.0,
                        "currency": "USD",
                        "star_rating": 4.6,
                        "amenities": ["wifi", "onsen"],
                    },
                    {
                        "property_id": "exp_luxury",
                        "name": "Ultra Luxury Palace",
                        "city": "Kyoto",
                        "price_per_night": 500.0,
                        "total_price": 1500.0,
                        "currency": "USD",
                    },
                ]
            }
        }
    )
    provider = ExpediaPropertyProvider(
        config=ExpediaConfig(
            base_url="https://api.expedia.example",
            api_key="exp-key",
            api_secret="exp-secret",
        ),
        transport=transport,
    )
    assert isinstance(provider, TravelSearchProvider)
    assert provider.is_configured is True

    req = _trip_request()
    assert asyncio.run(provider.search_flights(req)) == []
    assert asyncio.run(provider.search_activities(req)) == []

    hotels = asyncio.run(provider.search_hotels(req))
    assert len(hotels) == 1
    assert hotels[0].id == "exp_1"
    assert hotels[0].provider == "expedia"
    assert hotels[0].total_price == 660.0
    assert hotels[0].price_per_night == 220.0
    assert hotels[0].location.coordinates is not None
    assert hotels[0].location.coordinates.latitude == pytest.approx(35.0116)

    url, params, headers, _ = transport.calls[0]
    assert url == "https://api.expedia.example/properties"
    assert params["destination"] == "Kyoto"
    assert params["check_in"] == "2026-07-10"
    assert params["check_out"] == "2026-07-13"
    assert headers["Authorization"] == "Bearer exp-key"
    assert headers["X-Expedia-Secret"] == "exp-secret"


def test_expedia_provider_handles_unconfigured_empty_and_errors() -> None:
    req = _trip_request()

    unconfigured = ExpediaPropertyProvider(config=ExpediaConfig())
    assert unconfigured.is_configured is False
    with pytest.raises(ProviderError) as err:
        asyncio.run(unconfigured.search_hotels(req))
    assert err.value.code == "not_configured"

    empty_provider = ExpediaPropertyProvider(
        config=ExpediaConfig(base_url="https://api.expedia.example", api_key="k"),
        transport=FakeHttpTransport({"https://api.expedia.example/properties": {"properties": []}}),
    )
    assert asyncio.run(empty_provider.search_hotels(req)) == []

    error_provider = ExpediaPropertyProvider(
        config=ExpediaConfig(base_url="https://api.expedia.example", api_key="k"),
        transport=FakeHttpTransport(
            {"https://api.expedia.example/properties": {"error": "invalid token"}}
        ),
    )
    with pytest.raises(ProviderError) as upstream_err:
        asyncio.run(error_provider.search_hotels(req))
    assert upstream_err.value.code == "upstream_error"


def test_agoda_provider_parses_results_normalizes_rating_and_handles_errors() -> None:
    transport = FakeHttpTransport(
        {
            "https://api.agoda.example/properties/search": {
                "results": [
                    {
                        "hotelId": "ago_99",
                        "hotelName": "Gion Machiya Stay",
                        "city": "Kyoto",
                        "country": "JP",
                        "lat": 35.0037,
                        "lng": 135.7785,
                        "dailyRate": 190.0,
                        "currency": "USD",
                        "reviewScore": 9.2,
                        "amenities": ["wifi", "tea"],
                    }
                ]
            }
        }
    )
    provider = AgodaPropertyProvider(
        config=AgodaConfig(
            base_url="https://api.agoda.example",
            api_key="ago-key",
            site_id="site-42",
        ),
        transport=transport,
    )
    assert isinstance(provider, TravelSearchProvider)
    assert provider.is_configured is True

    req = _trip_request()
    assert asyncio.run(provider.search_flights(req)) == []
    assert asyncio.run(provider.search_activities(req)) == []

    hotels = asyncio.run(provider.search_hotels(req))
    assert len(hotels) == 1
    assert hotels[0].id == "ago_99"
    assert hotels[0].provider == "agoda"
    assert hotels[0].total_price == 570.0
    assert hotels[0].rating == pytest.approx(4.6)
    assert hotels[0].location.coordinates is not None
    assert hotels[0].location.coordinates.longitude == pytest.approx(135.7785)

    url, params, headers, _ = transport.calls[0]
    assert url == "https://api.agoda.example/properties/search"
    assert params["city"] == "Kyoto"
    assert params["checkIn"] == "2026-07-10"
    assert headers["Authorization"] == "apikey ago-key"
    assert headers["X-Agoda-Site-Id"] == "site-42"

    unconfigured = AgodaPropertyProvider(config=AgodaConfig())
    with pytest.raises(ProviderError) as err:
        asyncio.run(unconfigured.search_hotels(req))
    assert err.value.code == "not_configured"

    failing = AgodaPropertyProvider(
        config=AgodaConfig(base_url="https://api.agoda.example", api_key="k"),
        transport=FakeHttpTransport(
            {"https://api.agoda.example/properties/search": RuntimeError("timeout")}
        ),
    )
    with pytest.raises(ProviderError) as transport_err:
        asyncio.run(failing.search_hotels(req))
    assert transport_err.value.code == "transport_error"


def test_registry_wires_configured_partners_and_reports_unconfigured_states() -> None:
    transport = FakeHttpTransport(
        {
            "https://api.default.example/hotels": {"items": []},
            "https://api.expedia.example/properties": {
                "properties": [
                    {
                        "property_id": "exp_1",
                        "name": "Expedia Hotel",
                        "price_per_night": 200.0,
                    }
                ]
            },
            "https://api.agoda.example/properties/search": {
                "results": [
                    {
                        "hotelId": "ago_1",
                        "hotelName": "Agoda Hotel",
                        "dailyRate": 150.0,
                    }
                ]
            },
        }
    )

    composite = build_travel_search_provider(
        default_provider=RemoteTravelSearchProvider(
            config=TravelSearchConfig(base_url="https://api.default.example"),
            transport=transport,
        ),
        expedia_provider=ExpediaPropertyProvider(
            config=ExpediaConfig(base_url="https://api.expedia.example", api_key="exp-k"),
            transport=transport,
        ),
        agoda_provider=AgodaPropertyProvider(
            config=AgodaConfig(base_url="https://api.agoda.example", api_key="ago-k"),
            transport=transport,
        ),
    )
    assert len(composite.providers) == 3

    hotels = asyncio.run(composite.search_hotels(_trip_request()))
    assert {h.provider for h in hotels} == {"expedia", "agoda"}

    # Unconfigured partners are omitted from the composite and explicitly reported.
    composite_default_only = build_travel_search_provider(
        default_provider=RemoteTravelSearchProvider(
            config=TravelSearchConfig(base_url="https://api.default.example"),
            transport=transport,
        ),
        expedia_provider=ExpediaPropertyProvider(config=ExpediaConfig()),
        agoda_provider=AgodaPropertyProvider(config=AgodaConfig()),
    )
    assert len(composite_default_only.providers) == 1

    statuses = get_partner_provider_statuses(
        expedia_config=ExpediaConfig(),
        agoda_config=AgodaConfig(base_url="https://api.agoda.example", api_key="ago-k"),
    )
    by_name = {s.name: s for s in statuses}
    assert by_name["expedia"].configured is False
    assert by_name["expedia"].reason is not None
    assert by_name["agoda"].configured is True
    assert by_name["agoda"].reason is None
