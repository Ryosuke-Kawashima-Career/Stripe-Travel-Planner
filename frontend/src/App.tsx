import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ApiError, apiClient, type TravelPlannerApiClient } from "./api";
import { CalendarView } from "./components/CalendarView";
import { ChatPanel } from "./components/ChatPanel";
import { CheckoutPanel } from "./components/CheckoutPanel";
import { MapView } from "./components/MapView";
import { SwarmPanel } from "./components/SwarmPanel";
import { AppShell } from "./layout/AppShell";
import type {
  AgentEvent,
  ChatMessage,
  SessionState,
  StreamConnectionStatus,
} from "./types";

function mergeAgentEvents(
  existing: AgentEvent[],
  incoming?: AgentEvent[],
): AgentEvent[] {
  if (!incoming || incoming.length === 0) {
    return existing;
  }
  const seen = new Set(existing.map((evt) => evt.id));
  const merged = [...existing];
  for (const evt of incoming) {
    if (!seen.has(evt.id)) {
      seen.add(evt.id);
      merged.push(evt);
    }
  }
  return merged;
}

export interface AppProps {
  client?: TravelPlannerApiClient;
  initialSession?: SessionState | null;
  initialError?: string | null;
  chatPanel?: ReactNode;
  swarmPanel?: ReactNode;
  mapPanel?: ReactNode;
  calendarPanel?: ReactNode;
  itineraryPanel?: ReactNode;
  checkoutPanel?: ReactNode;
}

export function App({
  client = apiClient,
  initialSession = null,
  initialError = null,
  chatPanel,
  swarmPanel,
  mapPanel,
  calendarPanel,
  itineraryPanel,
  checkoutPanel,
}: AppProps) {
  const [session, setSession] = useState<SessionState | null>(initialSession);
  const [error, setError] = useState<string | null>(initialError);
  const [streamStatus, setStreamStatus] =
    useState<StreamConnectionStatus>("disconnected");
  const [isLoadingSession, setIsLoadingSession] = useState(false);
  const [isSendingChat, setIsSendingChat] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);

  const sessionId = session?.session_id ?? null;

  useEffect(() => {
    if (!sessionId) {
      setStreamStatus("disconnected");
      return;
    }

    const subscription = client.subscribeEvents(sessionId, {
      onEvent: (event) => {
        setSession((current) => {
          if (!current || current.session_id !== sessionId) {
            return current;
          }
          if (current.agent_events.some((existing) => existing.id === event.id)) {
            return current;
          }
          return {
            ...current,
            agent_events: [...current.agent_events, event],
          };
        });
      },
      onError: (streamError) => {
        setError(streamError.message);
      },
      onStatusChange: (status) => {
        setStreamStatus(status);
      },
    });

    return () => {
      subscription.close();
    };
  }, [client, sessionId]);

  const handleCreateSession = useCallback(async () => {
    setIsLoadingSession(true);
    setError(null);
    setChatError(null);
    try {
      const created = await client.createSession();
      setSession(created);
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : "Failed to create planning session";
      setError(message);
    } finally {
      setIsLoadingSession(false);
    }
  }, [client]);

  const handleSendMessage = useCallback(
    async (text: string) => {
      setIsSendingChat(true);
      setChatError(null);
      try {
        let activeSession = session;
        if (!activeSession) {
          activeSession = await client.createSession();
          setSession(activeSession);
        }

        const response = await client.sendChat(activeSession.session_id, {
          message: text,
        });

        setSession((current) => {
          const base = current ?? activeSession!;
          if (response.session) {
            return {
              ...response.session,
              agent_events: mergeAgentEvents(
                base.agent_events,
                response.session.agent_events,
              ),
            };
          }

          const userMessage: ChatMessage = {
            id: `msg_user_${Date.now()}`,
            role: "user",
            content: text,
            timestamp: new Date().toISOString(),
            metadata: {},
          };
          const nextMessages = [...base.messages, userMessage];
          if (!nextMessages.some((m) => m.id === response.message.id)) {
            nextMessages.push(response.message);
          }

          return {
            ...base,
            messages: nextMessages,
            itinerary:
              response.itinerary !== undefined
                ? response.itinerary
                : base.itinerary,
            agent_events: mergeAgentEvents(
              base.agent_events,
              response.agent_events,
            ),
            updated_at: response.message.timestamp,
          };
        });
      } catch (err) {
        const message =
          err instanceof ApiError
            ? err.message
            : err instanceof Error
              ? err.message
              : "Failed to send message";
        setChatError(message);
        throw err;
      } finally {
        setIsSendingChat(false);
      }
    },
    [client, session],
  );

  const defaultChatPanel = (
    <ChatPanel
      messages={session?.messages ?? []}
      itinerary={session?.itinerary ?? null}
      isSending={isSendingChat}
      error={chatError}
      sessionId={sessionId}
      onSendMessage={handleSendMessage}
      onDismissError={() => setChatError(null)}
    />
  );

  return (
    <AppShell
      sessionId={sessionId}
      streamStatus={streamStatus}
      isLoadingSession={isLoadingSession}
      error={error}
      onDismissError={() => setError(null)}
      onCreateSession={handleCreateSession}
      chatPanel={chatPanel ?? defaultChatPanel}
      swarmPanel={
        swarmPanel ?? (
          <SwarmPanel
            events={session?.agent_events ?? []}
            streamStatus={streamStatus}
          />
        )
      }
      mapPanel={mapPanel ?? <MapView itinerary={session?.itinerary ?? null} />}
      calendarPanel={
        calendarPanel ?? <CalendarView itinerary={session?.itinerary ?? null} />
      }
      itineraryPanel={itineraryPanel}
      checkoutPanel={
        checkoutPanel ?? (
          <CheckoutPanel
            sessionId={sessionId}
            itinerary={session?.itinerary ?? null}
            bookings={session?.bookings ?? []}
            payment={session?.payment ?? null}
            client={client}
            onBookingCreated={(booking) => {
              setSession((current) =>
                current && current.session_id === sessionId
                  ? { ...current, bookings: [...current.bookings, booking] }
                  : current,
              );
            }}
            onPaymentUpdated={(payment) => {
              setSession((current) =>
                current && current.session_id === sessionId
                  ? { ...current, payment }
                  : current,
              );
            }}
          />
        )
      }
    />
  );
}
