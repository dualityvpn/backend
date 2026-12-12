"""Purchases of the custom stores that reach Adapty through setTransaction (Telegram Stars, vouchers, payment methods)."""
from datetime import UTC, datetime

from adapters.adapty.event import AdaptyEventType
from model.account import UserAccount
from model.account.account import ProfileTier
from duality_config.catalog import CatalogEntry, InstalledConfig
from sdk.datetimes import as_utc

from ..models.requests import ProcessAdaptyEventV2Request
from ...adapty_purchase import RENEWAL_GRACE, SAME_END, recorded_purchase


def is_custom_store(store: str | None) -> bool:
    """A store of the sales the backend makes itself and registers in Adapty (the catalogue's custom stores)."""
    return store in InstalledConfig.catalog().custom_stores


def purchased_product(request: ProcessAdaptyEventV2Request) -> CatalogEntry | None:
    """The catalog product of the event; None when it is unknown."""
    return InstalledConfig.catalog().resolve_product(
        vendor_product_id=request.vendor_product_id,
        store=request.store,
        base_plan_id=request.base_plan_id,
    )


def purchased_access_level(request: ProcessAdaptyEventV2Request) -> str | None:
    """The event's access level; subscription, trial and purchase events carry none, so it is the product's."""
    if request.access_level_id:
        return request.access_level_id
    product = purchased_product(request)
    if product is None:
        return None
    return product.access_level


def is_data_pack_refund(user: UserAccount, request: ProcessAdaptyEventV2Request) -> bool:
    """The event refunds a data pack and the tier is the CONSUMABLE_ACTIVE one data packs write."""
    if request.event_type != AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED:
        return False
    if user.tier.tier != ProfileTier.CONSUMABLE_ACTIVE:
        return False
    product = purchased_product(request)
    if product is None:
        return False
    return product.period_months == 0


def held_longer_or_other_level(user: UserAccount, request: ProcessAdaptyEventV2Request, expires_at: datetime) -> bool:
    """
    The account holds an active SUBSCRIPTION a custom-store purchase must not overwrite: of the same
    level, one that runs at least as long; of another level, one that ranks higher.
    """
    current_until: datetime | None = as_utc(user.tier.active_until)
    if user.tier.tier != ProfileTier.SUBSCRIPTION or current_until is None:
        return False
    if not user.tier.is_premium:
        return False
    held: str | None = user.tier.access_level_id
    bought: str | None = purchased_access_level(request)
    if held == bought:
        return current_until >= as_utc(expires_at)
    # Of levels that rank the same, the bought one comes first and wins.
    return InstalledConfig.access_levels().highest([bought, held]) == held


async def tier_is_this_purchase(user: UserAccount, request: ProcessAdaptyEventV2Request) -> bool:
    """
    The account's tier is the one this custom-store purchase wrote, so its end or refund may end the tier.
    Decided from our record of the transaction; only without one from the event's own dates.
    A data pack's refund and a CONSUMABLE_ACTIVE tier: the tier data packs write.
    """
    if is_data_pack_refund(user, request):
        return True
    current_until: datetime | None = as_utc(user.tier.active_until)
    if user.tier.tier != ProfileTier.SUBSCRIPTION or current_until is None:
        return False
    level: str | None = purchased_access_level(request)
    props = request.event.event_properties
    recorded = await recorded_purchase(request.store, props.transaction_id)
    if recorded is not None and recorded.access_until is not None:
        if user.tier.access_level_id != (recorded.access_level_id or level):
            return False
        return recorded.wrote_tier_ending(current_until)
    if user.tier.access_level_id != level:
        return False
    expiries: list[datetime] = [as_utc(moment) for moment in (props.expires_at, request.subscription_expires_at)
                                if moment]
    return any(abs(current_until - expiry) <= SAME_END for expiry in expiries)


async def expires_inside_renewal_grace(user: UserAccount, request: ProcessAdaptyEventV2Request) -> bool:
    """
    The expiry of a renewing custom-store period while the tier still runs through our own renewal grace
    (the period end plus RENEWAL_GRACE, as the renewal wrote it): the tier ends by itself, or the renewal moves it.
    """
    if not is_custom_store(request.store):
        return False
    current_until: datetime | None = as_utc(user.tier.active_until)
    if user.tier.tier != ProfileTier.SUBSCRIPTION or current_until is None:
        return False
    if current_until <= datetime.now(UTC):
        return False
    recorded = await recorded_purchase(request.store, request.event.event_properties.transaction_id)
    if recorded is None or recorded.access_until is None:
        return False
    return abs(current_until - (as_utc(recorded.access_until) + RENEWAL_GRACE)) <= SAME_END
