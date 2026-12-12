"""Stripe sandbox payment integration for travel bookings."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import stripe
from dotenv import load_dotenv

from travel_planner.models import BookingRecord, PaymentSession, PaymentStatus
from travel_planner.protocols import ProviderError

logger = logging.getLogger(__name__)

STRIPE_PROVIDER_NAME = "stripe"
STRIPE_SECRET_KEY_ENV = "STRIPE_SECRET_KEY"
STRIPE_PUBLISHABLE_KEY_ENV = "STRIPE_PUBLISHABLE_KEY"
STRIPE_WEBHOOK_SECRET_ENV = "STRIPE_WEBHOOK_SECRET"

_SANDBOX_SECRET_PREFIXES = ("sk_test_", "rk_test_")
_SANDBOX_PUBLISHABLE_PREFIXES = ("pk_test_",)

_SECRET_PATTERN = re.compile(
    r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9_]+\b|\bwhsec_[A-Za-z0-9_]+\b"
)

# Stripe zero-decimal currencies do not multiply amounts by 100.
_ZERO_DECIMAL_CURRENCIES = frozenset(
    {
        "BIF",
        "CLP",
        "DJF",
        "GNF",
        "JPY",
        "KMF",
        "KRW",
        "MGA",
        "PYG",
        "RWF",
        "UGX",
        "VND",
        "VUV",
        "XAF",
        "XOF",
        "XPF",
    }
)


class StripeCheckoutSessionsAPI(Protocol):
    """Minimal subset of Stripe's Checkout Sessions service used by this app."""

    def create(self, params: dict[str, Any]) -> Any:
        """Create a Stripe Checkout Session."""
        ...

    def retrieve(self, session: str) -> Any:
        """Retrieve a Stripe Checkout Session by ID."""
        ...


class StripeCheckoutAPI(Protocol):
    """Stripe Checkout namespace."""

    @property
    def sessions(self) -> StripeCheckoutSessionsAPI: ...


class StripePaymentIntentsAPI(Protocol):
    """Minimal subset of Stripe's Payment Intents service used by this app."""

    def create(self, params: dict[str, Any]) -> Any:
        """Create a Stripe PaymentIntent."""
        ...

    def retrieve(self, intent: str) -> Any:
        """Retrieve a Stripe PaymentIntent by ID."""
        ...


class StripeV1API(Protocol):
    """Stripe v1 API namespace."""

    @property
    def checkout(self) -> StripeCheckoutAPI: ...

    @property
    def payment_intents(self) -> StripePaymentIntentsAPI: ...


class StripeClientProtocol(Protocol):
    """Protocol matching ``stripe.StripeClient`` for dependency injection."""

    @property
    def v1(self) -> StripeV1API: ...


class StripePaymentError(ProviderError):
    """Structured error raised when Stripe configuration or API calls fail."""

    def __init__(self, message: str, *, code: str) -> None:
        self.user_message = message
        super().__init__(STRIPE_PROVIDER_NAME, message, code=code)

    def to_dict(self) -> dict[str, str]:
        """Return a JSON-serializable structured error payload."""
        return {
            "provider": self.provider,
            "code": self.code or "stripe_error",
            "message": self.user_message,
        }


@dataclass(frozen=True)
class StripeConfig:
    """Validated Stripe sandbox configuration.

    Secret values are redacted in ``__repr__`` and ``__str__`` so they cannot
    leak into logs or error messages.
    """

    secret_key: str
    publishable_key: str | None = None
    webhook_secret: str | None = None

    def __repr__(self) -> str:
        pub = f"{self.publishable_key[:12]}..." if self.publishable_key else None
        has_webhook = self.webhook_secret is not None
        return (
            f"StripeConfig(secret_key='***redacted***', "
            f"publishable_key={pub!r}, webhook_secret_set={has_webhook})"
        )

    __str__ = __repr__


def _sanitize_error_message(message: str, *secrets: str | None) -> str:
    """Remove any Stripe secret keys or webhook secrets from an error string."""
    cleaned = message
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    return _SECRET_PATTERN.sub("[REDACTED]", cleaned)


