import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApiClient, type EventSourceLike } from "../api";
import type { BookingRecord, Itinerary, PaymentSession } from "../types";
import { CheckoutPanel } from "./CheckoutPanel";

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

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

const SAMPLE_ITINERARY: Itinerary = {
  id: "itin_tokyo_1",
  title: "Tokyo Spring Trip",
  destination: "Tokyo",
  currency: "USD",
  updated_at: "2026-05-01T10:00:00Z",
  flights: [
    {
      id: "flt_1",
      airline: "ANA",
      flight_number: "NH7",
      origin: { name: "SFO", city: "San Francisco", country: "US" },
      destination: { name: "NRT", city: "Tokyo", country: "JP" },
      departure_time: "2026-06-01T11:00:00Z",
      arrival_time: "2026-06-02T14:30:00Z",
      price: 850,
      currency: "USD",
      stops: 0,
      cabin_class: "Economy",
      provider: "amadeus",
    },
  ],
  hotels: [
    {
      id: "htl_1",
      name: "Park Hotel Tokyo",
      location: { name: "Shiodome", city: "Tokyo", country: "JP" },
      check_in: "2026-06-02",
      check_out: "2026-06-05",
      price_per_night: 220,
      total_price: 660,
      currency: "USD",
      rating: 4.6,
      amenities: ["Wi-Fi", "Breakfast"],
      provider: "expedia",
    },
  ],
  activities: [
    {
      id: "act_1",
      title: "TeamLab Planets Entry",
      location: { name: "Toyosu", city: "Tokyo", country: "JP" },
      start_time: "2026-06-03T10:00:00Z",
      end_time: "2026-06-03T12:00:00Z",
      price: 45,
      currency: "USD",
      category: "Art",
      provider: "viator",
    },
  ],
  days: [],
};

const CONFIRMED_BOOKING: BookingRecord = {
  id: "bk_123",
  session_id: "ses_1",
  status: "confirmed",
  currency: "USD",
  created_at: "2026-05-01T10:05:00Z",
  total_amount: 1555,
  items: [
    {
      item_id: "flt_1",
      item_type: "flight",
      title: "ANA NH7",
      unit_price: 850,
      quantity: 1,
      currency: "USD",
      provider: "amadeus",
    },
    {
      item_id: "htl_1",
      item_type: "hotel",
      title: "Park Hotel Tokyo",
      unit_price: 660,
      quantity: 1,
      currency: "USD",
      provider: "expedia",
    },
    {
      item_id: "act_1",
      item_type: "activity",
      title: "TeamLab Planets Entry",
      unit_price: 45,
      quantity: 1,
      currency: "USD",
      provider: "viator",
    },
  ],
};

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

