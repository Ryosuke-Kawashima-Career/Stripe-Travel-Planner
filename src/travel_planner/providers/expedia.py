"""Optional Expedia hotel and property search adapter."""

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
class ExpediaConfig:
    """Configuration for the Expedia property search adapter."""

    base_url: str | None = None
    api_key: str | None = None
    api_secret: str | None = None
    timeout_seconds: float = 15.0

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    @classmethod
    def from_env(cls) -> ExpediaConfig:
        base_url = os.getenv("EXPEDIA_API_BASE_URL") or None
        api_key = os.getenv("EXPEDIA_API_KEY") or None
        api_secret = os.getenv("EXPEDIA_API_SECRET") or None
        raw_timeout = os.getenv("EXPEDIA_API_TIMEOUT_SECONDS")
        timeout = float(raw_timeout) if raw_timeout else 15.0
        return cls(
            base_url=base_url.rstrip("/") if base_url else None,
            api_key=api_key,
            api_secret=api_secret,
            timeout_seconds=timeout,
        )


class ExpediaPropertyProvider:
    """TravelSearchProvider adapter for Expedia lodging/property listings."""

    provider_name = "expedia"

    def __init__(
        self,
        config: ExpediaConfig | None = None,
        transport: HttpTransport | None = None,
    ) -> None:
        self._config = config or ExpediaConfig.from_env()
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
                "Expedia API credentials are not configured "
                "(set EXPEDIA_API_BASE_URL and EXPEDIA_API_KEY)",
                code="not_configured",
            )

        params: dict[str, str] = {
            "destination": request.destination,
            "guests": str(request.travelers),
            "currency": request.currency,
        }
        if request.start_date:
            params["check_in"] = request.start_date.isoformat()
        if request.end_date:
            params["check_out"] = request.end_date.isoformat()
        if request.budget is not None:
            params["max_price"] = str(request.budget)

        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._config.api_key}",
        }
        if self._config.api_secret:
            headers["X-Expedia-Secret"] = self._config.api_secret

        url = f"{self._config.base_url.rstrip('/')}/properties"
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
                f"failed to search Expedia properties: {exc}",
                code="transport_error",
            ) from exc

        if payload.get("error"):
            raise ProviderError(
                self.provider_name,
                str(payload["error"]),
                code="upstream_error",
            )

        raw_properties = payload.get("properties")
        if raw_properties is None:
            raise ProviderError(
                self.provider_name,
                "missing 'properties' list in Expedia response",
                code="invalid_payload",
            )
        if not isinstance(raw_properties, list):
            raise ProviderError(
                self.provider_name,
                "'properties' in Expedia response must be a list",
                code="invalid_payload",
            )

        hotels = [self._parse_property(item, idx, request) for idx, item in enumerate(raw_properties)]
        if request.budget is not None:
            hotels = [h for h in hotels if h.total_price <= request.budget]
        return sorted(hotels, key=lambda h: (h.total_price, -(h.rating or 0.0)))

    def _parse_property(
        self,
        raw: Any,
        index: int,
        request: TripRequest,
    ) -> HotelOption:
        if not isinstance(raw, dict):
            raise ProviderError(
                self.provider_name,
                f"invalid Expedia property at index {index}: expected object",
                code="invalid_payload",
            )

        check_in = self._parse_date(raw.get("check_in")) or request.start_date
        check_out = self._parse_date(raw.get("check_out")) or request.end_date
        if check_in is None or check_out is None:
            raise ProviderError(
                self.provider_name,
                f"Expedia property at index {index} missing check_in/check_out dates",
                code="validation_error",
            )

        coords: Coordinates | None = None
        lat = raw.get("latitude")
        lon = raw.get("longitude")
        if lat is not None and lon is not None:
            try:
                coords = Coordinates(latitude=float(lat), longitude=float(lon))
            except (TypeError, ValueError, ValidationError) as exc:
                raise ProviderError(
                    self.provider_name,
                    f"invalid coordinates in Expedia property at index {index}",
                    code="validation_error",
                ) from exc

        try:
            location = Location(
                name=str(raw.get("name") or ""),
                city=raw.get("city"),
                country=raw.get("country"),
                address=raw.get("address"),
                coordinates=coords,
            )
            nights = (check_out - check_in).days
            total_price = raw.get("total_price")
            price_per_night = raw.get("price_per_night")
            if total_price is None and price_per_night is not None and nights > 0:
                total_price = round(float(price_per_night) * nights, 2)
            elif price_per_night is None and total_price is not None and nights > 0:
                price_per_night = round(float(total_price) / nights, 2)

            if total_price is None or price_per_night is None:
                raise ValueError("missing pricing fields")

            return HotelOption(
                id=str(raw["property_id"]) if raw.get("property_id") else f"expedia_{index}",
                name=str(raw.get("name") or ""),
                location=location,
                check_in=check_in,
                check_out=check_out,
                price_per_night=float(price_per_night),
                total_price=float(total_price),
                currency=str(raw.get("currency") or request.currency),
                rating=float(raw["star_rating"]) if raw.get("star_rating") is not None else None,
                amenities=list(raw.get("amenities") or []),
                provider=self.provider_name,
            )
        except (TypeError, ValueError, ValidationError) as exc:
            raise ProviderError(
                self.provider_name,
                f"invalid Expedia property at index {index}: {exc}",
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
