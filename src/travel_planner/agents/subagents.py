"""Specialized subagent runners and itinerary selection helpers."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from travel_planner.models import (
    ActivityOption,
    AgentEvent,
    AgentRole,
    AgentStatus,
    BookingItem,
    BookingItemType,
    ChatMessage,
    FlightOption,
    HotelOption,
    Itinerary,
    SessionState,
    TripRequest,
)
from travel_planner.protocols import TravelSearchProvider

AGENT_NAMES: dict[AgentRole, str] = {
    AgentRole.COORDINATOR: "coordinator",
    AgentRole.FLIGHTS: "flights-agent",
    AgentRole.HOTELS: "hotels-agent",
    AgentRole.ACTIVITIES: "activities-agent",
    AgentRole.BOOKING: "booking-agent",
    AgentRole.PAYMENT: "payment-agent",
}

EmitFn = Callable[..., AgentEvent]


class SubagentExecutionError(RuntimeError):
    """Raised when one or more subagents fail during an orchestrated step."""

    def __init__(self, errors: dict[AgentRole, Exception]) -> None:
        self.errors = dict(errors)
        details = "; ".join(f"{role.value}: {exc}" for role, exc in self.errors.items())
        super().__init__(f"Subagent execution failed ({details})")


@dataclass(frozen=True, slots=True)
class PlanResult:
    """Result returned after coordinating a trip planning or revision turn."""

    session: SessionState
    trip_request: TripRequest
    itinerary: Itinerary
    assistant_message: ChatMessage


def select_itinerary_items(
    itinerary: Itinerary,
    item_ids: Sequence[str],
) -> list[BookingItem]:
    """Convert selected flight, hotel, or activity IDs from an Itinerary into BookingItems."""
    if not item_ids:
        raise ValueError("At least one item_id must be selected")

    flights_by_id: dict[str, FlightOption] = {f.id: f for f in itinerary.flights}
    hotels_by_id: dict[str, HotelOption] = {h.id: h for h in itinerary.hotels}
    activities_by_id: dict[str, ActivityOption] = {a.id: a for a in itinerary.activities}

    for day in itinerary.days:
        for flight in day.flights:
            flights_by_id.setdefault(flight.id, flight)
        if day.hotel is not None:
            hotels_by_id.setdefault(day.hotel.id, day.hotel)
        for activity in day.activities:
            activities_by_id.setdefault(activity.id, activity)

    booking_items: list[BookingItem] = []
    missing_ids: list[str] = []

    for item_id in item_ids:
        if item_id in flights_by_id:
            flight = flights_by_id[item_id]
            booking_items.append(
                BookingItem(
                    item_id=flight.id,
                    item_type=BookingItemType.FLIGHT,
                    title=f"{flight.airline} {flight.flight_number}",
                    unit_price=flight.price,
                    currency=flight.currency,
                    provider=flight.provider,
                    metadata={
                        "origin": flight.origin.name,
                        "destination": flight.destination.name,
                    },
                )
            )
        elif item_id in hotels_by_id:
            hotel = hotels_by_id[item_id]
            booking_items.append(
                BookingItem(
                    item_id=hotel.id,
                    item_type=BookingItemType.HOTEL,
                    title=hotel.name,
                    unit_price=hotel.total_price,
                    currency=hotel.currency,
                    provider=hotel.provider,
                    metadata={
                        "check_in": hotel.check_in.isoformat(),
                        "check_out": hotel.check_out.isoformat(),
                    },
                )
            )
        elif item_id in activities_by_id:
            activity = activities_by_id[item_id]
            booking_items.append(
                BookingItem(
                    item_id=activity.id,
                    item_type=BookingItemType.ACTIVITY,
                    title=activity.title,
                    unit_price=activity.price,
                    currency=activity.currency,
                    provider=activity.provider,
                    metadata={"location": activity.location.name},
                )
            )
        else:
            missing_ids.append(item_id)

    if missing_ids:
        raise ValueError(f"Unknown itinerary item ID(s): {', '.join(missing_ids)}")

    return booking_items


async def run_flights_subagent(
    travel_provider: TravelSearchProvider,
    emit: EmitFn,
    session_id: str,
    request: TripRequest,
    *,
    is_revision: bool = False,
) -> list[FlightOption]:
    """Execute the flights search subagent and emit lifecycle events."""
    emit(
        session_id,
        role=AgentRole.FLIGHTS,
        status=AgentStatus.WORKING,
        summary=(
            f"Re-searching flights to {request.destination} for revision"
            if is_revision
            else f"Searching flights to {request.destination}"
        ),
        metadata={
            "destination": request.destination,
            "origin": request.origin,
            "is_revision": is_revision,
        },
    )
    try:
        flights = await travel_provider.search_flights(request)
    except Exception as exc:
        emit(
            session_id,
            role=AgentRole.FLIGHTS,
            status=AgentStatus.ERROR,
            summary=f"Flight search failed: {exc}",
            metadata={"error": str(exc), "is_revision": is_revision},
        )
        raise

    summary = (
        f"Found {len(flights)} flight option(s)"
        if flights
        else f"No matching flights found for {request.destination}"
    )
    emit(
        session_id,
        role=AgentRole.FLIGHTS,
        status=AgentStatus.DONE,
        summary=summary,
        metadata={"count": len(flights), "is_revision": is_revision},
    )
    return flights


async def run_hotels_subagent(
    travel_provider: TravelSearchProvider,
    emit: EmitFn,
    session_id: str,
    request: TripRequest,
    *,
    is_revision: bool = False,
) -> list[HotelOption]:
    """Execute the hotels search subagent and emit lifecycle events."""
    emit(
        session_id,
        role=AgentRole.HOTELS,
        status=AgentStatus.WORKING,
        summary=(
            f"Re-searching hotels in {request.destination} for revision"
            if is_revision
            else f"Searching hotels in {request.destination}"
        ),
        metadata={"destination": request.destination, "is_revision": is_revision},
    )
    try:
        hotels = await travel_provider.search_hotels(request)
    except Exception as exc:
        emit(
            session_id,
            role=AgentRole.HOTELS,
            status=AgentStatus.ERROR,
            summary=f"Hotel search failed: {exc}",
            metadata={"error": str(exc), "is_revision": is_revision},
        )
        raise

    summary = (
        f"Found {len(hotels)} hotel option(s)"
        if hotels
        else f"No matching hotels found in {request.destination}"
    )
    emit(
        session_id,
        role=AgentRole.HOTELS,
        status=AgentStatus.DONE,
        summary=summary,
        metadata={"count": len(hotels), "is_revision": is_revision},
    )
    return hotels


async def run_activities_subagent(
    travel_provider: TravelSearchProvider,
    emit: EmitFn,
    session_id: str,
    request: TripRequest,
    *,
    is_revision: bool = False,
) -> list[ActivityOption]:
    """Execute the activities search subagent and emit lifecycle events."""
    emit(
        session_id,
        role=AgentRole.ACTIVITIES,
        status=AgentStatus.WORKING,
        summary=(
            f"Re-searching activities in {request.destination} for revision"
            if is_revision
            else f"Searching activities in {request.destination}"
        ),
        metadata={"destination": request.destination, "is_revision": is_revision},
    )
    try:
        activities = await travel_provider.search_activities(request)
    except Exception as exc:
        emit(
            session_id,
            role=AgentRole.ACTIVITIES,
            status=AgentStatus.ERROR,
            summary=f"Activity search failed: {exc}",
            metadata={"error": str(exc), "is_revision": is_revision},
        )
        raise

    summary = (
        f"Found {len(activities)} activity option(s)"
        if activities
        else f"No matching activities found in {request.destination}"
    )
    emit(
        session_id,
        role=AgentRole.ACTIVITIES,
        status=AgentStatus.DONE,
        summary=summary,
        metadata={"count": len(activities), "is_revision": is_revision},
    )
    return activities


def resolve_booking(state: SessionState, booking_id: str | None) -> Any:
    """Resolve the target booking from session state by ID or default to latest."""
    if not state.bookings:
        raise ValueError(f"No bookings exist for session {state.session_id}")
    if booking_id is None:
        return state.bookings[-1]
    for booking in state.bookings:
        if booking.id == booking_id:
            return booking
    raise LookupError(f"Booking not found: {booking_id}")
