"""Registering a Stars charge in Adapty as one period of a subscription of the custom store telegram_stars."""
from datetime import datetime

from adapters.adapty.models import SetTransactionResponse, SubscriptionTerms
from duality_config.catalog import CatalogEntry, InstalledConfig, Store
from model.payments.telegram_stars import TelegramStarsPayment
from sdk.datetimes import as_utc
from sdk.lock import Lock
from sdk.usecase import ApplicationError
from usecases.api.subscription.adapty_purchase import RENEWAL_GRACE, adapty_client, register_external_purchase
from usecases.storage.lock import DMELock

from .payload import InvoicePayload

# Adapty's price for a Stars purchase: the product's USD price (Adapty needs an ISO currency; XTR is not one), less
# the discount of a follower's discounted invoice, so a partner's share is of what was paid.
PRICE_CURRENCY = "USD"
# How long a request outside the webhook waits for a charge's lock, seconds.
CHARGE_LOCK_WAIT = 15


def charge_lock(charge_id: str, wait: float = CHARGE_LOCK_WAIT) -> Lock:
    """One request at a time registers a charge (the webhook, a redelivery, the sweep)."""
    return DMELock.create_lock(resource=f"telegramStarsCharge:{charge_id}", timeout=60, blocking=True,
                               blocking_timeout=wait)


def registered_product(charge: TelegramStarsPayment) -> CatalogEntry:
    """
    The product a registered charge bought, even if it is no longer sold for Stars.

    Raises:
        ApplicationError: 409 when the product is gone from the catalog
    """
    product: CatalogEntry | None = InstalledConfig.catalog().get_by_config_product_id(charge.product_id)
    if not product or not product.price_usd:
        raise ApplicationError(status=409, message="The charge's product is not in the catalog")
    return product


def charge_price_usd(charge: TelegramStarsPayment, product: CatalogEntry) -> float:
    """The USD price Adapty records for the charge: the product's, less the discount its invoice was made at."""
    payload: InvoicePayload | None = InvoicePayload.parse(charge.invoice_payload)
    return payload.price_usd(product.price_usd) if payload else product.price_usd


def charge_terms(
        charge: TelegramStarsPayment,
        renews: bool,
        renew_status_changed_at: datetime | None = None,
        billing_issue_detected_at: datetime | None = None,
) -> SubscriptionTerms:
    """
    The subscription period the charge pays, as Adapty gets it.

    Adapty takes a grace period only together with a billing issue (a failed renewal):
    a renewing period without one keeps its tier through our own grace instead.
    """
    expires: datetime = as_utc(charge.access_until)
    grace_period_expires_at: datetime | None = None
    if billing_issue_detected_at is not None:
        grace_period_expires_at = expires + RENEWAL_GRACE
    return SubscriptionTerms(
        original_transaction_id=charge.original_charge_id or charge.telegram_payment_charge_id,
        originally_purchased_at=as_utc(charge.originally_purchased_at or charge.created_at),
        expires_at=expires,
        renews=renews,
        grace_period_expires_at=grace_period_expires_at,
        renew_status_changed_at=renew_status_changed_at,
        billing_issue_detected_at=billing_issue_detected_at,
    )


async def register_charge(
        charge: TelegramStarsPayment,
        product: CatalogEntry,
        terms: SubscriptionTerms | None,
        refunded_at: datetime | None = None,
) -> SetTransactionResponse:
    """
    Send the charge to Adapty (again: the same transaction id updates it), with ``refunded_at`` as a refund.

    Raises:
        ApplicationError: If Adapty could not be reached or refused the transaction
    """
    client = adapty_client()
    try:
        return await register_external_purchase(
            client,
            store=Store.TELEGRAM_STARS.value,
            user_id=charge.user_id,
            store_product_id=product.custom_store_product_id,
            store_transaction_id=charge.telegram_payment_charge_id,
            price_value=charge_price_usd(charge, product),
            price_currency=PRICE_CURRENCY,
            purchased_at=as_utc(charge.created_at),
            refunded_at=refunded_at,
            subscription=terms,
        )
    finally:
        await client.close()
