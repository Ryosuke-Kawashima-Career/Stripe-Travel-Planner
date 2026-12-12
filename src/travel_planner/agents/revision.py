"""Natural-language itinerary revision analysis and partial-update helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from travel_planner.models import (
    ActivityOption,
    AgentRole,
    FlightOption,
    HotelOption,
    Itinerary,
    ItineraryDay,
    TripRequest,
)

SEARCH_ROLES: tuple[AgentRole, ...] = (
    AgentRole.FLIGHTS,
    AgentRole.HOTELS,
    AgentRole.ACTIVITIES,
)

_FLIGHT_KEYWORDS = frozenset(
    {
        "flight",
        "flights",
        "airline",
        "airlines",
        "nonstop",
        "direct",
        "layover",
        "airport",
        "departure",
        "arrival",
        "cabin",
        "economy",
        "business",
        "first class",
    }
)

_HOTEL_KEYWORDS = frozenset(
    {
        "hotel",
        "hotels",
        "lodging",
        "stay",
        "stays",
        "room",
        "resort",
        "ryokan",
        "hostel",
        "accommodation",
        "accommodations",
        "check-in",
        "check-out",
        "riverside",
        "boutique",
    }
)

_ACTIVITY_KEYWORDS = frozenset(
    {
        "activity",
        "activities",
        "dinner",
        "lunch",
        "breakfast",
        "restaurant",
        "food",
        "museum",
        "tour",
        "tours",
        "excursion",
        "concert",
        "show",
        "hike",
        "sightseeing",
        "experience",
        "experiences",
        "spa",
        "nightlife",
    }
)

_FULL_REPLAN_PHRASES = (
    "start over",
    "replan everything",
    "entire itinerary",
    "whole trip",
    "different trip",
)

_CHEAPER_KEYWORDS = (
    "cheaper",
    "cheapest",
    "lower cost",
    "less expensive",
    "more affordable",
    "affordable",
    "save money",
    "budget",
)

_ADD_ACTIVITY_VERBS = ("add ", "include ", "extra ")

_RESCHEDULE_PATTERN = re.compile(
    r"\b(?:move|reschedule|shift|put)\s+(?:the\s+)?(?P<target>[a-z0-9\s\-']+?)\s+"
    r"(?:to|on)\s+(?:day\s*(?P<day>\d+))?\s*(?P<slot>morning|afternoon|evening|night)?\b",
    re.IGNORECASE,
)

_BUDGET_AMOUNT_PATTERN = re.compile(
    r"(?:budget(?:\s+(?:of|to|is|under|below|max|maximum))?|under|below|max(?:imum)?|less\s+than|"
    r"keep(?:\s+it|\s+the\s+total(?:\s+budget)?)?\s+under)\s*\$?\s*(?P<amount>\d[\d,]*(?:\.\d+)?)",
    re.IGNORECASE,
)

_TIME_OF_DAY_START: dict[str, time] = {
    "morning": time(9, 0),
    "afternoon": time(14, 0),
    "evening": time(19, 0),
    "night": time(20, 30),
}


@dataclass(frozen=True, slots=True)
class RescheduleDirective:
    """Parsed instruction to move an existing activity to another day or time slot."""

    target_query: str
    day_number: int | None = None
    time_of_day: str | None = None


@dataclass(frozen=True, slots=True)
class RevisionPlan:
    """Describes which subagents should re-search and which selections to preserve."""

    target_roles: tuple[AgentRole, ...]
    preserved_roles: tuple[AgentRole, ...]
    reschedule: RescheduleDirective | None = None
    budget_limit: float | None = None
    prefer_cheaper: bool = False
    merge_activities: bool = False
    reason: str = "Revising itinerary based on feedback"


def extract_budget_limit(message: str) -> float | None:
    """Extract an explicit numeric budget ceiling from natural-language feedback."""
    match = _BUDGET_AMOUNT_PATTERN.search(message)
    if not match:
        return None
    raw = match.group("amount").replace(",", "")
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def parse_reschedule_directive(message: str) -> RescheduleDirective | None:
    """Parse a natural-language activity reschedule request, if present."""
    match = _RESCHEDULE_PATTERN.search(message)
    if not match:
        return None
    day_raw = match.group("day")
    slot_raw = match.group("slot")
    if day_raw is None and slot_raw is None:
        return None
    target = match.group("target").strip(" .,!?")
    if not target:
        return None
    day_number = int(day_raw) if day_raw is not None else None
    if day_number is not None and day_number < 1:
        return None
    time_of_day = slot_raw.lower() if slot_raw is not None else None
    return RescheduleDirective(
        target_query=target,
        day_number=day_number,
        time_of_day=time_of_day,
    )


def _contains_any_keyword(text_lower: str, keywords: frozenset[str]) -> bool:
    for kw in keywords:
        if " " in kw:
            if kw in text_lower:
                return True
        elif re.search(rf"\b{re.escape(kw)}\b", text_lower):
            return True
    return False


def analyze_revision(
    message: str,
    current_request: TripRequest | None,
    updated_request: TripRequest,
    existing_itinerary: Itinerary,
) -> RevisionPlan:
    """Determine the minimal set of subagents to dispatch for a revision turn."""
    text_lower = message.lower().strip()
    budget_limit = extract_budget_limit(message)
    if (
        budget_limit is None
        and current_request is not None
        and updated_request.budget is not None
        and updated_request.budget != current_request.budget
    ):
        budget_limit = updated_request.budget

    prefer_cheaper = budget_limit is not None or any(
        phrase in text_lower for phrase in _CHEAPER_KEYWORDS
    )
    reschedule = parse_reschedule_directive(message)

    # Full replan if core trip parameters changed or explicitly requested.
    if current_request is not None:
        dest_changed = (
            updated_request.destination.strip().lower()
            != current_request.destination.strip().lower()
        )
        dates_changed = (
            updated_request.start_date != current_request.start_date
            or updated_request.end_date != current_request.end_date
        )
        travelers_changed = updated_request.travelers != current_request.travelers
        if dest_changed or dates_changed or travelers_changed:
            return RevisionPlan(
                target_roles=SEARCH_ROLES,
                preserved_roles=(),
                budget_limit=budget_limit,
                prefer_cheaper=prefer_cheaper,
                reason="Core trip parameters changed; re-searching all categories",
            )

    if any(phrase in text_lower for phrase in _FULL_REPLAN_PHRASES):
        return RevisionPlan(
            target_roles=SEARCH_ROLES,
            preserved_roles=(),
            budget_limit=budget_limit,
            prefer_cheaper=prefer_cheaper,
            reason="Full itinerary replan requested",
        )

    mentions_flights = _contains_any_keyword(text_lower, _FLIGHT_KEYWORDS)
    mentions_hotels = _contains_any_keyword(text_lower, _HOTEL_KEYWORDS)
    mentions_activities = _contains_any_keyword(text_lower, _ACTIVITY_KEYWORDS)
    wants_add_activity = any(verb in text_lower for verb in _ADD_ACTIVITY_VERBS)

    # Pure reschedule of an existing activity requires no external search calls.
    if (
        reschedule is not None
        and not mentions_flights
        and not mentions_hotels
        and not wants_add_activity
        and not prefer_cheaper
        and existing_itinerary.activities
    ):
        slot_desc = " ".join(
            part
            for part in (
                f"day {reschedule.day_number}" if reschedule.day_number is not None else "",
                reschedule.time_of_day or "",
            )
            if part
        )
        return RevisionPlan(
            target_roles=(),
            preserved_roles=SEARCH_ROLES,
            reschedule=reschedule,
            budget_limit=budget_limit,
            prefer_cheaper=False,
            reason=f"Rescheduling '{reschedule.target_query}' to {slot_desc}",
        )

    targeted: list[AgentRole] = []
    if mentions_flights:
        targeted.append(AgentRole.FLIGHTS)
    if mentions_hotels:
        targeted.append(AgentRole.HOTELS)
    if mentions_activities or (
        wants_add_activity and not mentions_flights and not mentions_hotels
    ):
        targeted.append(AgentRole.ACTIVITIES)

    if not targeted:
        # Budget-only or general feedback applies across all search categories.
        reason = (
            f"Updating trip options to fit budget (${budget_limit:.0f})"
            if budget_limit is not None
            else "Re-searching all categories to apply feedback"
        )
        return RevisionPlan(
            target_roles=SEARCH_ROLES,
            preserved_roles=(),
            reschedule=reschedule,
            budget_limit=budget_limit,
            prefer_cheaper=prefer_cheaper,
            reason=reason,
        )

    target_tuple = tuple(targeted)
    preserved_tuple = tuple(role for role in SEARCH_ROLES if role not in target_tuple)
    target_names = ", ".join(role.value for role in target_tuple)
    preserved_names = ", ".join(role.value for role in preserved_tuple)
    reason = (
        f"Re-searching {target_names} while preserving {preserved_names}"
        if preserved_names
        else f"Re-searching {target_names}"
    )
    return RevisionPlan(
        target_roles=target_tuple,
        preserved_roles=preserved_tuple,
        reschedule=reschedule,
        budget_limit=budget_limit,
        prefer_cheaper=prefer_cheaper,
        merge_activities=(AgentRole.ACTIVITIES in target_tuple and wants_add_activity),
        reason=reason,
    )


def apply_price_preference(
    *,
    flights: list[FlightOption],
    hotels: list[HotelOption],
    activities: list[ActivityOption],
    plan: RevisionPlan,
) -> tuple[list[FlightOption], list[HotelOption], list[ActivityOption]]:
    """Order newly searched options when the user requested cheaper or budget-bound choices."""
    resolved_flights = list(flights)
    resolved_hotels = list(hotels)
    resolved_activities = list(activities)

    if plan.prefer_cheaper:
        if AgentRole.FLIGHTS in plan.target_roles:
            resolved_flights.sort(key=lambda f: f.price)
        if AgentRole.HOTELS in plan.target_roles:
            resolved_hotels.sort(key=lambda h: h.total_price)
        if AgentRole.ACTIVITIES in plan.target_roles:
            resolved_activities.sort(key=lambda a: a.price)

    if plan.budget_limit is not None:
        if AgentRole.HOTELS in plan.target_roles and resolved_hotels:
            within = [h for h in resolved_hotels if h.total_price <= plan.budget_limit]
            if within:
                resolved_hotels = within
        if AgentRole.FLIGHTS in plan.target_roles and resolved_flights:
            within_f = [f for f in resolved_flights if f.price <= plan.budget_limit]
            if within_f:
                resolved_flights = within_f

    return resolved_flights, resolved_hotels, resolved_activities


def merge_activity_options(
    existing: list[ActivityOption],
    added: list[ActivityOption],
) -> list[ActivityOption]:
    """Merge existing preserved activities with newly discovered ones without duplicates."""
    merged: list[ActivityOption] = [a.model_copy(deep=True) for a in existing]
    seen_ids = {a.id for a in merged}
    for item in added:
        if item.id not in seen_ids:
            merged.append(item.model_copy(deep=True))
            seen_ids.add(item.id)
    return merged


def _matches_activity(activity: ActivityOption, target_query: str) -> bool:
    tokens = [t for t in re.findall(r"[a-z0-9]+", target_query.lower()) if len(t) > 1]
    if not tokens:
        return False
    haystack = " ".join(
        part
        for part in (
            activity.title,
            activity.category or "",
            activity.description or "",
            activity.location.name,
        )
        if part
    ).lower()
    return all(token in haystack for token in tokens)


def _resolve_day_date(
    itinerary: Itinerary,
    day_number: int,
    fallback_start: datetime | None,
) -> date | None:
    for day in itinerary.days:
        if day.day_number == day_number and day.date is not None:
            return day.date
    dated_days = [d for d in itinerary.days if d.date is not None]
    if dated_days:
        anchor = min(dated_days, key=lambda d: d.day_number)
        assert anchor.date is not None
        return anchor.date + timedelta(days=day_number - anchor.day_number)
    if fallback_start is not None:
        return fallback_start.date()
    return None


def apply_activity_reschedule(
    itinerary: Itinerary,
    directive: RescheduleDirective,
) -> Itinerary:
    """Move a matching activity to the requested day/time slot while preserving everything else."""
    updated = itinerary.model_copy(deep=True)
    matched: ActivityOption | None = None
    for act in updated.activities:
        if _matches_activity(act, directive.target_query):
            matched = act
            break

    if matched is None:
        for day in updated.days:
            for act in day.activities:
                if _matches_activity(act, directive.target_query):
                    matched = act
                    break
            if matched is not None:
                break

    if matched is None:
        return updated

    target_day_number = directive.day_number
    if target_day_number is None:
        for day in updated.days:
            if any(a.id == matched.id for a in day.activities):
                target_day_number = day.day_number
                break
        if target_day_number is None:
            target_day_number = 1

    duration = (
        matched.end_time - matched.start_time
        if matched.start_time is not None and matched.end_time is not None
        else timedelta(hours=2)
    )
    target_date = _resolve_day_date(updated, target_day_number, matched.start_time)
    start_clock = (
        _TIME_OF_DAY_START.get(directive.time_of_day or "", time(14, 0))
        if directive.time_of_day is not None
        else (matched.start_time.timetz().replace(tzinfo=None) if matched.start_time else time(14, 0))
    )

    new_start = (
        datetime.combine(target_date, start_clock, tzinfo=UTC)
        if target_date is not None
        else matched.start_time
    )
    new_end = (new_start + duration) if new_start is not None else matched.end_time

    rescheduled_activity = matched.model_copy(
        update={"start_time": new_start, "end_time": new_end}
    )

    updated.activities = [
        rescheduled_activity if a.id == matched.id else a for a in updated.activities
    ]
    if not any(a.id == matched.id for a in updated.activities):
        updated.activities.append(rescheduled_activity)

    # Remove from any previous day and place into the target day.
    for day in updated.days:
        day.activities = [a for a in day.activities if a.id != matched.id]

    target_day = next((d for d in updated.days if d.day_number == target_day_number), None)
    if target_day is None:
        target_day = ItineraryDay(
            day_number=target_day_number,
            date=target_date,
            summary=f"Day {target_day_number}",
            activities=[rescheduled_activity],
        )
        updated.days.append(target_day)
        updated.days.sort(key=lambda d: d.day_number)
    else:
        target_day.activities.append(rescheduled_activity)

    return updated
