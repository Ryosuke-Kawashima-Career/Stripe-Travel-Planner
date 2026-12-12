"""Coordinator and subagent orchestrator with live Swarm event streaming."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from typing import Any

from travel_planner.agents.event_bus import AgentEventBus
from travel_planner.agents.revision import (
    RevisionPlan,
    analyze_revision,
    apply_activity_reschedule,
    apply_price_preference,
    merge_activity_options,
)
from travel_planner.agents.subagents import (
    AGENT_NAMES,
    PlanResult,
    SubagentExecutionError,
    resolve_booking,
    run_activities_subagent,
    run_flights_subagent,
    run_hotels_subagent,
    select_itinerary_items,
)
from travel_planner.models import (
    ActivityOption,
    AgentEvent,
    AgentRole,
    AgentStatus,
    BookingItem,
    BookingRecord,
    BookingStatus,
    ChatMessage,
    FlightOption,
    HotelOption,
    Itinerary,
    MessageRole,
    PaymentSession,
    PaymentStatus,
    TripRequest,
)
from travel_planner.protocols import (
    LLMPlannerProvider,
    PaymentProvider,
    ProviderError,
    TravelSearchProvider,
)
from travel_planner.session_store import InMemorySessionStore

__all__ = [
    "AGENT_NAMES",
    "PlanResult",
    "SubagentExecutionError",
    "TravelOrchestrator",
    "select_itinerary_items",
]


class TravelOrchestrator:
    """Coordinates travel planning, revision, booking, and payment via specialized subagents."""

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

        revision_plan: RevisionPlan | None = None
        if is_revision and state.itinerary is not None:
            revision_plan = analyze_revision(
                content,
                state.trip_request,
                trip_request,
                state.itinerary,
            )
            if (
                revision_plan.budget_limit is not None
                and trip_request.budget != revision_plan.budget_limit
            ):
                trip_request = trip_request.model_copy(
                    update={"budget": revision_plan.budget_limit}
                )
                self._session_store.set_trip_request(session_id, trip_request)

            flights, hotels, activities = await self._execute_revision_search(
                session_id,
                trip_request,
                state.itinerary,
                revision_plan,
            )
        else:
            flights, hotels, activities = await self._execute_initial_search(
                session_id,
                trip_request,
            )

        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WORKING,
            summary=(
                f"Updating itinerary for {trip_request.destination}"
                if is_revision
                else f"Assembling itinerary for {trip_request.destination}"
            ),
            metadata={
                "phase": "build_itinerary",
                "is_revision": is_revision,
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
            if revision_plan is not None and revision_plan.reschedule is not None:
                itinerary = apply_activity_reschedule(itinerary, revision_plan.reschedule)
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
            summary=(
                f"Updated itinerary ready for {trip_request.destination}"
                if is_revision
                else f"Itinerary ready for {trip_request.destination}"
            ),
            metadata={
                "phase": "complete",
                "is_revision": is_revision,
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

    async def _execute_initial_search(
        self,
        session_id: str,
        trip_request: TripRequest,
    ) -> tuple[list[FlightOption], list[HotelOption], list[ActivityOption]]:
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
        results = await self._dispatch_search_roles(
            session_id,
            trip_request,
            (AgentRole.FLIGHTS, AgentRole.HOTELS, AgentRole.ACTIVITIES),
            is_revision=False,
        )
        return (
            results[AgentRole.FLIGHTS],
            results[AgentRole.HOTELS],
            results[AgentRole.ACTIVITIES],
        )

    async def _execute_revision_search(
        self,
        session_id: str,
        trip_request: TripRequest,
        existing_itinerary: Itinerary,
        plan: RevisionPlan,
    ) -> tuple[list[FlightOption], list[HotelOption], list[ActivityOption]]:
        flights = [f.model_copy(deep=True) for f in existing_itinerary.flights]
        hotels = [h.model_copy(deep=True) for h in existing_itinerary.hotels]
        activities = [a.model_copy(deep=True) for a in existing_itinerary.activities]

        if not plan.target_roles:
            self._emit(
                session_id,
                role=AgentRole.COORDINATOR,
                status=AgentStatus.WORKING,
                summary=f"Revising itinerary: {plan.reason}",
                metadata={
                    "phase": "revision_reschedule",
                    "is_revision": True,
                    "subagents": [],
                    "preserved": [role.value for role in plan.preserved_roles],
                },
            )
            return flights, hotels, activities

        self._emit(
            session_id,
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WAITING,
            summary=f"Revising itinerary: {plan.reason}",
            metadata={
                "phase": "revision_search",
                "is_revision": True,
                "destination": trip_request.destination,
                "subagents": [role.value for role in plan.target_roles],
                "preserved": [role.value for role in plan.preserved_roles],
                "budget_limit": plan.budget_limit,
            },
        )

        results = await self._dispatch_search_roles(
            session_id,
            trip_request,
            plan.target_roles,
            is_revision=True,
        )
        if AgentRole.FLIGHTS in results:
            flights = results[AgentRole.FLIGHTS]
        if AgentRole.HOTELS in results:
            hotels = results[AgentRole.HOTELS]
        if AgentRole.ACTIVITIES in results:
            searched = results[AgentRole.ACTIVITIES]
            activities = (
                merge_activity_options(activities, searched)
                if plan.merge_activities
                else searched
            )

        return apply_price_preference(
            flights=flights,
            hotels=hotels,
            activities=activities,
            plan=plan,
        )

    async def _dispatch_search_roles(
        self,
        session_id: str,
        trip_request: TripRequest,
        roles: Sequence[AgentRole],
        *,
        is_revision: bool,
    ) -> dict[AgentRole, Any]:
        tasks: list[Any] = []
        for role in roles:
            if role == AgentRole.FLIGHTS:
                tasks.append(
                    run_flights_subagent(
                        self._travel_provider,
                        self._emit,
                        session_id,
                        trip_request,
                        is_revision=is_revision,
                    )
                )
            elif role == AgentRole.HOTELS:
                tasks.append(
                    run_hotels_subagent(
                        self._travel_provider,
                        self._emit,
                        session_id,
                        trip_request,
                        is_revision=is_revision,
                    )
                )
            elif role == AgentRole.ACTIVITIES:
                tasks.append(
                    run_activities_subagent(
                        self._travel_provider,
                        self._emit,
                        session_id,
                        trip_request,
                        is_revision=is_revision,
                    )
                )

        raw_results = await asyncio.gather(*tasks, return_exceptions=True)
        errors: dict[AgentRole, Exception] = {}
        resolved: dict[AgentRole, Any] = {}
        for role, res in zip(roles, raw_results, strict=True):
            if isinstance(res, BaseException):
                if not isinstance(res, Exception):
                    raise res
                errors[role] = res
            else:
                resolved[role] = res

        if errors:
            failed_names = ", ".join(role.value for role in errors)
            self._emit(
                session_id,
                role=AgentRole.COORDINATOR,
                status=AgentStatus.ERROR,
                summary=f"Travel search failed for: {failed_names}",
                metadata={
                    "phase": "revision_search" if is_revision else "search",
                    "is_revision": is_revision,
                    "failed_roles": [role.value for role in errors],
                    "errors": {role.value: str(exc) for role, exc in errors.items()},
                },
            )
            raise SubagentExecutionError(errors)

        return resolved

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
        booking = resolve_booking(state, booking_id)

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
