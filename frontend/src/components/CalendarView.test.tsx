import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import type { Itinerary } from "../types";
import { CalendarView } from "./CalendarView";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

const INITIAL_ITINERARY: Itinerary = {
  id: "itin_cal_1",
  title: "Paris Weekend",
  destination: "Paris",
  currency: "USD",
  updated_at: "2026-06-01T10:00:00Z",
  total_estimated_cost: 1420,
  flights: [],
  hotels: [
    {
      id: "ht_paris_1",
      name: "Hotel Le Marais",
      location: {
        name: "Le Marais",
        address: "12 Rue de Turenne",
        city: "Paris",
        country: "France",
      },
      check_in: "2026-06-12",
      check_out: "2026-06-14",
      price_per_night: 240,
      total_price: 480,
      currency: "USD",
      rating: 4.6,
      amenities: ["Breakfast"],
      provider: "Expedia",
    },
  ],
  activities: [],
  days: [
    {
      day_number: 1,
      date: "2026-06-12",
      summary: "Arrive in Paris and explore Le Marais",
      flights: [
        {
          id: "fl_paris_1",
          airline: "Air France",
          flight_number: "AF83",
          origin: { name: "SFO" },
          destination: { name: "CDG" },
          departure_time: "2026-06-12T08:15:00Z",
          arrival_time: "2026-06-12T14:40:00Z",
          price: 780,
          currency: "USD",
          stops: 0,
          cabin_class: "Economy",
        },
      ],
      hotel: {
        id: "ht_paris_1",
        name: "Hotel Le Marais",
        location: {
          name: "Le Marais",
          address: "12 Rue de Turenne",
          city: "Paris",
          country: "France",
        },
        check_in: "2026-06-12",
        check_out: "2026-06-14",
        price_per_night: 240,
        total_price: 480,
        currency: "USD",
        rating: 4.6,
        amenities: ["Breakfast"],
        provider: "Expedia",
      },
      activities: [
        {
          id: "act_louvre",
          title: "Louvre Museum Tour",
          description: "Guided evening tour",
          location: { name: "Louvre Museum" },
          start_time: "2026-06-12T17:30:00Z",
          end_time: "2026-06-12T19:30:00Z",
          price: 65,
          currency: "USD",
          category: "Museum",
        },
      ],
    },
    {
      day_number: 2,
      date: "2026-06-13",
      summary: "Seine cruise and cafes",
      flights: [],
      hotel: {
        id: "ht_paris_1",
        name: "Hotel Le Marais",
        location: {
          name: "Le Marais",
          address: "12 Rue de Turenne",
          city: "Paris",
          country: "France",
        },
        check_in: "2026-06-12",
        check_out: "2026-06-14",
        price_per_night: 240,
        total_price: 480,
        currency: "USD",
        rating: 4.6,
        amenities: ["Breakfast"],
        provider: "Expedia",
      },
      activities: [
        {
          id: "act_seine",
          title: "Seine River Cruise",
          location: { name: "Port de la Bourdonnais" },
          start_time: "2026-06-13T10:00:00Z",
          end_time: "2026-06-13T11:30:00Z",
          price: 35,
          currency: "USD",
          category: "Sightseeing",
        },
      ],
    },
    {
      day_number: 3,
      date: "2026-06-14",
      summary: "Departure day",
      flights: [],
      hotel: null,
      activities: [],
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

describe("CalendarView", () => {
  it("renders an explicit empty state when no itinerary exists", () => {
    const container = mount(<CalendarView itinerary={null} />);

    const emptyState = container.querySelector(
      '[data-testid="calendar-empty-state"]',
    );
    expect(emptyState).not.toBeNull();
    expect(emptyState?.textContent).toContain("No scheduled days");
  });

  it("renders day-by-day flights, hotel check-in/stay/check-out, and timed activities", () => {
    const container = mount(<CalendarView itinerary={INITIAL_ITINERARY} />);

    expect(
      container.querySelector('[data-testid="calendar-view"]'),
    ).not.toBeNull();

    const day1 = container.querySelector('[data-testid="calendar-day-1"]');
    expect(day1?.textContent).toContain("Air France AF83");
    expect(day1?.textContent).toContain("08:15 → 14:40");
    expect(day1?.textContent).toContain("Hotel Check-in");
    expect(day1?.textContent).toContain("Hotel Le Marais");
    expect(day1?.textContent).toContain("Louvre Museum Tour");
    expect(day1?.textContent).toContain("17:30 – 19:30");

    const day2 = container.querySelector('[data-testid="calendar-day-2"]');
    expect(day2?.textContent).toContain("Hotel Stay");
    expect(day2?.textContent).toContain("Seine River Cruise");
    expect(day2?.textContent).toContain("10:00 – 11:30");

    const day3 = container.querySelector('[data-testid="calendar-day-3"]');
    expect(day3?.textContent).toContain("Hotel Check-out");
    expect(day3?.textContent).toContain("Hotel Le Marais");
  });

  it("updates automatically when the itinerary is revised", () => {
    const container = mount(<CalendarView itinerary={INITIAL_ITINERARY} />);

    expect(
      container.querySelector('[data-testid="calendar-day-1"]')?.textContent,
    ).toContain("Hotel Le Marais");

    const revisedItinerary: Itinerary = {
      ...INITIAL_ITINERARY,
      updated_at: "2026-06-01T10:15:00Z",
      hotels: [
        {
          ...INITIAL_ITINERARY.hotels[0],
          id: "ht_paris_budget",
          name: "Budget Latin Quarter Inn",
          price_per_night: 140,
          total_price: 280,
        },
      ],
      days: [
        {
          ...INITIAL_ITINERARY.days[0],
          hotel: {
            ...INITIAL_ITINERARY.days[0].hotel!,
            id: "ht_paris_budget",
            name: "Budget Latin Quarter Inn",
            price_per_night: 140,
            total_price: 280,
          },
          activities: [],
        },
        {
          ...INITIAL_ITINERARY.days[1],
          activities: [
            ...INITIAL_ITINERARY.days[1].activities,
            {
              id: "act_louvre",
              title: "Louvre Museum Tour",
              location: { name: "Louvre Museum" },
              start_time: "2026-06-13T14:00:00Z",
              end_time: "2026-06-13T16:00:00Z",
              price: 65,
              currency: "USD",
              category: "Museum",
            },
          ],
        },
        INITIAL_ITINERARY.days[2],
      ],
    };

    act(() => {
      activeRoot!.render(<CalendarView itinerary={revisedItinerary} />);
    });

    const day1 = container.querySelector('[data-testid="calendar-day-1"]');
    expect(day1?.textContent).toContain("Budget Latin Quarter Inn");
    expect(day1?.textContent).not.toContain("Hotel Le Marais");
    expect(day1?.textContent).not.toContain("Louvre Museum Tour");

    const day2 = container.querySelector('[data-testid="calendar-day-2"]');
    expect(day2?.textContent).toContain("Louvre Museum Tour");
    expect(day2?.textContent).toContain("14:00 – 16:00");
  });

  it("filters displayed days using the day selector pills", () => {
    const container = mount(<CalendarView itinerary={INITIAL_ITINERARY} />);

    const day2Button = Array.from(
      container.querySelectorAll<HTMLButtonElement>(".itinerary-filter-pill"),
    ).find((btn) => btn.textContent === "Day 2");
    expect(day2Button).toBeDefined();

    act(() => {
      day2Button!.click();
    });

    expect(
      container.querySelector('[data-testid="calendar-day-1"]'),
    ).toBeNull();
    expect(
      container.querySelector('[data-testid="calendar-day-2"]'),
    ).not.toBeNull();
    expect(
      container.querySelector('[data-testid="calendar-day-3"]'),
    ).toBeNull();
  });
});
