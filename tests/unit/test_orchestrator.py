"""Offline unit tests for the agentic orchestrator and live Swarm event bus."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime

import pytest

from travel_planner.agents import (
    AgentEventBus,
    SubagentExecutionError,
    TravelOrchestrator,
    select_itinerary_items,
)
from travel_planner.models import (
    ActivityOption,
    AgentEvent,
    AgentRole,
    AgentStatus,
    BookingItem,
    BookingItemType,
    BookingRecord,
    BookingStatus,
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
from travel_planner.protocols import ProviderError
from travel_planner.session_store import InMemorySessionStore, SessionNotFoundError


def _sample_flight() -> FlightOption:
    return FlightOption(
        id="flt_tokyo_1",
        airline="ANA",
        flight_number="NH7",
        origin=Location(
            name="SFO",
            city="San Francisco",
            coordinates=Coordinates(latitude=37.6213, longitude=-122.379),
        ),
        destination=Location(
            name="NRT",
            city="Tokyo",
            coordinates=Coordinates(latitude=35.772, longitude=140.3929),
        ),
        departure_time=datetime(2026, 10, 1, 12, 0, tzinfo=UTC),
        arrival_time=datetime(2026, 10, 2, 6, 0, tzinfo=UTC),
        price=820.0,
        provider="fake-air",
    )


def _sample_hotel() -> HotelOption:
    return HotelOption(
        id="htl_tokyo_1",
        name="Shinjuku Granbell Hotel",
        location=Location(
            name="Shinjuku",
            city="Tokyo",
            coordinates=Coordinates(latitude=35.6951, longitude=139.7044),
        ),
        check_in=date(2026, 10, 2),
        check_out=date(2026, 10, 5),
        price_per_night=180.0,
        total_price=540.0,
        rating=4.5,
        provider="fake-stays",
    )


def _sample_activity() -> ActivityOption:
    return ActivityOption(
        id="act_tokyo_1",
        title="TeamLab Planets",
        description="Immersive digital art museum in Toyosu",
        location=Location(
            name="Toyosu",
            city="Tokyo",
            coordinates=Coordinates(latitude=35.6491, longitude=139.7898),
        ),
        start_time=datetime(2026, 10, 3, 10, 0, tzinfo=UTC),
        end_time=datetime(2026, 10, 3, 12, 0, tzinfo=UTC),
        price=35.0,
        category="museum",
        provider="fake-experiences",
    )


class FakeTravelSearchProvider:
    def __init__(
        self,
        *,
        flights: list[FlightOption] | None = None,
        hotels: list[HotelOption] | None = None,
        activities: list[ActivityOption] | None = None,
        flights_error: Exception | None = None,
        hotels_error: Exception | None = None,
        activities_error: Exception | None = None,
    ) -> None:
        self._flights = [_sample_flight()] if flights is None else flights
        self._hotels = [_sample_hotel()] if hotels is None else hotels
        self._activities = [_sample_activity()] if activities is None else activities
        self._flights_error = flights_error
        self._hotels_error = hotels_error
        self._activities_error = activities_error
        self.calls: list[str] = []

    async def search_flights(self, request: TripRequest) -> list[FlightOption]:
        self.calls.append(f"flights:{request.destination}")
        await asyncio.sleep(0)
        if self._flights_error is not None:
            raise self._flights_error
        return list(self._flights)

    async def search_hotels(self, request: TripRequest) -> list[HotelOption]:
        self.calls.append(f"hotels:{request.destination}")
        await asyncio.sleep(0)
        if self._hotels_error is not None:
            raise self._hotels_error
        return list(self._hotels)

    async def search_activities(self, request: TripRequest) -> list[ActivityOption]:
        self.calls.append(f"activities:{request.destination}")
        await asyncio.sleep(0)
        if self._activities_error is not None:
            raise self._activities_error
        return list(self._activities)


class FakeLLMPlannerProvider:
    def __init__(
        self,
        *,
        parse_error: Exception | None = None,
        build_error: Exception | None = None,
        reply_error: Exception | None = None,
    ) -> None:
        self._parse_error = parse_error
        self._build_error = build_error
        self._reply_error = reply_error
        self.parse_calls: list[tuple[str, TripRequest | None]] = []
        self.build_calls: list[str | None] = []

    async def parse_trip_request(
        self,
        message: str,
        current_request: TripRequest | None = None,
    ) -> TripRequest:
        self.parse_calls.append((message, current_request))
        if self._parse_error is not None:
            raise self._parse_error
        if current_request is not None:
            return current_request.model_copy(update={"notes": message})
        return TripRequest(
            origin="SFO",
            destination="Tokyo",
            start_date=date(2026, 10, 1),
            end_date=date(2026, 10, 5),
            travelers=1,
            budget=2000.0,
        )

    async def build_itinerary(
        self,
        request: TripRequest,
        flights: list[FlightOption],
        hotels: list[HotelOption],
        activities: list[ActivityOption],
        feedback: str | None = None,
    ) -> Itinerary:
        self.build_calls.append(feedback)
        if self._build_error is not None:
            raise self._build_error
        return Itinerary(
            title=f"{request.destination} Adventure",
            destination=request.destination,
            flights=flights,
            hotels=hotels,
            activities=activities,
            days=[
                ItineraryDay(
                    day_number=1,
                    date=date(2026, 10, 2),
                    summary="Arrive and check in",
                    flights=flights,
                    hotel=hotels[0] if hotels else None,
                    activities=activities,
                )
            ],
            notes=feedback,
        )

    async def reply(self, session: SessionState, user_message: str) -> str:
        if self._reply_error is not None:
            raise self._reply_error
        dest = session.itinerary.destination if session.itinerary else "your trip"
        return f"Prepared an itinerary for {dest} based on: {user_message}"


class FakePaymentProvider:
    def __init__(
        self,
        *,
        create_error: Exception | None = None,
        status_error: Exception | None = None,
        initial_status: PaymentStatus = PaymentStatus.REQUIRES_ACTION,
        refreshed_status: PaymentStatus = PaymentStatus.SUCCEEDED,
    ) -> None:
        self._create_error = create_error
        self._status_error = status_error
        self._initial_status = initial_status
        self._refreshed_status = refreshed_status
        self._sessions: dict[str, PaymentSession] = {}

    async def create_checkout_session(
        self,
        session_id: str,
        booking: BookingRecord,
        *,
        success_url: str,
        cancel_url: str,
    ) -> PaymentSession:
        if self._create_error is not None:
            raise self._create_error
        provider_id = f"cs_test_{booking.id}"
        payment = PaymentSession(
            session_id=session_id,
            booking_id=booking.id,
            provider="stripe",
            provider_session_id=provider_id,
            checkout_url=f"https://checkout.stripe.test/pay/{provider_id}",
            amount=booking.total_amount,
            currency=booking.currency,
            status=self._initial_status,
            error="Card declined" if self._initial_status == PaymentStatus.FAILED else None,
        )
        self._sessions[provider_id] = payment
        return payment

    async def get_payment_status(self, provider_session_id: str) -> PaymentSession:
        if self._status_error is not None:
            raise self._status_error
        existing = self._sessions[provider_session_id]
        updated = existing.model_copy(
            update={
                "status": self._refreshed_status,
                "error": "Payment failed" if self._refreshed_status == PaymentStatus.FAILED else None,
            }
        )
        self._sessions[provider_session_id] = updated
        return updated


def test_plan_trip_emits_coordinator_and_subagent_lifecycle_events() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        session = store.create_session("ses_plan_1")
        travel = FakeTravelSearchProvider()
        llm = FakeLLMPlannerProvider()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=travel,
            llm_planner=llm,
        )

        result = await orchestrator.plan_trip(session.session_id, "Plan a 4-day trip to Tokyo")

        assert result.trip_request.destination == "Tokyo"
        assert result.itinerary.destination == "Tokyo"
        assert result.itinerary.total_estimated_cost == 1395.0
        assert result.assistant_message.role == MessageRole.ASSISTANT
        assert "Tokyo" in result.assistant_message.content

        stored = store.require_session(session.session_id)
        assert [m.role for m in stored.messages] == [MessageRole.USER, MessageRole.ASSISTANT]
        assert stored.itinerary is not None

        events_by_role: dict[AgentRole, list[AgentStatus]] = {}
        for event in stored.agent_events:
            events_by_role.setdefault(event.role, []).append(event.status)

        assert events_by_role[AgentRole.COORDINATOR] == [
            AgentStatus.WORKING,
            AgentStatus.WAITING,
            AgentStatus.WORKING,
            AgentStatus.DONE,
        ]
        assert events_by_role[AgentRole.FLIGHTS] == [AgentStatus.WORKING, AgentStatus.DONE]
        assert events_by_role[AgentRole.HOTELS] == [AgentStatus.WORKING, AgentStatus.DONE]
        assert events_by_role[AgentRole.ACTIVITIES] == [AgentStatus.WORKING, AgentStatus.DONE]

    asyncio.run(run())


def test_plan_trip_handles_empty_search_results_without_fabricating_data() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_empty")
        travel = FakeTravelSearchProvider(flights=[], hotels=[], activities=[])
        llm = FakeLLMPlannerProvider()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=travel,
            llm_planner=llm,
        )

        result = await orchestrator.plan_trip("ses_empty", "Plan a trip to Tokyo")
        assert result.itinerary.flights == []
        assert result.itinerary.hotels == []
        assert result.itinerary.activities == []
        assert result.itinerary.total_estimated_cost == 0.0

        stored = store.require_session("ses_empty")
        done_summaries = [
            e.summary
            for e in stored.agent_events
            if e.role in {AgentRole.FLIGHTS, AgentRole.HOTELS, AgentRole.ACTIVITIES}
            and e.status == AgentStatus.DONE
        ]
        assert len(done_summaries) == 3
        assert all("No matching" in summary for summary in done_summaries)

    asyncio.run(run())


def test_plan_trip_revision_passes_current_request_and_feedback() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_rev")
        llm = FakeLLMPlannerProvider()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=FakeTravelSearchProvider(),
            llm_planner=llm,
        )

        await orchestrator.plan_trip("ses_rev", "Plan a Tokyo trip")
        result = await orchestrator.plan_trip("ses_rev", "Switch to a cheaper hotel")

        assert llm.parse_calls[0][1] is None
        assert llm.parse_calls[1][1] is not None
        assert llm.parse_calls[1][1].destination == "Tokyo"
        assert llm.build_calls == [None, "Switch to a cheaper hotel"]
        assert result.itinerary.notes == "Switch to a cheaper hotel"

    asyncio.run(run())


def test_live_event_bus_streams_replays_and_isolates_sessions() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_live")
        store.create_session("ses_other")
        bus = AgentEventBus()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=FakeTravelSearchProvider(),
            llm_planner=FakeLLMPlannerProvider(),
            event_bus=bus,
        )

        live_received: list[AgentEvent] = []
        other_received: list[AgentEvent] = []

        async def collect(session_id: str, sink: list[AgentEvent]) -> None:
            async for event in orchestrator.subscribe(session_id, include_history=False):
                sink.append(event)

        live_task = asyncio.create_task(collect("ses_live", live_received))
        other_task = asyncio.create_task(collect("ses_other", other_received))
        await asyncio.sleep(0)

        assert bus.subscriber_count("ses_live") == 1
        assert bus.subscriber_count("ses_other") == 1

        await orchestrator.plan_trip("ses_live", "Plan a Tokyo trip")
        bus.close_session("ses_live")
        bus.close_session("ses_other")
        await asyncio.gather(live_task, other_task)

        stored_events = store.require_session("ses_live").agent_events
        assert [e.id for e in live_received] == [e.id for e in stored_events]
        assert other_received == []
        assert bus.subscriber_count("ses_live") == 0
        assert bus.subscriber_count("ses_other") == 0

        # Replay historical events + one new live event without duplication.
        replayed: list[AgentEvent] = []

        async def collect_with_history() -> None:
            async for event in orchestrator.subscribe("ses_live", include_history=True):
                replayed.append(event)

        replay_task = asyncio.create_task(collect_with_history())
        await asyncio.sleep(0)
        bus.close_session("ses_live")
        await replay_task

        assert [e.id for e in replayed] == [e.id for e in stored_events]

        with pytest.raises(SessionNotFoundError):
            orchestrator.subscribe("ses_unknown")

    asyncio.run(run())


def test_subagent_failure_emits_error_events_and_propagates_without_building_itinerary() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_fail_hotels")
        travel = FakeTravelSearchProvider(
            hotels_error=ProviderError("hotels", "upstream timeout", code="timeout")
        )
        llm = FakeLLMPlannerProvider()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=travel,
            llm_planner=llm,
        )

        with pytest.raises(SubagentExecutionError) as exc_info:
            await orchestrator.plan_trip("ses_fail_hotels", "Plan a Tokyo trip")

        assert AgentRole.HOTELS in exc_info.value.errors
        assert isinstance(exc_info.value.errors[AgentRole.HOTELS], ProviderError)
        assert llm.build_calls == []

        stored = store.require_session("ses_fail_hotels")
        assert stored.itinerary is None
        hotel_events = [e for e in stored.agent_events if e.role == AgentRole.HOTELS]
        assert [e.status for e in hotel_events] == [AgentStatus.WORKING, AgentStatus.ERROR]
        assert "upstream timeout" in hotel_events[-1].summary

        coord_events = [e for e in stored.agent_events if e.role == AgentRole.COORDINATOR]
        assert coord_events[-1].status == AgentStatus.ERROR
        assert "hotels" in coord_events[-1].metadata["failed_roles"]

        # Non-failing sibling subagents still recorded DONE cleanly.
        flight_events = [e for e in stored.agent_events if e.role == AgentRole.FLIGHTS]
        assert [e.status for e in flight_events] == [AgentStatus.WORKING, AgentStatus.DONE]

    asyncio.run(run())


def test_parse_and_build_errors_record_coordinator_error_and_propagate() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_parse_err")
        travel = FakeTravelSearchProvider()
        orchestrator_parse = TravelOrchestrator(
            session_store=store,
            travel_provider=travel,
            llm_planner=FakeLLMPlannerProvider(
                parse_error=ProviderError("llm", "invalid api key")
            ),
        )

        with pytest.raises(ProviderError, match="invalid api key"):
            await orchestrator_parse.plan_trip("ses_parse_err", "Plan a trip")

        assert travel.calls == []
        parse_events = store.require_session("ses_parse_err").agent_events
        assert [e.status for e in parse_events] == [AgentStatus.WORKING, AgentStatus.ERROR]

        store.create_session("ses_build_err")
        orchestrator_build = TravelOrchestrator(
            session_store=store,
            travel_provider=FakeTravelSearchProvider(),
            llm_planner=FakeLLMPlannerProvider(
                build_error=ProviderError("llm", "rate limited")
            ),
        )

        with pytest.raises(ProviderError, match="rate limited"):
            await orchestrator_build.plan_trip("ses_build_err", "Plan a Tokyo trip")

        build_coord_events = [
            e
            for e in store.require_session("ses_build_err").agent_events
            if e.role == AgentRole.COORDINATOR
        ]
        assert build_coord_events[-1].status == AgentStatus.ERROR

        with pytest.raises(ValueError, match="must not be empty"):
            await orchestrator_build.plan_trip("ses_build_err", "   ")

        with pytest.raises(SessionNotFoundError):
            await orchestrator_build.plan_trip("ses_missing", "Plan a Tokyo trip")

    asyncio.run(run())


def test_booking_and_payment_orchestration_happy_path_and_refresh() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_book_pay")
        payment_provider = FakePaymentProvider()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=FakeTravelSearchProvider(),
            llm_planner=FakeLLMPlannerProvider(),
            payment_provider=payment_provider,
        )

        plan = await orchestrator.plan_trip("ses_book_pay", "Plan a Tokyo trip")
        items = select_itinerary_items(
            plan.itinerary,
            ["flt_tokyo_1", "htl_tokyo_1", "act_tokyo_1"],
        )
        assert [i.item_type for i in items] == [
            BookingItemType.FLIGHT,
            BookingItemType.HOTEL,
            BookingItemType.ACTIVITY,
        ]

        booking = await orchestrator.create_booking("ses_book_pay", items)
        assert booking.status == BookingStatus.PENDING
        assert booking.total_amount == 1395.0

        payment = await orchestrator.initiate_payment(
            "ses_book_pay",
            success_url="http://localhost:5173/success",
            cancel_url="http://localhost:5173/cancel",
        )
        assert payment.booking_id == booking.id
        assert payment.status == PaymentStatus.REQUIRES_ACTION
        assert payment.checkout_url is not None

        refreshed = await orchestrator.refresh_payment_status("ses_book_pay")
        assert refreshed.status == PaymentStatus.SUCCEEDED

        stored = store.require_session("ses_book_pay")
        booking_events = [e for e in stored.agent_events if e.role == AgentRole.BOOKING]
        payment_events = [e for e in stored.agent_events if e.role == AgentRole.PAYMENT]
        assert [e.status for e in booking_events] == [AgentStatus.WORKING, AgentStatus.DONE]
        assert [e.status for e in payment_events] == [
            AgentStatus.WORKING,
            AgentStatus.DONE,
            AgentStatus.WORKING,
            AgentStatus.DONE,
        ]

    asyncio.run(run())


def test_booking_and_payment_error_handling_never_fakes_success() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_bp_err")
        orchestrator_no_pay = TravelOrchestrator(
            session_store=store,
            travel_provider=FakeTravelSearchProvider(),
            llm_planner=FakeLLMPlannerProvider(),
            payment_provider=None,
        )

        with pytest.raises(ValueError, match="At least one booking item"):
            await orchestrator_no_pay.create_booking("ses_bp_err", [])

        booking = await orchestrator_no_pay.create_booking(
            "ses_bp_err",
            [
                BookingItem(
                    item_id="htl_1",
                    item_type=BookingItemType.HOTEL,
                    title="Tokyo Hotel",
                    unit_price=200.0,
                )
            ],
        )

        with pytest.raises(ProviderError, match="not configured"):
            await orchestrator_no_pay.initiate_payment(
                "ses_bp_err",
                booking_id=booking.id,
                success_url="http://localhost/ok",
                cancel_url="http://localhost/cancel",
            )

        assert store.require_session("ses_bp_err").payment is None

        # Provider raises during checkout creation.
        orchestrator_pay_err = TravelOrchestrator(
            session_store=store,
            travel_provider=FakeTravelSearchProvider(),
            llm_planner=FakeLLMPlannerProvider(),
            payment_provider=FakePaymentProvider(
                create_error=ProviderError("stripe", "invalid test key", code="auth")
            ),
        )
        with pytest.raises(ProviderError, match="invalid test key"):
            await orchestrator_pay_err.initiate_payment(
                "ses_bp_err",
                success_url="http://localhost/ok",
                cancel_url="http://localhost/cancel",
            )

        # Provider returns FAILED payment status explicitly.
        orchestrator_pay_failed = TravelOrchestrator(
            session_store=store,
            travel_provider=FakeTravelSearchProvider(),
            llm_planner=FakeLLMPlannerProvider(),
            payment_provider=FakePaymentProvider(initial_status=PaymentStatus.FAILED),
        )
        failed_payment = await orchestrator_pay_failed.initiate_payment(
            "ses_bp_err",
            success_url="http://localhost/ok",
            cancel_url="http://localhost/cancel",
        )
        assert failed_payment.status == PaymentStatus.FAILED
        payment_events = [
            e for e in store.require_session("ses_bp_err").agent_events if e.role == AgentRole.PAYMENT
        ]
        assert payment_events[-1].status == AgentStatus.ERROR

        with pytest.raises(ValueError, match="Unknown itinerary item ID"):
            select_itinerary_items(
                Itinerary(title="Empty", destination="Tokyo"),
                ["missing_id"],
            )

    asyncio.run(run())
