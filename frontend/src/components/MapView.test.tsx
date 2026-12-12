import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import type { Itinerary } from "../types";
import { MapView } from "./MapView";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

const TOKYO_ITINERARY: Itinerary = {
  id: "itin_tokyo_1",
  title: "Tokyo Spring Getaway",
  destination: "Tokyo",
  currency: "USD",
  updated_at: "2026-05-01T10:00:00Z",
  total_estimated_cost: 1650,
  flights: [],
  hotels: [],
  activities: [],
  days: [
    {
      day_number: 1,
      date: "2026-05-10",
      summary: "Arrival and Shinjuku evening",
      flights: [
        {
          id: "fl_1",
          airline: "ANA",
          flight_number: "NH7",
          origin: {
            name: "San Francisco Intl (SFO)",
            city: "San Francisco",
            country: "USA",
            coordinates: { latitude: 37.6213, longitude: -122.379 },
          },
          destination: {
            name: "Haneda Airport (HND)",
            city: "Tokyo",
            country: "Japan",
            coordinates: { latitude: 35.5494, longitude: 139.7798 },
          },
          departure_time: "2026-05-10T11:30:00Z",
          arrival_time: "2026-05-11T15:10:00Z",
          price: 920,
          currency: "USD",
          stops: 0,
        },
      ],
      hotel: {
        id: "ht_1",
        name: "Park Hyatt Tokyo",
        location: {
          name: "Shinjuku Park Tower",
          city: "Tokyo",
          country: "Japan",
          coordinates: { latitude: 35.6854, longitude: 139.6909 },
        },
        check_in: "2026-05-10",
        check_out: "2026-05-12",
        price_per_night: 320,
        total_price: 640,
        currency: "USD",
        rating: 4.8,
        amenities: ["Wi-Fi", "Pool"],
      },
      activities: [
        {
          id: "act_1",
          title: "Omoide Yokocho Food Walk",
          location: {
            name: "Omoide Yokocho",
            city: "Tokyo",
            country: "Japan",
            coordinates: { latitude: 35.6929, longitude: 139.6995 },
          },
          start_time: "2026-05-10T18:30:00Z",
          end_time: "2026-05-10T20:30:00Z",
          price: 45,
          currency: "USD",
          category: "Dining",
        },
      ],
    },
    {
      day_number: 2,
      date: "2026-05-11",
      summary: "Asakusa & Museums",
      flights: [],
      hotel: null,
      activities: [
        {
          id: "act_2",
          title: "Senso-ji Temple Visit",
          location: {
            name: "Senso-ji",
            city: "Tokyo",
            country: "Japan",
            coordinates: { latitude: 35.7148, longitude: 139.7967 },
          },
          start_time: "2026-05-11T09:00:00Z",
          end_time: "2026-05-11T11:30:00Z",
          price: 0,
          currency: "USD",
          category: "Culture",
        },
      ],
    },
  ],
};

let activeRoot: Root | null = null;
let activeContainer: HTMLDivElement | null = null;

function mount(element: React.ReactElement): HTMLDivElement {
  activeContainer = document.createElement("div");
  document.body.appendChild(activeContainer);
  activeRoot = createRoot(activeContainer);
  act(() => {
    activeRoot!.render(element);
  });
  return activeContainer;
}

afterEach(() => {
  if (activeRoot) {
    act(() => {
      activeRoot!.unmount();
    });
    activeRoot = null;
  }
  if (activeContainer) {
    activeContainer.remove();
    activeContainer = null;
  }
});

