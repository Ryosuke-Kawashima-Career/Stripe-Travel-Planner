"""Core domain models for the Stripe Travel Planner backend."""

from __future__ import annotations

from datetime import UTC, datetime
from datetime import date as CalendarDate
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    """Generate a short, prefixed unique identifier."""
    return f"{prefix}_{uuid4().hex[:12]}"


class AgentRole(StrEnum):
    """Roles in the travel planning agent swarm."""

    COORDINATOR = "coordinator"
    FLIGHTS = "flights"
    HOTELS = "hotels"
    ACTIVITIES = "activities"
    BOOKING = "booking"
    PAYMENT = "payment"


class AgentStatus(StrEnum):
    """Lifecycle states reported by agents in the Swarm UI."""

    IDLE = "idle"
    WORKING = "working"
    WAITING = "waiting"
    DONE = "done"
    ERROR = "error"


class MessageRole(StrEnum):
    """Sender role for chat messages."""

    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class BookingItemType(StrEnum):
    """Category of a bookable itinerary item."""

    FLIGHT = "flight"
    HOTEL = "hotel"
    ACTIVITY = "activity"


class BookingStatus(StrEnum):
    """Status of a booking record."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PaymentStatus(StrEnum):
    """Status of a payment session."""

    PENDING = "pending"
    REQUIRES_ACTION = "requires_action"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Coordinates(BaseModel):
    """Geographic coordinates for map display."""

    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)


class Location(BaseModel):
    """Named location with optional coordinates and address."""

    name: str = Field(min_length=1)
    city: str | None = None
    country: str | None = None
    address: str | None = None
    coordinates: Coordinates | None = None


class TripRequest(BaseModel):
    """Structured travel planning request extracted from user input."""

    origin: str | None = None
    destination: str = Field(min_length=1)
    start_date: CalendarDate | None = None
    end_date: CalendarDate | None = None
    travelers: int = Field(default=1, ge=1)
    budget: float | None = Field(default=None, gt=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    preferences: list[str] = Field(default_factory=list)
    notes: str | None = None

    @model_validator(mode="after")
    def validate_dates(self) -> TripRequest:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        self.currency = self.currency.upper()
        return self


class ChatMessage(BaseModel):
    """A single chat message in a planning session."""

    id: str = Field(default_factory=lambda: new_id("msg"))
    role: MessageRole
    content: str = Field(min_length=1)
    timestamp: datetime = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)


class FlightOption(BaseModel):
    """A flight proposal returned by a travel search provider."""

    id: str = Field(default_factory=lambda: new_id("flt"))
    airline: str = Field(min_length=1)
    flight_number: str = Field(min_length=1)
    origin: Location
    destination: Location
    departure_time: datetime
    arrival_time: datetime
    price: float = Field(ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    stops: int = Field(default=0, ge=0)
    cabin_class: str | None = None
    provider: str | None = None

    @model_validator(mode="after")
    def validate_flight(self) -> FlightOption:
        if self.arrival_time <= self.departure_time:
            raise ValueError("arrival_time must be after departure_time")
        self.currency = self.currency.upper()
        return self


class HotelOption(BaseModel):
    """A hotel or lodging proposal returned by a travel search provider."""

    id: str = Field(default_factory=lambda: new_id("htl"))
    name: str = Field(min_length=1)
    location: Location
    check_in: CalendarDate
    check_out: CalendarDate
    price_per_night: float = Field(ge=0)
    total_price: float = Field(ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    rating: float | None = Field(default=None, ge=0, le=5)
    amenities: list[str] = Field(default_factory=list)
    provider: str | None = None

    @model_validator(mode="after")
    def validate_hotel(self) -> HotelOption:
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        self.currency = self.currency.upper()
        return self


class ActivityOption(BaseModel):
    """An activity or experience proposal returned by a travel search provider."""

    id: str = Field(default_factory=lambda: new_id("act"))
    title: str = Field(min_length=1)
    description: str | None = None
    location: Location
    start_time: datetime | None = None
    end_time: datetime | None = None
    price: float = Field(ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    category: str | None = None
    provider: str | None = None

    @model_validator(mode="after")
    def validate_activity(self) -> ActivityOption:
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        self.currency = self.currency.upper()
        return self


class ItineraryDay(BaseModel):
    """A single day's schedule within a trip itinerary."""

    day_number: int = Field(ge=1)
    date: CalendarDate | None = None
    summary: str | None = None
    flights: list[FlightOption] = Field(default_factory=list)
    hotel: HotelOption | None = None
    activities: list[ActivityOption] = Field(default_factory=list)


