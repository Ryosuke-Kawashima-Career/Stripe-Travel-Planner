import { useEffect, useMemo, useState } from "react";
import { ApiError, apiClient, type TravelPlannerApiClient } from "../api";
import type {
  ActivityOption,
  BookingItem,
  BookingItemType,
  BookingRecord,
  FlightOption,
  HotelOption,
  Itinerary,
  PaymentSession,
} from "../types";
import "./CheckoutPanel.css";

export interface CheckoutPanelProps {
  sessionId: string | null;
  itinerary: Itinerary | null;
  bookings?: BookingRecord[];
  payment?: PaymentSession | null;
  client?: TravelPlannerApiClient;
  onBookingCreated?: (booking: BookingRecord) => void;
  onPaymentUpdated?: (payment: PaymentSession) => void;
  onLaunchCheckout?: (checkoutUrl: string) => void;
}

interface SelectableProposalItem {
  key: string;
  item_id: string;
  item_type: BookingItemType;
  title: string;
  subtitle: string;
  unit_price: number;
  quantity: number;
  currency: string;
  provider?: string | null;
  metadata?: Record<string, unknown>;
}

const ZERO_DECIMAL_CURRENCIES = new Set([
  "BIF",
  "CLP",
  "DJF",
  "GNF",
  "JPY",
  "KMF",
  "KRW",
  "MGA",
  "PYG",
  "RWF",
  "UGX",
  "VND",
  "VUV",
  "XAF",
  "XOF",
  "XPF",
]);

const CATEGORY_ORDER: ReadonlyArray<{ type: BookingItemType; label: string }> = [
  { type: "flight", label: "Flights" },
  { type: "hotel", label: "Hotels" },
  { type: "activity", label: "Activities" },
];

export function formatMoney(amount: number, currency: string): string {
  const normalizedCurrency = (currency || "USD").toUpperCase();
  const decimals = ZERO_DECIMAL_CURRENCIES.has(normalizedCurrency) ? 0 : 2;
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: normalizedCurrency,
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    }).format(amount);
  } catch {
    return `${normalizedCurrency} ${amount.toFixed(decimals)}`;
  }
}

function buildFlightProposal(flight: FlightOption): SelectableProposalItem {
  const stopsText =
    flight.stops === 0
      ? "Nonstop"
      : `${flight.stops} stop${flight.stops === 1 ? "" : "s"}`;
  const parts = [
    `${flight.origin.name} -> ${flight.destination.name}`,
    stopsText,
    flight.cabin_class ?? null,
    flight.provider ? `via ${flight.provider}` : null,
  ].filter(Boolean);

  return {
    key: `flight:${flight.id}`,
    item_id: flight.id,
    item_type: "flight",
    title: `${flight.airline} ${flight.flight_number}`,
    subtitle: parts.join(" · "),
    unit_price: flight.price,
    quantity: 1,
    currency: flight.currency.toUpperCase(),
    provider: flight.provider ?? null,
    metadata: {
      airline: flight.airline,
      flight_number: flight.flight_number,
      departure_time: flight.departure_time,
      arrival_time: flight.arrival_time,
    },
  };
}

function buildHotelProposal(hotel: HotelOption): SelectableProposalItem {
  const parts = [
    `${hotel.check_in} to ${hotel.check_out}`,
    `${formatMoney(hotel.price_per_night, hotel.currency)}/night`,
    hotel.provider ? `via ${hotel.provider}` : null,
  ].filter(Boolean);

  return {
    key: `hotel:${hotel.id}`,
    item_id: hotel.id,
    item_type: "hotel",
    title: hotel.name,
    subtitle: parts.join(" · "),
    unit_price: hotel.total_price,
    quantity: 1,
    currency: hotel.currency.toUpperCase(),
    provider: hotel.provider ?? null,
    metadata: {
      check_in: hotel.check_in,
      check_out: hotel.check_out,
      price_per_night: hotel.price_per_night,
    },
  };
}

function buildActivityProposal(
  activity: ActivityOption,
): SelectableProposalItem {
  const parts = [
    activity.location.name,
    activity.category ?? null,
    activity.provider ? `via ${activity.provider}` : null,
  ].filter(Boolean);

  return {
    key: `activity:${activity.id}`,
    item_id: activity.id,
    item_type: "activity",
    title: activity.title,
    subtitle: parts.join(" · "),
    unit_price: activity.price,
    quantity: 1,
    currency: activity.currency.toUpperCase(),
    provider: activity.provider ?? null,
    metadata: {
      location: activity.location.name,
      start_time: activity.start_time ?? null,
      category: activity.category ?? null,
    },
  };
}

