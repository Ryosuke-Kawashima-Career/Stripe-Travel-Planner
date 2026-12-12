"""FastAPI REST and SSE routes for travel planning sessions."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse, Response, StreamingResponse

from travel_planner.agents import (
    SubagentExecutionError,
    TravelOrchestrator,
    select_itinerary_items,
)
from travel_planner.models import BookingRecord, PaymentSession, SessionState
from travel_planner.protocols import ProviderError
from travel_planner.routes.schemas import (
    ChatRequest,
    ChatResponse,
    CreateBookingRequest,
    CreateCheckoutRequest,
    CreateSessionRequest,
)
from travel_planner.session_store import InMemorySessionStore, SessionNotFoundError

_CONFIG_ERROR_CODES = frozenset(
    {
        "llm_not_configured",
        "payment_provider_missing",
        "stripe_missing_secret_key",
        "stripe_sandbox_key_required",
        "missing_config",
    }
)


def _error_response(
    status_code: int,
    detail: str,
    *,
    code: str | None = None,
    provider: str | None = None,
) -> JSONResponse:
    payload: dict[str, Any] = {"detail": detail}
    if code is not None:
        payload["code"] = code
    if provider is not None:
        payload["provider"] = provider
    return JSONResponse(status_code=status_code, content=payload)


def _provider_error_response(exc: ProviderError) -> JSONResponse:
    status_code = (
        status.HTTP_503_SERVICE_UNAVAILABLE
        if exc.code in _CONFIG_ERROR_CODES
        else status.HTTP_502_BAD_GATEWAY
    )
    return _error_response(
        status_code,
        str(exc),
        code=exc.code or "provider_error",
        provider=exc.provider,
    )


def build_sessions_router(
    *,
    session_store: InMemorySessionStore,
    orchestrator: TravelOrchestrator,
    frontend_origin: str = "http://localhost:5173",
) -> APIRouter:
    """Create the /api router for sessions, chat, SSE events, bookings, and checkout."""
    router = APIRouter(prefix="/api", tags=["sessions"])
    normalized_origin = frontend_origin.rstrip("/")

    @router.post(
        "/sessions",
        response_model=SessionState,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_session(
        body: CreateSessionRequest | None = None,
    ) -> SessionState:
        session = session_store.create_session()
        if body is not None and body.trip_request is not None:
            session_store.set_trip_request(session.session_id, body.trip_request)
            session = session_store.require_session(session.session_id)
        return session

    @router.get("/sessions/{session_id}", response_model=SessionState)
    async def get_session(session_id: str) -> Response | SessionState:
        try:
            return session_store.require_session(session_id)
        except SessionNotFoundError as exc:
            return _error_response(
                status.HTTP_404_NOT_FOUND,
                str(exc),
                code="session_not_found",
            )

    @router.post("/sessions/{session_id}/chat", response_model=ChatResponse)
    async def post_chat(
        session_id: str,
        body: ChatRequest,
    ) -> Response | ChatResponse:
        try:
            if body.trip_request is not None:
                session_store.set_trip_request(session_id, body.trip_request)
            result = await orchestrator.plan_trip(session_id, body.message)
        except SessionNotFoundError as exc:
            return _error_response(
                status.HTTP_404_NOT_FOUND,
                str(exc),
                code="session_not_found",
            )
        except ValueError as exc:
            return _error_response(
                status.HTTP_400_BAD_REQUEST,
                str(exc),
                code="invalid_request",
            )
        except SubagentExecutionError as exc:
            providers = ",".join(role.value for role in exc.errors)
            return _error_response(
                status.HTTP_502_BAD_GATEWAY,
                str(exc),
                code="subagent_error",
                provider=providers,
            )
        except ProviderError as exc:
            return _provider_error_response(exc)

        return ChatResponse(
            session_id=session_id,
            message=result.assistant_message,
            itinerary=result.itinerary,
            agent_events=result.session.agent_events,
            session=result.session,
        )

    @router.get("/sessions/{session_id}/events")
    async def stream_session_events(
        session_id: str,
        request: Request,
        include_history: bool = Query(default=True),
    ) -> Response:
        try:
            subscription = orchestrator.subscribe(
                session_id,
                include_history=include_history,
            )
        except SessionNotFoundError as exc:
            return _error_response(
                status.HTTP_404_NOT_FOUND,
                str(exc),
                code="session_not_found",
            )

        async def event_generator() -> AsyncIterator[str]:
            try:
                async for event in subscription:
                    if await request.is_disconnected():
                        break
                    yield (
                        f"event: agent_event\n"
                        f"id: {event.id}\n"
                        f"data: {event.model_dump_json()}\n\n"
                    )
            except asyncio.CancelledError:
                return

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @router.post(
        "/sessions/{session_id}/bookings",
        response_model=BookingRecord,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_booking(
        session_id: str,
        body: CreateBookingRequest,
    ) -> Response | BookingRecord:
        try:
            state = session_store.require_session(session_id)
            if body.items is not None:
                booking_items = body.items
            elif body.item_ids is not None:
                if state.itinerary is None:
                    raise ValueError(
                        "Cannot book by item_ids before an itinerary has been planned"
                    )
                booking_items = select_itinerary_items(state.itinerary, body.item_ids)
            else:
                raise ValueError("Provide either 'items' or 'item_ids' to create a booking")

            return await orchestrator.create_booking(
                session_id,
                booking_items,
                currency=body.currency,
            )
        except SessionNotFoundError as exc:
            return _error_response(
                status.HTTP_404_NOT_FOUND,
                str(exc),
                code="session_not_found",
            )
        except ValueError as exc:
            return _error_response(
                status.HTTP_400_BAD_REQUEST,
                str(exc),
                code="invalid_booking",
            )

    @router.post("/sessions/{session_id}/checkout", response_model=PaymentSession)
    async def create_checkout(
        session_id: str,
        body: CreateCheckoutRequest | None = None,
    ) -> Response | PaymentSession:
        payload = body or CreateCheckoutRequest()
        success_url = (
            payload.success_url
            or f"{normalized_origin}/?checkout=success&session_id={session_id}"
        )
        cancel_url = (
            payload.cancel_url
            or f"{normalized_origin}/?checkout=cancelled&session_id={session_id}"
        )

        try:
            return await orchestrator.initiate_payment(
                session_id,
                booking_id=payload.booking_id,
                success_url=success_url,
                cancel_url=cancel_url,
            )
        except SessionNotFoundError as exc:
            return _error_response(
                status.HTTP_404_NOT_FOUND,
                str(exc),
                code="session_not_found",
            )
        except LookupError as exc:
            return _error_response(
                status.HTTP_404_NOT_FOUND,
                str(exc),
                code="booking_not_found",
            )
        except ValueError as exc:
            return _error_response(
                status.HTTP_400_BAD_REQUEST,
                str(exc),
                code="invalid_checkout",
            )
        except ProviderError as exc:
            return _provider_error_response(exc)

    return router
