import asyncio
from typing import Self
from uuid import UUID
from adapters.notifications.email_adapter import EmailMessage
from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from model.account import UserSession, UserAccount

from adapters.notifications.message_factory import MessageFactory
from tasks.notifications.send_mail import SendEmailEvent

from .request import DeactivateAccountRequest
from .response import DeactivateAccountResponse

from usecases.api.profile.base import BaseProfileUseCase
from usecases.storage.shortcuts import get_session_storage

from usecases.api.admin.users.ban import BanUserRequest, BanUserResponse, BanUserUseCase, BanReason


class DeactivateAccountUseCase(BaseProfileUseCase):

    async def __execute__(
        self: Self,
        request: DeactivateAccountRequest,
    ) -> BaseUseCaseResponse[DeactivateAccountResponse]:
        user: UserAccount | None = await self.find_user(request.token.user_id)
        if not user:
            return BaseUseCaseResponse(DeactivateAccountResponse())
        sessions: list[UserSession] = await self.find_sessions(user.uuid)
        for session in sessions:
            session.is_active = False

        email: EmailMessage = await MessageFactory().account_deactivated(user.email)
        # NB: the user document (is_active=False, firebase_uid=None) is persisted by
        # BanUserUseCase under the per-user lock. Do NOT write the user doc here too -
        # concurrent full-document replaces caused a lost update (the account stayed
        # is_active=True). BanUserUseCase is the single writer of the user document.
        await asyncio.gather(*[
            SendEmailEvent.raise_background(email),
            *[self.update_session(s) for s in sessions],
            BanUserUseCase().execute(BanUserRequest(user_id=user.uuid, reason=BanReason.DEACTIVATION))
        ])
        if user.telegram_id:
            # A deleted account is not charged for Telegram Stars renewals any more.
            from usecases.api.subscription.telegram_stars.renewal import stop_renewals_of
            await stop_renewals_of(user.uuid, user.telegram_id, reason="account_deleted")

        return BaseUseCaseResponse(DeactivateAccountResponse())

    @classmethod
    async def find_sessions(cls, user_uuid: UUID) -> list[UserSession]:
        q = AndQueryUnit()
        q.add(QueryBuilder({"user_uuid": str(user_uuid)}))
        q.add(QueryBuilder({"is_active": True}))
        return await get_session_storage().list(spec=q)
