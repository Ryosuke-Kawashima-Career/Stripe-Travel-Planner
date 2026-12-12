"""Provider registry wiring the default travel provider with optional partner adapters."""

from __future__ import annotations

from dataclasses import dataclass

from travel_planner.protocols import TravelSearchProvider
from travel_planner.providers.agoda import AgodaConfig, AgodaPropertyProvider
from travel_planner.providers.expedia import ExpediaConfig, ExpediaPropertyProvider
from travel_planner.providers.travel import (
    CompositeTravelSearchProvider,
    HttpTransport,
    RemoteTravelSearchProvider,
    TravelSearchConfig,
)


@dataclass(frozen=True)
class ProviderRegistrationStatus:
    """Explicit configuration state for a registered or optional travel provider."""

    name: str
    configured: bool
    reason: str | None = None


def build_travel_search_provider(
    *,
    default_provider: TravelSearchProvider | None = None,
    expedia_provider: ExpediaPropertyProvider | None = None,
    agoda_provider: AgodaPropertyProvider | None = None,
    transport: HttpTransport | None = None,
) -> CompositeTravelSearchProvider:
    """Build a CompositeTravelSearchProvider registering configured partner adapters.

    Optional Expedia and Agoda adapters are registered alongside the default provider
    when configured (or explicitly injected). Unconfigured partner adapters are omitted
    so they never fabricate listings.
    """
    primary = default_provider or RemoteTravelSearchProvider(
        config=TravelSearchConfig.from_env(),
        transport=transport,
    )
    expedia = expedia_provider or ExpediaPropertyProvider(
        config=ExpediaConfig.from_env(),
        transport=transport,
    )
    agoda = agoda_provider or AgodaPropertyProvider(
        config=AgodaConfig.from_env(),
        transport=transport,
    )

    registered: list[TravelSearchProvider] = [primary]
    if expedia.is_configured:
        registered.append(expedia)
    if agoda.is_configured:
        registered.append(agoda)

    return CompositeTravelSearchProvider(providers=registered)


def get_partner_provider_statuses(
    *,
    expedia_config: ExpediaConfig | None = None,
    agoda_config: AgodaConfig | None = None,
) -> list[ProviderRegistrationStatus]:
    """Return explicit configuration statuses for optional Expedia and Agoda adapters."""
    exp_cfg = expedia_config or ExpediaConfig.from_env()
    ago_cfg = agoda_config or AgodaConfig.from_env()

    return [
        ProviderRegistrationStatus(
            name="expedia",
            configured=exp_cfg.is_configured,
            reason=None
            if exp_cfg.is_configured
            else "Set EXPEDIA_API_BASE_URL and EXPEDIA_API_KEY to enable Expedia listings",
        ),
        ProviderRegistrationStatus(
            name="agoda",
            configured=ago_cfg.is_configured,
            reason=None
            if ago_cfg.is_configured
            else "Set AGODA_API_BASE_URL and AGODA_API_KEY to enable Agoda listings",
        ),
    ]
