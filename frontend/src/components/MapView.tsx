import { useEffect, useMemo, useState } from "react";
import type {
  ActivityOption,
  Coordinates,
  FlightOption,
  HotelOption,
  Itinerary,
  Location,
} from "../types";
import "../styles/itinerary-views.css";

export type MapStopKind = "flight" | "hotel" | "activity";

export interface MapStop {
  id: string;
  order: number;
  kind: MapStopKind;
  dayNumber: number | null;
  label: string;
  locationName: string;
  subtitle: string;
  coordinates: Coordinates;
}

export interface UnlocatedStop {
  id: string;
  kind: MapStopKind;
  dayNumber: number | null;
  label: string;
  locationName: string;
}

export interface MapViewProps {
  itinerary?: Itinerary | null;
}

interface ProjectedStop extends MapStop {
  x: number;
  y: number;
}

const SVG_WIDTH = 640;
const SVG_HEIGHT = 340;
const PAD_X = 56;
const PAD_Y = 44;

function isValidCoordinates(
  coords: Coordinates | null | undefined,
): coords is Coordinates {
  if (!coords) {
    return false;
  }
  const { latitude, longitude } = coords;
  return (
    typeof latitude === "number" &&
    typeof longitude === "number" &&
    Number.isFinite(latitude) &&
    Number.isFinite(longitude) &&
    latitude >= -90 &&
    latitude <= 90 &&
    longitude >= -180 &&
    longitude <= 180
  );
}

function formatLocationSubtitle(location: Location): string {
  const parts = [location.address, location.city, location.country].filter(
    (part): part is string => Boolean(part && part.trim()),
  );
  return parts.join(", ");
}

function formatLat(lat: number): string {
  const suffix = lat >= 0 ? "N" : "S";
  return `${Math.abs(lat).toFixed(2)}°${suffix}`;
}

function formatLng(lng: number): string {
  const suffix = lng >= 0 ? "E" : "W";
  return `${Math.abs(lng).toFixed(2)}°${suffix}`;
}

function formatCoords(coords: Coordinates): string {
  return `${formatLat(coords.latitude)}, ${formatLng(coords.longitude)}`;
}

function compareTimeStrings(a?: string | null, b?: string | null): number {
  if (a && b) {
    return a.localeCompare(b);
  }
  if (a) {
    return -1;
  }
  if (b) {
    return 1;
  }
  return 0;
}

function extractStops(itinerary: Itinerary): {
  plotted: MapStop[];
  unlocated: UnlocatedStop[];
} {
  const plotted: MapStop[] = [];
  const unlocated: UnlocatedStop[] = [];
  const seenKeys = new Set<string>();

  const pushCandidate = (
    key: string,
    kind: MapStopKind,
    dayNumber: number | null,
    label: string,
    location: Location,
    subtitle: string,
  ) => {
    if (seenKeys.has(key)) {
      return;
    }
    seenKeys.add(key);

    if (isValidCoordinates(location.coordinates)) {
      plotted.push({
        id: key,
        order: plotted.length + 1,
        kind,
        dayNumber,
        label,
        locationName: location.name,
        subtitle: subtitle || formatLocationSubtitle(location),
        coordinates: location.coordinates,
      });
    } else {
      unlocated.push({
        id: key,
        kind,
        dayNumber,
        label,
        locationName: location.name,
      });
    }
  };

  const addFlight = (flight: FlightOption, dayNumber: number | null) => {
    const flightLabel = `${flight.airline} ${flight.flight_number}`.trim();
    pushCandidate(
      `flight:${flight.id}:origin`,
      "flight",
      dayNumber,
      `${flightLabel} Departure`,
      flight.origin,
      formatLocationSubtitle(flight.origin) || flight.origin.name,
    );
    pushCandidate(
      `flight:${flight.id}:destination`,
      "flight",
      dayNumber,
      `${flightLabel} Arrival`,
      flight.destination,
      formatLocationSubtitle(flight.destination) || flight.destination.name,
    );
  };

  const addHotel = (hotel: HotelOption, dayNumber: number | null) => {
    const stayRange = `${hotel.check_in} to ${hotel.check_out}`;
    const locSub = formatLocationSubtitle(hotel.location);
    pushCandidate(
      `hotel:${hotel.id}`,
      "hotel",
      dayNumber,
      hotel.name,
      hotel.location,
      locSub ? `${locSub} · ${stayRange}` : stayRange,
    );
  };

  const addActivity = (activity: ActivityOption, dayNumber: number | null) => {
    const locSub = formatLocationSubtitle(activity.location);
    const meta = activity.category
      ? locSub
        ? `${activity.category} · ${locSub}`
        : activity.category
      : locSub;
    pushCandidate(
      `activity:${activity.id}`,
      "activity",
      dayNumber,
      activity.title,
      activity.location,
      meta,
    );
  };

  const sortedDays = [...itinerary.days].sort(
    (a, b) => a.day_number - b.day_number,
  );

  for (const day of sortedDays) {
    const flights = [...day.flights].sort((a, b) =>
      compareTimeStrings(a.departure_time, b.departure_time),
    );
    for (const flight of flights) {
      addFlight(flight, day.day_number);
    }

    if (day.hotel) {
      addHotel(day.hotel, day.day_number);
    }

    const activities = [...day.activities].sort((a, b) =>
      compareTimeStrings(a.start_time, b.start_time),
    );
    for (const activity of activities) {
      addActivity(activity, day.day_number);
    }
  }

  for (const flight of itinerary.flights) {
    addFlight(flight, null);
  }
  for (const hotel of itinerary.hotels) {
    addHotel(hotel, null);
  }
  for (const activity of itinerary.activities) {
    addActivity(activity, null);
  }

  return { plotted, unlocated };
}

