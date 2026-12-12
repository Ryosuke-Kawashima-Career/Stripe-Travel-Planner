import {
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import type { ChatMessage, Itinerary, MessageRole } from "../types";
import "./ChatPanel.css";

export interface ChatPanelProps {
  messages: ChatMessage[];
  itinerary?: Itinerary | null;
  isSending?: boolean;
  error?: string | null;
  sessionId?: string | null;
  onSendMessage: (message: string) => void | Promise<void>;
  onDismissError?: () => void;
  onQuickFeedback?: (feedbackPrompt: string) => void;
}

const STARTER_PROMPTS: readonly string[] = [
  "Plan a 4-day trip to Tokyo from SFO for 2 travelers under $3,000",
  "Plan a 3-day weekend in Paris with museums and a boutique hotel",
];

function formatRoleLabel(role: MessageRole): string {
  switch (role) {
    case "user":
      return "You";
    case "assistant":
      return "Travel Planner";
    case "system":
      return "System";
  }
}

function formatTimestamp(raw: string): string {
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) {
    return raw;
  }
  return parsed.toISOString().slice(11, 16) + " UTC";
}

function formatCurrency(amount: number, currency: string): string {
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: currency.toUpperCase(),
      maximumFractionDigits: 2,
    }).format(amount);
  } catch {
    return `${currency.toUpperCase()} ${amount.toFixed(2)}`;
  }
}

function computeItineraryTotal(itinerary: Itinerary): number {
  if (typeof itinerary.total_estimated_cost === "number") {
    return itinerary.total_estimated_cost;
  }
  const flights = itinerary.flights.reduce((sum, item) => sum + item.price, 0);
  const hotels = itinerary.hotels.reduce(
    (sum, item) => sum + item.total_price,
    0,
  );
  const activities = itinerary.activities.reduce(
    (sum, item) => sum + item.price,
    0,
  );
  return Math.round((flights + hotels + activities) * 100) / 100;
}

