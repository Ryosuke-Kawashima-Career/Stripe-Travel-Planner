"""Offline unit tests for Stripe sandbox payment service."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
import stripe

from travel_planner.models import (
    BookingItem,
    BookingItemType,
    BookingRecord,
    PaymentStatus,
)
from travel_planner.payments import (
    StripeConfig,
    StripePaymentError,
    StripePaymentService,
    load_stripe_config,
)
from travel_planner.protocols import PaymentProvider, ProviderError


class _FakeCheckoutSessions:
    def __init__(self) -> None:
        self.created_params: list[dict[str, Any]] = []
        self.retrieved_ids: list[str] = []
        self.next_create_response: Any = {
            "id": "cs_test_a1b2c3",
            "url": "https://checkout.stripe.com/c/pay/cs_test_a1b2c3",
            "status": "open",
            "payment_status": "unpaid",
            "amount_total": 142550,
            "currency": "usd",
        }
        self.next_retrieve_response: Any = {
            "id": "cs_test_a1b2c3",
            "url": "https://checkout.stripe.com/c/pay/cs_test_a1b2c3",
            "status": "complete",
            "payment_status": "paid",
            "amount_total": 142550,
            "currency": "usd",
            "client_reference_id": "bkg_123",
            "metadata": {"session_id": "ses_123", "booking_id": "bkg_123"},
        }
        self.create_error: Exception | None = None
        self.retrieve_error: Exception | None = None

    def create(self, params: dict[str, Any]) -> Any:
        self.created_params.append(params)
        if self.create_error is not None:
            raise self.create_error
        return self.next_create_response

    def retrieve(self, session: str) -> Any:
        self.retrieved_ids.append(session)
        if self.retrieve_error is not None:
            raise self.retrieve_error
        return self.next_retrieve_response


class _FakeCheckout:
    def __init__(self) -> None:
        self.sessions = _FakeCheckoutSessions()


class _FakePaymentIntents:
    def __init__(self) -> None:
        self.created_params: list[dict[str, Any]] = []
        self.retrieved_ids: list[str] = []
        self.next_create_response: Any = {
            "id": "pi_test_999",
            "status": "requires_payment_method",
            "amount": 142550,
            "currency": "usd",
        }
        self.next_retrieve_response: Any = {
            "id": "pi_test_999",
            "status": "succeeded",
            "amount": 142550,
            "currency": "usd",
            "metadata": {"session_id": "ses_123", "booking_id": "bkg_123"},
        }
        self.create_error: Exception | None = None
        self.retrieve_error: Exception | None = None

    def create(self, params: dict[str, Any]) -> Any:
        self.created_params.append(params)
        if self.create_error is not None:
            raise self.create_error
        return self.next_create_response

    def retrieve(self, intent: str) -> Any:
        self.retrieved_ids.append(intent)
        if self.retrieve_error is not None:
            raise self.retrieve_error
        return self.next_retrieve_response


class _FakeV1:
    def __init__(self) -> None:
        self.checkout = _FakeCheckout()
        self.payment_intents = _FakePaymentIntents()


class FakeStripeClient:
    """In-memory fake matching ``stripe.StripeClient`` v1 namespaces."""

    def __init__(self) -> None:
        self.v1 = _FakeV1()


def _sample_booking(currency: str = "USD") -> BookingRecord:
    return BookingRecord(
        id="bkg_123",
        session_id="ses_123",
        currency=currency,
        items=[
            BookingItem(
                item_id="flt_1",
                item_type=BookingItemType.FLIGHT,
                title="ANA NH7 SFO -> NRT",
                unit_price=850.5,
                quantity=1,
                currency=currency,
                provider="demo-air",
            ),
            BookingItem(
                item_id="htl_1",
                item_type=BookingItemType.HOTEL,
                title="Shinjuku Granbell Hotel (3 nights)",
                unit_price=180.0,
                quantity=3,
                currency=currency,
                provider="expedia",
            ),
            BookingItem(
                item_id="act_1",
                item_type=BookingItemType.ACTIVITY,
                title="TeamLab Planets",
                unit_price=35.0,
                quantity=1,
                currency=currency,
                provider="demo-activities",
            ),
        ],
    )


def _valid_env() -> dict[str, str]:
    return {
        "STRIPE_SECRET_KEY": "sk_test_fake_secret_key_for_offline_unit_tests",
        "STRIPE_PUBLISHABLE_KEY": "pk_test_fake_publishable_key_for_offline_tests",
        "STRIPE_WEBHOOK_SECRET": "whsec_fake_webhook_secret_for_offline_tests",
    }


def test_service_implements_payment_provider_protocol() -> None:
    service = StripePaymentService(env=_valid_env(), client=FakeStripeClient())
    assert isinstance(service, PaymentProvider)


def test_load_stripe_config_validates_sandbox_keys_and_redacts_secrets() -> None:
    cfg = load_stripe_config(_valid_env())
    assert cfg.secret_key.startswith("sk_test_")
    assert cfg.publishable_key is not None
    assert cfg.publishable_key.startswith("pk_test_")
    assert cfg.webhook_secret is not None

    rendered = f"{cfg!r} {cfg!s}"
    assert cfg.secret_key not in rendered
    assert cfg.webhook_secret not in rendered
    assert "***redacted***" in rendered

    rk_cfg = load_stripe_config({"STRIPE_SECRET_KEY": "rk_test_restricted_key_123"})
    assert rk_cfg.secret_key == "rk_test_restricted_key_123"


def test_missing_or_live_keys_raise_structured_error_without_calling_stripe() -> None:
    fake_client = FakeStripeClient()
    booking = _sample_booking()

    # Missing secret key
    service_missing = StripePaymentService(
        env={},
        client=fake_client,
        load_dotenv_file=False,
    )
    with pytest.raises(StripePaymentError) as exc_info:
        asyncio.run(
            service_missing.create_checkout_session(
                "ses_123",
                booking,
                success_url="https://example.com/success",
                cancel_url="https://example.com/cancel",
            )
        )
    assert isinstance(exc_info.value, ProviderError)
    assert exc_info.value.code == "stripe_not_configured"
    assert exc_info.value.to_dict()["code"] == "stripe_not_configured"
    assert fake_client.v1.checkout.sessions.created_params == []

    # Live secret key rejected
    service_live = StripePaymentService(
        env={"STRIPE_SECRET_KEY": "sk_live_should_never_be_accepted"},
        client=fake_client,
        load_dotenv_file=False,
    )
    with pytest.raises(StripePaymentError) as live_exc:
        asyncio.run(service_live.create_payment_intent("ses_123", booking))
    assert live_exc.value.code == "stripe_sandbox_key_required"
    assert "sk_live_should_never_be_accepted" not in str(live_exc.value)
    assert fake_client.v1.payment_intents.created_params == []

    # Live publishable key rejected
    service_live_pk = StripePaymentService(
        config=StripeConfig(
            secret_key="sk_test_ok_123",
            publishable_key="pk_live_not_allowed",
        ),
        client=fake_client,
    )
    with pytest.raises(StripePaymentError) as pk_exc:
        service_live_pk.validate_config()
    assert pk_exc.value.code == "stripe_sandbox_key_required"


def test_create_checkout_session_builds_line_items_for_flight_hotel_activity() -> None:
    fake_client = FakeStripeClient()
    service = StripePaymentService(env=_valid_env(), client=fake_client)
    booking = _sample_booking()

    payment = asyncio.run(
        service.create_checkout_session(
            "ses_123",
            booking,
            success_url="http://localhost:5173/checkout/success",
            cancel_url="http://localhost:5173/checkout/cancel",
        )
    )

    assert payment.session_id == "ses_123"
    assert payment.booking_id == "bkg_123"
    assert payment.provider == "stripe"
    assert payment.provider_session_id == "cs_test_a1b2c3"
    assert payment.checkout_url == "https://checkout.stripe.com/c/pay/cs_test_a1b2c3"
    assert payment.amount == 1425.5
    assert payment.currency == "USD"
    assert payment.status == PaymentStatus.REQUIRES_ACTION
    assert payment.error is None

    assert len(fake_client.v1.checkout.sessions.created_params) == 1
    sent = fake_client.v1.checkout.sessions.created_params[0]
    assert sent["mode"] == "payment"
    assert sent["client_reference_id"] == "bkg_123"
    assert sent["metadata"] == {
        "session_id": "ses_123",
        "booking_id": "bkg_123",
        "item_types": "activity,flight,hotel",
    }
    assert len(sent["line_items"]) == 3
    assert sent["line_items"][0]["price_data"]["unit_amount"] == 85050
    assert sent["line_items"][0]["quantity"] == 1
    assert sent["line_items"][1]["price_data"]["unit_amount"] == 18000
    assert sent["line_items"][1]["quantity"] == 3
    assert sent["line_items"][2]["price_data"]["unit_amount"] == 3500
    assert sent["line_items"][2]["price_data"]["product_data"]["metadata"] == {
        "item_id": "act_1",
        "item_type": "activity",
    }


def test_zero_decimal_currency_handling_for_jpy() -> None:
    fake_client = FakeStripeClient()
    fake_client.v1.checkout.sessions.next_retrieve_response = {
        "id": "cs_test_jpy",
        "url": "https://checkout.stripe.com/c/pay/cs_test_jpy",
        "status": "complete",
        "payment_status": "paid",
        "amount_total": 15000,
        "currency": "jpy",
        "metadata": {"session_id": "ses_jpy", "booking_id": "bkg_jpy"},
    }
    service = StripePaymentService(env=_valid_env(), client=fake_client)
    jpy_booking = BookingRecord(
        id="bkg_jpy",
        session_id="ses_jpy",
        currency="JPY",
        items=[
            BookingItem(
                item_id="htl_jpy",
                item_type=BookingItemType.HOTEL,
                title="Ryokan Stay",
                unit_price=15000,
                quantity=1,
                currency="JPY",
            )
        ],
    )

    asyncio.run(
        service.create_checkout_session(
            "ses_jpy",
            jpy_booking,
            success_url="https://example.com/ok",
            cancel_url="https://example.com/cancel",
        )
    )
    sent = fake_client.v1.checkout.sessions.created_params[0]
    assert sent["line_items"][0]["price_data"]["currency"] == "jpy"
    assert sent["line_items"][0]["price_data"]["unit_amount"] == 15000

    status_result = asyncio.run(service.get_payment_status("cs_test_jpy"))
    assert status_result.currency == "JPY"
    assert status_result.amount == 15000.0
    assert status_result.status == PaymentStatus.SUCCEEDED


def test_create_payment_intent_and_retrieve_status() -> None:
    fake_client = FakeStripeClient()
    service = StripePaymentService(env=_valid_env(), client=fake_client)
    booking = _sample_booking()

    created = asyncio.run(service.create_payment_intent("ses_123", booking))
    assert created.provider_session_id == "pi_test_999"
    assert created.checkout_url is None
    assert created.amount == 1425.5
    assert created.status == PaymentStatus.REQUIRES_ACTION

    sent = fake_client.v1.payment_intents.created_params[0]
    assert sent["amount"] == 142550
    assert sent["currency"] == "usd"
    assert sent["automatic_payment_methods"] == {"enabled": True}

    retrieved = asyncio.run(service.get_payment_status("pi_test_999"))
    assert fake_client.v1.payment_intents.retrieved_ids == ["pi_test_999"]
    assert retrieved.status == PaymentStatus.SUCCEEDED
    assert retrieved.booking_id == "bkg_123"
    assert retrieved.amount == 1425.5


def test_get_payment_status_maps_checkout_and_intent_states() -> None:
    fake_client = FakeStripeClient()
    service = StripePaymentService(env=_valid_env(), client=fake_client)

    # Expired checkout session -> CANCELLED
    fake_client.v1.checkout.sessions.next_retrieve_response = {
        "id": "cs_test_exp",
        "status": "expired",
        "payment_status": "unpaid",
        "amount_total": 5000,
        "currency": "usd",
        "metadata": {"session_id": "ses_1", "booking_id": "bkg_1"},
    }
    expired = asyncio.run(service.get_payment_status("cs_test_exp"))
    assert expired.status == PaymentStatus.CANCELLED
    assert expired.amount == 50.0

    # PaymentIntent with card decline error -> REQUIRES_ACTION with sanitized error
    secret = _valid_env()["STRIPE_SECRET_KEY"]
    fake_client.v1.payment_intents.next_retrieve_response = {
        "id": "pi_test_err",
        "status": "requires_payment_method",
        "amount": 5000,
        "currency": "usd",
        "metadata": {"session_id": "ses_1", "booking_id": "bkg_1"},
        "last_payment_error": {"message": f"Card declined using {secret}"},
    }
    declined = asyncio.run(service.get_payment_status("pi_test_err"))
    assert declined.status == PaymentStatus.REQUIRES_ACTION
    assert declined.error is not None
    assert secret not in declined.error
    assert "[REDACTED]" in declined.error


def test_stripe_api_errors_raise_structured_error_and_never_leak_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    env = _valid_env()
    secret = env["STRIPE_SECRET_KEY"]
    fake_client = FakeStripeClient()
    fake_client.v1.checkout.sessions.create_error = stripe.AuthenticationError(
        f"Invalid API Key provided: {secret}"
    )
    service = StripePaymentService(env=env, client=fake_client)
    booking = _sample_booking()

    with caplog.at_level(logging.WARNING), pytest.raises(StripePaymentError) as exc_info:
        asyncio.run(
            service.create_checkout_session(
                "ses_123",
                booking,
                success_url="https://example.com/ok",
                cancel_url="https://example.com/cancel",
            )
        )

    err = exc_info.value
    assert err.code == "stripe_auth_error"
    assert secret not in str(err)
    assert secret not in err.to_dict()["message"]
    assert "[REDACTED]" in err.to_dict()["message"]
    for record in caplog.records:
        assert secret not in record.getMessage()

    # Rate limit and connection errors map to distinct codes
    fake_client.v1.checkout.sessions.create_error = stripe.RateLimitError("Too many requests")
    with pytest.raises(StripePaymentError) as rate_exc:
        asyncio.run(
            service.create_checkout_session(
                "ses_123",
                booking,
                success_url="https://example.com/ok",
                cancel_url="https://example.com/cancel",
            )
        )
    assert rate_exc.value.code == "stripe_rate_limit"

    fake_client.v1.checkout.sessions.retrieve_error = stripe.APIConnectionError("Network down")
    with pytest.raises(StripePaymentError) as conn_exc:
        asyncio.run(service.get_payment_status("cs_test_123"))
    assert conn_exc.value.code == "stripe_connection_error"


def test_invalid_inputs_and_incomplete_provider_responses_fail_explicitly() -> None:
    fake_client = FakeStripeClient()
    service = StripePaymentService(env=_valid_env(), client=fake_client)

    zero_booking = BookingRecord(
        id="bkg_zero",
        session_id="ses_123",
        items=[
            BookingItem(
                item_id="act_free",
                item_type=BookingItemType.ACTIVITY,
                title="Free Walking Tour",
                unit_price=0.0,
                quantity=1,
            )
        ],
    )
    with pytest.raises(StripePaymentError) as zero_exc:
        asyncio.run(
            service.create_checkout_session(
                "ses_123",
                zero_booking,
                success_url="https://example.com/ok",
                cancel_url="https://example.com/cancel",
            )
        )
    assert zero_exc.value.code == "invalid_booking"

    with pytest.raises(StripePaymentError) as url_exc:
        asyncio.run(
            service.create_checkout_session(
                "ses_123",
                _sample_booking(),
                success_url="",
                cancel_url="https://example.com/cancel",
            )
        )
    assert url_exc.value.code == "invalid_booking"

    fake_client.v1.checkout.sessions.next_create_response = {"id": "cs_test_no_url"}
    with pytest.raises(StripePaymentError) as resp_exc:
        asyncio.run(
            service.create_checkout_session(
                "ses_123",
                _sample_booking(),
                success_url="https://example.com/ok",
                cancel_url="https://example.com/cancel",
            )
        )
    assert resp_exc.value.code == "invalid_provider_response"

    with pytest.raises(StripePaymentError) as empty_id_exc:
        asyncio.run(service.get_payment_status("   "))
    assert empty_id_exc.value.code == "invalid_booking"
