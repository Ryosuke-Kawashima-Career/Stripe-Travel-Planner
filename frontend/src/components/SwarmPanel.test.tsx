import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { AGENT_ROLES, type AgentEvent } from "../types";
import { SwarmPanel, deriveAgentSnapshots } from "./SwarmPanel";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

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

const SAMPLE_EVENTS: AgentEvent[] = [
  {
    id: "evt_1",
    session_id: "ses_1",
    agent_name: "travel-coordinator",
    role: "coordinator",
    status: "working",
    summary: "Delegating Tokyo trip search to subagents",
    timestamp: "2026-05-01T10:00:01Z",
    metadata: { destination: "Tokyo" },
  },
  {
    id: "evt_2",
    session_id: "ses_1",
    agent_name: "flights-agent",
    role: "flights",
    status: "working",
    summary: "Searching nonstop SFO -> NRT flights",
    timestamp: "2026-05-01T10:00:02Z",
    metadata: { provider: "sky-search" },
  },
  {
    id: "evt_3",
    session_id: "ses_1",
    agent_name: "flights-agent",
    role: "flights",
    status: "done",
    summary: "Found 3 nonstop flights starting at $850",
    timestamp: "2026-05-01T10:00:04Z",
    metadata: { provider: "sky-search" },
  },
  {
    id: "evt_4",
    session_id: "ses_1",
    agent_name: "hotels-agent",
    role: "hotels",
    status: "error",
    summary: "Hotel search provider timed out",
    timestamp: "2026-05-01T10:00:05Z",
    metadata: {
      provider: "expedia",
      error: "Upstream 504 timeout from Expedia API",
    },
  },
  {
    id: "evt_5",
    session_id: "ses_1",
    agent_name: "booking-agent",
    role: "booking",
    status: "waiting",
    summary: "Waiting for user to confirm itinerary selections",
    timestamp: "2026-05-01T10:00:06Z",
    metadata: { blocked_by: "user confirmation" },
  },
];

describe("SwarmPanel", () => {
  it("renders coordinator and all five subagents in idle state with empty timeline", () => {
    const container = mount(<SwarmPanel events={[]} streamStatus="connected" />);

    for (const role of AGENT_ROLES) {
      const card = container.querySelector(`[data-testid="agent-card-${role}"]`);
      expect(card).not.toBeNull();
      expect(card?.getAttribute("data-agent-status")).toBe("idle");
      expect(
        container.querySelector(`[data-testid="agent-status-${role}"]`)
          ?.textContent,
      ).toContain("idle");
    }

    expect(
      container.querySelector('[data-testid="swarm-timeline-empty"]'),
    ).not.toBeNull();
    expect(
      container.querySelector('[data-testid="swarm-error-alert"]'),
    ).toBeNull();
    expect(
      container.querySelector('[data-testid="swarm-blocked-notice"]'),
    ).toBeNull();
  });

  it("displays live statuses, current tasks, and ordered activity timeline", () => {
    const container = mount(
      <SwarmPanel events={SAMPLE_EVENTS} streamStatus="connected" />,
    );

    expect(
      container.querySelector('[data-testid="agent-status-coordinator"]')
        ?.textContent,
    ).toContain("working");
    expect(
      container.querySelector('[data-testid="agent-status-flights"]')
        ?.textContent,
    ).toContain("done");
    expect(
      container.querySelector('[data-testid="agent-status-hotels"]')
        ?.textContent,
    ).toContain("error");
    expect(
      container.querySelector('[data-testid="agent-status-booking"]')
        ?.textContent,
    ).toContain("waiting");
    expect(
      container.querySelector('[data-testid="agent-status-activities"]')
        ?.textContent,
    ).toContain("idle");
    expect(
      container.querySelector('[data-testid="agent-status-payment"]')
        ?.textContent,
    ).toContain("idle");

    expect(
      container.querySelector('[data-testid="agent-card-flights"]')?.textContent,
    ).toContain("Found 3 nonstop flights starting at $850");

    const items = container.querySelectorAll('[data-testid="swarm-event"]');
    expect(items).toHaveLength(SAMPLE_EVENTS.length);
    expect(items[0].textContent).toContain("#1");
    expect(items[0].textContent).toContain("Delegating Tokyo trip search");
    expect(items[4].textContent).toContain("#5");
    expect(items[4].textContent).toContain(
      "Waiting for user to confirm itinerary selections",
    );
  });

  it("prominently highlights subagent errors, stream errors, and blocked states", () => {
    const container = mount(
      <SwarmPanel
        events={SAMPLE_EVENTS}
        streamStatus="error"
        streamError="SSE connection dropped"
      />,
    );

    const errorAlert = container.querySelector(
      '[data-testid="swarm-error-alert"]',
    );
    expect(errorAlert).not.toBeNull();
    expect(errorAlert?.getAttribute("role")).toBe("alert");
    expect(errorAlert?.textContent).toContain("SSE connection dropped");
    expect(errorAlert?.textContent).toContain("@hotels-agent");
    expect(errorAlert?.textContent).toContain(
      "Upstream 504 timeout from Expedia API",
    );

    const blockedNotice = container.querySelector(
      '[data-testid="swarm-blocked-notice"]',
    );
    expect(blockedNotice).not.toBeNull();
    expect(blockedNotice?.textContent).toContain("@booking-agent");
    expect(blockedNotice?.textContent).toContain("user confirmation");
  });

  it("filters the timeline by agent role and by errors", () => {
    const container = mount(
      <SwarmPanel events={SAMPLE_EVENTS} streamStatus="connected" />,
    );

    const flightsCard = container.querySelector<HTMLButtonElement>(
      '[data-testid="agent-card-flights"]',
    );
    expect(flightsCard).not.toBeNull();

    act(() => {
      flightsCard!.click();
    });

    let items = container.querySelectorAll('[data-testid="swarm-event"]');
    expect(items).toHaveLength(2);
    expect(items[0].getAttribute("data-event-role")).toBe("flights");
    expect(items[1].getAttribute("data-event-role")).toBe("flights");

    const errorsFilter = Array.from(
      container.querySelectorAll<HTMLButtonElement>(".swarm-filter-chip"),
    ).find((btn) => btn.textContent === "Errors");
    expect(errorsFilter).toBeDefined();

    act(() => {
      errorsFilter!.click();
    });

    items = container.querySelectorAll('[data-testid="swarm-event"]');
    expect(items).toHaveLength(1);
    expect(items[0].getAttribute("data-event-status")).toBe("error");

    const allFilter = Array.from(
      container.querySelectorAll<HTMLButtonElement>(".swarm-filter-chip"),
    ).find((btn) => btn.textContent === "All");
    act(() => {
      allFilter!.click();
    });

    expect(
      container.querySelectorAll('[data-testid="swarm-event"]'),
    ).toHaveLength(SAMPLE_EVENTS.length);
  });

  it("derives latest snapshot per role cleanly", () => {
    const snapshots = deriveAgentSnapshots(SAMPLE_EVENTS);
    expect(snapshots).toHaveLength(AGENT_ROLES.length);
    const flights = snapshots.find((s) => s.role === "flights");
    expect(flights?.status).toBe("done");
    expect(flights?.eventCount).toBe(2);
    const hotels = snapshots.find((s) => s.role === "hotels");
    expect(hotels?.errorDetail).toBe("Upstream 504 timeout from Expedia API");
  });
});
