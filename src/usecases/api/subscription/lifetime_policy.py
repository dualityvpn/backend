"""
The LIFETIME rule, in one place.

A LIFETIME tier is permanent: nothing that originates from a purchase or a store
subscription (started, renewed, expired, cancelled, billing issue, refund, store
access-level update, trial, data pack, expiry job) may change the user's tier,
``active_until``, ``access_level_id`` or unlimited traffic.

LIFETIME ends only through an explicit manual revoke: an INACTIVE access-level
event for a manual grant (store ``adapty``: dashboard or server-side API) of the
SAME access level the user's LIFETIME carries (``tier.access_level_id``). That
caller alone passes ``revoke_lifetime=True`` to the tier handler. An inactive
manual ``basic`` event does not end a LIFETIME ``premium``.

A manual lifetime grant never lowers a LIFETIME user's access level
(``lifetime_grant_access_level``).

Every writer asks this module:
  * event processors (Adapty v1 and v2) call ``lifetime_blocks_event`` before
    touching anything;
  * ``TierHandler`` calls ``lifetime_blocks_tier_change`` on every tier write, so a
    writer that forgot the first check still cannot leave LIFETIME.
"""
from model.account import UserAccount
from model.account.account import ProfileTier
from duality_config.catalog import InstalledConfig, Store
from model.payment.adapty_pseudo_product import AdaptyPseudoProduct
from adapters.adapty.event import AdaptyEventType, EventModel

LIFETIME_IGNORED = "ignored: user has LIFETIME"


def is_manual_grant_event(event: EventModel) -> bool:
    """
    True for an access level granted or revoked by hand: store ``adapty`` and the
    product id of the Adapty dashboard (a catalogue product's ``stores.adapty``) or of
    the server-side API (``adapty_server_side_product``).

    The store is required: the product catalog indexes the dashboard ids under
    every store, so a ``stripe`` / ``app_store`` / ``play_store`` event carrying one
    of them is an ordinary store event here, never a manual one.
    """
    props = event.event_properties
    if not props or props.store != Store.ADAPTY.value or not props.vendor_product_id:
        return False
    if props.vendor_product_id == AdaptyPseudoProduct.SERVER_SIDE:
        return True
    product = InstalledConfig.catalog().get_by_vendor_product_id(props.vendor_product_id, Store.ADAPTY.value)
    return bool(product and product.is_manual_grant)


def is_manual_lifetime_revoke(user: UserAccount, event: EventModel) -> bool:
    """
    The only event that may end LIFETIME: an explicitly inactive manual grant of the
    access level the user's LIFETIME carries. A LIFETIME stored without an access
    level cannot be matched, so no event revokes it.
    """
    if not user.tier.is_life_time:
        return False
    if event.event_type != AdaptyEventType.ACCESS_LEVEL_UPDATED or not is_manual_grant_event(event):
        return False
    props = event.event_properties
    return (
        props.is_active is False
        and bool(props.access_level_id)
        and props.access_level_id == user.tier.access_level_id
    )


def lifetime_blocks_event(user: UserAccount, event: EventModel) -> bool:
    """
    True when ``event`` must be acknowledged without changing anything because the
    user has LIFETIME. Always False for a non-LIFETIME user.

    For a LIFETIME user only two events are let through, both manual:
    the revoke of the level they hold, and an active lifetime grant.
    """
    if not user.tier.is_life_time:
        return False
    if is_manual_lifetime_revoke(user, event):
        return False
    props = event.event_properties
    is_manual_lifetime_grant = (
        event.event_type == AdaptyEventType.ACCESS_LEVEL_UPDATED
        and is_manual_grant_event(event)
        and props.is_active is True
        and props.is_lifetime is True
    )
    return not is_manual_lifetime_grant


def lifetime_grant_access_level(user: UserAccount, granted: str | None) -> str | None:
    """
    The access level a manual lifetime grant stores. For a user who is already
    LIFETIME the level is never lowered: the granted one is taken only when it
    ranks strictly higher than the one they hold.
    """
    held = user.tier.access_level_id
    if not user.tier.is_life_time or not held:
        return granted
    return InstalledConfig.access_levels().highest([held, granted])


def lifetime_blocks_tier_change(
    user: UserAccount,
    new_tier: ProfileTier,
    revoke_lifetime: bool = False,
) -> bool:
    """True when a tier write would take a user out of LIFETIME without a manual revoke."""
    return user.tier.is_life_time and new_tier != ProfileTier.LIFETIME and not revoke_lifetime