def load_stripe_config(
    env: Mapping[str, str] | None = None,
    *,
    load_dotenv_file: bool = True,
) -> StripeConfig:
    """Load and validate Stripe sandbox credentials from the environment.

    Raises ``StripePaymentError`` if ``STRIPE_SECRET_KEY`` is missing or is not
    a Stripe sandbox/test key (``sk_test_...`` or ``rk_test_...``).
    """
    if env is None:
        if load_dotenv_file:
            load_dotenv()
        source: Mapping[str, str] = os.environ
    else:
        source = env

    secret_key = (source.get(STRIPE_SECRET_KEY_ENV) or "").strip()
    if not secret_key:
        raise StripePaymentError(
            f"Missing required environment variable {STRIPE_SECRET_KEY_ENV} "
            "for Stripe sandbox checkout.",
            code="stripe_not_configured",
        )

    if not secret_key.startswith(_SANDBOX_SECRET_PREFIXES):
        raise StripePaymentError(
            f"{STRIPE_SECRET_KEY_ENV} must be a Stripe sandbox/test key "
            "(starting with 'sk_test_' or 'rk_test_'); live keys are not allowed.",
            code="stripe_sandbox_key_required",
        )

    publishable_key = (source.get(STRIPE_PUBLISHABLE_KEY_ENV) or "").strip() or None
    if publishable_key and not publishable_key.startswith(_SANDBOX_PUBLISHABLE_PREFIXES):
        raise StripePaymentError(
            f"{STRIPE_PUBLISHABLE_KEY_ENV} must be a Stripe sandbox/test publishable key "
            "(starting with 'pk_test_').",
            code="stripe_sandbox_key_required",
        )

    webhook_secret = (source.get(STRIPE_WEBHOOK_SECRET_ENV) or "").strip() or None
    return StripeConfig(
        secret_key=secret_key,
        publishable_key=publishable_key,
        webhook_secret=webhook_secret,
    )


def _to_stripe_amount(amount: float, currency: str) -> int:
    """Convert a major-unit decimal amount to Stripe's smallest currency unit."""
    if currency.upper() in _ZERO_DECIMAL_CURRENCIES:
        return round(amount)
    return round(amount * 100)


def _from_stripe_amount(amount_minor: int | None, currency: str) -> float:
    """Convert Stripe's smallest currency unit back to a major-unit float."""
    if amount_minor is None:
        return 0.0
    if currency.upper() in _ZERO_DECIMAL_CURRENCIES:
        return float(amount_minor)
    return round(amount_minor / 100, 2)


def _read_field(obj: Any, name: str, default: Any = None) -> Any:
    """Read a field from either a StripeObject/attribute object or a dict."""
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _map_checkout_status(status: str | None, payment_status: str | None) -> PaymentStatus:
    """Map Stripe Checkout Session status fields to ``PaymentStatus``."""
    if payment_status in {"paid", "no_payment_required"}:
        return PaymentStatus.SUCCEEDED
    if status == "expired":
        return PaymentStatus.CANCELLED
    if status == "open":
        return PaymentStatus.REQUIRES_ACTION
    if status == "complete" and payment_status == "unpaid":
        return PaymentStatus.PENDING
    return PaymentStatus.FAILED


def _map_payment_intent_status(status: str | None) -> PaymentStatus:
    """Map Stripe PaymentIntent status to ``PaymentStatus``."""
    if status == "succeeded":
        return PaymentStatus.SUCCEEDED
    if status == "processing":
        return PaymentStatus.PENDING
    if status in {
        "requires_payment_method",
        "requires_confirmation",
        "requires_action",
        "requires_capture",
    }:
        return PaymentStatus.REQUIRES_ACTION
    if status == "canceled":
        return PaymentStatus.CANCELLED
    return PaymentStatus.FAILED


def _classify_stripe_error(exc: Exception) -> str:
    """Return a structured error code for a Stripe SDK exception."""
    if isinstance(exc, stripe.AuthenticationError):
        return "stripe_auth_error"
    if isinstance(exc, stripe.CardError):
        return "stripe_card_error"
    if isinstance(exc, stripe.InvalidRequestError):
        return "stripe_invalid_request"
    if isinstance(exc, stripe.RateLimitError):
        return "stripe_rate_limit"
    if isinstance(exc, stripe.APIConnectionError):
        return "stripe_connection_error"
    return "stripe_api_error"