function projectStops(stops: MapStop[]): {
  projected: ProjectedStop[];
  minLat: number;
  maxLat: number;
  minLng: number;
  maxLng: number;
} {
  if (stops.length === 0) {
    return { projected: [], minLat: 0, maxLat: 0, minLng: 0, maxLng: 0 };
  }

  const lats = stops.map((s) => s.coordinates.latitude);
  const lngs = stops.map((s) => s.coordinates.longitude);
  const rawMinLat = Math.min(...lats);
  const rawMaxLat = Math.max(...lats);
  const rawMinLng = Math.min(...lngs);
  const rawMaxLng = Math.max(...lngs);

  const latSpan = rawMaxLat - rawMinLat;
  const lngSpan = rawMaxLng - rawMinLng;
  const latPad = latSpan === 0 ? 0.05 : latSpan * 0.14;
  const lngPad = lngSpan === 0 ? 0.05 : lngSpan * 0.14;

  const minLat = Math.max(-90, rawMinLat - latPad);
  const maxLat = Math.min(90, rawMaxLat + latPad);
  const minLng = Math.max(-180, rawMinLng - lngPad);
  const maxLng = Math.min(180, rawMaxLng + lngPad);

  const usableWidth = SVG_WIDTH - PAD_X * 2;
  const usableHeight = SVG_HEIGHT - PAD_Y * 2;
  const effectiveLatSpan = maxLat - minLat || 0.1;
  const effectiveLngSpan = maxLng - minLng || 0.1;

  const projected: ProjectedStop[] = stops.map((stop) => {
    const xRatio =
      lngSpan === 0 ? 0.5 : (stop.coordinates.longitude - minLng) / effectiveLngSpan;
    const yRatio =
      latSpan === 0 ? 0.5 : (maxLat - stop.coordinates.latitude) / effectiveLatSpan;

    return {
      ...stop,
      x: Math.round((PAD_X + xRatio * usableWidth) * 10) / 10,
      y: Math.round((PAD_Y + yRatio * usableHeight) * 10) / 10,
    };
  });

  return { projected, minLat, maxLat, minLng, maxLng };
}

