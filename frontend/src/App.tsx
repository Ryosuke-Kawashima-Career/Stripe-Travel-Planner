import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ApiError, apiClient, type TravelPlannerApiClient } from "./api";
import { AppShell } from "./layout/AppShell";
import type { SessionState, StreamConnectionStatus } from "./types";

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

  return (
    <AppShell
      sessionId={sessionId}
      streamStatus={streamStatus}
      isLoadingSession={isLoadingSession}
      error={error}
      onDismissError={() => setError(null)}
      onCreateSession={handleCreateSession}
      chatPanel={chatPanel}
      swarmPanel={swarmPanel}
      mapPanel={mapPanel}
      calendarPanel={calendarPanel}
      itineraryPanel={itineraryPanel}
      checkoutPanel={checkoutPanel}
    />
  );
}
