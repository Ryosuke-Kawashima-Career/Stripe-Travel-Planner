# Stripe Travel Planner Backlog

## #1 Backend domain models, session store, and service protocols
labels: P0

Define the core Pydantic data models, in-memory session store, and injectable service protocols so all backend modules share one contract.

- Create `src/travel_planner/models.py` with models for:
  - `TripRequest`, `ChatMessage`, `FlightOption`, `HotelOption`, `ActivityOption`, `ItineraryDay`, `Itinerary`
  - `AgentRole` (`coordinator`, `flights`, `hotels`, `activities`, `booking`, `payment`), `AgentStatus` (`idle`, `working`, `waiting`, `done`, `error`), and `AgentEvent` (agent name, role, status, summary, timestamp, metadata)
  - `BookingItem`, `BookingRecord`, `PaymentSession`
- Create `src/travel_planner/protocols.py` defining clean protocols for travel search, LLM planner, and payment providers (so tests inject fakes without production code detecting tests).
- Create `src/travel_planner/session_store.py` for storing session state (messages, itinerary, agent events, bookings, payment status).
- Add unit tests in `tests/unit/test_models.py` and `tests/unit/test_session_store.py`.

## #2 Travel search service for flights, hotels, and activities
labels: P0
blocked_by: 1

Implement the travel search service (`src/travel_planner/providers/travel.py`) that searches flights, hotels, and activities for a `TripRequest`.

- Support structured queries (origin, destination, dates, travelers, budget, preferences) returning `FlightOption`, `HotelOption`, and `ActivityOption` items with coordinates (for map display) and scheduled time slots (for calendar display).
- When a provider fails or returns no matches, return an explicit error or empty result—never fabricate data as if a live call succeeded.
- Add offline unit tests in `tests/unit/test_travel_provider.py` covering normal results, empty results, and provider failure handling.

## #3 Coordinator and subagent orchestrator with live Swarm event stream
labels: P0
blocked_by: 1

Implement the agentic orchestrator (`src/travel_planner/agents/orchestrator.py`) that plans itineraries and coordinates bookings via specialized subagents.

- Coordinator delegates work to subagents (`flights`, `hotels`, `activities`, `booking`, `payment`) and records every state transition as an `AgentEvent` in the session store.
- Provide an async event pub/sub mechanism so the frontend Swarm UI can subscribe to live updates for a session.
- Support both initial trip planning and booking/payment orchestration steps.
- Inject the LLM/planner and travel provider via protocols; add offline unit tests in `tests/unit/test_orchestrator.py` verifying subagent lifecycle events and error propagation.

## #4 Stripe sandbox payment service
labels: P0
blocked_by: 1

Implement Stripe sandbox payment integration (`src/travel_planner/payments/stripe_service.py`) using test credentials from `.env`.

- Add `stripe` to `pyproject.toml` dependencies via `uv`.
- Create checkout sessions / payment intents for selected flights, hotels, and activities in Stripe sandbox mode.
- Validate that required Stripe sandbox env vars exist before calling Stripe; return a clear, structured error if missing or if Stripe fails (never fake a paid status).
- Never expose secret keys in API responses or logs.
- Add offline unit tests in `tests/unit/test_stripe_service.py` using an injected fake Stripe client.

## #5 Backend REST and SSE API routes
labels: P0
blocked_by: 1, 2, 3, 4

Expose FastAPI routes (`src/travel_planner/routes/`) wiring the session store, orchestrator, travel provider, and Stripe sandbox service into `create_app()`.

- `POST /api/sessions` — create a new planning session.
- `GET /api/sessions/{session_id}` — return full session state (messages, itinerary, agent events, bookings, payment status) for reload persistence.
- `POST /api/sessions/{session_id}/chat` — submit a travel request or natural-language feedback to revise proposals.
- `GET /api/sessions/{session_id}/events` — Server-Sent Events (SSE) stream of live `AgentEvent` updates for the Swarm UI.
- `POST /api/sessions/{session_id}/bookings` — confirm selected flights, hotels, and activities for booking.
- `POST /api/sessions/{session_id}/checkout` — initiate Stripe sandbox checkout and return the checkout URL / payment session status.
- Configure CORS for the Vite dev server and add offline API tests in `tests/unit/test_routes.py`.

## #6 Frontend application shell, API client, and TypeScript types
labels: P0
blocked_by: 1

Build the frontend shell (`frontend/src/types/`, `frontend/src/api/`, `frontend/src/App.tsx`) matching the backend API contract.

- Define TypeScript interfaces for sessions, messages, itinerary items (flights, hotels, activities with coordinates and schedule), `AgentEvent`, bookings, and checkout responses.
- Implement a typed API + SSE client (`frontend/src/api/client.ts`) with explicit error handling (never swallow network or API failures).
- Build a clean, responsive layout supporting desktop (`1280x800`) and mobile (`390x844`) viewports with slots for: Chat panel, Swarm UI panel, Itinerary/Map/Calendar view, and Booking/Checkout panel.
- Add Vitest unit tests for the API client and layout shell.

## #7 Frontend Chat and natural-language proposal feedback panel
labels: P0
blocked_by: 6

Implement the interactive chat component (`frontend/src/components/ChatPanel.tsx`).

