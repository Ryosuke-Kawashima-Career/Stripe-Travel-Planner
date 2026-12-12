"""Coordinator and subagent orchestrator with live Swarm event streaming."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any

from travel_planner.agents.event_bus import AgentEventBus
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
    FlightOption,
    HotelOption,
    Itinerary,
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
from travel_planner.session_store import InMemorySessionStore

AGENT_NAMES: dict[AgentRole, str] = {
    AgentRole.COORDINATOR: "coordinator",
    AgentRole.FLIGHTS: "flights-agent",
    AgentRole.HOTELS: "hotels-agent",
    AgentRole.ACTIVITIES: "activities-agent",
    AgentRole.BOOKING: "booking-agent",
    AgentRole.PAYMENT: "payment-agent",
}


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


class TravelOrchestrator:
    """Coordinates travel planning, booking, and payment via specialized subagents."""

    def __init__(
        self,
        *,
        session_store: InMemorySessionStore,
        travel_provider: TravelSearchProvider,
        llm_planner: LLMPlannerProvider,
        payment_provider: PaymentProvider | None = None,
        event_bus: AgentEventBus | None = None,
    ) -> None:
        self._session_store = session_store
        self._travel_provider = travel_provider
        self._llm_planner = llm_planner
        self._payment_provider = payment_provider
        self._event_bus = event_bus or AgentEventBus()

    @property
    def event_bus(self) -> AgentEventBus:
        """Expose the underlying event bus for live subscriptions."""
        return self._event_bus

    def subscribe(
        self,
        session_id: str,
        *,
        include_history: bool = True,
    ) -> AsyncIterator[AgentEvent]:
        """Subscribe to live (and optionally historical) AgentEvents for a session."""
        state = self._session_store.require_session(session_id)
        replay = state.agent_events if include_history else ()
        return self._event_bus.subscribe(session_id, replay_events=replay)

    def _emit(
        self,
        session_id: str,
        *,
        role: AgentRole,
        status: AgentStatus,
        summary: str,
        metadata: dict[str, Any] | None = None,
    ) -> AgentEvent:
        event = AgentEvent(
            session_id=session_id,
            agent_name=AGENT_NAMES[role],
            role=role,
            status=status,
            summary=summary,
            metadata=metadata or {},
        )
        stored = self._session_store.add_agent_event(session_id, event)
        self._event_bus.publish(session_id, stored)
        return stored

    async def plan_trip(self, session_id: str, user_message: str) -> PlanResult:
        """Process a user travel request or feedback message and coordinate subagents."""
        content = user_message.strip()
        if not content:
            raise ValueError("user_message must not be empty")

        state = self._session_store.require_session(session_id)
        is_revision = state.itinerary is not None

        self._session_store.add_message(
            session_id,
            ChatMessage(role=MessageRole.USER, content=content),
        )
        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WORKING,
            summary=(
                "Analyzing feedback to update travel plan"
                if is_revision
                else "Analyzing travel request and planning subagent tasks"
            ),
            metadata={"phase": "parse_request", "is_revision": is_revision},
        )

        try:
            trip_request = await self._llm_planner.parse_trip_request(
                content,
                current_request=state.trip_request,
            )
        except Exception as exc:
            self._emit(
                session_id,
                role=AgentRole.COORDINATOR,
                status=AgentStatus.ERROR,
                summary=f"Failed to parse travel request: {exc}",
                metadata={"phase": "parse_request", "error": str(exc)},
            )
            raise

        self._session_store.set_trip_request(session_id, trip_request)
        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WAITING,
            summary=(
                f"Delegating flights, hotels, and activities search for "
                f"{trip_request.destination}"
            ),
            metadata={
                "phase": "search",
                "destination": trip_request.destination,
                "subagents": [
                    AgentRole.FLIGHTS.value,
                    AgentRole.HOTELS.value,
                    AgentRole.ACTIVITIES.value,
                ],
            },
        )

        flights_res, hotels_res, activities_res = await asyncio.gather(
            self._run_flights_subagent(session_id, trip_request),
            self._run_hotels_subagent(session_id, trip_request),
            self._run_activities_subagent(session_id, trip_request),
            return_exceptions=True,
        )

        errors: dict[AgentRole, Exception] = {}
        if isinstance(flights_res, BaseException):
            if not isinstance(flights_res, Exception):
                raise flights_res
            errors[AgentRole.FLIGHTS] = flights_res
        if isinstance(hotels_res, BaseException):
            if not isinstance(hotels_res, Exception):
                raise hotels_res
            errors[AgentRole.HOTELS] = hotels_res
        if isinstance(activities_res, BaseException):
            if not isinstance(activities_res, Exception):
                raise activities_res
            errors[AgentRole.ACTIVITIES] = activities_res

        if errors:
            failed_names = ", ".join(role.value for role in errors)
            self._emit(
                session_id,
                role=AgentRole.COORDINATOR,
                status=AgentStatus.ERROR,
                summary=f"Travel search failed for: {failed_names}",
                metadata={
                    "phase": "search",
                    "failed_roles": [role.value for role in errors],
                    "errors": {role.value: str(exc) for role, exc in errors.items()},
                },
            )
            raise SubagentExecutionError(errors)

        flights = flights_res
        hotels = hotels_res
        activities = activities_res

        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WORKING,
            summary=f"Assembling itinerary for {trip_request.destination}",
            metadata={
                "phase": "build_itinerary",
                "flights": len(flights),
                "hotels": len(hotels),
                "activities": len(activities),
            },
        )

        try:
            itinerary = await self._llm_planner.build_itinerary(
                trip_request,
                flights,
                hotels,
                activities,
                feedback=content if is_revision else None,
            )
            stored_itinerary = self._session_store.set_itinerary(session_id, itinerary)
            updated_session = self._session_store.require_session(session_id)
            reply_text = await self._llm_planner.reply(updated_session, content)
        except Exception as exc:
            self._emit(
                session_id,
                role=AgentRole.COORDINATOR,
                status=AgentStatus.ERROR,
                summary=f"Failed to build itinerary: {exc}",
                metadata={"phase": "build_itinerary", "error": str(exc)},
            )
            raise

        assistant_message = self._session_store.add_message(
            session_id,
            ChatMessage(role=MessageRole.ASSISTANT, content=reply_text),
        )
        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.DONE,
            summary=f"Itinerary ready for {trip_request.destination}",
            metadata={
                "phase": "complete",
                "itinerary_id": stored_itinerary.id,
                "total_estimated_cost": stored_itinerary.total_estimated_cost,
            },
        )

        final_session = self._session_store.require_session(session_id)
        return PlanResult(
            session=final_session,
            trip_request=trip_request,
            itinerary=stored_itinerary,
            assistant_message=assistant_message,
        )

    async def create_booking(
        self,
        session_id: str,
        items: Sequence[BookingItem],
        *,
        currency: str | None = None,
    ) -> BookingRecord:
        """Delegate booking creation for selected flights, hotels, and activities."""
        self._session_store.require_session(session_id)

        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WORKING,
            summary="Coordinating booking for selected itinerary items",
            metadata={"phase": "booking", "item_count": len(items)},
        )
        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WAITING,
            summary="Delegating booking preparation to booking agent",
            metadata={"phase": "booking", "subagents": [AgentRole.BOOKING.value]},
        )
        self._emit(
            session_id,
            role=AgentRole.BOOKING,
            status=AgentStatus.WORKING,
            summary=f"Validating and preparing {len(items)} selected item(s) for booking",
            metadata={"item_count": len(items)},
        )

        try:
            item_list = list(items)
            if not item_list:
                raise ValueError("At least one booking item is required")
            resolved_currency = (currency or item_list[0].currency).upper()
            record = BookingRecord(
                session_id=session_id,
                items=item_list,
                status=BookingStatus.PENDING,
                currency=resolved_currency,
            )
            stored = self._session_store.add_booking(session_id, record)
        except Exception as exc:
            self._emit(
                session_id,
                role=AgentRole.BOOKING,
                status=AgentStatus.ERROR,
                summary=f"Booking preparation failed: {exc}",
                metadata={"error": str(exc)},
            )
            self._emit(
                session_id,
                role=AgentRole.COORDINATOR,
                status=AgentStatus.ERROR,
                summary=f"Booking failed: {exc}",
                metadata={"phase": "booking", "error": str(exc)},
            )
            raise

        self._emit(
            session_id,
            role=AgentRole.BOOKING,
            status=AgentStatus.DONE,
            summary=(
                f"Prepared booking {stored.id} ({len(stored.items)} item(s), "
                f"{stored.total_amount:.2f} {stored.currency})"
            ),
            metadata={
                "booking_id": stored.id,
                "item_count": len(stored.items),
                "total_amount": stored.total_amount,
                "currency": stored.currency,
            },
        )
        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.DONE,
            summary=f"Booking {stored.id} ready for checkout",
            metadata={"phase": "booking", "booking_id": stored.id},
        )
        return stored

    async def initiate_payment(
        self,
        session_id: str,
        *,
        success_url: str,
        cancel_url: str,
        booking_id: str | None = None,
    ) -> PaymentSession:
        """Delegate checkout session creation to the payment subagent."""
        state = self._session_store.require_session(session_id)
        booking = self._resolve_booking(state, booking_id)

        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WORKING,
            summary=f"Coordinating payment for booking {booking.id}",
            metadata={"phase": "payment", "booking_id": booking.id},
        )
        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WAITING,
            summary="Delegating checkout session creation to payment agent",
            metadata={
                "phase": "payment",
                "booking_id": booking.id,
                "subagents": [AgentRole.PAYMENT.value],
            },
        )
        self._emit(
            session_id,
            role=AgentRole.PAYMENT,
            status=AgentStatus.WORKING,
            summary=(
                f"Creating checkout session for {booking.total_amount:.2f} {booking.currency}"
            ),
            metadata={
                "booking_id": booking.id,
                "amount": booking.total_amount,
                "currency": booking.currency,
            },
        )

        if self._payment_provider is None:
            err = ProviderError(
                "payment",
                "Payment provider is not configured",
                code="payment_provider_missing",
            )
            self._emit(
                session_id,
                role=AgentRole.PAYMENT,
                status=AgentStatus.ERROR,
                summary=str(err),
                metadata={"booking_id": booking.id, "error": str(err)},
            )
            self._emit(
                session_id,
                role=AgentRole.COORDINATOR,
                status=AgentStatus.ERROR,
                summary=f"Payment failed: {err}",
                metadata={"phase": "payment", "booking_id": booking.id, "error": str(err)},
            )
            raise err

        try:
            payment = await self._payment_provider.create_checkout_session(
                session_id,
                booking,
                success_url=success_url,
                cancel_url=cancel_url,
            )
        except Exception as exc:
            self._emit(
                session_id,
                role=AgentRole.PAYMENT,
                status=AgentStatus.ERROR,
                summary=f"Checkout session creation failed: {exc}",
                metadata={"booking_id": booking.id, "error": str(exc)},
            )
            self._emit(
                session_id,
                role=AgentRole.COORDINATOR,
                status=AgentStatus.ERROR,
                summary=f"Payment failed for booking {booking.id}: {exc}",
                metadata={"phase": "payment", "booking_id": booking.id, "error": str(exc)},
            )
            raise

        stored_payment = self._session_store.set_payment(session_id, payment)
        if stored_payment.status == PaymentStatus.FAILED:
            error_msg = stored_payment.error or "Payment session failed"
            self._emit(
                session_id,
                role=AgentRole.PAYMENT,
                status=AgentStatus.ERROR,
                summary=error_msg,
                metadata={
                    "payment_id": stored_payment.id,
                    "booking_id": booking.id,
                    "status": stored_payment.status.value,
                },
            )
            self._emit(
                session_id,
                role=AgentRole.COORDINATOR,
                status=AgentStatus.ERROR,
                summary=f"Payment failed for booking {booking.id}: {error_msg}",
                metadata={
                    "phase": "payment",
                    "payment_id": stored_payment.id,
                    "booking_id": booking.id,
                },
            )
            return stored_payment

        self._emit(
            session_id,
            role=AgentRole.PAYMENT,
            status=AgentStatus.DONE,
            summary=f"Checkout session ready ({stored_payment.status.value})",
            metadata={
                "payment_id": stored_payment.id,
                "booking_id": booking.id,
                "provider_session_id": stored_payment.provider_session_id,
                "checkout_url": stored_payment.checkout_url,
                "status": stored_payment.status.value,
            },
        )
        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.DONE,
            summary=f"Payment session {stored_payment.id} initiated for booking {booking.id}",
            metadata={
                "phase": "payment",
                "payment_id": stored_payment.id,
                "booking_id": booking.id,
            },
        )
        return stored_payment

    async def refresh_payment_status(self, session_id: str) -> PaymentSession:
        """Query the payment provider for the latest payment status and emit updates."""
        state = self._session_store.require_session(session_id)
        if state.payment is None or not state.payment.provider_session_id:
            raise ValueError(f"No active provider payment session for {session_id}")
        if self._payment_provider is None:
            raise ProviderError(
                "payment",
                "Payment provider is not configured",
                code="payment_provider_missing",
            )

        provider_session_id = state.payment.provider_session_id
        self._emit(
            session_id,
            role=AgentRole.PAYMENT,
            status=AgentStatus.WORKING,
            summary=f"Checking payment status for {provider_session_id}",
            metadata={"provider_session_id": provider_session_id},
        )

        try:
            updated = await self._payment_provider.get_payment_status(provider_session_id)
        except Exception as exc:
            self._emit(
                session_id,
                role=AgentRole.PAYMENT,
                status=AgentStatus.ERROR,
                summary=f"Failed to check payment status: {exc}",
                metadata={"provider_session_id": provider_session_id, "error": str(exc)},
            )
            raise

        stored = self._session_store.set_payment(session_id, updated)
        status = (
            AgentStatus.ERROR
            if stored.status == PaymentStatus.FAILED
            else AgentStatus.DONE
        )
        summary = (
            stored.error or "Payment failed"
            if stored.status == PaymentStatus.FAILED
            else f"Payment status updated: {stored.status.value}"
        )
        self._emit(
            session_id,
            role=AgentRole.PAYMENT,
            status=status,
            summary=summary,
            metadata={
                "payment_id": stored.id,
                "provider_session_id": stored.provider_session_id,
                "status": stored.status.value,
            },
        )
        return stored

    async def _run_flights_subagent(
        self,
        session_id: str,
        request: TripRequest,
    ) -> list[FlightOption]:
        self._emit(
            session_id,
            role=AgentRole.FLIGHTS,
            status=AgentStatus.WORKING,
            summary=f"Searching flights to {request.destination}",
            metadata={"destination": request.destination, "origin": request.origin},
        )
        try:
            flights = await self._travel_provider.search_flights(request)
        except Exception as exc:
            self._emit(
                session_id,
                role=AgentRole.FLIGHTS,
                status=AgentStatus.ERROR,
                summary=f"Flight search failed: {exc}",
                metadata={"error": str(exc)},
            )
            raise

        summary = (
            f"Found {len(flights)} flight option(s)"
            if flights
            else f"No matching flights found for {request.destination}"
        )
        self._emit(
            session_id,
            role=AgentRole.FLIGHTS,
            status=AgentStatus.DONE,
            summary=summary,
            metadata={"count": len(flights)},
        )
        return flights

    async def _run_hotels_subagent(
        self,
        session_id: str,
        request: TripRequest,
    ) -> list[HotelOption]:
        self._emit(
            session_id,
            role=AgentRole.HOTELS,
            status=AgentStatus.WORKING,
            summary=f"Searching hotels in {request.destination}",
            metadata={"destination": request.destination},
        )
        try:
            hotels = await self._travel_provider.search_hotels(request)
        except Exception as exc:
            self._emit(
                session_id,
                role=AgentRole.HOTELS,
                status=AgentStatus.ERROR,
                summary=f"Hotel search failed: {exc}",
                metadata={"error": str(exc)},
            )
            raise

        summary = (
            f"Found {len(hotels)} hotel option(s)"
            if hotels
            else f"No matching hotels found in {request.destination}"
        )
        self._emit(
            session_id,
            role=AgentRole.HOTELS,
            status=AgentStatus.DONE,
            summary=summary,
            metadata={"count": len(hotels)},
        )
        return hotels

    async def _run_activities_subagent(
        self,
        session_id: str,
        request: TripRequest,
    ) -> list[ActivityOption]:
        self._emit(
            session_id,
            role=AgentRole.ACTIVITIES,
            status=AgentStatus.WORKING,
            summary=f"Searching activities in {request.destination}",
            metadata={"destination": request.destination},
        )
        try:
            activities = await self._travel_provider.search_activities(request)
        except Exception as exc:
            self._emit(
                session_id,
                role=AgentRole.ACTIVITIES,
                status=AgentStatus.ERROR,
                summary=f"Activity search failed: {exc}",
                metadata={"error": str(exc)},
            )
            raise

        summary = (
            f"Found {len(activities)} activity option(s)"
            if activities
            else f"No matching activities found in {request.destination}"
        )
        self._emit(
            session_id,
            role=AgentRole.ACTIVITIES,
            status=AgentStatus.DONE,
            summary=summary,
            metadata={"count": len(activities)},
        )
        return activities

    @staticmethod
    def _resolve_booking(state: SessionState, booking_id: str | None) -> BookingRecord:
        if not state.bookings:
            raise ValueError(f"No bookings exist for session {state.session_id}")
        if booking_id is None:
            return state.bookings[-1]
        for booking in state.bookings:
            if booking.id == booking_id:
                return booking
        raise LookupError(f"Booking not found: {booking_id}")
