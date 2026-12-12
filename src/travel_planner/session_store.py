"""In-memory session store for travel planning sessions."""

from __future__ import annotations

from threading import RLock

from travel_planner.models import (
    AgentEvent,
    BookingRecord,
    ChatMessage,
    Itinerary,
    PaymentSession,
    PaymentStatus,
    SessionState,
    TripRequest,
    utc_now,
)


class SessionNotFoundError(KeyError):
    """Raised when an operation targets a session_id that does not exist."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        super().__init__(f"Session not found: {session_id}")


class InMemorySessionStore:
    """Thread-safe in-memory store for SessionState instances."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._sessions: dict[str, SessionState] = {}

    def create_session(self, session_id: str | None = None) -> SessionState:
        """Create and persist a new empty planning session."""
        with self._lock:
            state = SessionState(session_id=session_id) if session_id else SessionState()
            if state.session_id in self._sessions:
                raise ValueError(f"Session already exists: {state.session_id}")
            self._sessions[state.session_id] = state
            return state.model_copy(deep=True)

    def get_session(self, session_id: str) -> SessionState | None:
        """Return a deep copy of the session state, or None if not found."""
        with self._lock:
            state = self._sessions.get(session_id)
            return state.model_copy(deep=True) if state is not None else None

    def require_session(self, session_id: str) -> SessionState:
        """Return a deep copy of the session state or raise SessionNotFoundError."""
        state = self.get_session(session_id)
        if state is None:
            raise SessionNotFoundError(session_id)
        return state

    def list_sessions(self) -> list[SessionState]:
        """Return deep copies of all stored sessions ordered by creation time."""
        with self._lock:
            ordered = sorted(self._sessions.values(), key=lambda s: s.created_at)
            return [s.model_copy(deep=True) for s in ordered]

    def delete_session(self, session_id: str) -> bool:
        """Remove a session if present. Returns True if removed."""
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    def set_trip_request(self, session_id: str, trip_request: TripRequest) -> TripRequest:
        """Attach or update the structured TripRequest for a session."""
        with self._lock:
            state = self._get_or_raise(session_id)
            stored = trip_request.model_copy(deep=True)
            state.trip_request = stored
            state.updated_at = utc_now()
            return stored.model_copy(deep=True)

    def add_message(self, session_id: str, message: ChatMessage) -> ChatMessage:
        """Append a chat message to the session history."""
        with self._lock:
            state = self._get_or_raise(session_id)
            stored = message.model_copy(deep=True)
            state.messages.append(stored)
            state.updated_at = utc_now()
            return stored.model_copy(deep=True)

    def set_itinerary(self, session_id: str, itinerary: Itinerary) -> Itinerary:
        """Store or replace the proposed itinerary for a session."""
        with self._lock:
            state = self._get_or_raise(session_id)
            stored = itinerary.model_copy(deep=True)
            state.itinerary = stored
            state.updated_at = utc_now()
            return stored.model_copy(deep=True)

    def add_agent_event(self, session_id: str, event: AgentEvent) -> AgentEvent:
        """Append an AgentEvent to the session's Swarm UI timeline."""
        with self._lock:
            state = self._get_or_raise(session_id)
            if event.session_id is not None and event.session_id != session_id:
                raise ValueError(
                    f"AgentEvent session_id {event.session_id!r} does not match {session_id!r}"
                )
            stored = event.model_copy(deep=True, update={"session_id": session_id})
            state.agent_events.append(stored)
            state.updated_at = utc_now()
            return stored.model_copy(deep=True)

    def add_booking(self, session_id: str, booking: BookingRecord) -> BookingRecord:
        """Append a booking record to the session."""
        with self._lock:
            state = self._get_or_raise(session_id)
            if booking.session_id != session_id:
                raise ValueError(
                    f"BookingRecord session_id {booking.session_id!r} does not match {session_id!r}"
                )
            stored = booking.model_copy(deep=True)
            state.bookings.append(stored)
            state.updated_at = utc_now()
            return stored.model_copy(deep=True)

    def set_payment(self, session_id: str, payment: PaymentSession) -> PaymentSession:
        """Store or replace the active PaymentSession for a session."""
        with self._lock:
            state = self._get_or_raise(session_id)
            if payment.session_id != session_id:
                raise ValueError(
                    f"PaymentSession session_id {payment.session_id!r} does not match "
                    f"{session_id!r}"
                )
            stored = payment.model_copy(deep=True)
            state.payment = stored
            state.updated_at = utc_now()
            return stored.model_copy(deep=True)

    def update_payment_status(
        self,
        session_id: str,
        status: PaymentStatus,
        *,
        error: str | None = None,
    ) -> PaymentSession:
        """Update the status (and optional error) of the session's active payment."""
        with self._lock:
            state = self._get_or_raise(session_id)
            if state.payment is None:
                raise ValueError(f"No payment session exists for session {session_id}")
            now = utc_now()
            state.payment = state.payment.model_copy(
                update={"status": status, "error": error, "updated_at": now}
            )
            state.updated_at = now
            return state.payment.model_copy(deep=True)

    def _get_or_raise(self, session_id: str) -> SessionState:
        state = self._sessions.get(session_id)
        if state is None:
            raise SessionNotFoundError(session_id)
        return state
