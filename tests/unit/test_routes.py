"""Offline API tests for FastAPI REST and SSE routes."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime

from fastapi.testclient import TestClient

from travel_planner.app import create_app
from travel_planner.models import (
    ActivityOption,
    BookingRecord,
    Coordinates,
    FlightOption,
    HotelOption,
    Itinerary,
    ItineraryDay,
    Location,
    PaymentSession,
    PaymentStatus,
    SessionState,
    TripRequest,
)
from travel_planner.protocols import ProviderError


def _sample_flight() -> FlightOption:
    return FlightOption(
        id="flt_kyoto_1",
        airline="JAL",
        flight_number="JL1",
        origin=Location(
            name="SFO",
            city="San Francisco",
            coordinates=Coordinates(latitude=37.6213, longitude=-122.379),
        ),
        destination=Location(
            name="KIX",
            city="Osaka",
            coordinates=Coordinates(latitude=34.4347, longitude=135.244),
        ),
        departure_time=datetime(2026, 11, 1, 12, 0, tzinfo=UTC),
        arrival_time=datetime(2026, 11, 2, 5, 0, tzinfo=UTC),
        price=790.0,
        provider="fake-air",
    )


def _sample_hotel() -> HotelOption:
    return HotelOption(
        id="htl_kyoto_1",
        name="Kyoto Riverside Inn",
        location=Location(
            name="Gion",
            city="Kyoto",
            coordinates=Coordinates(latitude=35.0037, longitude=135.7785),
        ),
        check_in=date(2026, 11, 2),
        check_out=date(2026, 11, 5),
        price_per_night=160.0,
        total_price=480.0,
        rating=4.7,
        provider="fake-stays",
    )


def _sample_activity() -> ActivityOption:
    return ActivityOption(
        id="act_kyoto_1",
        title="Fushimi Inari Sunrise Walk",
        location=Location(
            name="Fushimi Inari",
            city="Kyoto",
            coordinates=Coordinates(latitude=34.9671, longitude=135.7727),
        ),
        start_time=datetime(2026, 11, 3, 7, 0, tzinfo=UTC),
        end_time=datetime(2026, 11, 3, 9, 30, tzinfo=UTC),
        price=25.0,
        category="tour",
        provider="fake-experiences",
    )


class FakeTravelProvider:
    def __init__(self, *, hotels_error: Exception | None = None) -> None:
        self._hotels_error = hotels_error

    async def search_flights(self, request: TripRequest) -> list[FlightOption]:
        return [_sample_flight()]

    async def search_hotels(self, request: TripRequest) -> list[HotelOption]:
        if self._hotels_error is not None:
            raise self._hotels_error
        return [_sample_hotel()]

    async def search_activities(self, request: TripRequest) -> list[ActivityOption]:
        return [_sample_activity()]


class FakeLLMPlanner:
    async def parse_trip_request(
        self,
        message: str,
        current_request: TripRequest | None = None,
    ) -> TripRequest:
        if current_request is not None:
            return current_request.model_copy(update={"notes": message})
        return TripRequest(
            origin="SFO",
            destination="Kyoto",
            start_date=date(2026, 11, 1),
            end_date=date(2026, 11, 5),
            travelers=2,
            budget=2500.0,
        )

    async def build_itinerary(
        self,
        request: TripRequest,
        flights: list[FlightOption],
        hotels: list[HotelOption],
        activities: list[ActivityOption],
        feedback: str | None = None,
    ) -> Itinerary:
        return Itinerary(
            title=f"{request.destination} Escape",
            destination=request.destination,
            flights=flights,
            hotels=hotels,
            activities=activities,
            days=[
                ItineraryDay(
                    day_number=1,
                    date=date(2026, 11, 2),
                    summary="Arrive in Kyoto",
                    flights=flights,
                    hotel=hotels[0] if hotels else None,
                    activities=activities,
                )
            ],
            notes=feedback,
        )

    async def reply(self, session: SessionState, user_message: str) -> str:
        dest = session.itinerary.destination if session.itinerary else "your trip"
        return f"Updated itinerary for {dest}: {user_message}"


class FakePaymentProvider:
    def __init__(self, *, error: Exception | None = None) -> None:
        self._error = error
        self.last_urls: tuple[str, str] | None = None

    async def create_checkout_session(
        self,
        session_id: str,
        booking: BookingRecord,
        *,
        success_url: str,
        cancel_url: str,
    ) -> PaymentSession:
        self.last_urls = (success_url, cancel_url)
        if self._error is not None:
            raise self._error
        return PaymentSession(
            session_id=session_id,
            booking_id=booking.id,
            provider="stripe",
            provider_session_id=f"cs_test_{booking.id}",
            checkout_url=f"https://checkout.stripe.test/pay/cs_test_{booking.id}",
            amount=booking.total_amount,
            currency=booking.currency,
            status=PaymentStatus.REQUIRES_ACTION,
        )

    async def get_payment_status(self, provider_session_id: str) -> PaymentSession:
        raise NotImplementedError


def _make_test_app(
    *,
    hotels_error: Exception | None = None,
    payment_error: Exception | None = None,
) -> tuple[TestClient, FakePaymentProvider]:
    payment_provider = FakePaymentProvider(error=payment_error)
    app = create_app(
        travel_provider=FakeTravelProvider(hotels_error=hotels_error),
        llm_planner=FakeLLMPlanner(),
        payment_provider=payment_provider,
    )
    return TestClient(app), payment_provider


def test_full_rest_session_lifecycle_and_reload_persistence() -> None:
    client, payment_provider = _make_test_app()

    # 1. Create session
    create_resp = client.post("/api/sessions", json={})
    assert create_resp.status_code == 201
    created = create_resp.json()
    session_id = created["session_id"]
    assert session_id.startswith("ses_")
    assert created["messages"] == []
    assert created["itinerary"] is None

    # 2. Chat to plan trip
    chat_resp = client.post(
        f"/api/sessions/{session_id}/chat",
        json={"message": "Plan a 4-day trip to Kyoto"},
    )
    assert chat_resp.status_code == 200
    chat_body = chat_resp.json()
    assert chat_body["session_id"] == session_id
    assert chat_body["message"]["role"] == "assistant"
    assert "Kyoto" in chat_body["message"]["content"]
    assert chat_body["itinerary"]["destination"] == "Kyoto"
    assert len(chat_body["agent_events"]) >= 8

    # 3. Follow-up revision via chat
    rev_resp = client.post(
        f"/api/sessions/{session_id}/chat",
        json={"message": "Prefer a riverside hotel"},
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["itinerary"]["notes"] == "Prefer a riverside hotel"

    # 4. Book selected items by item_ids
    book_resp = client.post(
        f"/api/sessions/{session_id}/bookings",
        json={"item_ids": ["flt_kyoto_1", "htl_kyoto_1", "act_kyoto_1"]},
    )
    assert book_resp.status_code == 201
    booking = book_resp.json()
    assert booking["session_id"] == session_id
    assert len(booking["items"]) == 3
    assert booking["status"] == "pending"

    # 5. Initiate Stripe sandbox checkout with default URLs
    checkout_resp = client.post(
        f"/api/sessions/{session_id}/checkout",
        json={"booking_id": booking["id"]},
    )
    assert checkout_resp.status_code == 200
    payment = checkout_resp.json()
    assert payment["booking_id"] == booking["id"]
    assert payment["status"] == "requires_action"
    assert payment["checkout_url"].startswith("https://checkout.stripe.test/")
    assert payment_provider.last_urls is not None
    assert "http://localhost:5173/" in payment_provider.last_urls[0]

    # 6. Reload persistence via GET /api/sessions/{session_id}
    reload_resp = client.get(f"/api/sessions/{session_id}")
    assert reload_resp.status_code == 200
    reloaded = reload_resp.json()
    assert reloaded["session_id"] == session_id
    assert len(reloaded["messages"]) == 4
    assert reloaded["itinerary"]["destination"] == "Kyoto"
    assert len(reloaded["bookings"]) == 1
    assert reloaded["payment"]["id"] == payment["id"]
    assert len(reloaded["agent_events"]) > 0


def test_create_session_with_initial_trip_request_and_book_with_explicit_items() -> None:
    client, _ = _make_test_app()
    resp = client.post(
        "/api/sessions",
        json={"trip_request": {"destination": "Kyoto", "travelers": 2}},
    )
    assert resp.status_code == 201
    session_id = resp.json()["session_id"]
    assert resp.json()["trip_request"]["destination"] == "Kyoto"

    book_resp = client.post(
        f"/api/sessions/{session_id}/bookings",
        json={
            "items": [
                {
                    "item_id": "htl_kyoto_1",
                    "item_type": "hotel",
                    "title": "Kyoto Riverside Inn",
                    "unit_price": 480.0,
                    "quantity": 1,
                    "currency": "USD",
                }
            ]
        },
    )
    assert book_resp.status_code == 201
    assert book_resp.json()["items"][0]["item_id"] == "htl_kyoto_1"


def test_sse_events_endpoint_streams_agent_events() -> None:
    app = create_app(
        travel_provider=FakeTravelProvider(),
        llm_planner=FakeLLMPlanner(),
        payment_provider=FakePaymentProvider(),
    )

    with TestClient(app) as client:
        session_id = client.post("/api/sessions", json={}).json()["session_id"]
        chat_resp = client.post(
            f"/api/sessions/{session_id}/chat",
            json={"message": "Plan a trip to Kyoto"},
        )
        assert chat_resp.status_code == 200
        expected_ids = [e["id"] for e in chat_resp.json()["agent_events"]]

        # Missing session returns 404 before opening a stream.
        missing_resp = client.get("/api/sessions/ses_missing/events")
        assert missing_resp.status_code == 404
        assert missing_resp.json()["code"] == "session_not_found"

        # Stream historical events and close the session bus cleanly.
        received_events: list[dict[str, object]] = []
        with client.stream("GET", f"/api/sessions/{session_id}/events") as stream:
            assert stream.status_code == 200
            assert stream.headers["content-type"].startswith("text/event-stream")
            event_name: str | None = None
            for line in stream.iter_lines():
                if line.startswith("event: "):
                    event_name = line.removeprefix("event: ").strip()
                elif line.startswith("data: "):
                    assert event_name == "agent_event"
                    payload = json.loads(line.removeprefix("data: "))
                    received_events.append(payload)
                    if len(received_events) == len(expected_ids):
                        app.state.event_bus.close_session(session_id)
                        break

        assert [e["id"] for e in received_events] == expected_ids


def test_error_responses_surface_explicit_status_codes_and_never_fake_success() -> None:
    # Unconfigured default app returns explicit 503 when LLM is not configured.
    default_client = TestClient(create_app())
    sid = default_client.post("/api/sessions", json={}).json()["session_id"]
    unconf_resp = default_client.post(
        f"/api/sessions/{sid}/chat",
        json={"message": "Plan a trip to Rome"},
    )
    assert unconf_resp.status_code == 503
    assert unconf_resp.json()["code"] == "llm_not_configured"
    assert unconf_resp.json()["provider"] == "llm"

    # Subagent failure returns 502 with provider details.
    fail_travel_client, _ = _make_test_app(
        hotels_error=ProviderError("hotels", "upstream unavailable", code="upstream_503")
    )
    sid2 = fail_travel_client.post("/api/sessions", json={}).json()["session_id"]
    sub_resp = fail_travel_client.post(
        f"/api/sessions/{sid2}/chat",
        json={"message": "Plan a trip to Kyoto"},
    )
    assert sub_resp.status_code == 502
    assert sub_resp.json()["code"] == "subagent_error"
    assert "hotels" in sub_resp.json()["provider"]

    # Checkout failure returns 502/503 and does not fake a paid status.
    fail_pay_client, _ = _make_test_app(
        payment_error=ProviderError(
            "stripe",
            "STRIPE_SECRET_KEY is missing",
            code="stripe_missing_secret_key",
        )
    )
    sid3 = fail_pay_client.post("/api/sessions", json={}).json()["session_id"]
    assert (
        fail_pay_client.post(
            f"/api/sessions/{sid3}/checkout",
            json={},
        ).status_code
        == 400
    )
    fail_pay_client.post(
        f"/api/sessions/{sid3}/bookings",
        json={
            "items": [
                {
                    "item_id": "flt_1",
                    "item_type": "flight",
                    "title": "JL1",
                    "unit_price": 790.0,
                }
            ]
        },
    )
    pay_resp = fail_pay_client.post(f"/api/sessions/{sid3}/checkout", json={})
    assert pay_resp.status_code == 503
    assert pay_resp.json()["provider"] == "stripe"
    assert fail_pay_client.get(f"/api/sessions/{sid3}").json()["payment"] is None

    # 404 and 400 edge cases.
    assert fail_pay_client.get("/api/sessions/ses_unknown").status_code == 404
    assert (
        fail_pay_client.post(
            "/api/sessions/ses_unknown/chat",
            json={"message": "Hello"},
        ).status_code
        == 404
    )
    assert (
        fail_pay_client.post(
            f"/api/sessions/{sid3}/chat",
            json={"message": "   "},
        ).status_code
        == 400
    )
    assert (
        fail_pay_client.post(
            f"/api/sessions/{sid3}/bookings",
            json={},
        ).status_code
        == 400
    )
    assert (
        fail_pay_client.post(
            f"/api/sessions/{sid3}/checkout",
            json={"booking_id": "bkg_missing"},
        ).status_code
        == 404
    )


def test_cors_allows_vite_dev_server_and_blocks_unknown_origins() -> None:
    client, _ = _make_test_app()

    preflight = client.options(
        "/api/sessions",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"

    blocked = client.options(
        "/api/sessions",
        headers={
            "Origin": "https://untrusted.example.com",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert blocked.headers.get("access-control-allow-origin") is None


def test_sse_live_events_pushed_during_stream() -> None:
    async def run() -> None:
        from travel_planner.models import AgentEvent, AgentRole, AgentStatus

        app = create_app(
            travel_provider=FakeTravelProvider(),
            llm_planner=FakeLLMPlanner(),
            payment_provider=FakePaymentProvider(),
        )
        session = app.state.session_store.create_session("ses_sse_live")
        live_event = AgentEvent(
            session_id=session.session_id,
            agent_name="coordinator",
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WORKING,
            summary="Live update test",
        )
        app.state.session_store.add_agent_event(session.session_id, live_event)

        sub = app.state.orchestrator.subscribe(session.session_id, include_history=True)
        first = await anext(sub)
        assert first.id == live_event.id
        app.state.event_bus.close_session(session.session_id)

    asyncio.run(run())