export function MapView({ itinerary = null }: MapViewProps) {
  const [selectedDay, setSelectedDay] = useState<number | "all">("all");
  const [selectedStopId, setSelectedStopId] = useState<string | null>(null);

  const { plotted, unlocated } = useMemo(
    () => (itinerary ? extractStops(itinerary) : { plotted: [], unlocated: [] }),
    [itinerary],
  );

  const availableDays = useMemo(() => {
    const set = new Set<number>();
    for (const stop of plotted) {
      if (stop.dayNumber !== null) {
        set.add(stop.dayNumber);
      }
    }
    return Array.from(set).sort((a, b) => a - b);
  }, [plotted]);

  useEffect(() => {
    if (selectedDay !== "all" && !availableDays.includes(selectedDay)) {
      setSelectedDay("all");
    }
  }, [availableDays, selectedDay]);

  const visibleStops = useMemo(() => {
    if (selectedDay === "all") {
      return plotted;
    }
    return plotted.filter((stop) => stop.dayNumber === selectedDay);
  }, [plotted, selectedDay]);

  useEffect(() => {
    if (
      selectedStopId &&
      !visibleStops.some((stop) => stop.id === selectedStopId)
    ) {
      setSelectedStopId(visibleStops[0]?.id ?? null);
    } else if (!selectedStopId && visibleStops.length > 0) {
      setSelectedStopId(visibleStops[0].id);
    }
  }, [visibleStops, selectedStopId]);

  if (!itinerary) {
    return (
      <div className="empty-state" data-testid="map-empty-state">
        <p className="empty-state-title">No itinerary on map</p>
        <p className="empty-state-copy">
          Destinations, hotels, and scheduled activities will appear here once
          an itinerary is generated.
        </p>
      </div>
    );
  }

  if (plotted.length === 0) {
    return (
      <div className="empty-state" data-testid="map-empty-state">
        <p className="empty-state-title">Map coordinates unavailable</p>
        <p className="empty-state-copy">
          {unlocated.length > 0
            ? `${unlocated.length} itinerary stop${unlocated.length === 1 ? "" : "s"} for ${itinerary.destination} did not include geographic coordinates.`
            : `No mappable destinations, hotels, or activities are present in "${itinerary.title}".`}
        </p>
      </div>
    );
  }

  const { projected, minLat, maxLat, minLng, maxLng } =
    projectStops(visibleStops);
  const selectedStop =
    projected.find((stop) => stop.id === selectedStopId) ?? projected[0] ?? null;

  return (
    <div className="itinerary-view" data-testid="map-view">
      <div className="itinerary-view-header">
        <div className="itinerary-view-heading">
          <h3 className="itinerary-view-title">{itinerary.title}</h3>
          <span className="itinerary-view-meta">
            {itinerary.destination} · {visibleStops.length} mapped{" "}
            {visibleStops.length === 1 ? "stop" : "stops"}
          </span>
        </div>
      </div>

      {availableDays.length > 1 && (
        <div
          className="itinerary-filter-bar"
          role="group"
          aria-label="Filter map stops by day"
        >
          <button
            type="button"
            className="itinerary-filter-pill"
            aria-pressed={selectedDay === "all"}
            onClick={() => setSelectedDay("all")}
          >
            All days
          </button>
          {availableDays.map((dayNum) => (
            <button
              key={dayNum}
              type="button"
              className="itinerary-filter-pill"
              aria-pressed={selectedDay === dayNum}
              onClick={() => setSelectedDay(dayNum)}
            >
              Day {dayNum}
            </button>
          ))}
        </div>
      )}

      <div className="map-canvas-frame">
        <svg
          className="map-svg"
          viewBox={`0 0 ${SVG_WIDTH} ${SVG_HEIGHT}`}
          role="img"
          aria-label={`Route map for ${itinerary.destination} showing ${projected.length} stops in order`}
          data-testid="map-svg"
        >
          {/* Coordinate graticule */}
          {[0.25, 0.5, 0.75].map((ratio) => {
            const gx = PAD_X + ratio * (SVG_WIDTH - PAD_X * 2);
            const gy = PAD_Y + ratio * (SVG_HEIGHT - PAD_Y * 2);
            return (
              <g key={ratio}>
                <line
                  className="map-grid-line"
                  x1={gx}
                  y1={PAD_Y / 2}
                  x2={gx}
                  y2={SVG_HEIGHT - PAD_Y / 2}
                />
                <line
                  className="map-grid-line"
                  x1={PAD_X / 2}
                  y1={gy}
                  x2={SVG_WIDTH - PAD_X / 2}
                  y2={gy}
                />
              </g>
            );
          })}

          {/* Axis bounds */}
          <text className="map-axis-label" x={10} y={PAD_Y - 14}>
            {formatLat(maxLat)}
          </text>
          <text className="map-axis-label" x={10} y={SVG_HEIGHT - 10}>
            {formatLat(minLat)}
          </text>
          <text className="map-axis-label" x={PAD_X} y={SVG_HEIGHT - 10}>
            {formatLng(minLng)}
          </text>
          <text
            className="map-axis-label"
            x={SVG_WIDTH - PAD_X}
            y={SVG_HEIGHT - 10}
            textAnchor="end"
          >
            {formatLng(maxLng)}
          </text>

          {/* Route legs in sequence */}
          {projected.slice(0, -1).map((from, idx) => {
            const to = projected[idx + 1];
            const isFlightLeg = from.kind === "flight" && to.kind === "flight";
            return (
              <line
                key={`${from.id}->${to.id}`}
                data-testid="map-route-leg"
                className={`map-route-leg${isFlightLeg ? " map-route-leg--flight" : ""}`}
                x1={from.x}
                y1={from.y}
                x2={to.x}
                y2={to.y}
              />
            );
          })}

          {/* Markers */}
          {projected.map((stop) => {
            const isSelected = selectedStop?.id === stop.id;
            return (
              <g
                key={stop.id}
                className="map-marker-group"
                data-testid={`map-marker-${stop.order}`}
                data-kind={stop.kind}
                data-selected={isSelected ? "true" : "false"}
                role="button"
                tabIndex={0}
                aria-label={`Stop ${stop.order}: ${stop.label} at ${stop.locationName}`}
                onClick={() => setSelectedStopId(stop.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setSelectedStopId(stop.id);
                  }
                }}
              >
                <circle
                  className="map-marker-ring"
                  cx={stop.x}
                  cy={stop.y}
                  r={17}
                />
                <circle
                  className={`map-marker-circle map-marker-circle--${stop.kind}`}
                  cx={stop.x}
                  cy={stop.y}
                  r={12}
                />
                <text className="map-marker-number" x={stop.x} y={stop.y}>
                  {stop.order}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      <div className="map-legend" aria-label="Map marker legend">
        <span className="map-legend-item">
          <span className="map-legend-dot map-legend-dot--flight" />
          Flight
        </span>
        <span className="map-legend-item">
          <span className="map-legend-dot map-legend-dot--hotel" />
          Hotel
        </span>
        <span className="map-legend-item">
          <span className="map-legend-dot map-legend-dot--activity" />
          Activity
        </span>
      </div>

      {selectedStop && (
        <div className="map-selected-card" data-testid="map-selected-stop">
          <div className="map-selected-header">
            <h4 className="map-selected-title">
              #{selectedStop.order} · {selectedStop.label}
            </h4>
            <span className="map-selected-coords">
              {formatCoords(selectedStop.coordinates)}
            </span>
          </div>
          <p className="map-selected-detail">
            {selectedStop.locationName}
            {selectedStop.subtitle ? ` — ${selectedStop.subtitle}` : ""}
            {selectedStop.dayNumber !== null
              ? ` (Day ${selectedStop.dayNumber})`
              : ""}
          </p>
        </div>
      )}

      <ol
        className="map-stop-list"
        aria-label="Route stops in order"
        data-testid="map-route-list"
      >
        {projected.map((stop) => {
          const isSelected = selectedStop?.id === stop.id;
          return (
            <li key={stop.id}>
              <button
                type="button"
                className="map-stop-button"
                aria-pressed={isSelected}
                onClick={() => setSelectedStopId(stop.id)}
              >
                <span
                  className={`map-stop-order map-stop-order--${stop.kind}`}
                >
                  {stop.order}
                </span>
                <span className="map-stop-body">
                  <span className="map-stop-name">{stop.label}</span>
                  <span className="map-stop-sub">
                    {stop.locationName}
                    {stop.subtitle ? ` · ${stop.subtitle}` : ""}
                  </span>
                </span>
                <span className="map-stop-tag">
                  {stop.dayNumber !== null ? `Day ${stop.dayNumber}` : stop.kind}
                </span>
              </button>
            </li>
          );
        })}
      </ol>

      {unlocated.length > 0 && (
        <div className="map-unlocated-notice" data-testid="map-unlocated-notice">
          {unlocated.length}{" "}
          {unlocated.length === 1 ? "stop omitted" : "stops omitted"} from the
          map because coordinates were not provided:{" "}
          {unlocated.map((item) => item.label).join(", ")}.
        </div>
      )}
    </div>
  );
}
