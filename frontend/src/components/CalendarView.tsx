import { useEffect, useMemo, useState } from "react";
import type {
  ActivityOption,
  FlightOption,
  HotelOption,
  Itinerary,
  ItineraryDay,
} from "../types";
import "../styles/itinerary-views.css";

export interface CalendarViewProps {
  itinerary?: Itinerary | null;
}

type CalendarEntryKind = "flight" | "hotel" | "activity";

interface CalendarEntry {
  id: string;
  kind: CalendarEntryKind;
  badge: string;
  timeLabel: string;
  sortKey: string;
  title: string;
  detail: string;
  meta: string;
}

interface NormalizedDay {
  dayNumber: number;
  date: string | null;
  summary: string | null;
  entries: CalendarEntry[];
}

function formatPrice(amount: number, currency: string): string {
  if (!Number.isFinite(amount)) {
    return "";
  }
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: currency || "USD",
      maximumFractionDigits: 2,
    }).format(amount);
  } catch {
    return `${currency} ${amount.toFixed(2)}`;
  }
}

function extractTimePortion(value?: string | null): string {
  if (!value) {
    return "";
  }
  const trimmed = value.trim();
  const isoMatch = trimmed.match(/T(\d{2}:\d{2})/);
  if (isoMatch) {
    return isoMatch[1];
  }
  const spaceTimeMatch = trimmed.match(/\b(\d{1,2}:\d{2}(?:\s?[APap][Mm])?)\b/);
  if (spaceTimeMatch) {
    return spaceTimeMatch[1];
  }
  return trimmed;
}

function formatDateLabel(dateStr?: string | null): string {
  if (!dateStr) {
    return "Date TBD";
  }
  const match = dateStr.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) {
    return dateStr;
  }
  const year = Number(match[1]);
  const month = Number(match[2]) - 1;
  const day = Number(match[3]);
  const dt = new Date(Date.UTC(year, month, day));
  if (Number.isNaN(dt.getTime())) {
    return dateStr;
  }
  return dt.toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

function buildFlightEntry(flight: FlightOption): CalendarEntry {
  const depTime = extractTimePortion(flight.departure_time);
  const arrTime = extractTimePortion(flight.arrival_time);
  const timeLabel =
    depTime && arrTime
      ? `${depTime} → ${arrTime}`
      : depTime || arrTime || "Time TBD";

  const stopsText =
    flight.stops === 0
      ? "Nonstop"
      : `${flight.stops} ${flight.stops === 1 ? "stop" : "stops"}`;
  const priceText = formatPrice(flight.price, flight.currency);
  const metaParts = [stopsText, flight.cabin_class, priceText].filter(
    (part): part is string => Boolean(part),
  );

  return {
    id: `flight:${flight.id}`,
    kind: "flight",
    badge: "Flight",
    timeLabel,
    sortKey: `0_${flight.departure_time || "99:99"}`,
    title: `${flight.airline} ${flight.flight_number}`.trim(),
    detail: `${flight.origin.name} → ${flight.destination.name}`,
    meta: metaParts.join(" · "),
  };
}

function buildHotelEntry(
  hotel: HotelOption,
  dayDate: string | null | undefined,
  mode: "auto" | "checkout" = "auto",
): CalendarEntry {
  let badge = "Hotel Stay";
  let timeLabel = `${hotel.check_in} → ${hotel.check_out}`;
  let sortKey = "1_hotel";

  if (mode === "checkout" || (dayDate && hotel.check_out === dayDate)) {
    badge = "Hotel Check-out";
    timeLabel = `Check-out · ${hotel.check_out}`;
    sortKey = "0_checkout";
  } else if (dayDate && hotel.check_in === dayDate) {
    badge = "Hotel Check-in";
    timeLabel = `Check-in · ${hotel.check_in}`;
    sortKey = "1_checkin";
  }

  const priceText = formatPrice(hotel.price_per_night, hotel.currency);
  const metaParts = [
    hotel.rating != null ? `${hotel.rating.toFixed(1)}★` : null,
    priceText ? `${priceText}/night` : null,
    hotel.provider ?? null,
  ].filter((part): part is string => Boolean(part));

  return {
    id: `hotel:${hotel.id}:${badge}`,
    kind: "hotel",
    badge,
    timeLabel,
    sortKey,
    title: hotel.name,
    detail: hotel.location.address
      ? `${hotel.location.name} · ${hotel.location.address}`
      : hotel.location.name,
    meta: metaParts.join(" · "),
  };
}

function buildActivityEntry(activity: ActivityOption): CalendarEntry {
  const start = extractTimePortion(activity.start_time);
  const end = extractTimePortion(activity.end_time);
  const timeLabel =
    start && end ? `${start} – ${end}` : start || end || "Time TBD";

  const priceText =
    activity.price > 0
      ? formatPrice(activity.price, activity.currency)
      : "Free";
  const metaParts = [activity.category, priceText].filter(
    (part): part is string => Boolean(part),
  );

  const detailParts = [activity.location.name, activity.description].filter(
    (part): part is string => Boolean(part && part.trim()),
  );

  return {
    id: `activity:${activity.id}`,
    kind: "activity",
    badge: "Activity",
    timeLabel,
    sortKey: `2_${activity.start_time || "99:99"}`,
    title: activity.title,
    detail: detailParts.join(" — "),
    meta: metaParts.join(" · "),
  };
}

