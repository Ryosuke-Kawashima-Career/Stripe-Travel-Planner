/**
 * Typed REST + SSE client for the Stripe Travel Planner backend API.
 * All network, HTTP, and payload errors are surfaced explicitly via ApiError.
 */

import type {
  AgentEvent,
  ApiErrorPayload,
  ChatRequest,
  ChatResponse,
  CheckoutResponse,
  CreateBookingRequest,
  CreateBookingResponse,
  CreateCheckoutRequest,
  CreateSessionRequest,
  CreateSessionResponse,
  SessionState,
  StreamConnectionStatus,
} from "../types";

export class ApiError extends Error {
  readonly status: number;
  readonly endpoint: string;
  readonly code?: string;
  readonly provider?: string;
  readonly details?: unknown;

  constructor(
    message: string,
    options: {
      status: number;
      endpoint: string;
      code?: string;
      provider?: string;
      details?: unknown;
      cause?: unknown;
    },
  ) {
    super(message, options.cause !== undefined ? { cause: options.cause } : undefined);
    this.name = "ApiError";
    this.status = options.status;
    this.endpoint = options.endpoint;
    this.code = options.code;
    this.provider = options.provider;
    this.details = options.details;
  }
}

export interface EventSourceLike {
  onopen: ((event: Event) => void) | null;
  onmessage: ((event: MessageEvent<string>) => void) | null;
  onerror: ((event: Event) => void) | null;
  addEventListener(type: string, listener: (event: Event) => void): void;
  removeEventListener(type: string, listener: (event: Event) => void): void;
  close(): void;
}

export type EventSourceFactory = (url: string) => EventSourceLike;

export interface EventStreamHandlers {
  onEvent: (event: AgentEvent) => void;
  onError: (error: ApiError) => void;
  onStatusChange?: (status: StreamConnectionStatus) => void;
}

export interface EventStreamSubscription {
  close(): void;
}

export interface ApiClientOptions {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  eventSourceFactory?: EventSourceFactory;
}

function normalizeBaseUrl(rawBaseUrl: string | undefined): string {
  if (!rawBaseUrl) {
    return "";
  }
  return rawBaseUrl.replace(/\/+$/, "");
}

function defaultBaseUrl(): string {
  const envUrl =
    typeof import.meta !== "undefined" &&
    typeof import.meta.env !== "undefined" &&
    typeof import.meta.env.VITE_API_BASE_URL === "string"
      ? import.meta.env.VITE_API_BASE_URL
      : "";
  return normalizeBaseUrl(envUrl);
}

function defaultEventSourceFactory(url: string): EventSourceLike {
  if (typeof EventSource === "undefined") {
    throw new ApiError("EventSource is not supported in this environment", {
      status: 0,
      endpoint: url,
      code: "SSE_UNSUPPORTED",
    });
  }
  return new EventSource(url);
}

function isAgentEventPayload(value: unknown): value is AgentEvent {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.agent_name === "string" &&
    typeof candidate.role === "string" &&
    typeof candidate.status === "string" &&
    typeof candidate.summary === "string"
  );
}

function extractErrorMessage(
  payload: unknown,
  fallbackStatus: number,
  fallbackStatusText: string,
): { message: string; code?: string; provider?: string } {
  if (typeof payload === "object" && payload !== null) {
    const body = payload as ApiErrorPayload;
    const message =
      (typeof body.detail === "string" && body.detail.trim()) ||
      (typeof body.message === "string" && body.message.trim()) ||
      `Request failed with status ${fallbackStatus}${fallbackStatusText ? ` (${fallbackStatusText})` : ""}`;
    return {
      message,
      code: typeof body.code === "string" ? body.code : undefined,
      provider: typeof body.provider === "string" ? body.provider : undefined,
    };
  }
  if (typeof payload === "string" && payload.trim()) {
    return { message: payload.trim() };
  }
  return {
    message: `Request failed with status ${fallbackStatus}${fallbackStatusText ? ` (${fallbackStatusText})` : ""}`,
  };
}

export class TravelPlannerApiClient {
  private readonly baseUrl: string;
  private readonly fetchImpl: typeof fetch;
  private readonly eventSourceFactory: EventSourceFactory;

