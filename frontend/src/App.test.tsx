import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApiClient, type EventSourceLike } from "./api";
import { App } from "./App";
import type { SessionState } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

const SAMPLE_SESSION: SessionState = {
  session_id: "ses_shell_1",
  trip_request: null,
  messages: [],
  itinerary: null,
  agent_events: [],
  bookings: [],
  payment: null,
  created_at: "2026-05-01T10:00:00Z",
  updated_at: "2026-05-01T10:00:00Z",
};

function makeNoopEventSource(): EventSourceLike {
  return {
    onopen: null,
    onmessage: null,
    onerror: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    close: () => undefined,
  };
}

let activeRoot: Root | null = null;
let activeContainer: HTMLDivElement | null = null;

function mount(element: React.ReactElement): HTMLDivElement {
  activeContainer = document.createElement("div");
  document.body.appendChild(activeContainer);
  activeRoot = createRoot(activeContainer);
  act(() => {
    activeRoot!.render(element);
  });
  return activeContainer;
}

afterEach(() => {
  if (activeRoot) {
    act(() => {
      activeRoot!.unmount();
    });
    activeRoot = null;
  }
  if (activeContainer) {
    activeContainer.remove();
    activeContainer = null;
  }
});

describe("App shell", () => {
  it("renders the heading and all four workspace slots with empty states", () => {
    const html = renderToStaticMarkup(<App />);

    expect(html).toContain("Stripe Travel Planner");
    expect(html).toContain('data-theme="light"');
    expect(html).toContain('data-slot="chat"');
    expect(html).toContain('data-slot="itinerary"');
    expect(html).toContain('data-slot="checkout"');
    expect(html).toContain('data-slot="swarm"');
    expect(html).toContain("No active session");
    expect(html).toContain("No itinerary on map");
  });

  it("renders custom panel slot content when provided", () => {
    const html = renderToStaticMarkup(
      <App
        chatPanel={<div>Custom Chat Panel</div>}
        swarmPanel={<div>Custom Swarm Panel</div>}
        mapPanel={<div>Custom Map Panel</div>}
        checkoutPanel={<div>Custom Checkout Panel</div>}
      />,
    );

    expect(html).toContain("Custom Chat Panel");
    expect(html).toContain("Custom Swarm Panel");
    expect(html).toContain("Custom Map Panel");
    expect(html).toContain("Custom Checkout Panel");
  });

  it("switches between Map and Calendar views and mobile navigation tabs", () => {
    const container = mount(<App />);

    expect(
      container.querySelector('[data-testid="map-empty-state"]'),
    ).not.toBeNull();
    expect(
      container.querySelector('[data-testid="calendar-empty-state"]'),
    ).toBeNull();

    const calendarTab = Array.from(container.querySelectorAll("button")).find(
      (btn) => btn.textContent === "Calendar",
    );
    expect(calendarTab).toBeDefined();

    act(() => {
      calendarTab!.click();
    });

    expect(
      container.querySelector('[data-testid="calendar-empty-state"]'),
    ).not.toBeNull();

    const swarmMobileTab = Array.from(
      container.querySelectorAll<HTMLButtonElement>(".mobile-nav-tab"),
    ).find((btn) => btn.textContent === "Swarm");
    expect(swarmMobileTab).toBeDefined();

    act(() => {
      swarmMobileTab!.click();
    });

    const swarmSection = container.querySelector('[data-slot="swarm"]');
    expect(swarmSection?.className).not.toContain("panel-card--mobile-hidden");
  });

  it("creates a session and surfaces explicit API errors in an alert banner", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Backend unavailable" }), {
          status: 503,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(SAMPLE_SESSION), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        }),
      );

    const client = createApiClient({
      fetchImpl: fetchMock,
      eventSourceFactory: makeNoopEventSource,
    });

    const container = mount(<App client={client} />);
    const newSessionButton = Array.from(
      container.querySelectorAll("button"),
    ).find((btn) => btn.textContent === "New Session");
    expect(newSessionButton).toBeDefined();

    await act(async () => {
      newSessionButton!.click();
      await Promise.resolve();
    });

    const alert = container.querySelector('[role="alert"]');
    expect(alert?.textContent).toContain("Backend unavailable");

    await act(async () => {
      newSessionButton!.click();
      await Promise.resolve();
    });

    expect(container.querySelector('[role="alert"]')).toBeNull();
    expect(
      container.querySelector('[data-testid="session-status-pill"]')
        ?.textContent,
    ).toContain("ses_shell_1");
  });
});
