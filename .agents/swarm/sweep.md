# UX sweep configuration

`ux_sweep.py` reads this file.

## How to test

- Start the backend with `make run` (FastAPI on `http://localhost:8000`) and the frontend with `npm --prefix frontend run dev` (Vite on `http://localhost:5173`), or use the dedicated agent deployment URL when one is configured. Never use ports other processes are using.
- Drive the UI with a headless browser (Playwright or equivalent); keep throwaway scripts in a temporary directory, never inside the repository.
- Test at both desktop (`1280x800`) and mobile (`390x844`) viewports, and judge visual layout, maps, and calendars from screenshots (pixels) — not merely whether DOM elements exist. A map or calendar container that renders blank or clipped is a failure.
- Compare behavior and error states against `specs/REQUIREMENTS.md`, `specs/ACCEPTANCE.md`, and `AGENTS.md` (never accept fabricated/placeholder data presented as real results when a service fails).
- Run `make verify` when checking that backend/frontend offline checks pass; use `.env` credentials only for the Real-service checks below.

## Journeys

- First load, layout, and chat box: desktop (`1280x800`) and phone (`390x844`) layout, chat input and submission, error/empty state handling (`specs/ACCEPTANCE.md` Mandatory #1)
- Travel itinerary planning: request a multi-day trip via natural-language chat and verify proposed flights, hotels, and activities render clearly (`specs/REQUIREMENTS.md`, `specs/ACCEPTANCE.md` Mandatory #1–#2)
- Swarm-style Agent-to-User UI: verify the UI shows what the coordinator agent and subagents are currently searching, comparing, and booking in real time, similar to Antigravity's `/swarm` view (`specs/REQUIREMENTS.md`, `specs/ACCEPTANCE.md` Mandatory #3)
- Map and calendar visualizations: verify itinerary stops/routes appear on the map and trip schedule appears on the calendar; confirm via screenshots that tiles, pins, and dates render without blank canvases or overlapping text (`specs/REQUIREMENTS.md`)
- Natural-language feedback and revision: reply to an agent proposal in chat (e.g., change hotel budget, swap an activity, shift dates) and verify the itinerary, map, calendar, and agent activity view update accordingly (`specs/ACCEPTANCE.md` Mandatory #4)
- Booking and Stripe sandbox checkout demo: proceed from an approved itinerary to booking flights, hotels, and activities and complete payment using the Stripe sandbox test flow (`specs/REQUIREMENTS.md`, `specs/ACCEPTANCE.md` Mandatory #2, #5)
- Failure and reload resilience: simulate an unavailable downstream service (must show an explicit error/empty state, never fake data per `AGENTS.md`) and reload mid-session to verify state handling

## Real-service checks

Run with the repository's `.env` credentials (live LLM + Stripe sandbox test account). Run each check at least 3 times with varied phrasings and report passes out of tries.

- End-to-end trip request: ask for a 3-day trip in different phrasings (e.g., "Plan a 3-day trip to Kyoto next month with flights from SFO, a mid-range hotel, and 2 activities", "Organize a weekend getaway to Tokyo including flight, hotel, and food tour"). Expect structured flight, hotel, and activity proposals plus visible subagent progress.
- Natural-language itinerary revision: after a proposal is generated, ask to modify one constraint (e.g., "Switch to a cheaper hotel near the station", "Move the museum to day 2 afternoon"). Expect the updated itinerary, calendar, and map to reflect the change without losing other selections.
- Stripe sandbox payment demo: initiate checkout on a proposed itinerary using Stripe test credentials from `.env`. Expect a valid Stripe sandbox checkout/payment intent flow that completes cleanly without exposing secret keys in the frontend or logs.