function extractProposalItems(
  itinerary: Itinerary | null,
): SelectableProposalItem[] {
  if (!itinerary) {
    return [];
  }

  const seen = new Set<string>();
  const items: SelectableProposalItem[] = [];

  const addIfNew = (item: SelectableProposalItem) => {
    if (seen.has(item.key)) {
      return;
    }
    seen.add(item.key);
    items.push(item);
  };

  for (const flight of itinerary.flights) {
    addIfNew(buildFlightProposal(flight));
  }
  for (const hotel of itinerary.hotels) {
    addIfNew(buildHotelProposal(hotel));
  }
  for (const activity of itinerary.activities) {
    addIfNew(buildActivityProposal(activity));
  }

  for (const day of itinerary.days) {
    for (const flight of day.flights) {
      addIfNew(buildFlightProposal(flight));
    }
    if (day.hotel) {
      addIfNew(buildHotelProposal(day.hotel));
    }
    for (const activity of day.activities) {
      addIfNew(buildActivityProposal(activity));
    }
  }

  return items;
}

function toBookingItem(item: SelectableProposalItem): BookingItem {
  return {
    item_id: item.item_id,
    item_type: item.item_type,
    title: item.title,
    unit_price: item.unit_price,
    quantity: item.quantity,
    currency: item.currency,
    provider: item.provider ?? null,
    metadata: item.metadata ?? {},
  };
}

function buildReturnUrls(sessionId: string): {
  success_url?: string;
  cancel_url?: string;
} {
  if (typeof window === "undefined" || !window.location?.origin) {
    return {};
  }
  const base = `${window.location.origin}${window.location.pathname}`;
  const encodedSession = encodeURIComponent(sessionId);
  return {
    success_url: `${base}?checkout=success&session_id=${encodedSession}`,
    cancel_url: `${base}?checkout=cancel&session_id=${encodedSession}`,
  };
}

function getBookingTotal(booking: BookingRecord): number {
  if (typeof booking.total_amount === "number") {
    return booking.total_amount;
  }
  return booking.items.reduce(
    (sum, item) => sum + item.unit_price * item.quantity,
    0,
  );
}

function extractErrorText(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  if (error instanceof Error && error.message.trim()) {
    return error.message;
  }
  return fallback;
}

