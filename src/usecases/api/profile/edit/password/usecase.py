from typing import Self

from sdk.usecase.use_case import BaseUseCaseResponse
from model.account import UserAccount

from adapters.notifications.message_factory import MessageFactory
from tasks.notifications.send_mail import SendEmailEvent

from .request import ChangePasswordRequest
from .response import ChangePasswordResponse

from usecases.api.profile.base import BaseProfileUseCase
from usecases.api.profile.exceptions import BasePasswordChangeException


class ChangePasswordUseCase(BaseProfileUseCase):

    async def __execute__(
        self: Self,
        request: ChangePasswordRequest,
    ) -> BaseUseCaseResponse[ChangePasswordResponse]:
        user: UserAccount | None = await self.find_user(request.token.user_id)
        if not user:
            raise BasePasswordChangeException(status=404, message="User not found")
        if request.new_password != request.confirm_password:
            raise BasePasswordChangeException(status=400, message="Passwords do not match.")
        if not user.is_valid_password(request.password):
            raise BasePasswordChangeException(status=400, message="Invalid current password")
        if user.is_valid_password(request.new_password):
            raise BasePasswordChangeException(status=400, message="Same password provided")

        user.vapid_password = UserAccount.hash_password(request.new_password)
        await self.update_user(user)

        await SendEmailEvent.raise_background(
            await MessageFactory().password_changed(user.email)
        )

        return BaseUseCaseResponse(ChangePasswordResponse())
