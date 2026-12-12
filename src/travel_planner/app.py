"""FastAPI application factory wiring routes, orchestrator, providers, and CORS."""

from __future__ import annotations

import os
from collections.abc import Sequence

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from travel_planner.agents import AgentEventBus, TravelOrchestrator
from travel_planner.models import (
    ActivityOption,
    FlightOption,
    HotelOption,
    Itinerary,
    SessionState,
    TripRequest,
)
from travel_planner.payments import StripePaymentService
from travel_planner.protocols import (
    LLMPlannerProvider,
    PaymentProvider,
    ProviderError,
    TravelSearchProvider,
)
from travel_planner.providers import build_travel_search_provider
from travel_planner.routes import build_sessions_router
from travel_planner.session_store import InMemorySessionStore

DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
)


class UnconfiguredLLMPlanner:
    """Default LLMPlannerProvider when no LLM service is configured."""

    async def parse_trip_request(
        self,
        message: str,
        current_request: TripRequest | None = None,
    ) -> TripRequest:
        raise ProviderError(
            "llm",
            "LLM planner provider is not configured",
            code="llm_not_configured",
        )

    async def build_itinerary(
        self,
        request: TripRequest,
        flights: list[FlightOption],
        hotels: list[HotelOption],
        activities: list[ActivityOption],
        feedback: str | None = None,
    ) -> Itinerary:
        raise ProviderError(
            "llm",
            "LLM planner provider is not configured",
            code="llm_not_configured",
        )

    async def reply(self, session: SessionState, user_message: str) -> str:
        raise ProviderError(
            "llm",
            "LLM planner provider is not configured",
            code="llm_not_configured",
        )


def _resolve_cors_origins(cors_origins: Sequence[str] | None) -> list[str]:
    if cors_origins is not None:
        return list(cors_origins)
    env_origins = os.getenv("CORS_ORIGINS", "").strip()
    if env_origins:
        return [origin.strip() for origin in env_origins.split(",") if origin.strip()]
    return list(DEFAULT_CORS_ORIGINS)


def create_app(
    *,
    session_store: InMemorySessionStore | None = None,
    orchestrator: TravelOrchestrator | None = None,
    travel_provider: TravelSearchProvider | None = None,
    llm_planner: LLMPlannerProvider | None = None,
    payment_provider: PaymentProvider | None = None,
    event_bus: AgentEventBus | None = None,
    cors_origins: Sequence[str] | None = None,
    frontend_origin: str | None = None,
) -> FastAPI:
    """Create and wire the Stripe Travel Planner FastAPI application."""
    app = FastAPI(title="Stripe Travel Planner")

    origins = _resolve_cors_origins(cors_origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    store = session_store or InMemorySessionStore()
    bus = event_bus or (orchestrator.event_bus if orchestrator is not None else AgentEventBus())
    resolved_orchestrator = orchestrator or TravelOrchestrator(
        session_store=store,
        travel_provider=travel_provider or build_travel_search_provider(),
        llm_planner=llm_planner or UnconfiguredLLMPlanner(),
        payment_provider=payment_provider or StripePaymentService(),
        event_bus=bus,
    )
    resolved_frontend_origin = (
        frontend_origin
        or os.getenv("FRONTEND_ORIGIN", "http://localhost:5173").strip()
        or "http://localhost:5173"
    )

    app.state.session_store = store
    app.state.event_bus = bus
    app.state.orchestrator = resolved_orchestrator

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(
        build_sessions_router(
            session_store=store,
            orchestrator=resolved_orchestrator,
            frontend_origin=resolved_frontend_origin,
        )
    )

    return app


app = create_app()
