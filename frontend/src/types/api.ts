/**
 * Request and response contracts for the backend REST and SSE API.
 */

import type {
  AgentEvent,
  BookingItem,
  BookingRecord,
  ChatMessage,
  Itinerary,
  PaymentSession,
  SessionState,
  TripRequest,
} from "./domain";

export interface CreateSessionRequest {
  trip_request?: TripRequest | null;
}

export type CreateSessionResponse = SessionState;

export interface ChatRequest {
  message: string;
  trip_request?: TripRequest | null;
}

export interface ChatResponse {
  session_id: string;
  message: ChatMessage;
  itinerary?: Itinerary | null;
  agent_events?: AgentEvent[];
  session?: SessionState;
}

export interface CreateBookingRequest {
  items: BookingItem[];
  currency?: string;
}

export type CreateBookingResponse = BookingRecord;

export interface CreateCheckoutRequest {
  booking_id?: string;
  success_url?: string;
  cancel_url?: string;
}

export type CheckoutResponse = PaymentSession;

export interface ApiErrorPayload {
  detail?: string;
  message?: string;
  code?: string;
  provider?: string;
}

export type StreamConnectionStatus =
  | "disconnected"
  | "connecting"
  | "connected"
  | "error";