describe("MapView", () => {
  it("renders an explicit empty state when no itinerary exists", () => {
    const container = mount(<MapView itinerary={null} />);

    const emptyState = container.querySelector(
      '[data-testid="map-empty-state"]',
    );
    expect(emptyState).not.toBeNull();
    expect(emptyState?.textContent).toContain("No itinerary on map");
    expect(container.querySelector('[data-testid="map-svg"]')).toBeNull();
  });

  it("renders an explicit empty state when coordinates are unavailable", () => {
    const unlocatedItinerary: Itinerary = {
      id: "itin_no_coords",
      title: "Mystery Trip",
      destination: "Kyoto",
      currency: "USD",
      updated_at: "2026-05-01T10:00:00Z",
      flights: [],
      hotels: [],
      activities: [],
      days: [
        {
          day_number: 1,
          date: "2026-06-01",
          flights: [],
          hotel: {
            id: "ht_unlocated",
            name: "Kyoto Ryokan",
            location: { name: "Gion", coordinates: null },
            check_in: "2026-06-01",
            check_out: "2026-06-03",
            price_per_night: 200,
            total_price: 400,
            currency: "USD",
            amenities: [],
          },
          activities: [],
        },
      ],
    };

    const container = mount(<MapView itinerary={unlocatedItinerary} />);

    const emptyState = container.querySelector(
      '[data-testid="map-empty-state"]',
    );
    expect(emptyState).not.toBeNull();
    expect(emptyState?.textContent).toContain("Map coordinates unavailable");
    expect(emptyState?.textContent).toContain("1 itinerary stop");
    expect(container.querySelector('[data-testid="map-svg"]')).toBeNull();
  });

  it("plots flight, hotel, and activity markers with route legs in order", () => {
    const container = mount(<MapView itinerary={TOKYO_ITINERARY} />);

    expect(container.querySelector('[data-testid="map-svg"]')).not.toBeNull();

    // 5 stops: SFO departure (1), HND arrival (2), Park Hyatt (3), Omoide Yokocho (4), Senso-ji (5)
    for (let i = 1; i <= 5; i += 1) {
      expect(
        container.querySelector(`[data-testid="map-marker-${i}"]`),
      ).not.toBeNull();
    }

    const legs = container.querySelectorAll('[data-testid="map-route-leg"]');
    expect(legs.length).toBe(4);

    const routeItems = Array.from(
      container.querySelectorAll('[data-testid="map-route-list"] li'),
    );
    expect(routeItems.length).toBe(5);
    expect(routeItems[0]?.textContent).toContain("ANA NH7 Departure");
    expect(routeItems[1]?.textContent).toContain("ANA NH7 Arrival");
    expect(routeItems[2]?.textContent).toContain("Park Hyatt Tokyo");
    expect(routeItems[3]?.textContent).toContain("Omoide Yokocho Food Walk");
    expect(routeItems[4]?.textContent).toContain("Senso-ji Temple Visit");
  });

  it("updates selected stop details when clicking a marker and filters by day", () => {
    const container = mount(<MapView itinerary={TOKYO_ITINERARY} />);

    const hotelMarker = container.querySelector<SVGGElement>(
      '[data-testid="map-marker-3"]',
    );
    expect(hotelMarker).not.toBeNull();

    act(() => {
      hotelMarker!.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });

    const selectedCard = container.querySelector(
      '[data-testid="map-selected-stop"]',
    );
    expect(selectedCard?.textContent).toContain("Park Hyatt Tokyo");
    expect(selectedCard?.textContent).toContain("35.69°N, 139.69°E");

    const day2Button = Array.from(
      container.querySelectorAll<HTMLButtonElement>(".itinerary-filter-pill"),
    ).find((btn) => btn.textContent === "Day 2");
    expect(day2Button).toBeDefined();

    act(() => {
      day2Button!.click();
    });

    const routeItems = container.querySelectorAll(
      '[data-testid="map-route-list"] li',
    );
    expect(routeItems.length).toBe(1);
    expect(routeItems[0]?.textContent).toContain("Senso-ji Temple Visit");
  });

  it("explicitly reports stops omitted due to missing coordinates", () => {
    const partialItinerary: Itinerary = {
      ...TOKYO_ITINERARY,
      days: [
        {
          ...TOKYO_ITINERARY.days[1],
          activities: [
            ...TOKYO_ITINERARY.days[1].activities,
            {
              id: "act_no_coords",
              title: "Secret Ramen Shop",
              location: { name: "Unknown Alley", coordinates: null },
              price: 15,
              currency: "USD",
            },
          ],
        },
      ],
    };

    const container = mount(<MapView itinerary={partialItinerary} />);

    expect(container.querySelector('[data-testid="map-svg"]')).not.toBeNull();
    const notice = container.querySelector(
      '[data-testid="map-unlocated-notice"]',
    );
    expect(notice).not.toBeNull();
    expect(notice?.textContent).toContain("1 stop omitted");
    expect(notice?.textContent).toContain("Secret Ramen Shop");
  });
});
