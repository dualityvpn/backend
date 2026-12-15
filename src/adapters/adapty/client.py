"""Adapty Server API client."""
import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import httpx

from sdk.usecase import ApplicationError
from .models import (
    AdaptyProfile,
    SetTransactionRequest,
    SubscriptionTerms,
    SetTransactionResponse,
    TransactionPrice,
    UpdateProfileRequest,
)


class AdaptyClient:
    """Adapty Server API client.

    Documentation: https://adapty.io/docs/getting-started-with-server-side-api
    """

    BASE_URL = "https://api.adapty.io/api/v2/server-side-api"
    DEFAULT_TIMEOUT = 30.0
    # Profile creation runs next to sign-up: it must give up quickly.
    PROFILE_TIMEOUT = 5.0
    PROFILE_PLATFORM = "web"
    TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

    def __init__(self, secret_key: str, environment: str = "production"):
        """
        Initialize Adapty client.

        Args:
            secret_key: Adapty Server API secret key (e.g., secret_live_...)
            environment: Environment name for determining Production/Sandbox
        """
        self.secret_key = secret_key
        self.environment = "Sandbox" if environment.lower() in ("staging", "development", "sandbox") else "Production"
        self.logger = logging.getLogger(__name__)
        self._http_client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=self.DEFAULT_TIMEOUT)
        return self._http_client

    async def close(self) -> None:
        """Close HTTP client."""
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()
            self._http_client = None

    def _build_headers(
        self,
        customer_user_id: str | None = None,
        platform: str | None = None,
    ) -> dict[str, str]:
        """Build HTTP headers for API request."""
        headers = {
            "Authorization": f"Api-Key {self.secret_key}",
            "Content-Type": "application/json",
        }
        if customer_user_id:
            headers["adapty-customer-user-id"] = customer_user_id
        if platform:
            headers["adapty-platform"] = platform
        return headers

    async def _make_request(
        self,
        method: str,
        endpoint: str,
        payload: dict[str, Any] | None = None,
        customer_user_id: str | None = None,
        platform: str | None = None,
        timeout: float | None = None,
        log_errors: bool = True,
    ) -> dict[str, Any]:
        """
        Make authenticated request to Adapty API.

        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint path (e.g., "/purchase/set/transaction/")
            payload: Request body as dict
            customer_user_id: Optional user ID for adapty-customer-user-id header
            platform: Optional value for the adapty-platform header
            timeout: Optional per-request timeout in seconds (client default otherwise)
            log_errors: False when the caller reports a failure itself (once), or
                expects one (a 404 for an account without a profile)

        Returns:
            Parsed JSON response

        Raises:
            ApplicationError: If the API request fails, or (status 502) if the
                response is not JSON
        """
        error_level = logging.ERROR if log_errors else logging.DEBUG
        url = f"{self.BASE_URL}{endpoint}"
        headers = self._build_headers(customer_user_id, platform)
        request_kwargs: dict[str, Any] = {}
        if timeout is not None:
            request_kwargs["timeout"] = timeout

        self.logger.info(f"Adapty API request: {method} {endpoint}")

        client = await self._get_client()

        try:
            response = await client.request(
                method=method,
                url=url,
                headers=headers,
                json=payload,
                **request_kwargs,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            self.logger.log(
                error_level,
                f"Adapty API error: status={e.response.status_code}, "
                f"response={e.response.text}"
            )
            raise ApplicationError(
                status=e.response.status_code,
                message=f"Adapty API error: {e.response.text}",
                error_source="adapty",
            )
        except httpx.RequestError as e:
            self.logger.log(error_level, f"Adapty request failed: {e}")
            raise ApplicationError(
                status=503,
                message=f"Adapty service unavailable: {str(e)}",
                error_source="adapty",
            )

        try:
            return response.json()
        except ValueError:
            self.logger.log(error_level, f"Adapty API returned a non-JSON body: status={response.status_code}")
            raise ApplicationError(
                status=502,
                message="Adapty API returned a malformed response",
                error_source="adapty",
            )

    @classmethod
    def _fmt(cls, moment: datetime | None) -> str | None:
        return moment.strftime(cls.TIMESTAMP_FORMAT) if moment else None

    @classmethod
    def _subscription_fields(cls, subscription: SubscriptionTerms | None) -> dict:
        """The setTransaction fields of one subscription period; none for a one-time purchase."""
        if subscription is None:
            return {}
        # Adapty refuses a grace period without a billing issue (grace_period_billing_error).
        grace_period_expires_at: datetime | None = None
        if subscription.billing_issue_detected_at is not None:
            grace_period_expires_at = subscription.grace_period_expires_at
        return dict(
            purchase_type="subscription",
            originally_purchased_at=cls._fmt(subscription.originally_purchased_at),
            expires_at=cls._fmt(subscription.expires_at),
            renew_status=subscription.renews,
            renew_status_changed_at=cls._fmt(subscription.renew_status_changed_at),
            billing_issue_detected_at=cls._fmt(subscription.billing_issue_detected_at),
            grace_period_expires_at=cls._fmt(grace_period_expires_at),
        )

    async def set_transaction(
        self,
        customer_user_id: UUID | str,
        store: str,
        store_product_id: str,
        store_transaction_id: str,
        price_value: float,
        price_currency: str,
        purchased_at: datetime | None = None,
        price_country: str = "US",
        refunded_at: datetime | None = None,
        cancellation_reason: str | None = None,
        subscription: SubscriptionTerms | None = None,
    ) -> SetTransactionResponse:
        """
        Register a purchase made in a custom store (Telegram Stars, a voucher, a payment method);
        the same ``store_transaction_id`` again updates it, with ``refunded_at`` as a refund.

        Args:
            customer_user_id: User UUID in our system
            store: Adapty store id of the custom store
            store_product_id: Product ID in that store (a catalogue product's id there, e.g. "example.premium.year")
            store_transaction_id: The store's id of the payment (at most 50 characters)
            price_value: Transaction amount
            price_currency: ISO currency code (e.g. "USD")
            purchased_at: When the purchase was made (defaults to now)
            price_country: Country code for price (defaults to "US")
            refunded_at: When the purchase was refunded, for a refund
            cancellation_reason: Adapty's reason code, for a refund (e.g. "refund")
            subscription: One period of a subscription on these terms; a one-time purchase without it

        Returns:
            SetTransactionResponse with profile and access level data

        Raises:
            ApplicationError: If the API request fails
        """
        original_transaction_id: str = store_transaction_id
        if subscription is not None:
            original_transaction_id = subscription.original_transaction_id
        request = SetTransactionRequest(
            store=store,
            environment=self.environment,
            store_product_id=store_product_id,
            store_transaction_id=store_transaction_id,
            store_original_transaction_id=original_transaction_id,
            **self._subscription_fields(subscription),
            price=TransactionPrice(country=price_country, currency=price_currency.upper(), value=float(price_value)),
            purchased_at=self._fmt(purchased_at or datetime.now(timezone.utc)),
            refunded_at=self._fmt(refunded_at),
            cancellation_reason=cancellation_reason,
        )
        self.logger.info(
            f"Calling Adapty setTransaction: store={store}, user={customer_user_id}, "
            f"product={store_product_id}, transaction={store_transaction_id}, refund={refunded_at is not None}"
        )
        result = await self._make_request(
            method="POST",
            endpoint="/purchase/set/transaction/",
            payload=request.model_dump(exclude_none=True),
            customer_user_id=str(customer_user_id),
        )
        response = SetTransactionResponse(**result.get("data", {}))
        self.logger.info(f"Adapty setTransaction success: profile_id={response.profile_id}")
        return response

    async def create_profile(self, customer_user_id: UUID | str) -> None:
        """
        Make sure an Adapty profile exists for one of our accounts: one idempotent
        POST /profile/. Any 2xx is success; nothing else is.

        Verified live: for a new id Adapty creates the profile with that
        customer_user_id; for an existing profile it answers 200 with the profile
        unchanged, so "already exists" needs no special case and the call cannot
        tell "created" from "was there".

        The body follows https://adapty.io/docs/api-adapty/operations/createProfile,
        which requires `installation_meta` with `device_id` in it. A server-created
        profile has no device: the account uuid is sent as the device id.

        Failures are not logged here: the caller reports them.

        Args:
            customer_user_id: Account UUID in our system

        Raises:
            ApplicationError: If the request fails (4xx, 5xx, timeout, non-JSON body)
        """
        await self._make_request(
            method="POST",
            endpoint="/profile/",
            payload={"installation_meta": {"device_id": str(customer_user_id)}},
            customer_user_id=str(customer_user_id),
            platform=self.PROFILE_PLATFORM,
            timeout=self.PROFILE_TIMEOUT,
            log_errors=False,
        )
        self.logger.info(f"Adapty profile ensured: user={customer_user_id}")

    async def update_profile(self, customer_user_id: UUID | str, request: UpdateProfileRequest) -> bool:
        """
        Write custom attributes of an account's profile: one PATCH /profile/
        (https://adapty.io/docs/api-adapty/operations/updateProfile). Idempotent: an
        attribute takes the value sent, and null removes it.

        Failures are not logged here: the caller reports them.

        Args:
            customer_user_id: Account UUID in our system
            request: The attributes to write

        Returns:
            True when written, False when Adapty has no profile of the account (404)

        Raises:
            ApplicationError: If the request fails otherwise (401/403, 5xx, timeout, non-JSON body)
        """
        try:
            await self._make_request(
                method="PATCH",
                endpoint="/profile/",
                payload=request.model_dump(mode="json"),
                customer_user_id=str(customer_user_id),
                log_errors=False,
            )
        except ApplicationError as e:
            if e.status == 404:
                return False
            raise
        self.logger.info(f"Adapty profile attributes written: user={customer_user_id}")
        return True

    async def find_profile(self, customer_user_id: UUID | str) -> dict[str, Any] | None:
        """
        Read an account's Adapty profile (GET /profile/, server-side API v2; this
        call has been verified live).

        An account that never opened the mobile app and never bought anything has
        no profile: that is an answer, not a failure.

        Failures are not logged here: the caller reports them.

        Returns:
            The profile object (the response's `data`), None if Adapty has no
            profile for the account (404)

        Raises:
            ApplicationError: If the request fails (401/403, 5xx, timeout), or with
                status 502 if the response is not a profile object
        """
        try:
            result = await self._make_request(
                method="GET",
                endpoint="/profile/",
                customer_user_id=str(customer_user_id),
                platform=self.PROFILE_PLATFORM,
                timeout=self.PROFILE_TIMEOUT,
                log_errors=False,
            )
        except ApplicationError as e:
            if e.status == 404:
                return None
            raise
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict):
            raise ApplicationError(
                status=502,
                message="Adapty API returned a malformed profile",
                error_source="adapty",
            )
        return data

    async def profile(self, customer_user_id: UUID | str) -> AdaptyProfile | None:
        """
        An account's Adapty profile, typed (``find_profile``).

        Returns:
            The profile, None if Adapty has no profile for the account

        Raises:
            ApplicationError: as ``find_profile``
        """
        data = await self.find_profile(customer_user_id)
        return None if data is None else AdaptyProfile.model_validate(data)