class Itinerary(BaseModel):
    """Complete proposed itinerary for a planning session."""

    id: str = Field(default_factory=lambda: new_id("itn"))
    title: str = Field(min_length=1)
    destination: str = Field(min_length=1)
    days: list[ItineraryDay] = Field(default_factory=list)
    flights: list[FlightOption] = Field(default_factory=list)
    hotels: list[HotelOption] = Field(default_factory=list)
    activities: list[ActivityOption] = Field(default_factory=list)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    notes: str | None = None
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def normalize_currency(self) -> Itinerary:
        self.currency = self.currency.upper()
        return self

    @property
    def total_estimated_cost(self) -> float:
        flight_total = sum(f.price for f in self.flights)
        hotel_total = sum(h.total_price for h in self.hotels)
        activity_total = sum(a.price for a in self.activities)
        return round(flight_total + hotel_total + activity_total, 2)


class AgentEvent(BaseModel):
    """A status or activity event emitted by an agent for the Swarm UI."""

    id: str = Field(default_factory=lambda: new_id("evt"))
    session_id: str | None = None
    agent_name: str = Field(min_length=1)
    role: AgentRole
    status: AgentStatus
    summary: str = Field(min_length=1)
    timestamp: datetime = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)


class BookingItem(BaseModel):
    """A selected flight, hotel, or activity included in a booking."""

    item_id: str = Field(min_length=1)
    item_type: BookingItemType
    title: str = Field(min_length=1)
    unit_price: float = Field(ge=0)
    quantity: int = Field(default=1, ge=1)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    provider: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def normalize_currency(self) -> BookingItem:
        self.currency = self.currency.upper()
        return self

    @property
    def total_price(self) -> float:
        return round(self.unit_price * self.quantity, 2)

    @property
    def amount_cents(self) -> int:
        return round(self.total_price * 100)


class BookingRecord(BaseModel):
    """A booking created for one or more selected itinerary items."""

    id: str = Field(default_factory=lambda: new_id("bkg"))
    session_id: str = Field(min_length=1)
    items: list[BookingItem] = Field(min_length=1)
    status: BookingStatus = BookingStatus.PENDING
    currency: str = Field(default="USD", min_length=3, max_length=3)
    created_at: datetime = Field(default_factory=utc_now)
    error: str | None = None

    @model_validator(mode="after")
    def validate_currencies(self) -> BookingRecord:
        self.currency = self.currency.upper()
        mismatched = {item.currency for item in self.items if item.currency != self.currency}
        if mismatched:
            raise ValueError(
                f"BookingItem currencies {sorted(mismatched)} do not match booking currency "
                f"{self.currency}"
            )
        return self

    @property
    def total_amount(self) -> float:
        return round(sum(item.total_price for item in self.items), 2)

    @property
    def total_amount_cents(self) -> int:
        return sum(item.amount_cents for item in self.items)


class PaymentSession(BaseModel):
    """A payment checkout session (e.g. Stripe sandbox) for a booking."""

    id: str = Field(default_factory=lambda: new_id("pay"))
    session_id: str = Field(min_length=1)
    booking_id: str | None = None
    provider: str = Field(default="stripe", min_length=1)
    provider_session_id: str | None = None
    checkout_url: str | None = None
    amount: float = Field(ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    status: PaymentStatus = PaymentStatus.PENDING
    error: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def normalize_currency(self) -> PaymentSession:
        self.currency = self.currency.upper()
        return self


class SessionState(BaseModel):
    """Full state for a user's travel planning session."""

    session_id: str = Field(default_factory=lambda: new_id("ses"))
    trip_request: TripRequest | None = None
    messages: list[ChatMessage] = Field(default_factory=list)
    itinerary: Itinerary | None = None
    agent_events: list[AgentEvent] = Field(default_factory=list)
    bookings: list[BookingRecord] = Field(default_factory=list)
    payment: PaymentSession | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
