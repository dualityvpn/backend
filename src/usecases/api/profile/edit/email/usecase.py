from datetime import timedelta
from typing import Self

from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.web.public_url import public_host
from model.account import UserAccount
from model.account.account import is_deliverable_email, trimmed_email
from usecases.storage.shortcuts import cache_storage, set_user_fields
from sdk.usecase import ApplicationError
from adapters.notifications.message_factory import MessageFactory
from tasks.notifications.send_mail import SendEmailEvent

from .models import PendingEmailChange
from .request import ChangeEmailRequest, ConfirmEmailChangeRequest
from .response import ChangeEmailResponse, ConfirmEmailChangeResponse

from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.profile.base import BaseProfileUseCase
from usecases.api.telegram_bot.notices import ask_email_change_approval


class ChangeEmailUseCase(BaseProfileUseCase):
    """
    The new address is stored only once the change is approved from the link sent
    to the current address, or through the bot for an account with a placeholder address.
    """

    CONFIRMATION_TTL: timedelta = timedelta(hours=24)

    async def __execute__(
        self: Self,
        request: ChangeEmailRequest,
    ) -> BaseUseCaseResponse[ChangeEmailResponse]:
        user: UserAccount | None = await self.find_user(request.token.user_id)
        if not user:
            raise ApplicationError(status=404, message="User not found")
        if not user.has_deliverable_email and not user.telegram_id:
            raise ApplicationError(status=400, message="The account has no email or Telegram to approve the change")
        if not is_deliverable_email(request.email):
            # Reserved for the placeholder addresses of Telegram accounts.
            raise ApplicationError(status=400, message="Invalid email address")
        if request.email == trimmed_email(user.email):
            raise ApplicationError(status=400, message="Same email provided")
        if await BaseAuthUseCase.find_user_by_email(request.email):
            raise ApplicationError(status=409, message="Another active account uses this email")

        change = PendingEmailChange(user_id=user.uuid, current_email=user.email, email=request.email)
        confirmation_token: str = await change.replace_pending(cache_storage(), self.CONFIRMATION_TTL)
        link: str = f"https://{public_host()}/email/confirm/{confirmation_token}"
        await self.ask_approval(user, request.email, link)

        return BaseUseCaseResponse(ChangeEmailResponse(pending=True))

    @classmethod
    async def ask_approval(cls, user: UserAccount, new_address: str, link: str) -> None:
        if user.has_deliverable_email:
            await SendEmailEvent.raise_background(
                await MessageFactory().email_change_approve(user.email, new_address, approval_link=link)
            )
            return
        # A placeholder address has no mailbox: the account's Telegram identity approves the change.
        await ask_email_change_approval(user, new_address, approval_link=link)


class ConfirmEmailChangeUseCase(BaseProfileUseCase):

    async def __execute__(
        self: Self,
        request: ConfirmEmailChangeRequest,
    ) -> BaseUseCaseResponse[ConfirmEmailChangeResponse]:
        change: PendingEmailChange | None = await PendingEmailChange.take(cache_storage(), request.confirmation_token)
        if not change:
            raise ApplicationError(status=400, message="Invalid or expired confirmation link")

        user: UserAccount | None = await self.find_user(change.user_id)
        if not user:
            raise ApplicationError(status=404, message="User not found")
        if user.email != change.current_email:
            raise ApplicationError(status=400, message="Invalid or expired confirmation link")
        if await BaseAuthUseCase.find_user_by_email(change.email):
            raise ApplicationError(status=409, message="Another active account uses this email")

        await set_user_fields(user.uuid, {"email": change.email})

        await SendEmailEvent.raise_background(
            await MessageFactory().email_changed(change.email)
        )

        return BaseUseCaseResponse(ConfirmEmailChangeResponse())
