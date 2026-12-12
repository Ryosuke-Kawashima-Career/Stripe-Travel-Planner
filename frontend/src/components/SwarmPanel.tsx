import { useMemo, useState } from "react";
import {
  AGENT_ROLES,
  type AgentEvent,
  type AgentRole,
  type AgentStatus,
  type StreamConnectionStatus,
} from "../types";
import "./SwarmPanel.css";

export interface SwarmPanelProps {
  events: readonly AgentEvent[];
  streamStatus?: StreamConnectionStatus;
  streamError?: string | null;
}

export interface AgentSnapshot {
  role: AgentRole;
  label: string;
  agentName: string;
  status: AgentStatus;
  currentTask: string | null;
  errorDetail: string | null;
  blockedReason: string | null;
  lastUpdated: string | null;
  eventCount: number;
  metadataTags: Array<{ key: string; value: string }>;
}

const ROLE_LABELS: Record<AgentRole, string> = {
  coordinator: "Coordinator",
  flights: "Flights",
  hotels: "Hotels",
  activities: "Activities",
  booking: "Booking",
  payment: "Payment",
};

const DISPLAY_METADATA_KEYS = [
  "provider",
  "destination",
  "step",
  "action",
  "blocked_by",
] as const;

function extractStringMetadata(
  metadata: Record<string, unknown> | undefined,
  key: string,
): string | null {
  if (!metadata) {
    return null;
  }
  const value = metadata[key];
  if (typeof value === "string" && value.trim().length > 0) {
    return value.trim();
  }
  return null;
}

function extractMetadataTags(
  metadata: Record<string, unknown> | undefined,
): Array<{ key: string; value: string }> {
  if (!metadata) {
    return [];
  }
  const tags: Array<{ key: string; value: string }> = [];
  for (const key of DISPLAY_METADATA_KEYS) {
    const raw = metadata[key];
    if (typeof raw === "string" && raw.trim().length > 0) {
      tags.push({ key, value: raw.trim() });
    } else if (typeof raw === "number") {
      tags.push({ key, value: String(raw) });
    }
  }
  return tags;
}

export function formatEventTime(timestamp: string): string {
  const parsed = new Date(timestamp);
  if (Number.isNaN(parsed.getTime())) {
    return timestamp;
  }
  return parsed.toISOString().slice(11, 19) + "Z";
}

export function deriveAgentSnapshots(
  events: readonly AgentEvent[],
): AgentSnapshot[] {
  const grouped = new Map<AgentRole, AgentEvent[]>();
  for (const role of AGENT_ROLES) {
    grouped.set(role, []);
  }
  for (const event of events) {
    const bucket = grouped.get(event.role);
    if (bucket) {
      bucket.push(event);
    }
  }

  return AGENT_ROLES.map((role) => {
    const roleEvents = grouped.get(role) ?? [];
    const latest = roleEvents[roleEvents.length - 1];

    if (!latest) {
      return {
        role,
        label: ROLE_LABELS[role],
        agentName: role,
        status: "idle",
        currentTask: null,
        errorDetail: null,
        blockedReason: null,
        lastUpdated: null,
        eventCount: 0,
        metadataTags: [],
      };
    }

    const explicitError = extractStringMetadata(latest.metadata, "error");
    const blockedBy =
      extractStringMetadata(latest.metadata, "blocked_by") ??
      extractStringMetadata(latest.metadata, "reason");

    return {
      role,
      label: ROLE_LABELS[role],
      agentName: latest.agent_name,
      status: latest.status,
      currentTask: latest.summary,
      errorDetail:
        latest.status === "error" ? (explicitError ?? latest.summary) : null,
      blockedReason:
        latest.status === "waiting" ? (blockedBy ?? latest.summary) : null,
      lastUpdated: latest.timestamp,
      eventCount: roleEvents.length,
      metadataTags: extractMetadataTags(latest.metadata),
    };
  });
}

type TimelineFilter = "all" | "errors" | AgentRole;

