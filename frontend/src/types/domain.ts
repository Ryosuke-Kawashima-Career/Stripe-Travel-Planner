/**
 * Core domain types matching `src/travel_planner/models.py`.
 * Field names use snake_case to match FastAPI/Pydantic JSON serialization.
 */

export type AgentRole =
  | "coordinator"
  | "flights"
  | "hotels"
  | "activities"
  | "booking"
  | "payment";

export const AGENT_ROLES: readonly AgentRole[] = [
  "coordinator",
  "flights",
  "hotels",
  "activities",
  "booking",
  "payment",
] as const;

export type AgentStatus = "idle" | "working" | "waiting" | "done" | "error";

export type MessageRole = "user" | "assistant" | "system";

export type BookingItemType = "flight" | "hotel" | "activity";

export type BookingStatus = "pending" | "confirmed" | "failed" | "cancelled";

export type PaymentStatus =
  | "pending"
  | "requires_action"
  | "succeeded"
  | "failed"
  | "cancelled";

export interface Coordinates {
  latitude: number;
  longitude: number;
}

export interface Location {
  name: string;
  city?: string | null;
  country?: string | null;
  address?: string | null;
  coordinates?: Coordinates | null;
}

export interface TripRequest {
  origin?: string | null;
  destination: string;
  start_date?: string | null;
  end_date?: string | null;
  travelers: number;
  budget?: number | null;
  currency: string;
  preferences: string[];
  notes?: string | null;
}

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  timestamp: string;
  metadata: Record<string, unknown>;
}

export interface FlightOption {
  id: string;
  airline: string;
  flight_number: string;
  origin: Location;
  destination: Location;
  departure_time: string;
  arrival_time: string;
  price: number;
  currency: string;
  stops: number;
  cabin_class?: string | null;
  provider?: string | null;
}

export interface HotelOption {
  id: string;
  name: string;
  location: Location;
  check_in: string;
  check_out: string;
  price_per_night: number;
  total_price: number;
  currency: string;
  rating?: number | null;
  amenities: string[];
  provider?: string | null;
}

export interface ActivityOption {
  id: string;
  title: string;
  description?: string | null;
  location: Location;
  start_time?: string | null;
  end_time?: string | null;
  price: number;
  currency: string;
  category?: string | null;
  provider?: string | null;
}

export interface ItineraryDay {
  day_number: number;
  date?: string | null;
  summary?: string | null;
  flights: FlightOption[];
  hotel?: HotelOption | null;
  activities: ActivityOption[];
}

export interface Itinerary {
  id: string;
  title: string;
  destination: string;
  days: ItineraryDay[];
  flights: FlightOption[];
  hotels: HotelOption[];
  activities: ActivityOption[];
  currency: string;
  notes?: string | null;
  updated_at: string;
  total_estimated_cost?: number;
}

export interface AgentEvent {
  id: string;
  session_id?: string | null;
  agent_name: string;
  role: AgentRole;
  status: AgentStatus;
  summary: string;
  timestamp: string;
  metadata: Record<string, unknown>;
}

export interface BookingItem {
  item_id: string;
  item_type: BookingItemType;
  title: string;
  unit_price: number;
  quantity: number;
  currency: string;
  provider?: string | null;
  metadata?: Record<string, unknown>;
  total_price?: number;
  amount_cents?: number;
}

export interface BookingRecord {
  id: string;
  session_id: string;
  items: BookingItem[];
  status: BookingStatus;
  currency: string;
  created_at: string;
  error?: string | null;
  total_amount?: number;
  total_amount_cents?: number;
}

export interface PaymentSession {
  id: string;
  session_id: string;
  booking_id?: string | null;
  provider: string;
  provider_session_id?: string | null;
  checkout_url?: string | null;
  amount: number;
  currency: string;
  status: PaymentStatus;
  error?: string | null;
  created_at: string;
  updated_at: string;
}

export interface SessionState {
  session_id: string;
  trip_request?: TripRequest | null;
  messages: ChatMessage[];
  itinerary?: Itinerary | null;
  agent_events: AgentEvent[];
  bookings: BookingRecord[];
  payment?: PaymentSession | null;
  created_at: string;
  updated_at: string;
}
