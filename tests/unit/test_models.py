"""Unit tests for core domain models and service protocols."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from travel_planner.models import (
    ActivityOption,
    AgentEvent,
    AgentRole,
    AgentStatus,
    BookingItem,
    BookingItemType,
    BookingRecord,
    BookingStatus,
    ChatMessage,
    Coordinates,
    FlightOption,
    HotelOption,
    Itinerary,
    ItineraryDay,
    Location,
    MessageRole,
    PaymentSession,
    PaymentStatus,
    SessionState,
    TripRequest,
)
from travel_planner.protocols import (
    LLMPlannerProvider,
    PaymentProvider,
    ProviderError,
    TravelSearchProvider,
)


def _sample_flight() -> FlightOption:
    return FlightOption(
        airline="ANA",
        flight_number="NH7",
        origin=Location(
            name="SFO",
            city="San Francisco",
            country="US",
            coordinates=Coordinates(latitude=37.6213, longitude=-122.379),
        ),
        destination=Location(
            name="NRT",
            city="Tokyo",
            country="JP",
            coordinates=Coordinates(latitude=35.772, longitude=140.3929),
        ),
        departure_time=datetime(2026, 5, 1, 12, 0, tzinfo=UTC),
        arrival_time=datetime(2026, 5, 2, 15, 30, tzinfo=UTC),
        price=850.5,
        currency="usd",
        stops=0,
        cabin_class="economy",
        provider="demo-air",
    )


def _sample_hotel() -> HotelOption:
    return HotelOption(
        name="Shinjuku Granbell Hotel",
        location=Location(
            name="Shinjuku Granbell Hotel",
            city="Tokyo",
            country="JP",
            coordinates=Coordinates(latitude=35.696, longitude=139.7055),
        ),
        check_in=date(2026, 5, 2),
        check_out=date(2026, 5, 5),
        price_per_night=180.0,
        total_price=540.0,
        currency="USD",
        rating=4.4,
        amenities=["wifi", "breakfast"],
        provider="expedia",
    )


def _sample_activity() -> ActivityOption:
    return ActivityOption(
        title="TeamLab Planets",
        description="Immersive digital art museum",
        location=Location(
            name="Toyosu",
            city="Tokyo",
            country="JP",
            coordinates=Coordinates(latitude=35.6491, longitude=139.7897),
        ),
        start_time=datetime(2026, 5, 3, 10, 0, tzinfo=UTC),
        end_time=datetime(2026, 5, 3, 12, 0, tzinfo=UTC),
        price=35.0,
        currency="USD",
        category="art",
        provider="demo-activities",
    )


def test_trip_request_validates_dates_and_normalizes_currency() -> None:
    req = TripRequest(
        origin="SFO",
        destination="Tokyo",
        start_date=date(2026, 5, 1),
        end_date=date(2026, 5, 5),
        travelers=2,
        budget=3000.0,
        currency="jpy",
        preferences=["ramen", "museums"],
    )
    assert req.currency == "JPY"
    assert req.travelers == 2
    assert req.notes is None

    with pytest.raises(ValidationError):
        TripRequest(
            destination="Tokyo",
            start_date=date(2026, 5, 5),
            end_date=date(2026, 5, 1),
        )


def test_flight_hotel_activity_time_validation() -> None:
    flight = _sample_flight()
    assert flight.currency == "USD"

    with pytest.raises(ValidationError):
        FlightOption(
            airline="ANA",
            flight_number="NH7",
            origin=flight.origin,
            destination=flight.destination,
            departure_time=datetime(2026, 5, 2, 12, 0, tzinfo=UTC),
            arrival_time=datetime(2026, 5, 2, 12, 0, tzinfo=UTC),
            price=500.0,
        )

    with pytest.raises(ValidationError):
        HotelOption(
            name="Bad Dates Hotel",
            location=Location(name="Tokyo"),
            check_in=date(2026, 5, 5),
            check_out=date(2026, 5, 5),
            price_per_night=100.0,
            total_price=100.0,
        )

    with pytest.raises(ValidationError):
        ActivityOption(
            title="Invalid Slot",
            location=Location(name="Tokyo"),
            start_time=datetime(2026, 5, 3, 14, 0, tzinfo=UTC),
            end_time=datetime(2026, 5, 3, 13, 0, tzinfo=UTC),
            price=20.0,
        )


def test_coordinates_reject_out_of_range_values() -> None:
    with pytest.raises(ValidationError):
        Coordinates(latitude=91.0, longitude=0.0)
    with pytest.raises(ValidationError):
        Coordinates(latitude=0.0, longitude=-181.0)


def test_itinerary_cost_and_json_roundtrip() -> None:
    flight = _sample_flight()
    hotel = _sample_hotel()
    activity = _sample_activity()
    day1 = ItineraryDay(
        day_number=1,
        date=date(2026, 5, 2),
        summary="Arrive in Tokyo and check in",
        flights=[flight],
        hotel=hotel,
        activities=[activity],
    )
    itinerary = Itinerary(
        title="Tokyo Spring Trip",
        destination="Tokyo",
        days=[day1],
        flights=[flight],
        hotels=[hotel],
        activities=[activity],
        currency="usd",
    )

    assert itinerary.currency == "USD"
    assert itinerary.total_estimated_cost == 1425.5

    restored = Itinerary.model_validate_json(itinerary.model_dump_json())
    assert restored.title == itinerary.title
    assert restored.total_estimated_cost == itinerary.total_estimated_cost
    assert len(restored.days) == 1


def test_agent_enums_and_event_model() -> None:
    assert {role.value for role in AgentRole} == {
        "coordinator",
        "flights",
        "hotels",
        "activities",
        "booking",
        "payment",
    }
    assert {status.value for status in AgentStatus} == {
        "idle",
        "working",
        "waiting",
        "done",
        "error",
    }

    event = AgentEvent(
        agent_name="flights-agent",
        role=AgentRole.FLIGHTS,
        status=AgentStatus.WORKING,
        summary="Searching SFO -> NRT flights",
        metadata={"origin": "SFO", "destination": "NRT"},
    )
    assert event.id.startswith("evt_")
    assert event.timestamp.tzinfo is not None
    assert event.metadata["origin"] == "SFO"


def test_booking_and_payment_models() -> None:
    item1 = BookingItem(
        item_id="flt_1",
        item_type=BookingItemType.FLIGHT,
        title="ANA NH7 SFO -> NRT",
        unit_price=850.5,
        quantity=2,
        currency="usd",
    )
    item2 = BookingItem(
        item_id="htl_1",
        item_type=BookingItemType.HOTEL,
        title="Shinjuku Granbell Hotel",
        unit_price=540.0,
        quantity=1,
        currency="USD",
    )
    assert item1.total_price == 1701.0
    assert item1.amount_cents == 170100

    record = BookingRecord(
        session_id="ses_123",
        items=[item1, item2],
        status=BookingStatus.CONFIRMED,
        currency="usd",
    )
    assert record.total_amount == 2241.0
    assert record.total_amount_cents == 224100

    with pytest.raises(ValidationError):
        BookingRecord(
            session_id="ses_123",
            items=[
                BookingItem(
                    item_id="act_1",
                    item_type=BookingItemType.ACTIVITY,
                    title="Museum",
                    unit_price=30.0,
                    currency="EUR",
                )
            ],
            currency="USD",
        )

    payment = PaymentSession(
        session_id="ses_123",
        booking_id=record.id,
        amount=record.total_amount,
        currency="usd",
        status=PaymentStatus.REQUIRES_ACTION,
        checkout_url="https://checkout.stripe.com/c/pay/cs_test_123",
    )
    assert payment.currency == "USD"
    assert payment.provider == "stripe"
    assert payment.error is None


def test_chat_message_and_protocols_runtime_checkable() -> None:
    msg = ChatMessage(role=MessageRole.USER, content="Plan a 4-day trip to Tokyo")
    assert msg.id.startswith("msg_")

    class FakeTravelProvider:
        async def search_flights(self, request: TripRequest) -> list[FlightOption]:
            return []

        async def search_hotels(self, request: TripRequest) -> list[HotelOption]:
            return []

        async def search_activities(self, request: TripRequest) -> list[ActivityOption]:
            return []

    class FakeLLMProvider:
        async def parse_trip_request(
            self,
            message: str,
            current_request: TripRequest | None = None,
        ) -> TripRequest:
            return TripRequest(destination="Tokyo")

        async def build_itinerary(
            self,
            request: TripRequest,
            flights: list[FlightOption],
            hotels: list[HotelOption],
            activities: list[ActivityOption],
            feedback: str | None = None,
        ) -> Itinerary:
            return Itinerary(title="Trip", destination=request.destination)

        async def reply(self, session: SessionState, user_message: str) -> str:
            return "Here is your plan."

    class FakePaymentProvider:
        async def create_checkout_session(
            self,
            session_id: str,
            booking: BookingRecord,
            *,
            success_url: str,
            cancel_url: str,
        ) -> PaymentSession:
            return PaymentSession(
                session_id=session_id,
                booking_id=booking.id,
                amount=booking.total_amount,
                currency=booking.currency,
            )

        async def get_payment_status(self, provider_session_id: str) -> PaymentSession:
            return PaymentSession(
                session_id="ses_1",
                provider_session_id=provider_session_id,
                amount=100.0,
            )

    assert isinstance(FakeTravelProvider(), TravelSearchProvider)
    assert isinstance(FakeLLMProvider(), LLMPlannerProvider)
    assert isinstance(FakePaymentProvider(), PaymentProvider)

    err = ProviderError("stripe", "missing API key", code="config_error")
    assert err.provider == "stripe"
    assert err.code == "config_error"
    assert "missing API key" in str(err)
