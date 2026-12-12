"""Unit tests for the in-memory session store."""

from __future__ import annotations

import pytest

from travel_planner.models import (
    AgentEvent,
    AgentRole,
    AgentStatus,
    BookingItem,
    BookingItemType,
    BookingRecord,
    ChatMessage,
    Itinerary,
    MessageRole,
    PaymentSession,
    PaymentStatus,
    TripRequest,
)
from travel_planner.session_store import InMemorySessionStore, SessionNotFoundError


def test_create_get_list_delete_sessions() -> None:
    store = InMemorySessionStore()

    s1 = store.create_session()
    s2 = store.create_session(session_id="ses_custom")

    assert s1.session_id.startswith("ses_")
    assert s2.session_id == "ses_custom"
    assert store.get_session("ses_missing") is None

    with pytest.raises(SessionNotFoundError):
        store.require_session("ses_missing")

    with pytest.raises(ValueError, match="already exists"):
        store.create_session(session_id="ses_custom")

    sessions = store.list_sessions()
    assert [s.session_id for s in sessions] == [s1.session_id, "ses_custom"]

    assert store.delete_session("ses_custom") is True
    assert store.delete_session("ses_custom") is False
    assert store.get_session("ses_custom") is None


def test_session_state_mutations_and_payment_updates() -> None:
    store = InMemorySessionStore()
    session = store.create_session("ses_trip1")

    req = store.set_trip_request("ses_trip1", TripRequest(destination="Kyoto", travelers=2))
    assert req.destination == "Kyoto"

    msg = store.add_message(
        "ses_trip1",
        ChatMessage(role=MessageRole.USER, content="Book me a weekend in Kyoto"),
    )
    assert msg.content == "Book me a weekend in Kyoto"

    itinerary = store.set_itinerary(
        "ses_trip1",
        Itinerary(title="Kyoto Weekend", destination="Kyoto"),
    )
    assert itinerary.destination == "Kyoto"

    event = store.add_agent_event(
        "ses_trip1",
        AgentEvent(
            agent_name="coordinator",
            role=AgentRole.COORDINATOR,
            status=AgentStatus.WORKING,
            summary="Dispatching flights and hotels subagents",
        ),
    )
    assert event.session_id == "ses_trip1"

    booking = store.add_booking(
        "ses_trip1",
        BookingRecord(
            session_id="ses_trip1",
            items=[
                BookingItem(
                    item_id="htl_1",
                    item_type=BookingItemType.HOTEL,
                    title="Kyoto Ryokan",
                    unit_price=250.0,
                )
            ],
        ),
    )
    assert booking.total_amount == 250.0

    payment = store.set_payment(
        "ses_trip1",
        PaymentSession(
            session_id="ses_trip1",
            booking_id=booking.id,
            amount=booking.total_amount,
            status=PaymentStatus.PENDING,
        ),
    )
    assert payment.status == PaymentStatus.PENDING

    updated = store.update_payment_status(
        "ses_trip1",
        PaymentStatus.FAILED,
        error="Card declined",
    )
    assert updated.status == PaymentStatus.FAILED
    assert updated.error == "Card declined"

    loaded = store.require_session("ses_trip1")
    assert loaded.trip_request is not None
    assert loaded.trip_request.destination == "Kyoto"
    assert len(loaded.messages) == 1
    assert loaded.itinerary is not None
    assert len(loaded.agent_events) == 1
    assert len(loaded.bookings) == 1
    assert loaded.payment is not None
    assert loaded.payment.status == PaymentStatus.FAILED
    assert loaded.updated_at >= session.updated_at


def test_session_store_rejects_mismatched_ids_and_missing_payment() -> None:
    store = InMemorySessionStore()
    store.create_session("ses_a")

    with pytest.raises(ValueError, match="does not match"):
        store.add_agent_event(
            "ses_a",
            AgentEvent(
                session_id="ses_b",
                agent_name="flights",
                role=AgentRole.FLIGHTS,
                status=AgentStatus.DONE,
                summary="Finished",
            ),
        )

    with pytest.raises(ValueError, match="does not match"):
        store.add_booking(
            "ses_a",
            BookingRecord(
                session_id="ses_b",
                items=[
                    BookingItem(
                        item_id="act_1",
                        item_type=BookingItemType.ACTIVITY,
                        title="Tour",
                        unit_price=40.0,
                    )
                ],
            ),
        )

    with pytest.raises(ValueError, match="does not match"):
        store.set_payment(
            "ses_a",
            PaymentSession(session_id="ses_b", amount=40.0),
        )

    with pytest.raises(ValueError, match="No payment session exists"):
        store.update_payment_status("ses_a", PaymentStatus.SUCCEEDED)


def test_session_store_returns_isolated_copies() -> None:
    store = InMemorySessionStore()
    store.create_session("ses_iso")
    store.add_message("ses_iso", ChatMessage(role=MessageRole.USER, content="Hello"))

    snapshot = store.require_session("ses_iso")
    snapshot.messages.append(ChatMessage(role=MessageRole.ASSISTANT, content="Mutated"))
    snapshot.messages[0].content = "Tampered"

    fresh = store.require_session("ses_iso")
    assert len(fresh.messages) == 1
    assert fresh.messages[0].content == "Hello"


def test_mutations_on_missing_session_raise_not_found() -> None:
    store = InMemorySessionStore()
    with pytest.raises(SessionNotFoundError):
        store.add_message("ses_nope", ChatMessage(role=MessageRole.USER, content="Hi"))
    with pytest.raises(SessionNotFoundError):
        store.set_itinerary("ses_nope", Itinerary(title="T", destination="Paris"))
    with pytest.raises(SessionNotFoundError):
        store.update_payment_status("ses_nope", PaymentStatus.CANCELLED)
