"""Travel search service for flights, hotels, and activities."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol, TypeVar, runtime_checkable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from pydantic import BaseModel, Field, ValidationError

from travel_planner.models import (
    ActivityOption,
    FlightOption,
    HotelOption,
    TripRequest,
)
from travel_planner.protocols import ProviderError, TravelSearchProvider

ModelT = TypeVar("ModelT", bound=BaseModel)
_MAX_UTC = datetime.max.replace(tzinfo=UTC)


@runtime_checkable
class HttpTransport(Protocol):
    """Minimal async JSON GET transport so external HTTP calls can be injected."""

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, str],
        headers: dict[str, str],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        """Perform a GET request and return the parsed JSON object."""
        ...


class UrllibJsonTransport:
    """Default stdlib HTTP JSON transport using urllib in a worker thread."""

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, str],
        headers: dict[str, str],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._sync_get_json,
            url,
            params,
            headers,
            timeout_seconds,
        )

    @staticmethod
    def _sync_get_json(
        url: str,
        params: dict[str, str],
        headers: dict[str, str],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        query = urlencode(params)
        full_url = f"{url}?{query}" if query else url
        req = Request(full_url, headers=headers, method="GET")
        try:
            with urlopen(req, timeout=timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
        except HTTPError as exc:
            raise ProviderError(
                "travel-search",
                f"upstream HTTP {exc.code}: {exc.reason}",
                code=f"http_{exc.code}",
            ) from exc
        except URLError as exc:
            raise ProviderError(
                "travel-search",
                f"network error contacting travel provider: {exc.reason}",
                code="network_error",
            ) from exc

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ProviderError(
                "travel-search",
                "invalid JSON returned by travel provider",
                code="invalid_json",
            ) from exc

        if not isinstance(payload, dict):
            raise ProviderError(
                "travel-search",
                "expected JSON object from travel provider",
                code="invalid_payload",
            )
        return payload


@dataclass(frozen=True)
class TravelSearchConfig:
    """Configuration for the remote travel search provider."""

    base_url: str | None = None
    api_key: str | None = None
    timeout_seconds: float = 15.0
    provider_name: str = "travel-search"

    @classmethod
    def from_env(cls) -> TravelSearchConfig:
        base_url = os.getenv("TRAVEL_API_BASE_URL") or None
        api_key = os.getenv("TRAVEL_API_KEY") or None
        raw_timeout = os.getenv("TRAVEL_API_TIMEOUT_SECONDS")
        timeout = float(raw_timeout) if raw_timeout else 15.0
        return cls(
            base_url=base_url.rstrip("/") if base_url else None,
            api_key=api_key,
            timeout_seconds=timeout,
        )


class TravelSearchBundle(BaseModel):
    """Combined search results across categories plus any per-category errors."""

    flights: list[FlightOption] = Field(default_factory=list)
    hotels: list[HotelOption] = Field(default_factory=list)
    activities: list[ActivityOption] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)


def _build_query_params(request: TripRequest) -> dict[str, str]:
    """Serialize a structured TripRequest into query string parameters."""
    params: dict[str, str] = {
        "destination": request.destination,
        "travelers": str(request.travelers),
        "currency": request.currency,
    }
    if request.origin:
        params["origin"] = request.origin
    if request.start_date:
        params["start_date"] = request.start_date.isoformat()
    if request.end_date:
        params["end_date"] = request.end_date.isoformat()
    if request.budget is not None:
        params["budget"] = str(request.budget)
    if request.preferences:
        params["preferences"] = ",".join(request.preferences)
    return params


class RemoteTravelSearchProvider:
    """Travel search provider backed by a configured HTTP JSON travel API."""

    def __init__(
        self,
        config: TravelSearchConfig | None = None,
        transport: HttpTransport | None = None,
    ) -> None:
        self._config = config or TravelSearchConfig.from_env()
        self._transport = transport or UrllibJsonTransport()

    async def search_flights(self, request: TripRequest) -> list[FlightOption]:
        items = await self._fetch_items("flights", request)
        flights = self._parse_models(items, FlightOption, "flights")
        if request.budget is not None:
            flights = [f for f in flights if f.price <= request.budget]
        return sorted(flights, key=lambda f: (f.price, f.departure_time))

    async def search_hotels(self, request: TripRequest) -> list[HotelOption]:
        items = await self._fetch_items("hotels", request)
        hotels = self._parse_models(items, HotelOption, "hotels")
        if request.budget is not None:
            hotels = [h for h in hotels if h.total_price <= request.budget]
        return sorted(hotels, key=lambda h: (h.total_price, -(h.rating or 0.0)))

    async def search_activities(self, request: TripRequest) -> list[ActivityOption]:
        items = await self._fetch_items("activities", request)
        activities = self._parse_models(items, ActivityOption, "activities")
        if request.budget is not None:
            activities = [a for a in activities if a.price <= request.budget]
        return sorted(
            activities,
            key=lambda a: (a.start_time is None, a.start_time or _MAX_UTC, a.price),
        )

    async def _fetch_items(self, category: str, request: TripRequest) -> list[dict[str, Any]]:
        if not self._config.base_url:
            raise ProviderError(
                self._config.provider_name,
                "Travel search service is not configured (missing TRAVEL_API_BASE_URL)",
                code="not_configured",
            )

        url = f"{self._config.base_url.rstrip('/')}/{category}"
        headers = {"Accept": "application/json"}
        if self._config.api_key:
            headers["Authorization"] = f"Bearer {self._config.api_key}"

        try:
            payload = await self._transport.get_json(
                url,
                params=_build_query_params(request),
                headers=headers,
                timeout_seconds=self._config.timeout_seconds,
            )
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(
                self._config.provider_name,
                f"failed to search {category}: {exc}",
                code="transport_error",
            ) from exc

        if payload.get("error"):
            raise ProviderError(
                self._config.provider_name,
                str(payload["error"]),
                code="upstream_error",
            )

        raw_items = payload.get("items")
        if raw_items is None:
            raise ProviderError(
                self._config.provider_name,
                f"missing 'items' list in {category} response",
                code="invalid_payload",
            )
        if not isinstance(raw_items, list):
            raise ProviderError(
                self._config.provider_name,
                f"'items' in {category} response must be a list",
                code="invalid_payload",
            )
        return raw_items

    def _parse_models(
        self,
        raw_items: list[dict[str, Any]],
        model_cls: type[ModelT],
        category: str,
    ) -> list[ModelT]:
        parsed: list[ModelT] = []
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                raise ProviderError(
                    self._config.provider_name,
                    f"invalid {category} entry at index {idx}: expected object",
                    code="invalid_payload",
                )
            try:
                parsed.append(model_cls.model_validate(item))
            except ValidationError as exc:
                raise ProviderError(
                    self._config.provider_name,
                    f"invalid {category} entry at index {idx}: {exc.error_count()} validation error(s)",
                    code="validation_error",
                ) from exc
        return parsed


@dataclass
class CompositeTravelSearchProvider:
    """Aggregates one or more TravelSearchProvider instances with explicit error handling."""

    providers: list[TravelSearchProvider] = field(default_factory=list)

    async def search_flights(self, request: TripRequest) -> list[FlightOption]:
        return await self._fan_out("flights", request, lambda p: p.search_flights(request))

    async def search_hotels(self, request: TripRequest) -> list[HotelOption]:
        return await self._fan_out("hotels", request, lambda p: p.search_hotels(request))

    async def search_activities(self, request: TripRequest) -> list[ActivityOption]:
        return await self._fan_out("activities", request, lambda p: p.search_activities(request))

    async def search_all(self, request: TripRequest) -> TravelSearchBundle:
        """Search all three categories concurrently, recording per-category errors explicitly."""
        categories = ("flights", "hotels", "activities")
        coros = (
            self.search_flights(request),
            self.search_hotels(request),
            self.search_activities(request),
        )
        results = await asyncio.gather(*coros, return_exceptions=True)

        bundle = TravelSearchBundle()
        for category, outcome in zip(categories, results, strict=True):
            if isinstance(outcome, BaseException):
                bundle.errors[category] = str(outcome)
            else:
                setattr(bundle, category, outcome)
        return bundle

    async def _fan_out(
        self,
        category: str,
        request: TripRequest,
        call: Any,
    ) -> list[Any]:
        if not self.providers:
            raise ProviderError(
                "travel-search",
                f"no travel search providers registered for {category}",
                code="not_configured",
            )

        outcomes = await asyncio.gather(*(call(p) for p in self.providers), return_exceptions=True)
        merged: list[Any] = []
        errors: list[str] = []
        succeeded = False

        for outcome in outcomes:
            if isinstance(outcome, BaseException):
                errors.append(str(outcome))
            else:
                succeeded = True
                merged.extend(outcome)

        if not succeeded:
            raise ProviderError(
                "travel-search",
                f"all providers failed for {category}: {'; '.join(errors)}",
                code="all_providers_failed",
            )
        return merged
