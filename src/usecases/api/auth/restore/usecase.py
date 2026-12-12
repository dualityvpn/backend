import asyncio
import secrets
from datetime import timedelta
from typing import Self

from model.account import UserAccount
from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.web.public_url import public_host
from tasks.notifications.send_push import SendPushEvent
from adapters.notifications.apple_adapter import PushNotification
from usecases.api.auth.restore.models import PendingPasswordReset
from usecases.api.auth.restore.request import ConfirmPasswordResetRequest, RestorePasswordRequest
from usecases.api.auth.restore.response import ConfirmPasswordResetResponse, RestorePasswordResponse
from usecases.storage.shortcuts import cache_storage, set_user_fields
from usecases.api.profile.base import BaseProfileUseCase
from usecases.api.auth.base import BaseAuthUseCase
from adapters.notifications.message_factory import MessageFactory
from tasks.notifications.send_mail import SendEmailEvent


class RestorePasswordUseCase(BaseProfileUseCase, BaseAuthUseCase):
    """
    The password stays as it is until the reset is confirmed from the link sent to the
    account's email: knowing an address is not enough to change its account's password.
    """

    CONFIRMATION_TTL: timedelta = timedelta(minutes=30)
    THROTTLE: timedelta = timedelta(minutes=15)

    async def __execute__(
        self: Self,
        request: RestorePasswordRequest,
    ) -> BaseUseCaseResponse[RestorePasswordResponse]:
        user: UserAccount | None = await self.find_user_by_email(request.email)
        if not user or not user.has_deliverable_email:
            # A Telegram account's placeholder address has no mailbox and no password to restore.
            return BaseUseCaseResponse()

        if await self.throttle(user):
            return BaseUseCaseResponse()

        reset = PendingPasswordReset(user_id=user.uuid, email=user.email)
        confirmation_token: str = await reset.replace_pending(cache_storage(), self.CONFIRMATION_TTL)
        link: str = f"https://{public_host()}/password/confirm/{confirmation_token}"

        await self.notify(user)
        await SendEmailEvent.raise_background(
            await MessageFactory().password_reset_approve(user.email, approval_link=link)
        )
        return BaseUseCaseResponse()

    @classmethod
    async def throttle(cls, user: UserAccount) -> bool:
        _cache_key: str = f"passwordReset::{user.email}"

        cache = cache_storage()
        if await cache.get(_cache_key):
            return True
        await cache.set(_cache_key, value=1, ex=cls.THROTTLE)
        return False

    @classmethod
    async def notify(cls, user: UserAccount) -> None:
        notifications: list[PushNotification] = [PushNotification(
            title="Security alert!",
            message="Password restore requested, please check your email.",
            device_id=device.device_id,
            account=user.uuid,
        ) for device in user.devices]
        await asyncio.gather(*[SendPushEvent.raise_background(n) for n in notifications])


class ConfirmPasswordResetUseCase(BaseProfileUseCase):
    """The link from the email was used: the account gets a new password, sent to the same address."""

    NEW_PASSWORD_LEN: int = 10

    async def __execute__(
        self: Self,
        request: ConfirmPasswordResetRequest,
    ) -> BaseUseCaseResponse[ConfirmPasswordResetResponse]:
        reset: PendingPasswordReset | None = await PendingPasswordReset.take(
            cache_storage(), request.confirmation_token,
        )
        if not reset:
            raise ApplicationError(status=400, message="Invalid or expired confirmation link")

        user: UserAccount | None = await self.find_user(reset.user_id)
        if not user:
            raise ApplicationError(status=404, message="User not found")
        if user.email != reset.email:
            # The address changed after the link was sent: its mailbox no longer speaks for the account.
            raise ApplicationError(status=400, message="Invalid or expired confirmation link")

        plain_password: str = secrets.token_urlsafe(self.NEW_PASSWORD_LEN)
        user.vapid_password = UserAccount.hash_password(plain_password)
        await set_user_fields(user.uuid, {"vapid_password": user.serialize()["vapid_password"]})

        await SendEmailEvent.raise_background(await MessageFactory().password_reset(
            address=user.email,
            username=user.email.split("@")[0],
            password=plain_password,
        ))
        return BaseUseCaseResponse(ConfirmPasswordResetResponse())
