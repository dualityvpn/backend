import asyncio
from uuid import UUID
from datetime import datetime, UTC
from pydantic import Field
from typing import Self
from model.account import UserAccount
from model.account.account import ProfileTier
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError
from adapters.adapty.event import EventModel, AdaptyEventType
from usecases.storage.shortcuts import get_user_storage
from adapters.telegram import get_herald
from interfaces import UserTrafficInterface
from model.traffic.package import DataPackage, PackageID
from model.traffic.catalogue import package_factory
from model.traffic.package_code import UnknownPackageCode, package_of_code
from usecases.api.referral.service import ReferralService
from model.referral import ReferralRecord
from usecases.api.subscription.lifetime_policy import LIFETIME_IGNORED


class ProcessAdaptyEventRequest(BaseUseCaseRequest):
    event: EventModel


class ProcessAdaptyEventResponse(BaseUseCaseResponseData):
    success: bool = Field(default=True)


class ProcessAdaptyEventUseCase(BaseUseCase):

    def __init__(self):
        super().__init__()
        self.user_limit_interface: UserTrafficInterface | None = None

    def init_limit_interface(self, user_id: UUID) -> UserTrafficInterface:
        if not self.user_limit_interface or self.user_limit_interface.user_id != user_id:
            self.user_limit_interface = UserTrafficInterface(user_id=user_id)
        return self.user_limit_interface

    async def __execute__(
            self: Self,
            request: ProcessAdaptyEventRequest,
    ) -> BaseUseCaseResponse[ProcessAdaptyEventResponse]:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(request.event.customer_user_id)}))
        user: UserAccount | None = await self.get_user(request.event.customer_user_id)
        if not user:
            raise ApplicationError(message="user not found")

        # LIFETIME is permanent against purchase/store events (see lifetime_policy).
        # This legacy processor cannot handle manual grants, so the manual revoke
        # only exists on the v2 endpoint: here a LIFETIME user is never changed.
        if user.tier.is_life_time:
            self.logger.warning(
                f"{LIFETIME_IGNORED}: user_id={user.uuid}, "
                f"event_id={request.event.event_properties.profile_event_id}"
            )
            return BaseUseCaseResponse(ProcessAdaptyEventResponse())

        if request.event_type in (
            AdaptyEventType.SUBSCRIPTION_STARTED,
            AdaptyEventType.SUBSCRIPTION_RENEWED,
            AdaptyEventType.ACCESS_LEVEL_UPDATED,
            AdaptyEventType.NON_SUBSCRIPTION_PURCHASE,
            AdaptyEventType.TRIAL_CONVERTED,
        ):
            await self._apply_referral_logic(request)
            
        _readable_expires_at = request.event.event_properties.subscription_expires_at.isoformat() \
            if request.event.event_properties.subscription_expires_at else None

        await get_herald().send_server_event(
            f"Adapty Event:\n"
            f"User ID: {user.uuid}\n"
            f"Event Type: {request.event.event_type}\n"
            f"Access level: {request.event.event_properties.access_level_id}\n"
            f"Vendor Product ID: {request.event.event_properties.vendor_product_id}\n"
            f"Expires At: {_readable_expires_at}\n"
        )

        self.init_limit_interface(user_id=user.uuid)

        if request.event.event_type in (
            AdaptyEventType.SUBSCRIPTION_EXPIRED,
            AdaptyEventType.TRIAL_EXPIRED,
        ):
            await self.downgrade_user(user)
            return BaseUseCaseResponse(ProcessAdaptyEventResponse())

        product_id: str | None = request.event.event_properties.vendor_product_id
        try:
            # The legacy webhook names a package by its code: the App Store id it was first sold under.
            validated_id: PackageID = package_of_code(product_id)
            requested_package: DataPackage = package_factory(validated_id)
        except UnknownPackageCode:
            raise ApplicationError(
                status=400,
                message=f"Invalid package ID: {product_id}"
            )

        product_id: str | None = request.event.event_properties.vendor_product_id
        # Data Packages
        if request.event.event_type in (
            AdaptyEventType.NON_SUBSCRIPTION_PURCHASE,
        ) and product_id:
            current_package: DataPackage = await self.user_limit_interface.current_package()
            can_extend: bool = current_package.id in (PackageID.SMALL, PackageID.MEDIUM, PackageID.DEFAULT)
            await self.user_limit_interface.add_package(requested_package, as_new=not can_extend)
            await self.set_user_tier(user=user, tier=ProfileTier.CONSUMABLE_ACTIVE)
            return BaseUseCaseResponse(ProcessAdaptyEventResponse())

        # Lifetime
        if request.event.event_properties.is_lifetime:
            await self.set_user_tier(user=user, tier=ProfileTier.LIFETIME)
            await self.user_limit_interface.set_unlimited()
            return BaseUseCaseResponse(ProcessAdaptyEventResponse())

        # Subscription
        expires_at: datetime = request.event.event_properties.subscription_expires_at
        if not expires_at:
            return BaseUseCaseResponse(ProcessAdaptyEventResponse())

        if expires_at < datetime.now(UTC):
            await self.downgrade_user(user)
            return BaseUseCaseResponse(ProcessAdaptyEventResponse())

        await self.set_user_tier(user=user, tier=ProfileTier.SUBSCRIPTION, active_until=expires_at)
        # Active subscription = unlimited traffic regardless of the purchased plan.
        await self.user_limit_interface.set_unlimited()
        return BaseUseCaseResponse(ProcessAdaptyEventResponse())

    async def _apply_referral_logic(self, request: ProcessAdaptyEventRequest) -> None:
        service = ReferralService()
        referral_record: ReferralRecord | None = await service.get_referral_record_by_referred_id(user_id=request.event.customer_user_id)

        if not referral_record:
            return

        if referral_record.referrer_package_id is None:
            referrer_reward = PackageID.RECURRENT_MEDIUM
            await service.store_deferred_reward(referrer_record=referral_record, referrer_reward=referrer_reward)

        referral_record.mark_completed()

        await service.update_refferal_record(referral_record)

    @classmethod
    async def get_user(cls, user_id: str) -> UserAccount | None:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(user_id)}))
        spec.add(QueryBuilder({"is_active": True}))
        return await get_user_storage().get_single(spec=spec)

    @classmethod
    def should_reset(cls, user: UserAccount, new_tier: ProfileTier, active_until: datetime | None) -> bool:
        if new_tier != user.tier.tier:
            return True
        return active_until and active_until != user.tier.active_until

    async def set_user_tier(
            self,
            user: UserAccount,
            tier: ProfileTier,
            active_until: datetime | None = None
    ):
        await get_herald().send_server_event(
            f"access level: upgraded from {user.tier.tier}->{tier} until: "
            f"{active_until.isoformat()}\n{user.uuid}"
        )
        user.tier.tier = tier
        user.tier.active_until = active_until

        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(user.uuid)}))
        # Send notification
        return await get_user_storage().update(item=user, spec=spec)

    async def downgrade_user(
            self,
            user: UserAccount,
            tier: ProfileTier = ProfileTier.FREE
    ):
        if user.tier.tier == ProfileTier.FREE:
            return
        await get_herald().send_server_event(
            f"access level: downgraded from {user.tier.tier}->{tier}\n{user.uuid}"
        )
        # Send notification
        user.tier.tier = ProfileTier.FREE
        user.tier.active_until = None
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(user.uuid)}))

        default_package: DataPackage = package_factory(PackageID.DEFAULT)
        await asyncio.gather(*[
            self.user_limit_interface.add_package(default_package, as_new=True),
            get_user_storage().update(item=user, spec=spec)
        ])
