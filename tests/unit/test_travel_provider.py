"""Offline unit tests for the travel search service."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

import pytest

from travel_planner.models import (
    ActivityOption,
    FlightOption,
    HotelOption,
    TripRequest,
)
from travel_planner.protocols import ProviderError, TravelSearchProvider
from travel_planner.providers.travel import (
    CompositeTravelSearchProvider,
    RemoteTravelSearchProvider,
    TravelSearchConfig,
)


class FakeTransport:
    """In-memory fake HTTP JSON transport for offline tests."""

    def __init__(
        self,
        responses: dict[str, dict[str, Any] | Exception] | None = None,
    ) -> None:
        self.responses = responses or {}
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
            raise AssertionError(f"Unexpected URL requested: {url}")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _sample_request(**overrides: Any) -> TripRequest:
    data: dict[str, Any] = {
        "origin": "SFO",
        "destination": "Tokyo",
        "start_date": date(2026, 6, 1),
        "end_date": date(2026, 6, 5),
        "travelers": 2,
        "budget": 1200.0,
        "currency": "USD",
        "preferences": ["nonstop", "central"],
    }
    data.update(overrides)
    return TripRequest(**data)


def _flight_payload(price: float = 820.0, flight_number: str = "NH7") -> dict[str, Any]:
    return {
        "id": f"flt_{flight_number.lower()}",
        "airline": "ANA",
        "flight_number": flight_number,
        "origin": {
            "name": "SFO",
            "city": "San Francisco",
            "country": "US",
            "coordinates": {"latitude": 37.6213, "longitude": -122.379},
        },
        "destination": {
            "name": "NRT",
            "city": "Tokyo",
            "country": "JP",
            "coordinates": {"latitude": 35.772, "longitude": 140.3929},
        },
        "departure_time": "2026-06-01T12:00:00Z",
        "arrival_time": "2026-06-02T15:30:00Z",
        "price": price,
        "currency": "USD",
        "stops": 0,
        "provider": "partner-air",
    }


def _hotel_payload(total_price: float = 760.0, name: str = "Shinjuku Granbell") -> dict[str, Any]:
    return {
        "id": "htl_granbell",
        "name": name,
        "location": {
            "name": name,
            "city": "Tokyo",
            "country": "JP",
            "coordinates": {"latitude": 35.696, "longitude": 139.7055},
        },
        "check_in": "2026-06-02",
        "check_out": "2026-06-06",
        "price_per_night": total_price / 4,
        "total_price": total_price,
        "currency": "USD",
        "rating": 4.5,
        "amenities": ["wifi", "breakfast"],
        "provider": "expedia",
    }


def _activity_payload(
    price: float = 45.0,
    title: str = "TeamLab Planets",
    start_time: str | None = "2026-06-03T10:00:00Z",
    end_time: str | None = "2026-06-03T12:00:00Z",
) -> dict[str, Any]:
    return {
        "id": "act_teamlab",
        "title": title,
        "description": "Immersive digital art museum",
        "location": {
            "name": "Toyosu",
            "city": "Tokyo",
            "country": "JP",
            "coordinates": {"latitude": 35.6491, "longitude": 139.7897},
        },
        "start_time": start_time,
        "end_time": end_time,
        "price": price,
        "currency": "USD",
        "category": "art",
        "provider": "partner-activities",
    }


def test_remote_provider_returns_structured_results_with_coordinates_and_times() -> None:
    transport = FakeTransport(
        {
            "https://api.travel.example/flights": {
                "items": [
                    _flight_payload(price=1500.0, flight_number="JL1"),
                    _flight_payload(price=820.0, flight_number="NH7"),
                ]
            },
            "https://api.travel.example/hotels": {
                "items": [_hotel_payload(total_price=760.0)]
            },
            "https://api.travel.example/activities": {
                "items": [_activity_payload(price=45.0)]
            },
        }
    )
    provider = RemoteTravelSearchProvider(
        config=TravelSearchConfig(
            base_url="https://api.travel.example",
            api_key="test-key",
            timeout_seconds=10.0,
        ),
        transport=transport,
    )
    assert isinstance(provider, TravelSearchProvider)

    req = _sample_request()
    flights = asyncio.run(provider.search_flights(req))
    hotels = asyncio.run(provider.search_hotels(req))
    activities = asyncio.run(provider.search_activities(req))

    # Budget filter excludes the 1500.0 flight, keeping the 820.0 flight.
    assert len(flights) == 1
    assert flights[0].flight_number == "NH7"
    assert flights[0].destination.coordinates is not None
    assert flights[0].destination.coordinates.latitude == pytest.approx(35.772)

    assert len(hotels) == 1
    assert hotels[0].name == "Shinjuku Granbell"
    assert hotels[0].location.coordinates is not None
    assert hotels[0].check_in == date(2026, 6, 2)

    assert len(activities) == 1
    assert activities[0].title == "TeamLab Planets"
    assert activities[0].start_time is not None
    assert activities[0].end_time is not None

    # Verify structured query parameters and auth header were sent.
    url, params, headers, timeout = transport.calls[0]
    assert url == "https://api.travel.example/flights"
    assert params["origin"] == "SFO"
    assert params["destination"] == "Tokyo"
    assert params["start_date"] == "2026-06-01"
    assert params["end_date"] == "2026-06-05"
    assert params["travelers"] == "2"
    assert params["budget"] == "1200.0"
    assert params["preferences"] == "nonstop,central"
    assert headers["Authorization"] == "Bearer test-key"
    assert timeout == 10.0


def test_remote_provider_returns_empty_list_when_no_matches() -> None:
    transport = FakeTransport(
        {
            "https://api.travel.example/flights": {"items": []},
            "https://api.travel.example/hotels": {
                "items": [_hotel_payload(total_price=2500.0)]
            },
            "https://api.travel.example/activities": {"items": []},
        }
    )
    provider = RemoteTravelSearchProvider(
        config=TravelSearchConfig(base_url="https://api.travel.example"),
        transport=transport,
    )
    req = _sample_request(budget=500.0)

    assert asyncio.run(provider.search_flights(req)) == []
    assert asyncio.run(provider.search_hotels(req)) == []
    assert asyncio.run(provider.search_activities(req)) == []


def test_remote_provider_raises_explicit_error_when_unconfigured() -> None:
    provider = RemoteTravelSearchProvider(config=TravelSearchConfig(base_url=None))
    req = _sample_request()

    with pytest.raises(ProviderError) as exc_info:
        asyncio.run(provider.search_flights(req))
    assert exc_info.value.code == "not_configured"


def test_remote_provider_propagates_transport_upstream_and_validation_errors() -> None:
    req = _sample_request()

    failing_transport = FakeTransport(
        {
            "https://api.travel.example/flights": RuntimeError("connection reset"),
            "https://api.travel.example/hotels": {"error": "rate limit exceeded"},
            "https://api.travel.example/activities": {
                "items": [{"id": "bad", "title": "Broken"}]
            },
        }
    )
    provider = RemoteTravelSearchProvider(
        config=TravelSearchConfig(base_url="https://api.travel.example"),
        transport=failing_transport,
    )

    with pytest.raises(ProviderError) as flight_err:
        asyncio.run(provider.search_flights(req))
    assert flight_err.value.code == "transport_error"

    with pytest.raises(ProviderError) as hotel_err:
        asyncio.run(provider.search_hotels(req))
    assert hotel_err.value.code == "upstream_error"
    assert "rate limit exceeded" in str(hotel_err.value)

    with pytest.raises(ProviderError) as act_err:
        asyncio.run(provider.search_activities(req))
    assert act_err.value.code == "validation_error"


def test_composite_provider_aggregates_and_reports_partial_or_total_failures() -> None:
    class WorkingProvider:
        async def search_flights(self, request: TripRequest) -> list[FlightOption]:
            return [FlightOption.model_validate(_flight_payload())]

        async def search_hotels(self, request: TripRequest) -> list[HotelOption]:
            return []

        async def search_activities(self, request: TripRequest) -> list[ActivityOption]:
            raise ProviderError("partner-activities", "service unavailable", code="http_503")

    class FailingProvider:
        async def search_flights(self, request: TripRequest) -> list[FlightOption]:
            raise ProviderError("backup-air", "timeout", code="timeout")

        async def search_hotels(self, request: TripRequest) -> list[HotelOption]:
            return [HotelOption.model_validate(_hotel_payload())]

        async def search_activities(self, request: TripRequest) -> list[ActivityOption]:
            raise ProviderError("backup-activities", "offline", code="network_error")

    composite = CompositeTravelSearchProvider(providers=[WorkingProvider(), FailingProvider()])
    assert isinstance(composite, TravelSearchProvider)

    bundle = asyncio.run(composite.search_all(_sample_request()))
    assert len(bundle.flights) == 1
    assert len(bundle.hotels) == 1
    assert bundle.activities == []
    assert "activities" in bundle.errors
    assert "flights" not in bundle.errors
    assert "hotels" not in bundle.errors

    empty_composite = CompositeTravelSearchProvider(providers=[])
    with pytest.raises(ProviderError) as exc_info:
        asyncio.run(empty_composite.search_flights(_sample_request()))
    assert exc_info.value.code == "not_configured"