class StripePaymentService:
    """Stripe sandbox implementation of ``PaymentProvider``.

    Supports both Checkout Sessions (redirect flow) and Payment Intents for
    flights, hotels, and activities. Never fakes a paid status on failure and
    never exposes secret keys in errors or logs.
    """

    def __init__(
        self,
        *,
        config: StripeConfig | None = None,
        client: StripeClientProtocol | None = None,
        env: Mapping[str, str] | None = None,
        load_dotenv_file: bool = True,
    ) -> None:
        self._config = config
        self._client = client
        self._env = env
        self._load_dotenv_file = load_dotenv_file

    def validate_config(self) -> StripeConfig:
        """Validate and return the Stripe sandbox configuration."""
        if self._config is not None:
            if not self._config.secret_key.startswith(_SANDBOX_SECRET_PREFIXES):
                raise StripePaymentError(
                    f"{STRIPE_SECRET_KEY_ENV} must be a Stripe sandbox/test key "
                    "(starting with 'sk_test_' or 'rk_test_'); live keys are not allowed.",
                    code="stripe_sandbox_key_required",
                )
            if self._config.publishable_key and not self._config.publishable_key.startswith(
                _SANDBOX_PUBLISHABLE_PREFIXES
            ):
                raise StripePaymentError(
                    f"{STRIPE_PUBLISHABLE_KEY_ENV} must be a Stripe sandbox/test publishable key "
                    "(starting with 'pk_test_').",
                    code="stripe_sandbox_key_required",
                )
            return self._config
        config = load_stripe_config(self._env, load_dotenv_file=self._load_dotenv_file)
        self._config = config
        return config

    def _get_client(self) -> tuple[StripeConfig, StripeClientProtocol]:
        config = self.validate_config()
        if self._client is None:
            self._client = stripe.StripeClient(config.secret_key)
        return config, self._client

    def _handle_stripe_exception(
        self,
        exc: Exception,
        config: StripeConfig,
        *,
        action: str,
    ) -> StripePaymentError:
        raw_message = getattr(exc, "user_message", None) or str(exc) or "Stripe request failed"
        safe_message = _sanitize_error_message(
            raw_message,
            config.secret_key,
            config.webhook_secret,
        )
        code = _classify_stripe_error(exc)
        logger.warning("Stripe %s failed (code=%s): %s", action, code, safe_message)
        return StripePaymentError(f"Stripe {action} failed: {safe_message}", code=code)

    def _validate_booking_for_payment(self, session_id: str, booking: BookingRecord) -> int:
        if not session_id.strip():
            raise StripePaymentError("session_id must not be empty.", code="invalid_booking")
        if not booking.items:
            raise StripePaymentError(
                "Cannot initiate payment for a booking with no items.",
                code="invalid_booking",
            )
        total_minor = sum(
            _to_stripe_amount(item.unit_price, item.currency) * item.quantity
            for item in booking.items
        )
        if total_minor <= 0:
            raise StripePaymentError(
                "Cannot initiate Stripe payment for a booking with zero total amount.",
                code="invalid_booking",
            )
        return total_minor

    def _build_line_items(self, booking: BookingRecord) -> list[dict[str, Any]]:
        line_items: list[dict[str, Any]] = []
        for item in booking.items:
            description = f"{item.item_type.value.title()} booking"
            if item.provider:
                description = f"{description} via {item.provider}"
            line_items.append(
                {
                    "price_data": {
                        "currency": item.currency.lower(),
                        "unit_amount": _to_stripe_amount(item.unit_price, item.currency),
                        "product_data": {
                            "name": item.title,
                            "description": description,
                            "metadata": {
                                "item_id": item.item_id,
                                "item_type": item.item_type.value,
                            },
                        },
                    },
                    "quantity": item.quantity,
                }
            )
        return line_items

    async def create_checkout_session(
        self,
        session_id: str,
        booking: BookingRecord,
        *,
        success_url: str,
        cancel_url: str,
    ) -> PaymentSession:
        """Create a Stripe sandbox Checkout Session for the booking's items."""
        config, client = self._get_client()
        self._validate_booking_for_payment(session_id, booking)

        if not success_url.strip() or not cancel_url.strip():
            raise StripePaymentError(
                "Both success_url and cancel_url are required for Stripe Checkout.",
                code="invalid_booking",
            )

        item_types = ",".join(sorted({item.item_type.value for item in booking.items}))
        params: dict[str, Any] = {
            "mode": "payment",
            "line_items": self._build_line_items(booking),
            "success_url": success_url,
            "cancel_url": cancel_url,
            "client_reference_id": booking.id,
            "metadata": {
                "session_id": session_id,
                "booking_id": booking.id,
                "item_types": item_types,
            },
        }

        try:
            raw_session = await asyncio.to_thread(client.v1.checkout.sessions.create, params)
        except Exception as exc:
            raise self._handle_stripe_exception(
                exc,
                config,
                action="checkout session creation",
            ) from exc

        provider_session_id = _read_field(raw_session, "id")
        checkout_url = _read_field(raw_session, "url")
        if not provider_session_id or not checkout_url:
            raise StripePaymentError(
                "Stripe checkout session response was missing required id or checkout url.",
                code="invalid_provider_response",
            )

        status = _map_checkout_status(
            _read_field(raw_session, "status"),
            _read_field(raw_session, "payment_status"),
        )
        return PaymentSession(
            session_id=session_id,
            booking_id=booking.id,
            provider=STRIPE_PROVIDER_NAME,
            provider_session_id=str(provider_session_id),
            checkout_url=str(checkout_url),
            amount=booking.total_amount,
            currency=booking.currency,
            status=status,
        )

    async def create_payment_intent(
        self,
        session_id: str,
        booking: BookingRecord,
    ) -> PaymentSession:
        """Create a Stripe sandbox PaymentIntent for the booking's items."""
        config, client = self._get_client()
        total_minor = self._validate_booking_for_payment(session_id, booking)

        item_types = ",".join(sorted({item.item_type.value for item in booking.items}))
        params: dict[str, Any] = {
            "amount": total_minor,
            "currency": booking.currency.lower(),
            "automatic_payment_methods": {"enabled": True},
            "description": f"Travel booking {booking.id} ({len(booking.items)} item(s))",
            "metadata": {
                "session_id": session_id,
                "booking_id": booking.id,
                "item_types": item_types,
            },
        }

        try:
            raw_intent = await asyncio.to_thread(client.v1.payment_intents.create, params)
        except Exception as exc:
            raise self._handle_stripe_exception(
                exc,
                config,
                action="payment intent creation",
            ) from exc

        provider_intent_id = _read_field(raw_intent, "id")
        if not provider_intent_id:
            raise StripePaymentError(
                "Stripe payment intent response was missing required id.",
                code="invalid_provider_response",
            )

        status = _map_payment_intent_status(_read_field(raw_intent, "status"))
        return PaymentSession(
            session_id=session_id,
            booking_id=booking.id,
            provider=STRIPE_PROVIDER_NAME,
            provider_session_id=str(provider_intent_id),
            checkout_url=None,
            amount=booking.total_amount,
            currency=booking.currency,
            status=status,
        )

    async def get_payment_status(self, provider_session_id: str) -> PaymentSession:
        """Retrieve the latest status of a Stripe Checkout Session or PaymentIntent."""
        config, client = self._get_client()
        cleaned_id = provider_session_id.strip()
        if not cleaned_id:
            raise StripePaymentError(
                "provider_session_id must not be empty.",
                code="invalid_booking",
            )

        is_payment_intent = cleaned_id.startswith("pi_")
        try:
            if is_payment_intent:
                raw = await asyncio.to_thread(client.v1.payment_intents.retrieve, cleaned_id)
            else:
                raw = await asyncio.to_thread(client.v1.checkout.sessions.retrieve, cleaned_id)
        except Exception as exc:
            raise self._handle_stripe_exception(
                exc,
                config,
                action="payment status lookup",
            ) from exc

        returned_id = _read_field(raw, "id")
        if not returned_id:
            raise StripePaymentError(
                "Stripe status response was missing required id.",
                code="invalid_provider_response",
            )

        metadata = _read_field(raw, "metadata") or {}
        session_id = str(_read_field(metadata, "session_id") or cleaned_id)
        booking_id_raw = _read_field(metadata, "booking_id") or _read_field(
            raw, "client_reference_id"
        )
        booking_id = str(booking_id_raw) if booking_id_raw else None

        currency = str(_read_field(raw, "currency") or "USD").upper()
        if is_payment_intent:
            amount_minor = _read_field(raw, "amount")
            status = _map_payment_intent_status(_read_field(raw, "status"))
            checkout_url = None
            last_error = _read_field(raw, "last_payment_error")
            error_msg = _read_field(last_error, "message") if last_error else None
        else:
            amount_minor = _read_field(raw, "amount_total")
            status = _map_checkout_status(
                _read_field(raw, "status"),
                _read_field(raw, "payment_status"),
            )
            checkout_url_raw = _read_field(raw, "url")
            checkout_url = str(checkout_url_raw) if checkout_url_raw else None
            error_msg = None

        safe_error = (
            _sanitize_error_message(str(error_msg), config.secret_key, config.webhook_secret)
            if error_msg
            else None
        )

        return PaymentSession(
            session_id=session_id,
            booking_id=booking_id,
            provider=STRIPE_PROVIDER_NAME,
            provider_session_id=str(returned_id),
            checkout_url=checkout_url,
            amount=_from_stripe_amount(amount_minor, currency),
            currency=currency,
            status=status,
            error=safe_error,
        )