export function CheckoutPanel({
  sessionId,
  itinerary,
  bookings = [],
  payment = null,
  client = apiClient,
  onBookingCreated,
  onPaymentUpdated,
  onLaunchCheckout,
}: CheckoutPanelProps) {
  const proposalItems = useMemo(
    () => extractProposalItems(itinerary),
    [itinerary],
  );
  const proposalKeySignature = useMemo(
    () => proposalItems.map((item) => item.key).join("|"),
    [proposalItems],
  );

  const [selectedKeys, setSelectedKeys] = useState<string[]>(() =>
    proposalItems.map((item) => item.key),
  );
  const [knownKeys, setKnownKeys] = useState<string[]>(() =>
    proposalItems.map((item) => item.key),
  );
  const [activeBooking, setActiveBooking] = useState<BookingRecord | null>(
    () => bookings[bookings.length - 1] ?? null,
  );
  const [activePayment, setActivePayment] = useState<PaymentSession | null>(
    payment,
  );
  const [isBookingSubmitting, setIsBookingSubmitting] = useState(false);
  const [isCheckoutSubmitting, setIsCheckoutSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    const nextKeys = proposalItems.map((item) => item.key);
    setSelectedKeys((previousSelected) => {
      const nextKeySet = new Set(nextKeys);
      const knownKeySet = new Set(knownKeys);
      const retained = previousSelected.filter((key) => nextKeySet.has(key));
      const newlyAdded = nextKeys.filter((key) => !knownKeySet.has(key));
      return [...retained, ...newlyAdded];
    });
    setKnownKeys(nextKeys);
  }, [proposalKeySignature]);

  useEffect(() => {
    if (bookings.length > 0) {
      setActiveBooking(bookings[bookings.length - 1]);
    } else if (!sessionId) {
      setActiveBooking(null);
    }
  }, [bookings, sessionId]);

  useEffect(() => {
    setActivePayment(payment ?? null);
  }, [payment]);

  useEffect(() => {
    setErrorMessage(null);
  }, [sessionId]);

  const selectedKeySet = useMemo(() => new Set(selectedKeys), [selectedKeys]);
  const selectedItems = useMemo(
    () => proposalItems.filter((item) => selectedKeySet.has(item.key)),
    [proposalItems, selectedKeySet],
  );

  const currenciesInSelection = useMemo(
    () => Array.from(new Set(selectedItems.map((item) => item.currency))),
    [selectedItems],
  );
  const hasMixedCurrencies = currenciesInSelection.length > 1;
  const primaryCurrency =
    currenciesInSelection[0] ?? itinerary?.currency?.toUpperCase() ?? "USD";

  const totalsByCurrency = useMemo(() => {
    const totals = new Map<string, number>();
    for (const item of selectedItems) {
      const current = totals.get(item.currency) ?? 0;
      totals.set(item.currency, current + item.unit_price * item.quantity);
    }
    return Array.from(totals.entries());
  }, [selectedItems]);

  const selectedTotal = useMemo(
    () =>
      selectedItems.reduce(
        (sum, item) => sum + item.unit_price * item.quantity,
        0,
      ),
    [selectedItems],
  );

  const handleToggleItem = (key: string) => {
    setErrorMessage(null);
    setSelectedKeys((previous) =>
      previous.includes(key)
        ? previous.filter((existing) => existing !== key)
        : [...previous, key],
    );
    // Selection changed; require confirming the updated selection before paying.
    setActiveBooking(null);
  };

  const handleSelectAll = () => {
    setErrorMessage(null);
    setSelectedKeys(proposalItems.map((item) => item.key));
    setActiveBooking(null);
  };

  const handleClearSelection = () => {
    setErrorMessage(null);
    setSelectedKeys([]);
    setActiveBooking(null);
  };

  const handleConfirmBooking = async () => {
    if (!sessionId) {
      setErrorMessage("Start a planning session before confirming a booking.");
      return;
    }
    if (selectedItems.length === 0) {
      setErrorMessage("Select at least one flight, hotel, or activity to book.");
      return;
    }
    if (hasMixedCurrencies) {
      setErrorMessage(
        `Selected items use multiple currencies (${currenciesInSelection.join(", ")}). Select items in a single currency to book.`,
      );
      return;
    }

    setIsBookingSubmitting(true);
    setErrorMessage(null);
    try {
      const created = await client.createBooking(sessionId, {
        items: selectedItems.map(toBookingItem),
        currency: primaryCurrency,
      });
      setActiveBooking(created);
      onBookingCreated?.(created);
      if (created.status === "failed" || created.error) {
        setErrorMessage(
          created.error ?? "Booking could not be confirmed by the server.",
        );
      }
    } catch (error) {
      setErrorMessage(
        extractErrorText(error, "Failed to confirm booking. Please try again."),
      );
    } finally {
      setIsBookingSubmitting(false);
    }
  };

  const handleStartCheckout = async () => {
    if (!sessionId) {
      setErrorMessage("Start a planning session before starting checkout.");
      return;
    }
    if (!activeBooking || activeBooking.status === "failed") {
      setErrorMessage(
        "Confirm your booking selection before launching Stripe sandbox checkout.",
      );
      return;
    }

    setIsCheckoutSubmitting(true);
    setErrorMessage(null);
    try {
      const returnUrls = buildReturnUrls(sessionId);
      const paymentSession = await client.createCheckout(sessionId, {
        booking_id: activeBooking.id,
        ...returnUrls,
      });
      setActivePayment(paymentSession);
      onPaymentUpdated?.(paymentSession);

      if (paymentSession.status === "failed" || paymentSession.error) {
        setErrorMessage(
          paymentSession.error ??
            "Stripe sandbox checkout failed. No payment was completed.",
        );
      } else if (paymentSession.checkout_url && onLaunchCheckout) {
        onLaunchCheckout(paymentSession.checkout_url);
      }
    } catch (error) {
      setActivePayment(null);
      setErrorMessage(
        extractErrorText(
          error,
          "Stripe sandbox checkout failed. No payment was completed.",
        ),
      );
    } finally {
      setIsCheckoutSubmitting(false);
    }
  };

  if (!sessionId) {
    return (
      <div className="empty-state" data-testid="checkout-no-session">
        <p className="empty-state-title">No active session</p>
        <p className="empty-state-copy">
          Start a session to review proposed flights, hotels, and activities and
          run Stripe sandbox checkout.
        </p>
      </div>
    );
  }

  if (proposalItems.length === 0 && !activeBooking && !activePayment) {
    return (
      <div className="empty-state" data-testid="checkout-empty-state">
        <p className="empty-state-title">Nothing selected to book</p>
        <p className="empty-state-copy">
          Once the travel planner proposes flights, hotels, or activities,
          select your items here to review totals and launch Stripe sandbox
          checkout.
        </p>
      </div>
    );
  }

  const bookingIsReadyForCheckout =
    activeBooking !== null &&
    activeBooking.status !== "failed" &&
    activeBooking.status !== "cancelled" &&
    !activeBooking.error;

  const isBusy = isBookingSubmitting || isCheckoutSubmitting;

  return (
    <div className="checkout-panel" data-testid="checkout-panel">
      {errorMessage && (
        <div
          className="checkout-alert"
          role="alert"
          data-testid="checkout-error"
        >
          <p className="checkout-alert-title">Booking / Payment Error</p>
          <p className="checkout-alert-copy">{errorMessage}</p>
        </div>
      )}

      {proposalItems.length > 0 && (
        <>
          <div className="checkout-section-header">
            <span className="checkout-section-title">
              Proposed Items ({selectedItems.length}/{proposalItems.length})
            </span>
            <div className="checkout-actions">
              <button
                type="button"
                className="checkout-secondary-button"
                onClick={handleSelectAll}
                disabled={isBusy || selectedItems.length === proposalItems.length}
              >
                Select all
              </button>
              <button
                type="button"
                className="checkout-secondary-button"
                onClick={handleClearSelection}
                disabled={isBusy || selectedItems.length === 0}
              >
                Clear
              </button>
            </div>
          </div>

          {CATEGORY_ORDER.map(({ type, label }) => {
            const categoryItems = proposalItems.filter(
              (item) => item.item_type === type,
            );
            if (categoryItems.length === 0) {
              return null;
            }
            const selectedInCategory = categoryItems.filter((item) =>
              selectedKeySet.has(item.key),
            );
            const categoryCurrencies = new Set(
              selectedInCategory.map((item) => item.currency),
            );
            const categorySubtotal = selectedInCategory.reduce(
              (sum, item) => sum + item.unit_price * item.quantity,
              0,
            );

            return (
              <div
                key={type}
                className="checkout-section"
                data-testid={`checkout-group-${type}`}
              >
                <div className="checkout-section-header">
                  <h3 className="checkout-section-title">{label}</h3>
                  <span className="checkout-section-subtotal">
                    {selectedInCategory.length === 0
                      ? "None selected"
                      : categoryCurrencies.size === 1
                        ? formatMoney(
                            categorySubtotal,
                            selectedInCategory[0].currency,
                          )
                        : `${selectedInCategory.length} selected`}
                  </span>
                </div>

                <ul className="checkout-item-list">
                  {categoryItems.map((item) => {
                    const isSelected = selectedKeySet.has(item.key);
                    return (
                      <li
                        key={item.key}
                        className={`checkout-item${
                          isSelected ? " checkout-item--selected" : ""
                        }`}
                      >
                        <label className="checkout-item-label">
                          <input
                            type="checkbox"
                            className="checkout-item-checkbox"
                            checked={isSelected}
                            disabled={isBusy}
                            onChange={() => handleToggleItem(item.key)}
                            aria-label={`Select ${item.title}`}
                          />
                          <span className="checkout-item-info">
                            <span className="checkout-item-title">
                              {item.title}
                            </span>
                            {item.subtitle && (
                              <span className="checkout-item-meta">
                                {item.subtitle}
                              </span>
                            )}
                          </span>
                        </label>
                        <span className="checkout-item-price">
                          {formatMoney(item.unit_price, item.currency)}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </div>
            );
          })}

          <div
            className="checkout-summary"
            data-testid="checkout-itemized-summary"
          >
            {selectedItems.length === 0 ? (
              <div className="checkout-summary-row">
                <span>No items selected</span>
                <span className="checkout-summary-amount">
                  {formatMoney(0, primaryCurrency)}
                </span>
              </div>
            ) : (
              selectedItems.map((item) => (
                <div key={item.key} className="checkout-summary-row">
                  <span>{item.title}</span>
                  <span className="checkout-summary-amount">
                    {formatMoney(
                      item.unit_price * item.quantity,
                      item.currency,
                    )}
                  </span>
                </div>
              ))
            )}

            <div className="checkout-summary-total" data-testid="checkout-total">
              <span>Total ({selectedItems.length} item{selectedItems.length === 1 ? "" : "s"})</span>
              <span className="checkout-summary-amount">
                {hasMixedCurrencies
                  ? totalsByCurrency
                      .map(([curr, amt]) => formatMoney(amt, curr))
                      .join(" + ")
                  : formatMoney(selectedTotal, primaryCurrency)}
              </span>
            </div>
          </div>

          <div className="checkout-actions">
            <button
              type="button"
              className="primary-button"
              data-testid="confirm-booking-button"
              onClick={handleConfirmBooking}
              disabled={isBusy || selectedItems.length === 0 || hasMixedCurrencies}
            >
              {isBookingSubmitting
                ? "Confirming booking..."
                : activeBooking && bookingIsReadyForCheckout
                  ? "Update Booking"
                  : "Confirm Booking"}
            </button>

            <button
              type="button"
              className="primary-button"
              data-testid="launch-checkout-button"
              onClick={handleStartCheckout}
              disabled={isBusy || !bookingIsReadyForCheckout}
            >
              {isCheckoutSubmitting
                ? "Starting Stripe Checkout..."
                : "Pay with Stripe Sandbox"}
            </button>
          </div>
        </>
      )}

      {activeBooking && (
        <div
          className="checkout-status-card"
          data-testid="booking-status-card"
          data-tone={
            activeBooking.status === "confirmed"
              ? "confirmed"
              : activeBooking.status === "failed" ||
                  activeBooking.status === "cancelled"
                ? "error"
                : "pending"
          }
        >
          <div className="checkout-status-header">
            <h3 className="checkout-status-title">Booking Status</h3>
            <span
              className="checkout-badge"
              data-testid="booking-status-badge"
              data-tone={
                activeBooking.status === "confirmed"
                  ? "confirmed"
                  : activeBooking.status === "failed" ||
                      activeBooking.status === "cancelled"
                    ? "error"
                    : "pending"
              }
            >
              {activeBooking.status}
            </span>
          </div>
          <p className="checkout-status-copy">
            {activeBooking.status === "confirmed"
              ? `Booking confirmed for ${activeBooking.items.length} item${activeBooking.items.length === 1 ? "" : "s"}. Ready for Stripe sandbox checkout.`
              : activeBooking.status === "pending"
                ? "Booking is pending confirmation."
                : activeBooking.error ??
                  `Booking ${activeBooking.status}. Review items and try again.`}
          </p>
          <div className="checkout-status-meta">
            <span>Booking: {activeBooking.id}</span>
            <span>
              Total: {formatMoney(getBookingTotal(activeBooking), activeBooking.currency)}
            </span>
          </div>
        </div>
      )}

      {activePayment && <PaymentStatusCard payment={activePayment} />}
    </div>
  );
}

function PaymentStatusCard({ payment }: { payment: PaymentSession }) {
  const isSucceeded = payment.status === "succeeded" && !payment.error;
  const isFailed = payment.status === "failed" || Boolean(payment.error);
  const isCancelled = payment.status === "cancelled";

  const tone = isSucceeded
    ? "confirmed"
    : isFailed || isCancelled
      ? "error"
      : "pending";

  const heading = isSucceeded
    ? "Stripe Sandbox Payment Confirmed"
    : isFailed
      ? "Stripe Sandbox Payment Failed"
      : isCancelled
        ? "Stripe Sandbox Payment Cancelled"
        : payment.status === "requires_action"
          ? "Stripe Sandbox Checkout Ready"
          : "Stripe Sandbox Payment Pending";

  const description = isSucceeded
    ? "Your Stripe sandbox payment has been confirmed."
    : isFailed
      ? payment.error ??
        "Stripe sandbox checkout could not be completed. No charge was confirmed."
      : isCancelled
        ? "Checkout was cancelled before payment completed. You can start a new Stripe sandbox checkout when ready."
        : payment.status === "requires_action"
          ? "Complete the payment in the Stripe sandbox checkout page. Payment is not confirmed until Stripe completes it."
          : "Payment is currently processing in Stripe sandbox.";

  return (
    <div
      className="checkout-status-card"
      data-testid="payment-status-card"
      data-status={payment.status}
      data-tone={tone}
    >
      <div className="checkout-status-header">
        <h3 className="checkout-status-title">{heading}</h3>
        <span
          className="checkout-badge"
          data-testid="payment-status-badge"
          data-tone={tone}
        >
          {payment.status}
        </span>
      </div>

      <p className="checkout-status-copy">{description}</p>

      <div className="checkout-status-meta">
        <span>Amount: {formatMoney(payment.amount, payment.currency)}</span>
        {payment.provider_session_id && (
          <span>Stripe Session: {payment.provider_session_id}</span>
        )}
        {payment.booking_id && <span>Booking: {payment.booking_id}</span>}
      </div>

      {!isSucceeded && !isFailed && payment.checkout_url && (
        <a
          href={payment.checkout_url}
          target="_blank"
          rel="noopener noreferrer"
          className="checkout-external-link"
          data-testid="stripe-checkout-link"
        >
          Open Stripe Sandbox Checkout
        </a>
      )}
    </div>
  );
}
