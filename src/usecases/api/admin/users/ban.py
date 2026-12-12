from pydantic import Field
from typing import Self
from uuid import UUID
from sdk.lock import Lock
from usecases.storage.lock import DMELock
from model.account.account import UserAccount
from usecases.storage.shortcuts import get_user_storage, get_vpn_access_storage, set_user_fields
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError
from tasks.notifications.send_mail import SendEmailEvent
from adapters.notifications.message_factory import MessageFactory
from enum import Enum


class BanReason(Enum):
    DEACTIVATION = 0
    ADMIN_BAN = 1
    TRAFFIC_LIMIT = 2


class BanUserRequest(BaseUseCaseRequest):
    user_id: UUID
    reason: BanReason
    send_mail: bool = Field(default=True)


class BanUserResponse(BaseUseCaseResponseData):
    success: bool


class BanUserUseCase(BaseUseCase):

    async def __execute__(
            self: Self,
            request: BanUserRequest,
    ) -> BaseUseCaseResponse[BanUserResponse]:

        lock: Lock = DMELock.create_lock(
            resource=str(f"{request.user_id}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )
        async with lock as _lock:
            spec = AndQueryUnit()
            # note: you can ban inactive (is_active: False) user, to clean up his server accesses
            spec.add(QueryBuilder({"uuid": str(request.user_id)}))
            user: UserAccount | None = await get_user_storage().get_single(spec=spec)
            if not user:
                raise ApplicationError(status=404, message="User not found")
            if user.is_suspended:
                raise ApplicationError(status=400, message="User already suspended")
            changes: dict = self.apply_ban(user, request.reason)
            # Imported here: the interfaces package imports this module.
            from interfaces.vpn.access_revocation import UserAccessRevocation
            await UserAccessRevocation(user.uuid).revoke(forget_failed=True)

            await self.mark_access_inactive(user_id=user.uuid)
            if changes:
                await set_user_fields(user.uuid, changes)

            if not request.send_mail:
                return BaseUseCaseResponse(BanUserResponse(success=True))

            if request.reason == BanReason.ADMIN_BAN:
                await SendEmailEvent.raise_background(await MessageFactory().user_suspended(user.email))

            self.logger.info(
                f"user suspended: {request.reason.name}",
                extra={"user_id": str(request.user_id)}
            )

            return BaseUseCaseResponse(BanUserResponse(success=True))

    @classmethod
    def apply_ban(cls, user: UserAccount, reason: BanReason) -> dict:
        """Set on ``user`` the fields a ban for ``reason`` changes, and return them for the write."""
        if reason == BanReason.ADMIN_BAN:
            user.is_suspended = True
            return {"is_suspended": True}
        if reason == BanReason.DEACTIVATION:
            # telegram_id stays: only active accounts are looked up, so the user can register again.
            user.is_active = False
            user.firebase_uid = None
            user.subscription_token = None
            return {"is_active": False, "firebase_uid": None, "subscription_token": None}
        return {}

    @classmethod
    async def mark_access_inactive(cls, user_id: UUID):
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"user_id": str(user_id)}))
        spec.add(QueryBuilder({"is_active": True}))
        await get_vpn_access_storage().update_custom(spec=spec, custom_update_set={
            "$set": {"is_active": False}
        })
