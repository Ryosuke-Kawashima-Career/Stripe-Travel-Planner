import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApiClient, type EventSourceLike } from "../api";
import { App } from "../App";
import type { ChatMessage, Itinerary, SessionState } from "../types";
import { ChatPanel } from "./ChatPanel";

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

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

function setTextareaValue(textarea: HTMLTextAreaElement, value: string): void {
  const descriptor = Object.getOwnPropertyDescriptor(
    window.HTMLTextAreaElement.prototype,
    "value",
  );
  descriptor?.set?.call(textarea, value);
  textarea.dispatchEvent(new Event("input", { bubbles: true }));
}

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

const SAMPLE_MESSAGES: ChatMessage[] = [
  {
    id: "msg_1",
    role: "user",
    content: "Plan a 4-day trip to Tokyo from SFO",
    timestamp: "2026-05-01T10:00:00Z",
    metadata: {},
  },
  {
    id: "msg_2",
    role: "assistant",
    content: "I found ANA NH7, Shinjuku Granbell Hotel, and TeamLab Planets.",
    timestamp: "2026-05-01T10:01:00Z",
    metadata: {},
  },
];

const SAMPLE_ITINERARY: Itinerary = {
  id: "itn_tokyo_1",
  title: "Tokyo Spring Getaway",
  destination: "Tokyo",
  currency: "USD",
  updated_at: "2026-05-01T10:01:00Z",
  total_estimated_cost: 1425.5,
  days: [
    {
      day_number: 1,
      date: "2026-05-02",
      summary: "Arrival in Tokyo",
      flights: [],
      hotel: null,
      activities: [],
    },
    {
      day_number: 2,
      date: "2026-05-03",
      summary: "Toyosu & Shinjuku",
      flights: [],
      hotel: null,
      activities: [],
    },
  ],
  flights: [
    {
      id: "flt_1",
      airline: "ANA",
      flight_number: "NH7",
      origin: { name: "SFO", city: "San Francisco", country: "US" },
      destination: { name: "NRT", city: "Tokyo", country: "JP" },
      departure_time: "2026-05-01T12:00:00Z",
      arrival_time: "2026-05-02T15:30:00Z",
      price: 850.5,
      currency: "USD",
      stops: 0,
    },
  ],
  hotels: [
    {
      id: "htl_1",
      name: "Shinjuku Granbell Hotel",
      location: { name: "Shinjuku", city: "Tokyo", country: "JP" },
      check_in: "2026-05-02",
      check_out: "2026-05-05",
      price_per_night: 180,
      total_price: 540,
      currency: "USD",
      amenities: ["wifi"],
    },
  ],
  activities: [
    {
      id: "act_1",
      title: "TeamLab Planets",
      location: { name: "Toyosu", city: "Tokyo", country: "JP" },
      price: 35,
      currency: "USD",
    },
  ],
};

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