export function ChatPanel({
  messages,
  itinerary = null,
  isSending = false,
  error = null,
  sessionId = null,
  onSendMessage,
  onDismissError,
  onQuickFeedback,
}: ChatPanelProps) {
  const [draft, setDraft] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const visibleError = error ?? localError;
  const trimmedDraft = draft.trim();
  const canSubmit = trimmedDraft.length > 0 && !isSending;

  const submitMessage = async () => {
    if (!canSubmit) {
      return;
    }
    const outgoing = trimmedDraft;
    setLocalError(null);
    try {
      await onSendMessage(outgoing);
      setDraft("");
    } catch (err) {
      const detail =
        err instanceof Error && err.message.trim()
          ? err.message
          : "Failed to send chat message";
      setLocalError(detail);
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void submitMessage();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submitMessage();
    }
  };

  const handleApplyPrompt = (prompt: string) => {
    setDraft(prompt);
    onQuickFeedback?.(prompt);
    textareaRef.current?.focus();
  };

  const handleDismissError = () => {
    setLocalError(null);
    onDismissError?.();
  };

  const estimatedTotal = itinerary ? computeItineraryTotal(itinerary) : null;
  const primaryFlight = itinerary?.flights[0] ?? null;
  const primaryHotel = itinerary?.hotels[0] ?? null;
  const activitiesCount = itinerary?.activities.length ?? 0;

  return (
    <div className="chat-panel" data-testid="chat-panel">
      {itinerary && (
        <section
          className="chat-proposal-summary"
          aria-label="Current proposal summary"
          data-testid="proposal-summary"
        >
          <div className="chat-proposal-header">
            <h3 className="chat-proposal-title">{itinerary.title}</h3>
            {estimatedTotal !== null && (
              <span
                className="chat-proposal-total"
                data-testid="proposal-total"
              >
                {formatCurrency(estimatedTotal, itinerary.currency)}
              </span>
            )}
          </div>
          <p className="chat-proposal-meta">
            {`${itinerary.destination} · ${itinerary.days.length} day${
              itinerary.days.length === 1 ? "" : "s"
            }`}
          </p>

          <div className="chat-proposal-sections">
            <div className="chat-proposal-row">
              <div className="chat-proposal-row-info">
                <span className="chat-proposal-row-label">Flights</span>
                {primaryFlight ? (
                  <span className="chat-proposal-row-value">
                    {`${primaryFlight.airline} ${primaryFlight.flight_number} (${primaryFlight.origin.name} → ${primaryFlight.destination.name}) · ${formatCurrency(primaryFlight.price, primaryFlight.currency)}`}
                  </span>
                ) : (
                  <span className="chat-proposal-row-empty">
                    No flights proposed yet
                  </span>
                )}
              </div>
              <button
                type="button"
                className="chat-feedback-chip"
                disabled={isSending}
                onClick={() =>
                  handleApplyPrompt(
                    primaryFlight
                      ? `Please revise the flight (${primaryFlight.airline} ${primaryFlight.flight_number}) to a cheaper or nonstop option.`
                      : "Please search for flight options for this itinerary.",
                  )
                }
              >
                Revise flight
              </button>
            </div>

            <div className="chat-proposal-row">
              <div className="chat-proposal-row-info">
                <span className="chat-proposal-row-label">Hotel</span>
                {primaryHotel ? (
                  <span className="chat-proposal-row-value">
                    {`${primaryHotel.name} (${primaryHotel.check_in} to ${primaryHotel.check_out}) · ${formatCurrency(primaryHotel.total_price, primaryHotel.currency)}`}
                  </span>
                ) : (
                  <span className="chat-proposal-row-empty">
                    No hotel proposed yet
                  </span>
                )}
              </div>
              <button
                type="button"
                className="chat-feedback-chip"
                disabled={isSending}
                onClick={() =>
                  handleApplyPrompt(
                    primaryHotel
                      ? `Please replace ${primaryHotel.name} with a different hotel option.`
                      : "Please suggest a hotel for these dates.",
                  )
                }
              >
                Revise hotel
              </button>
            </div>

            <div className="chat-proposal-row">
              <div className="chat-proposal-row-info">
                <span className="chat-proposal-row-label">Activities</span>
                {activitiesCount > 0 ? (
                  <span className="chat-proposal-row-value">
                    {`${activitiesCount} planned: ${itinerary.activities
                      .slice(0, 2)
                      .map((a) => a.title)
                      .join(", ")}${activitiesCount > 2 ? "…" : ""}`}
                  </span>
                ) : (
                  <span className="chat-proposal-row-empty">
                    No activities proposed yet
                  </span>
                )}
              </div>
              <button
                type="button"
                className="chat-feedback-chip"
                disabled={isSending}
                onClick={() =>
                  handleApplyPrompt(
                    "Please adjust the proposed activities and suggest an alternative experience.",
                  )
                }
              >
                Revise activities
              </button>
            </div>
          </div>
        </section>
      )}

      {visibleError && (
        <div
          className="chat-error-banner"
          role="alert"
          data-testid="chat-error"
        >
          <span>{visibleError}</span>
          <button
            type="button"
            className="error-banner-dismiss"
            onClick={handleDismissError}
          >
            Dismiss
          </button>
        </div>
      )}

      <div
        className="chat-thread"
        role="log"
        aria-live="polite"
        aria-label="Conversation history"
        data-testid="chat-thread"
      >
        {messages.length === 0 ? (
          <div className="empty-state" data-testid="chat-empty-state">
            <p className="empty-state-title">
              {sessionId
                ? "Describe your trip to get started"
                : "Ask the travel planner for a trip"}
            </p>
            <p className="empty-state-copy">
              Include your destination, dates, travelers, or budget. Once a
              proposal appears, send follow-up feedback to revise flights,
              hotels, or activities.
            </p>
            <div className="chat-starters">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="chat-starter-button"
                  disabled={isSending}
                  onClick={() => handleApplyPrompt(prompt)}
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => (
            <article
              key={msg.id}
              className={`chat-message chat-message--${msg.role}`}
              data-testid={`chat-message-${msg.role}`}
            >
              <div className="chat-message-meta">
                <span className="chat-message-role">
                  {formatRoleLabel(msg.role)}
                </span>
                <span className="chat-message-time">
                  {formatTimestamp(msg.timestamp)}
                </span>
              </div>
              <p className="chat-message-content">{msg.content}</p>
            </article>
          ))
        )}

        {isSending && (
          <div
            className="chat-loading-indicator"
            role="status"
            data-testid="chat-loading"
          >
            <span className="chat-loading-dot" aria-hidden="true" />
            <span>
              {itinerary
                ? "Revising itinerary with your feedback..."
                : "Planning your itinerary with subagents..."}
            </span>
          </div>
        )}
      </div>

      <form
        className="chat-composer"
        onSubmit={handleSubmit}
        data-testid="chat-form"
      >
        <label className="chat-composer-label" htmlFor="chat-message-input">
          {itinerary
            ? "Send feedback on this proposal"
            : "Request a travel plan"}
        </label>
        <div className="chat-composer-row">
          <textarea
            ref={textareaRef}
            id="chat-message-input"
            className="chat-textarea"
            rows={2}
            value={draft}
            disabled={isSending}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={
              itinerary
                ? "e.g. Switch to a cheaper hotel or move the museum to day 2..."
                : "e.g. Plan a 4-day trip to Tokyo from SFO in May..."
            }
          />
          <button
            type="submit"
            className="primary-button"
            disabled={!canSubmit}
            data-testid="chat-submit-button"
          >
            {isSending ? "Sending..." : itinerary ? "Send Feedback" : "Send"}
          </button>
        </div>
      </form>
    </div>
  );
}
