"""In-memory async pub/sub event bus for live Swarm UI agent events."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator, Sequence

from travel_planner.models import AgentEvent


class AgentEventBus:
    """Per-session async pub/sub hub for streaming AgentEvent updates."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[AgentEvent | None]]] = defaultdict(set)

    def publish(self, session_id: str, event: AgentEvent) -> None:
        """Broadcast a copy of an AgentEvent to all active subscribers for a session."""
        queues = self._subscribers.get(session_id)
        if not queues:
            return
        for queue in list(queues):
            queue.put_nowait(event.model_copy(deep=True))

    def close_session(self, session_id: str) -> None:
        """Signal all active subscribers for a session that the stream has ended."""
        queues = self._subscribers.get(session_id)
        if not queues:
            return
        for queue in list(queues):
            queue.put_nowait(None)

    def subscriber_count(self, session_id: str) -> int:
        """Return the number of active subscribers for a session."""
        return len(self._subscribers.get(session_id, ()))

    async def subscribe(
        self,
        session_id: str,
        *,
        replay_events: Sequence[AgentEvent] = (),
    ) -> AsyncIterator[AgentEvent]:
        """Yield historical events (if provided) followed by live events for a session."""
        queue: asyncio.Queue[AgentEvent | None] = asyncio.Queue()
        self._subscribers[session_id].add(queue)
        seen_ids: set[str] = set()
        try:
            for historical in replay_events:
                seen_ids.add(historical.id)
                yield historical.model_copy(deep=True)

            while True:
                event = await queue.get()
                if event is None:
                    break
                if event.id in seen_ids:
                    continue
                seen_ids.add(event.id)
                yield event
        finally:
            queues = self._subscribers.get(session_id)
            if queues is not None:
                queues.discard(queue)
                if not queues:
                    self._subscribers.pop(session_id, None)