describe("CheckoutPanel", () => {
  it("renders explicit empty states when there is no session or no proposed items", () => {
    const noSessionContainer = mount(
      <CheckoutPanel sessionId={null} itinerary={null} />,
    );
    expect(
      noSessionContainer.querySelector('[data-testid="checkout-no-session"]'),
    ).not.toBeNull();

    act(() => {
      activeRoot!.render(<CheckoutPanel sessionId="ses_1" itinerary={null} />);
    });
    expect(
      noSessionContainer.querySelector('[data-testid="checkout-empty-state"]'),
    ).not.toBeNull();
  });

  it("lets users toggle proposed flights, hotels, and activities and updates itemized totals", () => {
    const container = mount(
      <CheckoutPanel sessionId="ses_1" itinerary={SAMPLE_ITINERARY} />,
    );

    expect(
      container.querySelector('[data-testid="checkout-group-flight"]'),
    ).not.toBeNull();
    expect(
      container.querySelector('[data-testid="checkout-group-hotel"]'),
    ).not.toBeNull();
    expect(
      container.querySelector('[data-testid="checkout-group-activity"]'),
    ).not.toBeNull();

    const totalEl = container.querySelector('[data-testid="checkout-total"]');
    expect(totalEl?.textContent).toContain("$1,555.00");
    expect(totalEl?.textContent).toContain("3 items");

    const activityCheckbox = container.querySelector<HTMLInputElement>(
      'input[aria-label="Select TeamLab Planets Entry"]',
    );
    expect(activityCheckbox?.checked).toBe(true);

    act(() => {
      activityCheckbox!.click();
    });

    expect(activityCheckbox?.checked).toBe(false);
    expect(totalEl?.textContent).toContain("$1,510.00");
    expect(totalEl?.textContent).toContain("2 items");

    const clearBtn = Array.from(container.querySelectorAll("button")).find(
      (btn) => btn.textContent === "Clear",
    );
    act(() => {
      clearBtn!.click();
    });

    expect(totalEl?.textContent).toContain("$0.00");
    const confirmBtn = container.querySelector<HTMLButtonElement>(
      '[data-testid="confirm-booking-button"]',
    );
    expect(confirmBtn?.disabled).toBe(true);
  });

  it("confirms booking via POST /bookings and launches Stripe sandbox checkout via POST /checkout", async () => {
    const checkoutResponse: PaymentSession = {
      id: "pay_1",
      session_id: "ses_1",
      booking_id: "bk_123",
      provider: "stripe",
      provider_session_id: "cs_test_abc123",
      checkout_url: "https://checkout.stripe.com/c/pay/cs_test_abc123",
      amount: 1555,
      currency: "USD",
      status: "requires_action",
      error: null,
      created_at: "2026-05-01T10:06:00Z",
      updated_at: "2026-05-01T10:06:00Z",
    };

    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(CONFIRMED_BOOKING), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(checkoutResponse), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        }),
      );

    const client = createApiClient({
      fetchImpl: fetchMock,
      eventSourceFactory: makeNoopEventSource,
    });
    const onBookingCreated = vi.fn();
    const onPaymentUpdated = vi.fn();
    const onLaunchCheckout = vi.fn();

    const container = mount(
      <CheckoutPanel
        sessionId="ses_1"
        itinerary={SAMPLE_ITINERARY}
        client={client}
        onBookingCreated={onBookingCreated}
        onPaymentUpdated={onPaymentUpdated}
        onLaunchCheckout={onLaunchCheckout}
      />,
    );

    const confirmBtn = container.querySelector<HTMLButtonElement>(
      '[data-testid="confirm-booking-button"]',
    )!;
    const checkoutBtn = container.querySelector<HTMLButtonElement>(
      '[data-testid="launch-checkout-button"]',
    )!;

    expect(checkoutBtn.disabled).toBe(true);

    await act(async () => {
      confirmBtn.click();
      await Promise.resolve();
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [bookingUrl, bookingInit] = fetchMock.mock.calls[0];
    expect(bookingUrl).toBe("/api/sessions/ses_1/bookings");
    expect(bookingInit?.method).toBe("POST");
    const bookingPayload = JSON.parse(String(bookingInit?.body));
    expect(bookingPayload.items).toHaveLength(3);
    expect(bookingPayload.currency).toBe("USD");

    expect(onBookingCreated).toHaveBeenCalledWith(CONFIRMED_BOOKING);
    expect(
      container.querySelector('[data-testid="booking-status-badge"]')
        ?.textContent,
    ).toBe("confirmed");
    expect(checkoutBtn.disabled).toBe(false);

    await act(async () => {
      checkoutBtn.click();
      await Promise.resolve();
    });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [checkoutUrl, checkoutInit] = fetchMock.mock.calls[1];
    expect(checkoutUrl).toBe("/api/sessions/ses_1/checkout");
    expect(checkoutInit?.method).toBe("POST");
    const checkoutPayload = JSON.parse(String(checkoutInit?.body));
    expect(checkoutPayload.booking_id).toBe("bk_123");

    expect(onPaymentUpdated).toHaveBeenCalledWith(checkoutResponse);
    expect(onLaunchCheckout).toHaveBeenCalledWith(
      "https://checkout.stripe.com/c/pay/cs_test_abc123",
    );

    const paymentCard = container.querySelector(
      '[data-testid="payment-status-card"]',
    );
    expect(paymentCard?.getAttribute("data-status")).toBe("requires_action");
    expect(paymentCard?.textContent).toContain("Stripe Sandbox Checkout Ready");
    expect(paymentCard?.textContent).not.toContain("Payment Confirmed");

    const stripeLink = container.querySelector<HTMLAnchorElement>(
      '[data-testid="stripe-checkout-link"]',
    );
    expect(stripeLink?.href).toBe(
      "https://checkout.stripe.com/c/pay/cs_test_abc123",
    );
  });

  it("shows explicit error and never renders a fake paid receipt when Stripe checkout fails", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: "Missing required environment variable STRIPE_SECRET_KEY",
          code: "stripe_not_configured",
        }),
        {
          status: 503,
          headers: { "Content-Type": "application/json" },
        },
      ),
    );

    const client = createApiClient({
      fetchImpl: fetchMock,
      eventSourceFactory: makeNoopEventSource,
    });

    const container = mount(
      <CheckoutPanel
        sessionId="ses_1"
        itinerary={SAMPLE_ITINERARY}
        bookings={[CONFIRMED_BOOKING]}
        client={client}
      />,
    );

    const checkoutBtn = container.querySelector<HTMLButtonElement>(
      '[data-testid="launch-checkout-button"]',
    )!;
    expect(checkoutBtn.disabled).toBe(false);

    await act(async () => {
      checkoutBtn.click();
      await Promise.resolve();
    });

    const alert = container.querySelector('[data-testid="checkout-error"]');
    expect(alert?.textContent).toContain("STRIPE_SECRET_KEY");
    expect(
      container.querySelector('[data-testid="payment-status-card"]'),
    ).toBeNull();
    expect(
      container.querySelector('[data-testid="stripe-checkout-link"]'),
    ).toBeNull();
    expect(container.textContent).not.toContain("Payment Confirmed");
  });

  it("shows explicit error when Stripe returns a failed payment session", async () => {
    const failedPayment: PaymentSession = {
      id: "pay_fail",
      session_id: "ses_1",
      booking_id: "bk_123",
      provider: "stripe",
      provider_session_id: "cs_test_failed",
      checkout_url: null,
      amount: 1555,
      currency: "USD",
      status: "failed",
      error: "Card declined in Stripe sandbox",
      created_at: "2026-05-01T10:06:00Z",
      updated_at: "2026-05-01T10:06:00Z",
    };

    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(
      new Response(JSON.stringify(failedPayment), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const client = createApiClient({
      fetchImpl: fetchMock,
      eventSourceFactory: makeNoopEventSource,
    });

    const container = mount(
      <CheckoutPanel
        sessionId="ses_1"
        itinerary={SAMPLE_ITINERARY}
        bookings={[CONFIRMED_BOOKING]}
        client={client}
      />,
    );

    await act(async () => {
      container
        .querySelector<HTMLButtonElement>(
          '[data-testid="launch-checkout-button"]',
        )!
        .click();
      await Promise.resolve();
    });

    expect(
      container.querySelector('[data-testid="checkout-error"]')?.textContent,
    ).toContain("Card declined in Stripe sandbox");

    const paymentCard = container.querySelector(
      '[data-testid="payment-status-card"]',
    );
    expect(paymentCard?.getAttribute("data-status")).toBe("failed");
    expect(paymentCard?.getAttribute("data-tone")).toBe("error");
    expect(paymentCard?.textContent).toContain("Stripe Sandbox Payment Failed");
    expect(paymentCard?.textContent).not.toContain("Payment Confirmed");
    expect(
      container.querySelector('[data-testid="stripe-checkout-link"]'),
    ).toBeNull();
  });

  it("shows confirmed payment receipt only when payment status is succeeded", () => {
    const succeededPayment: PaymentSession = {
      id: "pay_ok",
      session_id: "ses_1",
      booking_id: "bk_123",
      provider: "stripe",
      provider_session_id: "cs_test_paid_123",
      checkout_url: "https://checkout.stripe.com/c/pay/cs_test_paid_123",
      amount: 1555,
      currency: "USD",
      status: "succeeded",
      error: null,
      created_at: "2026-05-01T10:06:00Z",
      updated_at: "2026-05-01T10:07:00Z",
    };

    const container = mount(
      <CheckoutPanel
        sessionId="ses_1"
        itinerary={SAMPLE_ITINERARY}
        bookings={[CONFIRMED_BOOKING]}
        payment={succeededPayment}
      />,
    );

    const paymentCard = container.querySelector(
      '[data-testid="payment-status-card"]',
    );
    expect(paymentCard?.getAttribute("data-status")).toBe("succeeded");
    expect(paymentCard?.getAttribute("data-tone")).toBe("confirmed");
    expect(paymentCard?.textContent).toContain(
      "Stripe Sandbox Payment Confirmed",
    );
    expect(paymentCard?.textContent).toContain("$1,555.00");
    expect(paymentCard?.textContent).toContain("cs_test_paid_123");
    expect(
      container.querySelector('[data-testid="stripe-checkout-link"]'),
    ).toBeNull();
  });

  it("shows pending and cancelled states accurately and requires re-confirming when selection changes", () => {
    const pendingPayment: PaymentSession = {
      id: "pay_pend",
      session_id: "ses_1",
      booking_id: "bk_123",
      provider: "stripe",
      provider_session_id: "pi_test_pending",
      checkout_url: null,
      amount: 1555,
      currency: "USD",
      status: "pending",
      error: null,
      created_at: "2026-05-01T10:06:00Z",
      updated_at: "2026-05-01T10:06:00Z",
    };

    const container = mount(
      <CheckoutPanel
        sessionId="ses_1"
        itinerary={SAMPLE_ITINERARY}
        bookings={[CONFIRMED_BOOKING]}
        payment={pendingPayment}
      />,
    );

    const paymentCard = container.querySelector(
      '[data-testid="payment-status-card"]',
    );
    expect(paymentCard?.getAttribute("data-tone")).toBe("pending");
    expect(paymentCard?.textContent).toContain(
      "Stripe Sandbox Payment Pending",
    );

    // Changing selection invalidates the active booking so checkout button disables
    const flightCheckbox = container.querySelector<HTMLInputElement>(
      'input[aria-label="Select ANA NH7"]',
    )!;
    act(() => {
      flightCheckbox.click();
    });

    const checkoutBtn = container.querySelector<HTMLButtonElement>(
      '[data-testid="launch-checkout-button"]',
    )!;
    expect(checkoutBtn.disabled).toBe(true);
  });

  it("surfaces booking API errors without enabling checkout", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Flight seat no longer available" }), {
        status: 409,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const client = createApiClient({
      fetchImpl: fetchMock,
      eventSourceFactory: makeNoopEventSource,
    });

    const container = mount(
      <CheckoutPanel
        sessionId="ses_1"
        itinerary={SAMPLE_ITINERARY}
        client={client}
      />,
    );

    await act(async () => {
      container
        .querySelector<HTMLButtonElement>(
          '[data-testid="confirm-booking-button"]',
        )!
        .click();
      await Promise.resolve();
    });

    expect(
      container.querySelector('[data-testid="checkout-error"]')?.textContent,
    ).toContain("Flight seat no longer available");
    expect(
      container.querySelector<HTMLButtonElement>(
        '[data-testid="launch-checkout-button"]',
      )?.disabled,
    ).toBe(true);
  });
});
