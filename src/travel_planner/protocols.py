"""Injectable service protocols for travel search, LLM planning, and payments."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from travel_planner.models import (
    ActivityOption,
    BookingRecord,
    FlightOption,
    HotelOption,
    Itinerary,
    PaymentSession,
    SessionState,
    TripRequest,
)


class ProviderError(RuntimeError):
    """Raised when an external provider fails or is misconfigured."""

    def __init__(self, provider: str, message: str, *, code: str | None = None) -> None:
        self.provider = provider
        self.code = code
        super().__init__(f"{provider}: {message}")


@runtime_checkable
class TravelSearchProvider(Protocol):
    """Contract for searching flights, hotels, and activities."""

    async def search_flights(self, request: TripRequest) -> list[FlightOption]:
        """Search for flights matching the trip request."""
        ...

    async def search_hotels(self, request: TripRequest) -> list[HotelOption]:
        """Search for hotels matching the trip request."""
        ...

    async def search_activities(self, request: TripRequest) -> list[ActivityOption]:
        """Search for activities matching the trip request."""
        ...


@runtime_checkable
class LLMPlannerProvider(Protocol):
    """Contract for natural-language trip parsing, itinerary planning, and replies."""

    async def parse_trip_request(
        self,
        message: str,
        current_request: TripRequest | None = None,
    ) -> TripRequest:
        """Extract or refine a structured TripRequest from natural-language input."""
        ...

    async def build_itinerary(
        self,
        request: TripRequest,
        flights: list[FlightOption],
        hotels: list[HotelOption],
        activities: list[ActivityOption],
        feedback: str | None = None,
    ) -> Itinerary:
        """Assemble or revise an Itinerary from retrieved options and optional feedback."""
        ...

    async def reply(self, session: SessionState, user_message: str) -> str:
        """Generate a natural-language assistant response summarizing the current proposal."""
        ...


@runtime_checkable
class PaymentProvider(Protocol):
    """Contract for creating and checking payment checkout sessions (e.g. Stripe)."""

    async def create_checkout_session(
        self,
        session_id: str,
        booking: BookingRecord,
        *,
        success_url: str,
        cancel_url: str,
    ) -> PaymentSession:
        """Initiate a checkout session for the given booking."""
        ...

    async def get_payment_status(self, provider_session_id: str) -> PaymentSession:
        """Retrieve the latest payment status from the payment provider."""
        ...
