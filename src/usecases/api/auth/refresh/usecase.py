from typing import Self
from uuid import uuid4, UUID
from datetime import datetime

from sdk.usecase.use_case import BaseUseCaseResponse
from model.account import UserSession
from usecases.api.auth.refresh.response import RefreshTokenResponse
from usecases.api.auth.refresh.request import RefreshTokenRequest
from ..exceptions import BaseRefreshTokenException
from ..base import BaseAuthUseCase


class RefreshTokenUseCase(BaseAuthUseCase):

    async def __execute__(
        self: Self,
        request: RefreshTokenRequest,
    ) -> BaseUseCaseResponse[RefreshTokenResponse]:
        session: UserSession | None = await self.find_active_session_by_uuid(request.token.session_id)

        if not session:
            raise BaseRefreshTokenException(status=401)

        session.uuid = uuid4()
        session.last_active = datetime.now()
        await self.update_session_by_old_uuid(session, request.token.session_id)

        return BaseUseCaseResponse(
            RefreshTokenResponse(
                access_token=self.create_access_token(session.user_uuid, scopes=session.scopes),
                refresh_token=self.create_refresh_token(session.uuid),
            )
        )