export function SwarmPanel({
  events,
  streamStatus = "disconnected",
  streamError = null,
}: SwarmPanelProps) {
  const [filter, setFilter] = useState<TimelineFilter>("all");

  const snapshots = useMemo(() => deriveAgentSnapshots(events), [events]);

  const errorAgents = useMemo(
    () => snapshots.filter((agent) => agent.status === "error"),
    [snapshots],
  );

  const waitingAgents = useMemo(
    () => snapshots.filter((agent) => agent.status === "waiting"),
    [snapshots],
  );

  const counts = useMemo(() => {
    let working = 0;
    let waiting = 0;
    let done = 0;
    let error = 0;
    for (const agent of snapshots) {
      if (agent.status === "working") working += 1;
      else if (agent.status === "waiting") waiting += 1;
      else if (agent.status === "done") done += 1;
      else if (agent.status === "error") error += 1;
    }
    return { working, waiting, done, error };
  }, [snapshots]);

  const orderedEvents = useMemo(
    () => events.map((event, index) => ({ event, seq: index + 1 })),
    [events],
  );

  const filteredEvents = useMemo(() => {
    if (filter === "all") {
      return orderedEvents;
    }
    if (filter === "errors") {
      return orderedEvents.filter(({ event }) => event.status === "error");
    }
    return orderedEvents.filter(({ event }) => event.role === filter);
  }, [filter, orderedEvents]);

  const toggleRoleFilter = (role: AgentRole) => {
    setFilter((current) => (current === role ? "all" : role));
  };

  return (
    <div className="swarm-panel" data-testid="swarm-panel">
      <div className="swarm-summary-bar" data-testid="swarm-summary">
        <div className="swarm-summary-counts">
          <span className="swarm-count--working">
            working: {counts.working}
          </span>
          <span className="swarm-count--waiting">
            waiting: {counts.waiting}
          </span>
          <span className="swarm-count--done">done: {counts.done}</span>
          <span className="swarm-count--error">errors: {counts.error}</span>
        </div>
        <span data-testid="swarm-stream-state">stream: {streamStatus}</span>
      </div>

      {(streamError || errorAgents.length > 0) && (
        <div
          className="swarm-alert swarm-alert--error"
          role="alert"
          data-testid="swarm-error-alert"
        >
          <p className="swarm-alert-title">
            {errorAgents.length > 0
              ? `Agent failure detected (${errorAgents.length})`
              : "Live stream error"}
          </p>
          <ul className="swarm-alert-list">
            {streamError && <li>Stream: {streamError}</li>}
            {errorAgents.map((agent) => (
              <li key={agent.role}>
                <strong>@{agent.agentName}</strong> ({agent.label}):{" "}
                {agent.errorDetail}
              </li>
            ))}
          </ul>
        </div>
      )}

      {waitingAgents.length > 0 && (
        <div
          className="swarm-alert swarm-alert--waiting"
          role="status"
          data-testid="swarm-blocked-notice"
        >
          <p className="swarm-alert-title">
            Waiting / blocked ({waitingAgents.length})
          </p>
          <ul className="swarm-alert-list">
            {waitingAgents.map((agent) => (
              <li key={agent.role}>
                <strong>@{agent.agentName}</strong>: {agent.blockedReason}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="swarm-roster" data-testid="swarm-roster">
        {snapshots.map((agent) => {
          const isSelected = filter === agent.role;
          return (
            <button
              key={agent.role}
              type="button"
              className={`swarm-agent-card${
                agent.role === "coordinator"
                  ? " swarm-agent-card--coordinator"
                  : ""
              }${isSelected ? " swarm-agent-card--selected" : ""}`}
              data-testid={`agent-card-${agent.role}`}
              data-agent-role={agent.role}
              data-agent-status={agent.status}
              aria-pressed={isSelected}
              onClick={() => toggleRoleFilter(agent.role)}
            >
              <div className="swarm-agent-top">
                <div className="swarm-agent-identity">
                  <span className="swarm-agent-role">{agent.label}</span>
                  <span className="swarm-agent-handle">@{agent.agentName}</span>
                </div>
                <span
                  className={`swarm-status-badge swarm-status-badge--${agent.status}`}
                  data-testid={`agent-status-${agent.role}`}
                >
                  <span className="swarm-status-dot" aria-hidden="true" />
                  {agent.status}
                </span>
              </div>

              <p
                className={`swarm-agent-task${
                  agent.status === "error" ? " swarm-agent-task--error" : ""
                }`}
              >
                {agent.currentTask ?? "Idle — awaiting delegation"}
              </p>

              {agent.metadataTags.length > 0 && (
                <div className="swarm-agent-meta">
                  {agent.metadataTags.map((tag) => (
                    <span key={tag.key} className="swarm-meta-chip">
                      {tag.key}: {tag.value}
                    </span>
                  ))}
                </div>
              )}
            </button>
          );
        })}
      </div>

      <div className="swarm-timeline-section" data-testid="swarm-timeline">
        <div className="swarm-timeline-header">
          <h3 className="swarm-section-title">
            Activity Timeline ({filteredEvents.length})
          </h3>
          <div className="swarm-filter-bar" role="group" aria-label="Filter timeline">
            <button
              type="button"
              className="swarm-filter-chip"
              aria-pressed={filter === "all"}
              onClick={() => setFilter("all")}
            >
              All
            </button>
            {errorAgents.length > 0 && (
              <button
                type="button"
                className="swarm-filter-chip"
                aria-pressed={filter === "errors"}
                onClick={() =>
                  setFilter((current) =>
                    current === "errors" ? "all" : "errors",
                  )
                }
              >
                Errors
              </button>
            )}
          </div>
        </div>

        {filteredEvents.length === 0 ? (
          <div className="empty-state" data-testid="swarm-timeline-empty">
            <p className="empty-state-title">
              {events.length === 0
                ? "No agent activity yet"
                : "No matching events"}
            </p>
            <p className="empty-state-copy">
              {events.length === 0
                ? "Send a travel request to watch the coordinator delegate to flights, hotels, activities, booking, and payment subagents."
                : "Clear the active agent filter to view all swarm events."}
            </p>
          </div>
        ) : (
          <ol className="swarm-timeline-list">
            {filteredEvents.map(({ event, seq }) => {
              const errorMeta = extractStringMetadata(event.metadata, "error");
              return (
                <li
                  key={event.id}
                  className="swarm-event-item"
                  data-testid="swarm-event"
                  data-event-role={event.role}
                  data-event-status={event.status}
                >
                  <div className="swarm-event-meta">
                    <span className="swarm-event-seq">#{seq}</span>
                    <span className="swarm-event-agent">
                      @{event.agent_name}
                    </span>
                    <span
                      className={`swarm-status-badge swarm-status-badge--${event.status}`}
                    >
                      {event.status}
                    </span>
                    <time dateTime={event.timestamp}>
                      {formatEventTime(event.timestamp)}
                    </time>
                  </div>
                  <p className="swarm-event-summary">{event.summary}</p>
                  {errorMeta && errorMeta !== event.summary && (
                    <p className="swarm-event-error-detail">{errorMeta}</p>
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </div>
    </div>
  );
}
