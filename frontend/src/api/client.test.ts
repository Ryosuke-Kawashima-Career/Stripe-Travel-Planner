import { describe, expect, it, vi } from "vitest";
import {
  ApiError,
  createApiClient,
  type EventSourceLike,
} from "./client";
import type {
  AgentEvent,
  BookingRecord,
  ChatResponse,
  PaymentSession,
  SessionState,
  StreamConnectionStatus,
} from "../types";

function makeJsonResponse(
  body: unknown,
  init: { status?: number; statusText?: string } = {},
): Response {
  const status = init.status ?? 200;
  return new Response(JSON.stringify(body), {
    status,
    statusText: init.statusText ?? (status >= 400 ? "Error" : "OK"),
    headers: { "Content-Type": "application/json" },
  });
}

class FakeEventSource implements EventSourceLike {
  readonly url: string;
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent<string>) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  closed = false;
  private listeners = new Map<string, Set<(event: Event) => void>>();

  constructor(url: string) {
    this.url = url;
  }

  addEventListener(type: string, listener: (event: Event) => void): void {
    const existing = this.listeners.get(type) ?? new Set();
    existing.add(listener);
    this.listeners.set(type, existing);
  }

  removeEventListener(type: string, listener: (event: Event) => void): void {
    this.listeners.get(type)?.delete(listener);
  }

  close(): void {
    this.closed = true;
  }

  emitOpen(): void {
    this.onopen?.(new Event("open"));
  }

  emitMessage(data: string): void {
    this.onmessage?.(new MessageEvent("message", { data }));
  }

  emitNamed(type: string, data: string): void {
    const event = new MessageEvent(type, { data });
    for (const listener of this.listeners.get(type) ?? []) {
      listener(event);
    }
  }

  emitError(): void {
    this.onerror?.(new Event("error"));
  }
}

const SAMPLE_SESSION: SessionState = {
  session_id: "ses_abc123",
  trip_request: null,
  messages: [],
  itinerary: null,
  agent_events: [],
  bookings: [],
  payment: null,
  created_at: "2026-05-01T10:00:00Z",
  updated_at: "2026-05-01T10:00:00Z",
};

const SAMPLE_EVENT: AgentEvent = {
  id: "evt_001",
  session_id: "ses_abc123",
  agent_name: "flights-agent",
  role: "flights",
  status: "working",
  summary: "Searching nonstop flights to Tokyo",
  timestamp: "2026-05-01T10:01:00Z",
  metadata: {},
};

