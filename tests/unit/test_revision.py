"""Offline unit tests for natural-language itinerary revision and partial updates."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime

import pytest

from travel_planner.agents import (
    SubagentExecutionError,
    TravelOrchestrator,
    extract_budget_limit,
    parse_reschedule_directive,
)
from travel_planner.models import (
    ActivityOption,
    AgentRole,
    AgentStatus,
    Coordinates,
    FlightOption,
    HotelOption,
    Itinerary,
    ItineraryDay,
    Location,
    SessionState,
    TripRequest,
)
from travel_planner.protocols import ProviderError
from travel_planner.session_store import InMemorySessionStore


def _flight(flight_id: str = "flt_1", price: float = 750.0) -> FlightOption:
    return FlightOption(
        id=flight_id,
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
        price=price,
        provider="fake-air",
    )


def _hotel(hotel_id: str, name: str, total_price: float) -> HotelOption:
    return HotelOption(
        id=hotel_id,
        name=name,
        location=Location(
            name="Shinjuku",
            city="Tokyo",
            coordinates=Coordinates(latitude=35.6951, longitude=139.7044),
        ),
        check_in=date(2026, 10, 2),
        check_out=date(2026, 10, 5),
        price_per_night=round(total_price / 3, 2),
        total_price=total_price,
        rating=4.5,
        provider="fake-stays",
    )


def _activity(
    act_id: str,
    title: str,
    *,
    category: str,
    start_time: datetime,
    end_time: datetime,
    price: float = 40.0,
) -> ActivityOption:
    return ActivityOption(
        id=act_id,
        title=title,
        location=Location(
            name="Tokyo",
            city="Tokyo",
            coordinates=Coordinates(latitude=35.6762, longitude=139.6503),
        ),
        start_time=start_time,
        end_time=end_time,
        price=price,
        category=category,
        provider="fake-exp",
    )


class RecordingTravelProvider:
    def __init__(
        self,
        *,
        flights: list[FlightOption] | None = None,
        hotels: list[HotelOption] | None = None,
        activities: list[ActivityOption] | None = None,
        hotels_error: Exception | None = None,
    ) -> None:
        self.flights = flights if flights is not None else [_flight()]
        self.hotels = (
            hotels
            if hotels is not None
            else [_hotel("htl_luxury", "Luxury Palace", 900.0)]
        )
        self.activities = (
            activities
            if activities is not None
            else [
                _activity(
                    "act_museum",
                    "National Art Museum",
                    category="museum",
                    start_time=datetime(2026, 10, 2, 10, 0, tzinfo=UTC),
                    end_time=datetime(2026, 10, 2, 12, 0, tzinfo=UTC),
                    price=30.0,
                )
            ]
        )
        self.hotels_error = hotels_error
        self.calls: list[tuple[str, float | None, str]] = []

    async def search_flights(self, request: TripRequest) -> list[FlightOption]:
        self.calls.append(("flights", request.budget, request.destination))
        return list(self.flights)

    async def search_hotels(self, request: TripRequest) -> list[HotelOption]:
        self.calls.append(("hotels", request.budget, request.destination))
        if self.hotels_error is not None:
            raise self.hotels_error
        return list(self.hotels)

    async def search_activities(self, request: TripRequest) -> list[ActivityOption]:
        self.calls.append(("activities", request.budget, request.destination))
        return list(self.activities)


class RevisionTestLLMPlanner:
    def __init__(self, *, next_destination: str | None = None) -> None:
        self.next_destination = next_destination

    async def parse_trip_request(
        self,
        message: str,
        current_request: TripRequest | None = None,
    ) -> TripRequest:
        if current_request is not None:
            dest = self.next_destination or current_request.destination
            return current_request.model_copy(update={"destination": dest, "notes": message})
        return TripRequest(
            origin="SFO",
            destination="Tokyo",
            start_date=date(2026, 10, 2),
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
        return Itinerary(
            title=f"{request.destination} Trip",
            destination=request.destination,
            flights=flights,
            hotels=hotels,
            activities=activities,
            days=[
                ItineraryDay(
                    day_number=1,
                    date=date(2026, 10, 2),
                    summary="Day 1",
                    flights=flights,
                    hotel=hotels[0] if hotels else None,
                    activities=list(activities),
                ),
                ItineraryDay(
                    day_number=2,
                    date=date(2026, 10, 3),
                    summary="Day 2",
                    hotel=hotels[0] if hotels else None,
                    activities=[],
                ),
            ],
            notes=feedback,
        )

    async def reply(self, session: SessionState, user_message: str) -> str:
        return f"Applied update: {user_message}"


def test_hotel_swap_dispatches_only_hotels_and_preserves_flights_and_activities() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_hotel_swap")
        travel = RecordingTravelProvider()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=travel,
            llm_planner=RevisionTestLLMPlanner(),
        )

        initial = await orchestrator.plan_trip("ses_hotel_swap", "Plan a 3-day trip to Tokyo")
        assert len(travel.calls) == 3
        travel.calls.clear()

        # Provider now returns two hotels; cheapest should be ordered first.
        travel.hotels = [
            _hotel("htl_mid", "Midtown Inn", 540.0),
            _hotel("htl_budget", "Shinjuku Capsule & Loft", 270.0),
        ]

        before_event_count = len(store.require_session("ses_hotel_swap").agent_events)
        revised = await orchestrator.plan_trip("ses_hotel_swap", "Switch to a cheaper hotel")

        # Only hotels subagent ran.
        assert [c[0] for c in travel.calls] == ["hotels"]
        assert [f.id for f in revised.itinerary.flights] == [f.id for f in initial.itinerary.flights]
        assert [a.id for a in revised.itinerary.activities] == [
            a.id for a in initial.itinerary.activities
        ]
        assert [h.id for h in revised.itinerary.hotels] == ["htl_budget", "htl_mid"]

        revision_events = store.require_session("ses_hotel_swap").agent_events[before_event_count:]
        roles_emitted = {e.role for e in revision_events}
        assert roles_emitted == {AgentRole.COORDINATOR, AgentRole.HOTELS}

        hotel_working = next(
            e
            for e in revision_events
            if e.role == AgentRole.HOTELS and e.status == AgentStatus.WORKING
        )
        assert "Re-searching hotels" in hotel_working.summary
        assert hotel_working.metadata["is_revision"] is True

        coord_waiting = next(
            e
            for e in revision_events
            if e.role == AgentRole.COORDINATOR and e.status == AgentStatus.WAITING
        )
        assert coord_waiting.metadata["subagents"] == ["hotels"]
        assert coord_waiting.metadata["preserved"] == ["flights", "activities"]

    asyncio.run(run())


def test_activity_reschedule_moves_museum_to_day_2_afternoon_without_researching() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_resched")
        travel = RecordingTravelProvider()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=travel,
            llm_planner=RevisionTestLLMPlanner(),
        )

        initial = await orchestrator.plan_trip("ses_resched", "Plan a Tokyo trip")
        travel.calls.clear()
        before_event_count = len(store.require_session("ses_resched").agent_events)

        revised = await orchestrator.plan_trip(
            "ses_resched",
            "Move the museum to day 2 afternoon",
        )

        # Pure reschedule should NOT call any travel search subagent.
        assert travel.calls == []
        assert [f.id for f in revised.itinerary.flights] == [f.id for f in initial.itinerary.flights]
        assert [h.id for h in revised.itinerary.hotels] == [h.id for h in initial.itinerary.hotels]

        day1 = next(d for d in revised.itinerary.days if d.day_number == 1)
        day2 = next(d for d in revised.itinerary.days if d.day_number == 2)
        assert day1.activities == []
        assert len(day2.activities) == 1
        moved = day2.activities[0]
        assert moved.id == "act_museum"
        assert moved.start_time == datetime(2026, 10, 3, 14, 0, tzinfo=UTC)
        assert moved.end_time == datetime(2026, 10, 3, 16, 0, tzinfo=UTC)

        revision_events = store.require_session("ses_resched").agent_events[before_event_count:]
        assert {e.role for e in revision_events} == {AgentRole.COORDINATOR}
        assert any(
            e.metadata.get("phase") == "revision_reschedule" for e in revision_events
        )

    asyncio.run(run())


def test_add_dinner_activity_dispatches_only_activities_and_merges_existing() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_add_act")
        travel = RecordingTravelProvider()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=travel,
            llm_planner=RevisionTestLLMPlanner(),
        )

        await orchestrator.plan_trip("ses_add_act", "Plan a Tokyo trip")
        travel.calls.clear()
        travel.activities = [
            _activity(
                "act_dinner",
                "Izakaya Omakase Dinner",
                category="dinner",
                start_time=datetime(2026, 10, 2, 19, 0, tzinfo=UTC),
                end_time=datetime(2026, 10, 2, 21, 0, tzinfo=UTC),
                price=85.0,
            )
        ]

        revised = await orchestrator.plan_trip("ses_add_act", "Add a dinner activity")

        assert [c[0] for c in travel.calls] == ["activities"]
        assert [a.id for a in revised.itinerary.activities] == ["act_museum", "act_dinner"]

    asyncio.run(run())


def test_budget_constraint_updates_trip_request_and_filters_options() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_budget")
        travel = RecordingTravelProvider()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=travel,
            llm_planner=RevisionTestLLMPlanner(),
        )

        await orchestrator.plan_trip("ses_budget", "Plan a Tokyo trip")
        travel.calls.clear()
        travel.hotels = [
            _hotel("htl_expensive", "Grand Tower", 800.0),
            _hotel("htl_fit", "Cozy Business Hotel", 300.0),
        ]

        # Category-scoped budget constraint: only hotels re-searched and filtered <= 350.
        revised = await orchestrator.plan_trip(
            "ses_budget",
            "Find a hotel under $350",
        )
        assert [c[0] for c in travel.calls] == ["hotels"]
        assert travel.calls[0][1] == 350.0
        assert revised.trip_request.budget == 350.0
        assert [h.id for h in revised.itinerary.hotels] == ["htl_fit"]

        # Trip-wide budget constraint: all 3 subagents re-searched with updated budget.
        travel.calls.clear()
        revised_all = await orchestrator.plan_trip(
            "ses_budget",
            "Keep the total budget under $1000",
        )
        assert [c[0] for c in travel.calls] == ["flights", "hotels", "activities"]
        assert all(c[1] == 1000.0 for c in travel.calls)
        assert revised_all.trip_request.budget == 1000.0

    asyncio.run(run())


def test_destination_change_and_revision_subagent_error_preserve_prior_itinerary() -> None:
    async def run() -> None:
        store = InMemorySessionStore()
        store.create_session("ses_dest_change")
        travel = RecordingTravelProvider()
        llm = RevisionTestLLMPlanner()
        orchestrator = TravelOrchestrator(
            session_store=store,
            travel_provider=travel,
            llm_planner=llm,
        )

        initial = await orchestrator.plan_trip("ses_dest_change", "Plan a Tokyo trip")
        travel.calls.clear()

        # Destination changed -> all 3 subagents run.
        llm.next_destination = "Osaka"
        revised = await orchestrator.plan_trip("ses_dest_change", "Actually let's go to Osaka")
        assert [c[0] for c in travel.calls] == ["flights", "hotels", "activities"]
        assert revised.itinerary.destination == "Osaka"

        # Failed targeted revision propagates error and preserves previous valid itinerary.
        travel.calls.clear()
        travel.hotels_error = ProviderError("hotels", "partner timeout", code="timeout")
        with pytest.raises(SubagentExecutionError) as exc_info:
            await orchestrator.plan_trip("ses_dest_change", "Switch to a cheaper hotel")

        assert AgentRole.HOTELS in exc_info.value.errors
        assert [c[0] for c in travel.calls] == ["hotels"]
        assert store.require_session("ses_dest_change").itinerary is not None
        assert store.require_session("ses_dest_change").itinerary.id == revised.itinerary.id
        assert initial.itinerary.id != revised.itinerary.id

    asyncio.run(run())


def test_revision_parsers_extract_budget_and_reschedule_directives() -> None:
    assert extract_budget_limit("Keep it under $1,250 please") == 1250.0
    assert extract_budget_limit("budget of 900") == 900.0
    assert extract_budget_limit("no numbers here") is None

    directive = parse_reschedule_directive("Move the museum to day 2 afternoon")
    assert directive is not None
    assert directive.target_query == "museum"
    assert directive.day_number == 2
    assert directive.time_of_day == "afternoon"

    assert parse_reschedule_directive("Switch to a cheaper hotel") is None
