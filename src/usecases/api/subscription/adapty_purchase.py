"""Purchases made outside the app stores go to Adapty as custom-store transactions; its webhook then writes the tier."""
import hashlib
import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from adapters.adapty.client import AdaptyClient
from adapters.adapty.models import SetTransactionResponse, SubscriptionTerms
from duality_config.catalog import CatalogEntry, InstalledConfig, Store
from sdk.datetimes import as_utc
from sdk.usecase import ApplicationError
from settings import Settings

logger = logging.getLogger(__name__)

# A renewing custom-store subscription stays active this long after its period
# ends (Adapty's grace_period_expires_at), so the tier does not lapse in the
# minutes between the end of a period and the registration of its renewal.
RENEWAL_GRACE = timedelta(hours=24)

# A tier and a purchase's period end "at the same time" within this (clock skew
# between Adapty's dates and ours).
SAME_END = timedelta(hours=1)


def purchase_ends(access_until: datetime | None) -> list[datetime]:
    """When a tier a custom-store purchase wrote ends: its period's end, or that plus a renewal's grace."""
    if access_until is None:
        return []
    until = as_utc(access_until)
    return [until, until + RENEWAL_GRACE]


def tier_ends_with(tier_until: datetime | None, access_until: datetime | None) -> bool:
    """Whether a tier ending at ``tier_until`` is the one a purchase paid until ``access_until`` wrote."""
    if tier_until is None:
        return False
    return any(abs(as_utc(tier_until) - end) <= SAME_END for end in purchase_ends(access_until))


# Adapty refuses a store_transaction_id longer than this.
MAX_TRANSACTION_ID = 50
REFUND_REASON = "refund"


def adapty_transaction_id(store_transaction_id: str) -> str:
    """The id Adapty gets: the store's own when it fits, else a stable hash of it."""
    if len(store_transaction_id) <= MAX_TRANSACTION_ID:
        return store_transaction_id
    return "h" + hashlib.sha256(store_transaction_id.encode("utf-8")).hexdigest()[:MAX_TRANSACTION_ID - 1]


def adapty_client() -> AdaptyClient:
    return AdaptyClient(secret_key=Settings.ADAPTY_SECRET_KEY, environment=Settings.ENVIRONMENT)


async def register_external_purchase(
        client: AdaptyClient,
        store: str,
        user_id: UUID,
        store_product_id: str,
        store_transaction_id: str,
        price_value: float,
        price_currency: str,
        purchased_at: datetime,
        refunded_at: datetime | None = None,
        subscription: SubscriptionTerms | None = None,
) -> SetTransactionResponse:
    """
    Register (with ``refunded_at``: refund) a purchase in Adapty, after a best-effort ensure of the Adapty profile.

    Args:
        store: The custom store's name in Adapty: a ``Store`` value, or a payment method's ``adapty_store``

    Raises:
        ApplicationError: If Adapty could not be reached or refused the transaction
    """
    profile_failed = False
    if refunded_at is None:
        try:
            await client.create_profile(user_id)
        except Exception as e:  # noqa
            profile_failed = True
            logger.warning("adapty: profile not ensured before a %s transaction (%s): user_id=%s",
                           store, type(e).__name__, user_id)
    if subscription is not None:
        subscription = replace(
            subscription, original_transaction_id=adapty_transaction_id(subscription.original_transaction_id),
        )
    try:
        return await client.set_transaction(
            customer_user_id=user_id,
            store=store,
            store_product_id=store_product_id,
            store_transaction_id=adapty_transaction_id(store_transaction_id),
            price_value=price_value,
            price_currency=price_currency,
            purchased_at=purchased_at,
            refunded_at=refunded_at,
            cancellation_reason=REFUND_REASON if refunded_at else None,
            subscription=subscription,
        )
    except ApplicationError as e:
        refused: bool = bool(e.status) and 400 <= e.status < 500
        if profile_failed and refused:
            # Most likely the missing profile, not the transaction: worth retrying.
            raise ApplicationError(status=503, message=f"Adapty profile not ensured ({e.status})",
                                   error_source="adapty")
        raise


def access_level_expiry(
        result: SetTransactionResponse, access_level_id: str | None = None, store_product_id: str | None = None,
) -> datetime | None:
    """The expiry of the access level the transaction gave, when Adapty reported it active; None otherwise."""
    now = datetime.now(UTC)
    for level in result.access_levels or []:
        if access_level_id is not None and level.access_level_id != access_level_id:
            continue
        if store_product_id is not None and level.store_product_id != store_product_id:
            continue
        if level.expires_at and as_utc(level.expires_at) > now:
            return as_utc(level.expires_at)
    return None


