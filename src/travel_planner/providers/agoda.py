"""Optional Agoda hotel and property search adapter."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import ValidationError

from travel_planner.models import (
    ActivityOption,
    Coordinates,
    FlightOption,
    HotelOption,
    Location,
    TripRequest,
)
from travel_planner.protocols import ProviderError
from travel_planner.providers.travel import HttpTransport, UrllibJsonTransport


@dataclass(frozen=True)
class AgodaConfig:
    """Configuration for the Agoda property search adapter."""

    base_url: str | None = None
    api_key: str | None = None
    site_id: str | None = None
    timeout_seconds: float = 15.0

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    @classmethod
    def from_env(cls) -> AgodaConfig:
        base_url = os.getenv("AGODA_API_BASE_URL") or None
        api_key = os.getenv("AGODA_API_KEY") or None
        site_id = os.getenv("AGODA_SITE_ID") or None
        raw_timeout = os.getenv("AGODA_API_TIMEOUT_SECONDS")
        timeout = float(raw_timeout) if raw_timeout else 15.0
        return cls(
            base_url=base_url.rstrip("/") if base_url else None,
            api_key=api_key,
            site_id=site_id,
            timeout_seconds=timeout,
        )


class AgodaPropertyProvider:
    """TravelSearchProvider adapter for Agoda hotel/property listings."""

    provider_name = "agoda"

    def __init__(
        self,
        config: AgodaConfig | None = None,
        transport: HttpTransport | None = None,
    ) -> None:
        self._config = config or AgodaConfig.from_env()
        self._transport = transport or UrllibJsonTransport()

    @property
    def is_configured(self) -> bool:
        return self._config.is_configured

    async def search_flights(self, request: TripRequest) -> list[FlightOption]:
        return []

    async def search_activities(self, request: TripRequest) -> list[ActivityOption]:
        return []

    async def search_hotels(self, request: TripRequest) -> list[HotelOption]:
        if not self._config.is_configured or not self._config.base_url or not self._config.api_key:
            raise ProviderError(
                self.provider_name,
                "Agoda API credentials are not configured "
                "(set AGODA_API_BASE_URL and AGODA_API_KEY)",
                code="not_configured",
            )

        params: dict[str, str] = {
            "city": request.destination,
            "adults": str(request.travelers),
            "currency": request.currency,
        }
        if request.start_date:
            params["checkIn"] = request.start_date.isoformat()
        if request.end_date:
            params["checkOut"] = request.end_date.isoformat()
        if request.budget is not None:
            params["maxPrice"] = str(request.budget)

        headers = {
            "Accept": "application/json",
            "Authorization": f"apikey {self._config.api_key}",
        }
        if self._config.site_id:
            headers["X-Agoda-Site-Id"] = self._config.site_id

        url = f"{self._config.base_url.rstrip('/')}/properties/search"
        try:
            payload = await self._transport.get_json(
                url,
                params=params,
                headers=headers,
                timeout_seconds=self._config.timeout_seconds,
            )
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(
                self.provider_name,
                f"failed to search Agoda properties: {exc}",
                code="transport_error",
            ) from exc

        if payload.get("error"):
            raise ProviderError(
                self.provider_name,
                str(payload["error"]),
                code="upstream_error",
            )

        raw_results = payload.get("results")
        if raw_results is None:
            raise ProviderError(
                self.provider_name,
                "missing 'results' list in Agoda response",
                code="invalid_payload",
            )
        if not isinstance(raw_results, list):
            raise ProviderError(
                self.provider_name,
                "'results' in Agoda response must be a list",
                code="invalid_payload",
            )

        hotels = [self._parse_result(item, idx, request) for idx, item in enumerate(raw_results)]
        if request.budget is not None:
            hotels = [h for h in hotels if h.total_price <= request.budget]
        return sorted(hotels, key=lambda h: (h.total_price, -(h.rating or 0.0)))

    def _parse_result(
        self,
        raw: Any,
        index: int,
        request: TripRequest,
    ) -> HotelOption:
        if not isinstance(raw, dict):
            raise ProviderError(
                self.provider_name,
                f"invalid Agoda property at index {index}: expected object",
                code="invalid_payload",
            )

        check_in = self._parse_date(raw.get("checkIn")) or request.start_date
        check_out = self._parse_date(raw.get("checkOut")) or request.end_date
        if check_in is None or check_out is None:
            raise ProviderError(
                self.provider_name,
                f"Agoda property at index {index} missing checkIn/checkOut dates",
                code="validation_error",
            )

        coords: Coordinates | None = None
        lat = raw.get("lat")
        lng = raw.get("lng")
        if lat is not None and lng is not None:
            try:
                coords = Coordinates(latitude=float(lat), longitude=float(lng))
            except (TypeError, ValueError, ValidationError) as exc:
                raise ProviderError(
                    self.provider_name,
                    f"invalid coordinates in Agoda property at index {index}",
                    code="validation_error",
                ) from exc

        try:
            hotel_name = str(raw.get("hotelName") or "")
            location = Location(
                name=hotel_name,
                city=raw.get("city"),
                country=raw.get("country"),
                address=raw.get("address"),
                coordinates=coords,
            )
            nights = (check_out - check_in).days
            total_rate = raw.get("totalRate")
            daily_rate = raw.get("dailyRate")
            if total_rate is None and daily_rate is not None and nights > 0:
                total_rate = round(float(daily_rate) * nights, 2)
            elif daily_rate is None and total_rate is not None and nights > 0:
                daily_rate = round(float(total_rate) / nights, 2)

            if total_rate is None or daily_rate is None:
                raise ValueError("missing pricing fields")

            raw_rating = raw.get("reviewScore")
            rating: float | None = None
            if raw_rating is not None:
                # Agoda review scores are commonly out of 10; normalize to 0-5 if > 5.
                score = float(raw_rating)
                rating = round(score / 2.0, 2) if score > 5.0 else score

            return HotelOption(
                id=str(raw["hotelId"]) if raw.get("hotelId") else f"agoda_{index}",
                name=hotel_name,
                location=location,
                check_in=check_in,
                check_out=check_out,
                price_per_night=float(daily_rate),
                total_price=float(total_rate),
                currency=str(raw.get("currency") or request.currency),
                rating=rating,
                amenities=list(raw.get("amenities") or []),
                provider=self.provider_name,
            )
        except (TypeError, ValueError, ValidationError) as exc:
            raise ProviderError(
                self.provider_name,
                f"invalid Agoda property at index {index}: {exc}",
                code="validation_error",
            ) from exc

    @staticmethod
    def _parse_date(value: Any) -> date | None:
        if value is None:
            return None
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            try:
                return date.fromisoformat(value)
            except ValueError:
                return None
        return None
