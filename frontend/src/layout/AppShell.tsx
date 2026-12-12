import { useState, type ReactNode } from "react";
import type { StreamConnectionStatus } from "../types";

export type MobilePanelId = "chat" | "swarm" | "itinerary" | "checkout";
export type ItineraryViewMode = "map" | "calendar";

export interface AppShellProps {
  sessionId?: string | null;
  streamStatus?: StreamConnectionStatus;
  isLoadingSession?: boolean;
  error?: string | null;
  onDismissError?: () => void;
  onCreateSession?: () => void;
  chatPanel?: ReactNode;
  swarmPanel?: ReactNode;
  mapPanel?: ReactNode;
  calendarPanel?: ReactNode;
  itineraryPanel?: ReactNode;
  checkoutPanel?: ReactNode;
}

const MOBILE_TABS: ReadonlyArray<{ id: MobilePanelId; label: string }> = [
  { id: "chat", label: "Chat" },
  { id: "itinerary", label: "Itinerary" },
  { id: "swarm", label: "Swarm" },
  { id: "checkout", label: "Booking" },
];

export function AppShell({
  sessionId = null,
  streamStatus = "disconnected",
  isLoadingSession = false,
  error = null,
  onDismissError,
  onCreateSession,
  chatPanel,
  swarmPanel,
  mapPanel,
  calendarPanel,
  itineraryPanel,
  checkoutPanel,
}: AppShellProps) {
  const [activeMobilePanel, setActiveMobilePanel] =
    useState<MobilePanelId>("chat");
  const [itineraryView, setItineraryView] = useState<ItineraryViewMode>("map");

  const panelClass = (slot: MobilePanelId) =>
    `panel-card panel-slot-${slot}${
      activeMobilePanel !== slot ? " panel-card--mobile-hidden" : ""
    }`;

  return (
    <div className="app-shell" data-theme="light">
      <header className="app-header">
        <div className="app-brand">
          <span className="app-brand-mark" aria-hidden="true">
            S
          </span>
          <h1 className="app-title">Stripe Travel Planner</h1>
        </div>

        <div className="app-header-controls">
          <span
            className="status-pill"
            data-testid="session-status-pill"
            data-status={sessionId ? "connected" : "disconnected"}
          >
            <span className="status-dot" aria-hidden="true" />
            {sessionId ? `Session: ${sessionId}` : "No active session"}
          </span>

          <span
            className="status-pill"
            data-testid="stream-status-pill"
            data-status={streamStatus}
          >
            <span className="status-dot" aria-hidden="true" />
            {`Swarm: ${streamStatus}`}
          </span>

          {onCreateSession && (
            <button
              type="button"
              className="primary-button"
              onClick={onCreateSession}
              disabled={isLoadingSession}
            >
              {isLoadingSession ? "Starting..." : "New Session"}
            </button>
          )}
        </div>
      </header>

      {error && (
        <div className="error-banner" role="alert">
          <span>{error}</span>
          {onDismissError && (
            <button
              type="button"
              className="error-banner-dismiss"
              onClick={onDismissError}
            >
              Dismiss
            </button>
          )}
        </div>
      )}

      <nav
        className="mobile-panel-nav"
        aria-label="Workspace panels"
        role="tablist"
      >
        {MOBILE_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={activeMobilePanel === tab.id}
            className="mobile-nav-tab"
            onClick={() => setActiveMobilePanel(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </nav>

      <main className="workspace-grid">
        <section
          className={panelClass("chat")}
          data-slot="chat"
          aria-label="Chat panel"
        >
          <div className="panel-header">
            <h2 className="panel-title">Travel Chat</h2>
            <span className="panel-subtitle">Plan &amp; revise</span>
          </div>
          <div className="panel-body">
            {chatPanel ?? (
              <div className="empty-state">
                <p className="empty-state-title">No conversation started</p>
                <p className="empty-state-copy">
                  Start a session to request a travel plan or send feedback on
                  proposed flights, hotels, and activities.
                </p>
              </div>
            )}
          </div>
        </section>

        <section
          className={panelClass("itinerary")}
          data-slot="itinerary"
          aria-label="Itinerary panel"
        >
          <div className="panel-header">
            <h2 className="panel-title">Itinerary</h2>
            {!itineraryPanel && (
              <div
                className="segmented-tabs"
                role="tablist"
                aria-label="Itinerary view"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={itineraryView === "map"}
                  className="segmented-tab"
                  onClick={() => setItineraryView("map")}
                >
                  Map
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={itineraryView === "calendar"}
                  className="segmented-tab"
                  onClick={() => setItineraryView("calendar")}
                >
                  Calendar
                </button>
              </div>
            )}
          </div>
          <div className="panel-body">
            {itineraryPanel ??
              (itineraryView === "map"
                ? (mapPanel ?? (
                    <div className="empty-state" data-testid="map-empty-state">
                      <p className="empty-state-title">No itinerary on map</p>
                      <p className="empty-state-copy">
                        Destinations, hotels, and scheduled activities will
                        appear here once an itinerary is generated.
                      </p>
                    </div>
                  ))
                : (calendarPanel ?? (
                    <div
                      className="empty-state"
                      data-testid="calendar-empty-state"
                    >
                      <p className="empty-state-title">No scheduled days</p>
                      <p className="empty-state-copy">
                        Your day-by-day schedule of flights, hotel stays, and
                        activities will appear here once planned.
                      </p>
                    </div>
                  )))}
          </div>
        </section>

        <section
          className={panelClass("checkout")}
          data-slot="checkout"
          aria-label="Booking and checkout panel"
        >
          <div className="panel-header">
            <h2 className="panel-title">Booking &amp; Checkout</h2>
            <span className="panel-subtitle">Stripe Sandbox</span>
          </div>
          <div className="panel-body">
            {checkoutPanel ?? (
              <div className="empty-state">
                <p className="empty-state-title">Nothing selected to book</p>
                <p className="empty-state-copy">
                  Confirm proposed flights, hotels, and activities to review
                  totals and launch Stripe sandbox checkout.
                </p>
              </div>
            )}
          </div>
        </section>

        <section
          className={panelClass("swarm")}
          data-slot="swarm"
          aria-label="Swarm UI panel"
        >
          <div className="panel-header">
            <h2 className="panel-title">Agent Swarm</h2>
            <span className="panel-subtitle">Live activity</span>
          </div>
          <div className="panel-body">
            {swarmPanel ?? (
              <div className="empty-state">
                <p className="empty-state-title">Swarm idle</p>
                <p className="empty-state-copy">
                  Coordinator and subagent activity (flights, hotels,
                  activities, booking, payment) will stream here in real time.
                </p>
              </div>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
