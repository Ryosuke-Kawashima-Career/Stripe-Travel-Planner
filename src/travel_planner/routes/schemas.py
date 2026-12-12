"""Request and response schemas for the travel planner REST API."""

from __future__ import annotations

from pydantic import BaseModel, Field

from travel_planner.models import (
    AgentEvent,
    BookingItem,
    ChatMessage,
    Itinerary,
    SessionState,
    TripRequest,
)


class CreateSessionRequest(BaseModel):
    """Optional payload when creating a new planning session."""

    trip_request: TripRequest | None = None


class ChatRequest(BaseModel):
    """Payload for submitting a travel request or natural-language revision."""

    message: str = Field(min_length=1)
    trip_request: TripRequest | None = None


class ChatResponse(BaseModel):
    """Response returned after orchestrating a chat planning/revision turn."""

    session_id: str
    message: ChatMessage
    itinerary: Itinerary | None = None
    agent_events: list[AgentEvent] = Field(default_factory=list)
    session: SessionState


class CreateBookingRequest(BaseModel):
    """Payload for confirming selected flights, hotels, and activities for booking."""

    items: list[BookingItem] | None = None
    item_ids: list[str] | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)


class CreateCheckoutRequest(BaseModel):
    """Payload for initiating a Stripe sandbox checkout session."""

    booking_id: str | None = None
    success_url: str | None = None
    cancel_url: str | None = None