function normalizeDays(itinerary: Itinerary): NormalizedDay[] {
  if (itinerary.days.length > 0) {
    const sortedDays: ItineraryDay[] = [...itinerary.days].sort(
      (a, b) => a.day_number - b.day_number,
    );

    return sortedDays.map((day) => {
      const entries: CalendarEntry[] = [];

      for (const flight of day.flights) {
        entries.push(buildFlightEntry(flight));
      }

      const checkoutHotelIds = new Set<string>();
      if (day.date) {
        for (const hotel of itinerary.hotels) {
          if (hotel.check_out === day.date && day.hotel?.id !== hotel.id) {
            entries.push(buildHotelEntry(hotel, day.date, "checkout"));
            checkoutHotelIds.add(hotel.id);
          }
        }
      }

      if (day.hotel && !checkoutHotelIds.has(day.hotel.id)) {
        entries.push(buildHotelEntry(day.hotel, day.date, "auto"));
      }

      for (const activity of day.activities) {
        entries.push(buildActivityEntry(activity));
      }

      entries.sort((a, b) => a.sortKey.localeCompare(b.sortKey));

      return {
        dayNumber: day.day_number,
        date: day.date ?? null,
        summary: day.summary ?? null,
        entries,
      };
    });
  }

  // Fallback when days[] is empty but top-level items exist
  const hasTopLevelItems =
    itinerary.flights.length > 0 ||
    itinerary.hotels.length > 0 ||
    itinerary.activities.length > 0;

  if (!hasTopLevelItems) {
    return [];
  }

  const entries: CalendarEntry[] = [
    ...itinerary.flights.map(buildFlightEntry),
    ...itinerary.hotels.map((hotel) => buildHotelEntry(hotel, null, "auto")),
    ...itinerary.activities.map(buildActivityEntry),
  ];
  entries.sort((a, b) => a.sortKey.localeCompare(b.sortKey));

  return [
    {
      dayNumber: 1,
      date: null,
      summary: "Unassigned itinerary items",
      entries,
    },
  ];
}

export function CalendarView({ itinerary = null }: CalendarViewProps) {
  const [selectedDay, setSelectedDay] = useState<number | "all">("all");

  const days = useMemo(
    () => (itinerary ? normalizeDays(itinerary) : []),
    [itinerary],
  );

  useEffect(() => {
    if (
      selectedDay !== "all" &&
      !days.some((day) => day.dayNumber === selectedDay)
    ) {
      setSelectedDay("all");
    }
  }, [days, selectedDay]);

  if (!itinerary || days.length === 0) {
    return (
      <div className="empty-state" data-testid="calendar-empty-state">
        <p className="empty-state-title">No scheduled days</p>
        <p className="empty-state-copy">
          Your day-by-day schedule of flights, hotel stays, and activities will
          appear here once planned.
        </p>
      </div>
    );
  }

  const visibleDays =
    selectedDay === "all"
      ? days
      : days.filter((day) => day.dayNumber === selectedDay);

  const estimatedCost =
    typeof itinerary.total_estimated_cost === "number" &&
    Number.isFinite(itinerary.total_estimated_cost)
      ? formatPrice(itinerary.total_estimated_cost, itinerary.currency)
      : null;

  return (
    <div className="itinerary-view" data-testid="calendar-view">
      <div className="itinerary-view-header">
        <div className="itinerary-view-heading">
          <h3 className="itinerary-view-title">{itinerary.title}</h3>
          <span className="itinerary-view-meta">
            {itinerary.destination} · {days.length}{" "}
            {days.length === 1 ? "day" : "days"}
            {estimatedCost ? ` · Est. ${estimatedCost}` : ""}
          </span>
        </div>
      </div>

      {days.length > 1 && (
        <div
          className="itinerary-filter-bar"
          role="group"
          aria-label="Filter schedule by day"
        >
          <button
            type="button"
            className="itinerary-filter-pill"
            aria-pressed={selectedDay === "all"}
            onClick={() => setSelectedDay("all")}
          >
            All days
          </button>
          {days.map((day) => (
            <button
              key={day.dayNumber}
              type="button"
              className="itinerary-filter-pill"
              aria-pressed={selectedDay === day.dayNumber}
              onClick={() => setSelectedDay(day.dayNumber)}
            >
              Day {day.dayNumber}
            </button>
          ))}
        </div>
      )}

      <div className="calendar-days">
        {visibleDays.map((day) => (
          <article
            key={day.dayNumber}
            className="calendar-day-card"
            data-testid={`calendar-day-${day.dayNumber}`}
            aria-label={`Day ${day.dayNumber} schedule`}
          >
            <header className="calendar-day-header">
              <h4 className="calendar-day-title">Day {day.dayNumber}</h4>
              <span className="calendar-day-date">
                {formatDateLabel(day.date)}
              </span>
            </header>

            {day.summary && (
              <p className="calendar-day-summary">{day.summary}</p>
            )}

            {day.entries.length === 0 ? (
              <p className="calendar-day-empty">
                No flights, hotel stays, or activities scheduled for this day.
              </p>
            ) : (
              <ul className="calendar-entry-list">
                {day.entries.map((entry) => (
                  <li
                    key={entry.id}
                    className={`calendar-entry calendar-entry--${entry.kind}`}
                    data-testid={`calendar-entry-${entry.kind}`}
                  >
                    <div className="calendar-entry-aside">
                      <span
                        className={`calendar-entry-badge calendar-entry-badge--${entry.kind}`}
                      >
                        {entry.badge}
                      </span>
                      <span className="calendar-entry-time">
                        {entry.timeLabel}
                      </span>
                    </div>
                    <div className="calendar-entry-main">
                      <p className="calendar-entry-title">{entry.title}</p>
                      {entry.detail && (
                        <p className="calendar-entry-detail">{entry.detail}</p>
                      )}
                      {entry.meta && (
                        <p className="calendar-entry-detail">{entry.meta}</p>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </article>
        ))}
      </div>
    </div>
  );
}
