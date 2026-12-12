from typing import Self
from datetime import datetime

from sdk.usecase.use_case import BaseUseCaseResponse
from model.account import UserSession
from usecases.api.auth.logout.response import LogoutResponse
from usecases.api.auth.logout.request import LogoutRequest
from ..exceptions import BaseLogoutException
from ..base import BaseAuthUseCase


class LogoutUseCase(BaseAuthUseCase):

    async def __execute__(
        self: Self,
        request: LogoutRequest,
    ) -> BaseUseCaseResponse[LogoutResponse]:
        session: UserSession | None = await self.find_active_session(request.token.session_id)
        if not session:
            raise BaseLogoutException(status=400, message="Invalid session")
        session.is_active = False
        session.last_active = datetime.now()
        await self.update_session(session)
        return BaseUseCaseResponse(LogoutResponse())