- Allow users to request a travel plan in natural language and send follow-up feedback to revise proposed flights, hotels, or activities.
- Render conversation history, loading/in-progress state, and explicit error banners when requests fail.
- Display actionable proposal summaries alongside the chat thread.
- Add Vitest tests in `frontend/src/components/ChatPanel.test.tsx`.

## #8 Frontend Swarm UI (Agent-to-User Interface)
labels: P0
blocked_by: 6

Implement the Swarm-style Agent-to-User UI (`frontend/src/components/SwarmPanel.tsx`) inspired by Antigravity's `/swarm` view.

- Show the coordinator and each subagent (`flights`, `hotels`, `activities`, `booking`, `payment`) with live status badges (`idle`, `working`, `waiting`, `done`, `error`).
- Display what each agent is currently searching, comparing, booking, or paying for, plus an ordered activity timeline of `AgentEvent` updates streamed via SSE.
- Clearly highlight subagent errors or blocked states without hiding failures.
- Add Vitest tests in `frontend/src/components/SwarmPanel.test.tsx`.

## #9 Frontend Map and Calendar itinerary visualizations
labels: P0
blocked_by: 6

Implement map and calendar views (`frontend/src/components/MapView.tsx`, `frontend/src/components/CalendarView.tsx`) to visualize the proposed itinerary.

- **Map view:** Plot itinerary destinations, hotels, and activities with markers and route order; show an explicit empty state when no itinerary exists or coordinates are unavailable (never render a blank/broken canvas).
- **Calendar view:** Display a day-by-day schedule of flights, hotel check-in/check-out, and timed activities, updating automatically when the user revises the itinerary.
- Ensure readable layout on both desktop (`1280x800`) and mobile (`390x844`) viewports.
- Add Vitest tests for both components.

## #10 Frontend Booking and Stripe sandbox checkout panel
labels: P0
blocked_by: 6

Implement the booking review and Stripe sandbox payment demo UI (`frontend/src/components/CheckoutPanel.tsx`).

- Let users select/confirm proposed flights, hotels, and activities and see itemized totals.
- Trigger `POST /api/sessions/{id}/bookings` and `POST /api/sessions/{id}/checkout` to launch the Stripe sandbox payment demo flow.
- Show clear confirmation, pending, or error states (never display a fake paid receipt if Stripe checkout fails).
- Add Vitest tests in `frontend/src/components/CheckoutPanel.test.tsx`.

## #11 Natural-language itinerary revision and partial-update engine
labels: P1
blocked_by: 3, 5

Enhance the orchestrator (`src/travel_planner/agents/revision.py`) to handle iterative natural-language feedback cleanly.

- When a user asks to revise one part of a proposal (e.g., "switch to a cheaper hotel", "move the museum to day 2 afternoon", "add a dinner activity"), dispatch only the relevant subagent(s) and preserve unchanged selections.
- Emit clear revision `AgentEvent` entries so the Swarm UI shows which subagent is re-searching.
- Add unit tests in `tests/unit/test_revision.py` covering hotel swap, activity reschedule, and budget constraint updates.

## #12 End-to-end offline integration and smoke test suite
labels: P1
blocked_by: 5, 7, 8, 9, 10

Add comprehensive offline E2E tests (`tests/e2e/`) and strengthen `tests/e2e/test_smoke.py`.

- Cover the full mandatory acceptance flow in `specs/ACCEPTANCE.md` using injected fakes (zero network calls, zero credentials):
  1. Create session and request a travel plan via chat.
  2. Verify coordinator and subagent events are emitted.
  3. Send natural-language feedback and verify itinerary updates.
  4. Book flights, hotels, and activities and complete fake Stripe checkout.
  5. Verify explicit error responses when a downstream service fails.
- Ensure `make verify` and `make verify-fast` stay fast (under 1 minute for `verify-fast`).

## #13 Session reload persistence and service-failure UX hardening
labels: P1
blocked_by: 5, 7, 8, 9, 10

Harden frontend/backend state recovery and error handling.

- Persist the active `session_id` in URL/localStorage so reloading the page restores chat history, itinerary (map + calendar), Swarm UI timeline, and booking/payment status via `GET /api/sessions/{id}`.
- Verify every panel displays an explicit error or empty state when the backend, travel search, or Stripe sandbox fails.
- Add unit/Vitest tests covering reload restoration and failure states.

## #14 Live verification tests for real LLM and Stripe sandbox
labels: P1
blocked_by: 4, 11

Add `@pytest.mark.live` tests in `tests/live/test_live_flow.py` for `make verify-live`.

- Skip gracefully when `.env` credentials are not configured.
- Exercise real Stripe sandbox Checkout Session / PaymentIntent creation and real LLM itinerary planning + natural-language revision, reporting passes cleanly.
- Keep `make verify` and `make verify-fast` completely unaffected (offline).

## #15 Optional Expedia and Agoda property search adapters
labels: P2
blocked_by: 2

Add optional Expedia and Agoda hotel/property adapters (`src/travel_planner/providers/expedia.py`, `src/travel_planner/providers/agoda.py`) per `specs/ACCEPTANCE.md` Optional criteria.

- Register them alongside the default travel search provider via clean dependency injection.
- Return clear configuration/empty states when partner API credentials are not provided—never fabricate partner listings.
- Add offline unit tests with injected HTTP fakes.
