from typing import Self

from sdk.security.telegram import TelegramInitData, TelegramInitDataError, read_init_data
from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCaseResponse
from settings import Settings

from .base import BaseTelegramAuthUseCase
from .request import EnsureTelegramAccountRequest, TelegramLoginRequest
from .response import EnsureTelegramAccountResponse, TelegramLoginResponse


class TelegramLoginUseCase(BaseTelegramAuthUseCase):
    """Login with Telegram: Mini App ``initData`` in, the normal token pair out."""

    DEFAULT_FINGERPRINT = "telegram_mini_app"

    async def __execute__(
        self: Self,
        request: TelegramLoginRequest,
    ) -> BaseUseCaseResponse[TelegramLoginResponse]:
        init_data: TelegramInitData = self.verify_init_data(request.init_data)
        user, created = await self.find_or_create_account(
            telegram_id=init_data.user.id,
            language_code=init_data.user.language_code,
            acceptance=request,
            # Only from the signed initData: a field of the request body could be made up.
            signup_source=init_data.start_param,
        )
        session = await self.create_session(
            user=user,
            fingerprint=request.fingerprint or self.DEFAULT_FINGERPRINT,
            scopes=self.user_granted_scopes,
        )
        return BaseUseCaseResponse(TelegramLoginResponse(
            user_id=user.uuid,
            is_new_account=created,
            legal=user.legal_info,
            access_token=self.create_access_token(user.uuid, session.scopes),
            refresh_token=self.create_refresh_token(session.uuid),
        ))

    def verify_init_data(self, init_data: str) -> TelegramInitData:
        if not Settings.TELEGRAM_CUSTOMER_BOT_TOKEN:
            raise ApplicationError(status=503, message="Login with Telegram is not configured")
        try:
            return read_init_data(
                init_data=init_data,
                bot_token=Settings.TELEGRAM_CUSTOMER_BOT_TOKEN,
                max_age_seconds=Settings.TELEGRAM_INIT_DATA_MAX_AGE,
            )
        except TelegramInitDataError as error:
            # The reason goes to the log only: the client learns nothing about why.
            self.logger.info("telegram login refused: %s", error)
            raise ApplicationError(status=403, message="Invalid Telegram init data")


class EnsureTelegramAccountUseCase(BaseTelegramAuthUseCase):
    """
    Makes sure a Telegram user has an account, without a Mini App session: used
    by the bot's webhook for the sender of an update, whose id comes from
    Telegram itself (the webhook is authenticated by Telegram's secret token).
    """

    async def __execute__(
        self: Self,
        request: EnsureTelegramAccountRequest,
    ) -> BaseUseCaseResponse[EnsureTelegramAccountResponse]:
        user, created = await self.find_or_create_account(
            telegram_id=request.telegram_id,
            language_code=request.language_code,
            acceptance=request,
            signup_source=request.signup_source,
        )
        return BaseUseCaseResponse(EnsureTelegramAccountResponse(
            user_id=user.uuid,
            is_new_account=created,
            legal=user.legal_info,
            signup_source=user.signup_source,
        ))