@dataclass(frozen=True)
class CustomStorePeriod:
    """
    One non-renewing period of a subscription given outside the app stores (a voucher redemption, a partner's
    premium trial), registered in a custom store under the product's custom store id, as a Stars charge is.
    """
    store: Store
    user_id: UUID
    product: CatalogEntry
    transaction_id: str
    starts_at: datetime
    ends_at: datetime
    price_value: float
    price_currency: str


async def register_custom_store_period(period: CustomStorePeriod) -> datetime:
    """
    Register ``period`` with Adapty; its webhook then writes the tier. The same ``transaction_id`` again registers
    the same period, not a second one.

    Returns:
        When the access ends: Adapty's end of the product's access level when it reported it active, else ``ends_at``.

    Raises:
        ApplicationError: If Adapty could not be reached or refused the transaction
    """
    store_product_id: str = period.product.custom_store_product_id
    client = adapty_client()
    try:
        result = await register_external_purchase(
            client,
            store=period.store.value,
            user_id=period.user_id,
            store_product_id=store_product_id,
            store_transaction_id=period.transaction_id,
            price_value=period.price_value,
            price_currency=period.price_currency,
            purchased_at=period.starts_at,
            subscription=SubscriptionTerms(
                original_transaction_id=period.transaction_id,
                originally_purchased_at=period.starts_at,
                expires_at=period.ends_at,
                renews=False,
            ),
        )
    finally:
        await client.close()
    return access_level_expiry(result, store_product_id=store_product_id) or period.ends_at


@dataclass(frozen=True)
class RecordedPurchase:
    """Our record of a custom-store transaction: its access level and the end of the period it paid."""
    access_level_id: str | None
    access_until: datetime | None

    def wrote_tier_ending(self, tier_until: datetime | None) -> bool:
        return tier_ends_with(tier_until, self.access_until)


async def recorded_purchase(store: str | None, transaction_id: str | None) -> RecordedPurchase | None:
    """
    The purchase behind an Adapty transaction of a custom store, from our own
    records: a Telegram Stars charge by its ``adapty_transaction_id``, a payment
    with a payment method of the catalogue (in the method's custom store) by its
    ``adapty_transaction_id``, a redeemed voucher by its ``uuid``, a premium
    trial by ``premium_trial_transaction_id``, a referrer's premium month by
    ``referrer_reward_transaction_id``.
    None when there is no such record.
    """
    if not transaction_id:
        return None
    if store == Store.TELEGRAM_STARS.value:
        from usecases.api.subscription.telegram_stars import payments
        charge = await payments.find_by_adapty_transaction(transaction_id)
        if charge is None:
            return None
        product = InstalledConfig.catalog().get_by_config_product_id(charge.product_id)
        return RecordedPurchase(product.access_level if product else None, charge.access_until)
    if store in InstalledConfig.catalog().payment_method_stores:
        return await recorded_external_payment(transaction_id)
    if store == Store.VOUCHER.value:
        from usecases.api.partner.premium_trial import given_premium_trial_of
        from usecases.api.referral.base import BaseReferralUseCase
        from usecases.api.voucher.grant import redeemed_voucher_of
        voucher = await redeemed_voucher_of(transaction_id)
        if voucher is not None:
            product_id, access_until = voucher.product_id, voucher.access_until
        elif (trial := await given_premium_trial_of(transaction_id)) is not None:
            product_id, access_until = trial.product_id, trial.access_until
        elif (reward := await BaseReferralUseCase.find_given_reward(transaction_id)) is not None:
            product_id, access_until = reward.product_id, reward.access_until
        else:
            return None
        product = InstalledConfig.catalog().get_voucher_product(product_id)
        return RecordedPurchase(product.access_level if product else None, access_until)
    return None


async def recorded_external_payment(transaction_id: str) -> RecordedPurchase | None:
    """A payment with a payment method of the catalogue that Adapty knows under ``transaction_id``; None for none."""
    from usecases.api.subscription.payment_methods.payments import find_by_adapty_transaction
    payment = await find_by_adapty_transaction(transaction_id)
    if payment is None:
        return None
    product = InstalledConfig.catalog().get_by_config_product_id(payment.product_id)
    return RecordedPurchase(product.access_level if product else None, payment.access_until)