describe("ChatPanel", () => {
  it("renders empty state, starter prompts, and submits a trimmed travel request", async () => {
    const onSendMessage = vi.fn().mockResolvedValue(undefined);
    const container = mount(
      <ChatPanel messages={[]} onSendMessage={onSendMessage} />,
    );

    expect(
      container.querySelector('[data-testid="chat-empty-state"]'),
    ).not.toBeNull();

    const submitButton = container.querySelector<HTMLButtonElement>(
      '[data-testid="chat-submit-button"]',
    )!;
    expect(submitButton.disabled).toBe(true);

    // Clicking a starter prompt fills the textarea
    const starterBtn = container.querySelector<HTMLButtonElement>(
      ".chat-starter-button",
    )!;
    act(() => {
      starterBtn.click();
    });

    const textarea = container.querySelector<HTMLTextAreaElement>(
      "#chat-message-input",
    )!;
    expect(textarea.value).toContain("Tokyo");
    expect(submitButton.disabled).toBe(false);

    // Override with custom padded text and submit
    act(() => {
      setTextareaValue(textarea, "  Plan a 3-day trip to Kyoto  ");
    });

    await act(async () => {
      submitButton.click();
      await Promise.resolve();
    });

    expect(onSendMessage).toHaveBeenCalledTimes(1);
    expect(onSendMessage).toHaveBeenCalledWith("Plan a 3-day trip to Kyoto");
    expect(textarea.value).toBe("");
  });

  it("renders conversation history and loading state while sending", () => {
    const container = mount(
      <ChatPanel
        messages={SAMPLE_MESSAGES}
        isSending={true}
        onSendMessage={vi.fn()}
      />,
    );

    expect(
      container.querySelectorAll('[data-testid="chat-message-user"]'),
    ).toHaveLength(1);
    expect(
      container.querySelectorAll('[data-testid="chat-message-assistant"]'),
    ).toHaveLength(1);
    expect(container.textContent).toContain(
      "Plan a 4-day trip to Tokyo from SFO",
    );
    expect(container.textContent).toContain("Shinjuku Granbell Hotel");

    const loading = container.querySelector('[data-testid="chat-loading"]');
    expect(loading).not.toBeNull();
    expect(loading?.textContent).toContain("Planning your itinerary");

    const submitButton = container.querySelector<HTMLButtonElement>(
      '[data-testid="chat-submit-button"]',
    )!;
    expect(submitButton.disabled).toBe(true);
    expect(submitButton.textContent).toBe("Sending...");
  });

  it("displays explicit error banners and preserves draft on submission failure", async () => {
    const onSendMessage = vi
      .fn()
      .mockRejectedValue(new Error("Travel search provider timed out"));
    const onDismissError = vi.fn();

    const container = mount(
      <ChatPanel
        messages={SAMPLE_MESSAGES}
        onSendMessage={onSendMessage}
        onDismissError={onDismissError}
      />,
    );

    const textarea = container.querySelector<HTMLTextAreaElement>(
      "#chat-message-input",
    )!;
    const submitButton = container.querySelector<HTMLButtonElement>(
      '[data-testid="chat-submit-button"]',
    )!;

    act(() => {
      setTextareaValue(textarea, "Switch to a cheaper hotel");
    });

    await act(async () => {
      submitButton.click();
      await Promise.resolve();
    });

    const errorBanner = container.querySelector('[data-testid="chat-error"]');
    expect(errorBanner).not.toBeNull();
    expect(errorBanner?.getAttribute("role")).toBe("alert");
    expect(errorBanner?.textContent).toContain(
      "Travel search provider timed out",
    );
    // Draft is preserved so the user can retry without retyping
    expect(textarea.value).toBe("Switch to a cheaper hotel");

    const dismissButton = errorBanner!.querySelector<HTMLButtonElement>(
      ".error-banner-dismiss",
    )!;
    act(() => {
      dismissButton.click();
    });

    expect(onDismissError).toHaveBeenCalledTimes(1);
    expect(container.querySelector('[data-testid="chat-error"]')).toBeNull();
  });

  it("renders actionable proposal summary and pre-fills revision feedback", () => {
    const onQuickFeedback = vi.fn();
    const container = mount(
      <ChatPanel
        messages={SAMPLE_MESSAGES}
        itinerary={SAMPLE_ITINERARY}
        onSendMessage={vi.fn()}
        onQuickFeedback={onQuickFeedback}
      />,
    );

    const summary = container.querySelector('[data-testid="proposal-summary"]');
    expect(summary).not.toBeNull();
    expect(summary?.textContent).toContain("Tokyo Spring Getaway");
    expect(summary?.textContent).toContain("$1,425.50");
    expect(summary?.textContent).toContain("ANA NH7");
    expect(summary?.textContent).toContain("Shinjuku Granbell Hotel");
    expect(summary?.textContent).toContain("TeamLab Planets");

    const reviseHotelBtn = Array.from(
      summary!.querySelectorAll<HTMLButtonElement>(".chat-feedback-chip"),
    ).find((btn) => btn.textContent === "Revise hotel");
    expect(reviseHotelBtn).toBeDefined();

    act(() => {
      reviseHotelBtn!.click();
    });

    const textarea = container.querySelector<HTMLTextAreaElement>(
      "#chat-message-input",
    )!;
    expect(textarea.value).toContain("Shinjuku Granbell Hotel");
    expect(onQuickFeedback).toHaveBeenCalledWith(
      expect.stringContaining("Shinjuku Granbell Hotel"),
    );

    const submitButton = container.querySelector<HTMLButtonElement>(
      '[data-testid="chat-submit-button"]',
    )!;
    expect(submitButton.textContent).toBe("Send Feedback");
  });

  it("wires into App to auto-create a session, send chat, and surface API failures", async () => {
    const createdSession: SessionState = {
      session_id: "ses_chat_1",
      trip_request: null,
      messages: [],
      itinerary: null,
      agent_events: [],
      bookings: [],
      payment: null,
      created_at: "2026-05-01T10:00:00Z",
      updated_at: "2026-05-01T10:00:00Z",
    };

    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(createdSession), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            session_id: "ses_chat_1",
            message: SAMPLE_MESSAGES[1],
            itinerary: SAMPLE_ITINERARY,
            agent_events: [],
          }),
          {
            status: 200,
            headers: { "Content-Type": "application/json" },
          },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Planner service unavailable" }), {
          status: 502,
          headers: { "Content-Type": "application/json" },
        }),
      );

    const client = createApiClient({
      fetchImpl: fetchMock,
      eventSourceFactory: makeNoopEventSource,
    });

    const container = mount(<App client={client} />);
    const textarea = container.querySelector<HTMLTextAreaElement>(
      "#chat-message-input",
    )!;
    const submitButton = container.querySelector<HTMLButtonElement>(
      '[data-testid="chat-submit-button"]',
    )!;

    act(() => {
      setTextareaValue(textarea, "Plan a 4-day trip to Tokyo from SFO");
    });

    await act(async () => {
      submitButton.click();
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(container.textContent).toContain("Tokyo Spring Getaway");
    expect(container.textContent).toContain("Shinjuku Granbell Hotel");

    // Follow-up feedback fails -> explicit error banner shown
    act(() => {
      setTextareaValue(textarea, "Make the hotel cheaper");
    });

    await act(async () => {
      submitButton.click();
      await Promise.resolve();
      await Promise.resolve();
    });

    const chatError = container.querySelector('[data-testid="chat-error"]');
    expect(chatError?.textContent).toContain("Planner service unavailable");
    expect(textarea.value).toBe("Make the hotel cheaper");
  });
});