  constructor(options: ApiClientOptions = {}) {
    this.baseUrl =
      options.baseUrl !== undefined
        ? normalizeBaseUrl(options.baseUrl)
        : defaultBaseUrl();
    this.fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init));
    this.eventSourceFactory =
      options.eventSourceFactory ?? defaultEventSourceFactory;
  }

  private buildUrl(path: string): string {
    return `${this.baseUrl}${path}`;
  }

  private requireSessionId(sessionId: string, endpoint: string): string {
    const trimmed = sessionId.trim();
    if (!trimmed) {
      throw new ApiError("sessionId is required", {
        status: 0,
        endpoint,
        code: "INVALID_SESSION_ID",
      });
    }
    return encodeURIComponent(trimmed);
  }

  private async requestJson<T>(
    path: string,
    init: RequestInit = {},
  ): Promise<T> {
    const url = this.buildUrl(path);
    const headers = new Headers(init.headers);
    headers.set("Accept", "application/json");
    if (init.body !== undefined && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }

    let response: Response;
    try {
      response = await this.fetchImpl(url, { ...init, headers });
    } catch (error) {
      const detail = error instanceof Error ? error.message : "Network error";
      throw new ApiError(`Network request failed: ${detail}`, {
        status: 0,
        endpoint: url,
        code: "NETWORK_ERROR",
        cause: error,
      });
    }

    const rawText = await response.text();
    let parsedBody: unknown = undefined;
    let jsonParseError: unknown = undefined;

    if (rawText.trim().length > 0) {
      try {
        parsedBody = JSON.parse(rawText);
      } catch (error) {
        jsonParseError = error;
      }
    }

    if (!response.ok) {
      const { message, code, provider } = extractErrorMessage(
        parsedBody ?? rawText,
        response.status,
        response.statusText,
      );
      throw new ApiError(message, {
        status: response.status,
        endpoint: url,
        code,
        provider,
        details: parsedBody ?? rawText,
      });
    }

    if (jsonParseError !== undefined || parsedBody === undefined) {
      throw new ApiError("Server returned invalid or empty JSON response", {
        status: response.status,
        endpoint: url,
        code: "INVALID_JSON",
        details: rawText,
        cause: jsonParseError,
      });
    }

    return parsedBody as T;
  }

  async createSession(
    request?: CreateSessionRequest,
    signal?: AbortSignal,
  ): Promise<CreateSessionResponse> {
    return this.requestJson<CreateSessionResponse>("/api/sessions", {
      method: "POST",
      body: request ? JSON.stringify(request) : JSON.stringify({}),
      signal,
    });
  }

  async getSession(
    sessionId: string,
    signal?: AbortSignal,
  ): Promise<SessionState> {
    const encodedId = this.requireSessionId(sessionId, "/api/sessions/{id}");
    return this.requestJson<SessionState>(`/api/sessions/${encodedId}`, {
      method: "GET",
      signal,
    });
  }

  async sendChat(
    sessionId: string,
    request: ChatRequest,
    signal?: AbortSignal,
  ): Promise<ChatResponse> {
    const encodedId = this.requireSessionId(
      sessionId,
      "/api/sessions/{id}/chat",
    );
    return this.requestJson<ChatResponse>(`/api/sessions/${encodedId}/chat`, {
      method: "POST",
      body: JSON.stringify(request),
      signal,
    });
  }

  async createBooking(
    sessionId: string,
    request: CreateBookingRequest,
    signal?: AbortSignal,
  ): Promise<CreateBookingResponse> {
    const encodedId = this.requireSessionId(
      sessionId,
      "/api/sessions/{id}/bookings",
    );
    return this.requestJson<CreateBookingResponse>(
      `/api/sessions/${encodedId}/bookings`,
      {
        method: "POST",
        body: JSON.stringify(request),
        signal,
      },
    );
  }

  async createCheckout(
    sessionId: string,
    request: CreateCheckoutRequest = {},
    signal?: AbortSignal,
  ): Promise<CheckoutResponse> {
    const encodedId = this.requireSessionId(
      sessionId,
      "/api/sessions/{id}/checkout",
    );
    return this.requestJson<CheckoutResponse>(
      `/api/sessions/${encodedId}/checkout`,
      {
        method: "POST",
        body: JSON.stringify(request),
        signal,
      },
    );
  }

  subscribeEvents(
    sessionId: string,
    handlers: EventStreamHandlers,
  ): EventStreamSubscription {
    const encodedId = this.requireSessionId(
      sessionId,
      "/api/sessions/{id}/events",
    );
    const url = this.buildUrl(`/api/sessions/${encodedId}/events`);

    handlers.onStatusChange?.("connecting");

    let source: EventSourceLike;
    try {
      source = this.eventSourceFactory(url);
    } catch (error) {
      const apiError =
        error instanceof ApiError
          ? error
          : new ApiError(
              error instanceof Error
                ? error.message
                : "Failed to open event stream",
              {
                status: 0,
                endpoint: url,
                code: "SSE_OPEN_ERROR",
                cause: error,
              },
            );
      handlers.onStatusChange?.("error");
      handlers.onError(apiError);
      return { close: () => undefined };
    }

    const handleRawEvent = (event: Event) => {
      const data = (event as MessageEvent<string>).data;
      if (typeof data !== "string" || data.trim().length === 0) {
        handlers.onError(
          new ApiError("Received empty SSE event payload", {
            status: 0,
            endpoint: url,
            code: "SSE_EMPTY_PAYLOAD",
          }),
        );
        return;
      }

      let parsed: unknown;
      try {
        parsed = JSON.parse(data);
      } catch (error) {
        handlers.onError(
          new ApiError("Received malformed JSON from SSE event stream", {
            status: 0,
            endpoint: url,
            code: "SSE_INVALID_JSON",
            details: data,
            cause: error,
          }),
        );
        return;
      }

      if (!isAgentEventPayload(parsed)) {
        handlers.onError(
          new ApiError("Received SSE payload that does not match AgentEvent", {
            status: 0,
            endpoint: url,
            code: "SSE_INVALID_EVENT",
            details: parsed,
          }),
        );
        return;
      }

      handlers.onEvent(parsed);
    };

    source.onopen = () => {
      handlers.onStatusChange?.("connected");
    };

    source.onmessage = (event) => {
      handleRawEvent(event);
    };

    source.addEventListener("agent_event", handleRawEvent);

    source.onerror = () => {
      handlers.onStatusChange?.("error");
      handlers.onError(
        new ApiError("Live agent event stream connection failed", {
          status: 0,
          endpoint: url,
          code: "SSE_CONNECTION_ERROR",
        }),
      );
    };

    let closed = false;
    return {
      close: () => {
        if (closed) {
          return;
        }
        closed = true;
        source.removeEventListener("agent_event", handleRawEvent);
        source.onopen = null;
        source.onmessage = null;
        source.onerror = null;
        source.close();
        handlers.onStatusChange?.("disconnected");
      },
    };
  }
}

export function createApiClient(
  options?: ApiClientOptions,
): TravelPlannerApiClient {
  return new TravelPlannerApiClient(options);
}

export const apiClient = createApiClient();