describe("TravelPlannerApiClient", () => {
  it("creates and retrieves a session via typed REST endpoints", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(makeJsonResponse(SAMPLE_SESSION, { status: 201 }))
      .mockResolvedValueOnce(makeJsonResponse(SAMPLE_SESSION));

    const client = createApiClient({
      baseUrl: "http://localhost:8000/",
      fetchImpl: fetchMock,
    });

    const created = await client.createSession();
    expect(created.session_id).toBe("ses_abc123");
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "http://localhost:8000/api/sessions",
      expect.objectContaining({ method: "POST" }),
    );

    const fetched = await client.getSession("ses_abc123");
    expect(fetched).toEqual(SAMPLE_SESSION);
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "http://localhost:8000/api/sessions/ses_abc123",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("sends chat messages, bookings, and checkout requests", async () => {
    const chatResponse: ChatResponse = {
      session_id: "ses_abc123",
      message: {
        id: "msg_1",
        role: "assistant",
        content: "Here is your 3-day Tokyo itinerary.",
        timestamp: "2026-05-01T10:02:00Z",
        metadata: {},
      },
      itinerary: null,
      agent_events: [SAMPLE_EVENT],
    };

    const bookingResponse: BookingRecord = {
      id: "bkg_1",
      session_id: "ses_abc123",
      items: [
        {
          item_id: "flt_1",
          item_type: "flight",
          title: "SFO to NRT",
          unit_price: 850,
          quantity: 1,
          currency: "USD",
        },
      ],
      status: "confirmed",
      currency: "USD",
      created_at: "2026-05-01T10:03:00Z",
    };

    const paymentResponse: PaymentSession = {
      id: "pay_1",
      session_id: "ses_abc123",
      booking_id: "bkg_1",
      provider: "stripe",
      provider_session_id: "cs_test_123",
      checkout_url: "https://checkout.stripe.com/c/pay/cs_test_123",
      amount: 850,
      currency: "USD",
      status: "pending",
      created_at: "2026-05-01T10:04:00Z",
      updated_at: "2026-05-01T10:04:00Z",
    };

    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(makeJsonResponse(chatResponse))
      .mockResolvedValueOnce(makeJsonResponse(bookingResponse, { status: 201 }))
      .mockResolvedValueOnce(makeJsonResponse(paymentResponse, { status: 201 }));

    const client = createApiClient({ fetchImpl: fetchMock });

    const chat = await client.sendChat("ses_abc123", {
      message: "Plan a 3-day trip to Tokyo",
    });
    expect(chat.message.content).toContain("Tokyo");

    const booking = await client.createBooking("ses_abc123", {
      items: bookingResponse.items,
      currency: "USD",
    });
    expect(booking.id).toBe("bkg_1");

    const checkout = await client.createCheckout("ses_abc123", {
      booking_id: "bkg_1",
    });
    expect(checkout.checkout_url).toContain("checkout.stripe.com");
  });

  it("throws ApiError with structured details on HTTP errors", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(
      makeJsonResponse(
        {
          detail: "Stripe API key is missing",
          code: "STRIPE_UNCONFIGURED",
          provider: "stripe",
        },
        { status: 503, statusText: "Service Unavailable" },
      ),
    );

    const client = createApiClient({ fetchImpl: fetchMock });

    await expect(client.createCheckout("ses_abc123")).rejects.toMatchObject({
      name: "ApiError",
      status: 503,
      message: "Stripe API key is missing",
      code: "STRIPE_UNCONFIGURED",
      provider: "stripe",
    });
  });

  it("throws ApiError on network failures and invalid JSON responses", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(new Response("not-json", { status: 200 }));

    const client = createApiClient({ fetchImpl: fetchMock });

    await expect(client.createSession()).rejects.toMatchObject({
      name: "ApiError",
      status: 0,
      code: "NETWORK_ERROR",
    });

    await expect(client.getSession("ses_abc123")).rejects.toMatchObject({
      name: "ApiError",
      status: 200,
      code: "INVALID_JSON",
    });
  });

  it("rejects empty sessionId before making any request", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    const client = createApiClient({ fetchImpl: fetchMock });

    await expect(client.getSession("   ")).rejects.toBeInstanceOf(ApiError);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("streams AgentEvent updates over SSE and surfaces stream errors", () => {
    let createdSource: FakeEventSource | null = null;
    const client = createApiClient({
      baseUrl: "http://localhost:8000",
      eventSourceFactory: (url) => {
        createdSource = new FakeEventSource(url);
        return createdSource;
      },
    });

    const received: AgentEvent[] = [];
    const errors: ApiError[] = [];
    const statuses: StreamConnectionStatus[] = [];

    const subscription = client.subscribeEvents("ses_abc123", {
      onEvent: (evt) => received.push(evt),
      onError: (err) => errors.push(err),
      onStatusChange: (status) => statuses.push(status),
    });

    expect(createdSource).not.toBeNull();
    expect(createdSource!.url).toBe(
      "http://localhost:8000/api/sessions/ses_abc123/events",
    );
    expect(statuses).toEqual(["connecting"]);

    createdSource!.emitOpen();
    expect(statuses).toEqual(["connecting", "connected"]);

    createdSource!.emitMessage(JSON.stringify(SAMPLE_EVENT));
    createdSource!.emitNamed(
      "agent_event",
      JSON.stringify({ ...SAMPLE_EVENT, id: "evt_002", status: "done" }),
    );
    expect(received).toHaveLength(2);
    expect(received[1].status).toBe("done");

    createdSource!.emitMessage("{bad json");
    createdSource!.emitMessage(JSON.stringify({ invalid: true }));
    createdSource!.emitError();

    expect(errors.map((e) => e.code)).toEqual([
      "SSE_INVALID_JSON",
      "SSE_INVALID_EVENT",
      "SSE_CONNECTION_ERROR",
    ]);
    expect(statuses[statuses.length - 1]).toBe("error");

    subscription.close();
    expect(createdSource!.closed).toBe(true);
    expect(statuses[statuses.length - 1]).toBe("disconnected");
  });
});
