import logging
from datetime import datetime, timezone
from adapters.adapty.event import AdaptyEventType
from sdk.datetimes import as_utc
from model.account.account import ProfileTier
from model.traffic.package import PackageID
from duality_config.catalog import InstalledConfig, Store
from model.payment.adapty_pseudo_product import AdaptyPseudoProduct
from model.payment.product_package import ProductPackage
from model.traffic.package_code import package_code
from ..models.events import ProcessedEvent
from ..models.requests import ProcessAdaptyEventV2Request
from ..handlers.package_handler import PackageHandler
from .base_processor import BaseEventProcessor
from ...adapty_purchase import SAME_END
from .external_stores import held_longer_or_other_level, is_custom_store
from ...lifetime_policy import (
    is_manual_lifetime_revoke,
    lifetime_grant_access_level,
)

logger = logging.getLogger(__name__)


class AccessEventProcessor(BaseEventProcessor):
    """Processes access level change events."""

    HANDLED_EVENTS = {
        AdaptyEventType.ACCESS_LEVEL_UPDATED
    }
    
    async def _process(self, request: ProcessAdaptyEventV2Request, user) -> ProcessedEvent:
        """Process access level events."""
        package_handler = self._get_package_handler(request.user_id)

        if request.event_type == AdaptyEventType.ACCESS_LEVEL_UPDATED:
            # Grant made through Adapty's server-side API: one product id for all levels
            if (
                request.store == Store.ADAPTY.value
                and request.vendor_product_id == AdaptyPseudoProduct.SERVER_SIDE
            ):
                return await self._handle_access_level_update_adapty_server_side(request, user, package_handler)

            # Check if this is a manual grant from Adapty dashboard
            product = InstalledConfig.catalog().resolve_product(
                vendor_product_id=request.vendor_product_id,
                store=request.store,
                base_plan_id=request.base_plan_id
            )

            if product and product.is_manual_grant:
                return await self._handle_access_level_update_adapty_dashboard(request, user, package_handler, ProductPackage.of(product))
            if product and is_custom_store(request.store):
                return await self._handle_external_store_purchase(request, user, package_handler, ProductPackage.of(product))
            if product and self._grants_unrecorded_subscription(request, user):
                return await self._handle_unrecorded_subscription(request, user, package_handler)
            return await self._handle_access_level_update(request, user, package_handler)

        raise ValueError(f"Unhandled access event: {request.event_type}")

    @staticmethod
    def _grants_unrecorded_subscription(request: ProcessAdaptyEventV2Request, user) -> bool:
        """
        An active App Store, Play or Stripe access level while the account is on no
        subscription: its subscription_started never reached us. Adapty does not send
        that event for a profile its Stripe integration creates at the purchase.
        """
        props = request.event.event_properties
        return (
            bool(props.is_active)
            and props.expires_at is not None
            and as_utc(props.expires_at) > datetime.now(timezone.utc)
            and user.tier.tier != ProfileTier.SUBSCRIPTION
        )

    async def _handle_unrecorded_subscription(
            self,
            request: ProcessAdaptyEventV2Request,
            user,
            package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Grant the subscription this access level is for, as subscription_started would have."""
        tier_before, tier_after = await self._activate_subscription(
            user, package_handler,
            active_until=as_utc(request.event.event_properties.expires_at),
            access_level_id=request.access_level_id,
        )
        action_desc = f"Access level '{request.access_level_id}' active with no subscription - set to {tier_after.name} tier"
        logger.warning("%s: user_id=%s, event_id=%s", action_desc, request.user_id, request.event_id)
        return await self._create_processed_event(
            request=request,
            action_taken=action_desc,
            tier_before=tier_before,
            tier_after=tier_after
        )

    async def _handle_access_level_update(
            self,
            request: ProcessAdaptyEventV2Request,
            user,
            package_handler: PackageHandler # noqa
    ) -> ProcessedEvent:
        """Handle access level update event."""

        tier_before = user.tier.tier
        before_level = user.tier.access_level_id
        access_level = request.access_level_id

        if not request.event.event_properties.is_active:
            access_level = None

        # Log the event but don't make automatic changes without more context
        action_desc = f"Access level updated to '{before_level}->{access_level}'"

        processed_event = await self._create_processed_event(
            request=request,
            action_taken=action_desc,
            tier_before=tier_before,
            tier_after=tier_before
        )
        if before_level == access_level:
            return processed_event

        # Never reached for a LIFETIME user: BaseEventProcessor.process ignores store
        # access-level events for them, so their access_level_id is not overwritten.
        user.tier.access_level_id = access_level
        # Persist only access_level_id; a full document write would clobber a tier
        # upgrade applied by a concurrent subscription_started webhook.
        await self.user_handler.persist_tier_fields(user, "access_level_id")

        return processed_event

    async def _handle_access_level_update_adapty_server_side(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """
        Handle access level update event with adapty_server_side_product.

        Behaves like the equivalent dashboard grant; the access level comes from the
        event because the product id is the same for every level.
        """
        product = InstalledConfig.catalog().get_manual_grant_by_access_level(request.access_level_id)
        if not product:
            return await self._ignore_server_side_event(
                request, user,
                f"Unknown access level '{request.access_level_id}' for "
                f"{AdaptyPseudoProduct.SERVER_SIDE} - event ignored"
            )

        # Nothing a server-side event does may take away what the user holds by
        # other means (a paid subscription or a lifetime tier). When in doubt the
        # event is ignored and logged.
        props = request.event.event_properties
        expires_at = as_utc(props.expires_at or request.subscription_expires_at)
        current_until = as_utc(user.tier.active_until)
        now = datetime.now(timezone.utc)

        if not props.is_active:
            still_paid = (
                user.tier.tier == ProfileTier.SUBSCRIPTION
                and current_until is not None
                and current_until > now + SAME_END
                and (expires_at is None or current_until > expires_at + SAME_END)
            )
            if still_paid:
                return await self._ignore_server_side_event(
                    request, user,
                    "Inactive server-side access level ignored: the user's subscription "
                    f"runs until {current_until.isoformat()}, past this access level"
                )
        elif props.is_lifetime:
            pass
        elif expires_at is None:
            # The documented API marks a grant without expires_at as is_lifetime.
            return await self._ignore_server_side_event(
                request, user,
                "Active server-side access level with neither is_lifetime nor an expiry - event ignored"
            )
        elif user.tier.is_life_time:
            return await self._ignore_server_side_event(
                request, user, "Timed server-side grant ignored: the user already has LIFETIME"
            )
        elif (
            user.tier.tier == ProfileTier.SUBSCRIPTION
            and current_until is not None
            and current_until >= expires_at
        ):
            return await self._ignore_server_side_event(
                request, user,
                "Timed server-side grant ignored: the user's subscription already runs "
                f"until {current_until.isoformat()}, not earlier than the grant"
            )

        return await self._handle_access_level_update_adapty_dashboard(
            request, user, package_handler, ProductPackage.of(product)
        )

    async def _handle_external_store_purchase(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler,
        package_id: PackageID,
    ) -> ProcessedEvent:
        """
        The access level of a custom-store purchase (Telegram Stars, a voucher, a payment method).

        Active: SUBSCRIPTION until the access level's expiry, unlimited traffic,
        unless the account already holds a subscription that runs at least as long.
        Inactive (refunded, expired, revoked in Adapty): the subscription ends now,
        but only while the tier is still this purchase's (``tier_is_this_purchase``).
        """
        props = request.event.event_properties
        if not props.is_active:
            return await self._foreign_tier(request, user) or await self.process_no_active(
                user, package_handler, request
            )
        expires_at = as_utc(props.expires_at or request.subscription_expires_at)
        current_until = as_utc(user.tier.active_until)
        if expires_at is None:
            return await self._ignore_server_side_event(
                request, user, f"Active {request.store} access level without an expiry - event ignored"
            )
        if held_longer_or_other_level(user, request, expires_at):
            return await self._ignore_server_side_event(
                request, user,
                f"{request.store} access level ignored: the user's subscription "
                f"({user.tier.access_level_id} until {current_until.isoformat()}) runs longer or is another level"
            )
        return await self.process_time_limited(user, package_handler, request, package_id)

    async def _ignore_server_side_event(
        self, request: ProcessAdaptyEventV2Request, user, warning: str
    ) -> ProcessedEvent:
        """Record a server-side event that changes nothing, with the reason."""
        logger.warning(f"{warning}: user_id={request.user_id}, event_id={request.event_id}")
        processed_event = await self._create_processed_event(
            request=request,
            action_taken=warning,
            tier_before=user.tier.tier,
            tier_after=user.tier.tier
        )
        processed_event.add_warning(warning)
        return processed_event

    async def _handle_access_level_update_adapty_dashboard(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler,
        package_id: PackageID
    ) -> ProcessedEvent:
        """Handle access level update event with an Adapty dashboard product (a catalogue product's `stores.adapty`)."""
        is_active = request.event.event_properties.is_active
        is_lifetime = request.event.event_properties.is_lifetime
        if not is_active:
            return await self.process_no_active(user, package_handler, request)
        if is_lifetime:
            return await self.process_lifetime(user, package_handler, request)
        return await self.process_time_limited(user, package_handler, request, package_id)


    async def process_no_active(
            self, user, package_handler: PackageHandler, request: ProcessAdaptyEventV2Request
    ) -> ProcessedEvent:
        # Inactive manual grant - downgrade user. This is the ONE path that may end
        # LIFETIME: an explicitly inactive manual grant is the manual revoke.
        tier_before, tier_after = await self._downgrade_user(
            user, revoke_lifetime=is_manual_lifetime_revoke(user, request.event)
        )
        if tier_before == ProfileTier.LIFETIME:
            if tier_after == ProfileTier.LIFETIME:
                return await self._ignore_for_lifetime(request, user)
            logger.warning(f"LIFETIME revoked manually: user_id={request.user_id}, event_id={request.event_id}")

        # Reset to default package
        await package_handler.reset_to_default()
        user.tier.access_level_id = None
        # _downgrade_user already persisted tier/active_until; only access_level_id
        # remains. Use a targeted $set to avoid clobbering concurrent writers.
        await self.user_handler.persist_tier_fields(user, "access_level_id")

        processed_event = await self._create_processed_event(
            request=request,
            action_taken=f"Access level deactivated - downgraded to {tier_after.name} tier",
            tier_before=tier_before,
            tier_after=tier_after,
            package_added=None,
            package_as_new=True
        )
        if tier_before == ProfileTier.LIFETIME:
            processed_event.add_warning("LIFETIME revoked by an inactive manual grant")
        return processed_event

    async def grant_lifetime(
            self, user, package_handler: PackageHandler, access_level_id: str | None
    ) -> tuple[ProfileTier, ProfileTier]:
        """
        Make the user LIFETIME with unlimited traffic. The one implementation of a
        manual lifetime grant.
        """
        tier_before, tier_after = await self._set_user_tier(
            user=user,
            tier=ProfileTier.LIFETIME,
            active_until=None,  # No expiration for lifetime
            # A user who is already LIFETIME keeps the higher access level.
            access_level_id=lifetime_grant_access_level(user, access_level_id)
        )
        # Set unlimited traffic for lifetime
        await package_handler.set_unlimited()
        return tier_before, tier_after

    async def process_lifetime(
            self, user,  package_handler: PackageHandler, request: ProcessAdaptyEventV2Request
    ) -> ProcessedEvent:
        tier_before, tier_after = await self.grant_lifetime(user, package_handler, request.access_level_id)
        return await self._create_processed_event(
            request=request,
            action_taken=f"Access level activated - set to {tier_after.name} tier with unlimited traffic",
            tier_before=tier_before,
            tier_after=tier_after,
            package_added=None,  # Unlimited is not a package
            package_as_new=True
        )

    async def process_time_limited(
            self, user, package_handler: PackageHandler, request: ProcessAdaptyEventV2Request, package_id: PackageID
    ) -> ProcessedEvent:
        # Time-limited subscription = unlimited traffic until expires_at
        expires_at = request.event.event_properties.expires_at or request.subscription_expires_at

        tier_before, tier_after = await self._set_user_tier(
            user=user,
            tier=ProfileTier.SUBSCRIPTION,
            active_until=expires_at,
            access_level_id=request.access_level_id
        )
        await package_handler.set_unlimited()
        action_desc = f"Access level activated - set to {tier_after.name} tier with unlimited traffic"
        if package_id:
            action_desc += f" (product: {package_code(package_id)})"

        return await self._create_processed_event(
            request=request,
            action_taken=action_desc,
            tier_before=tier_before,
            tier_after=tier_after,
            package_added=package_id,
            package_as_new=True
        )
