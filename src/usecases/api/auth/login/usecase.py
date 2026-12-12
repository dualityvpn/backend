from typing import Self
from sdk.usecase.use_case import BaseUseCaseResponse
from model.account import UserAccount, UserSession
from usecases.storage.shortcuts import get_session_storage
from usecases.api.auth.login.response import LoginResponse
from usecases.api.auth.login.request import LoginRequest
from ..exceptions import BaseLoginException
from ..base import BaseAuthUseCase
from usecases.storage.shortcuts import get_user_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from fastapi import HTTPException, status

class LoginUseCase(BaseAuthUseCase):

    async def __execute__(
        self: Self,
        request: LoginRequest,
    ) -> BaseUseCaseResponse[LoginResponse]:

        user: UserAccount | None = await self.find_user_by_email(request.email)
        if not user or not user.is_valid_password(request.password):
            raise BaseLoginException(status=400, message="Invalid credentials")

        session: UserSession = UserSession.new(
            user_uuid=user.uuid,
            fingerprint=request.fingerprint,
            scopes=self.user_granted_scopes
        )
        await get_session_storage().create(session)

        refresh_token: str = self.create_refresh_token(session_id=session.uuid)
        access_token: str = self.create_access_token(user_id=user.uuid, scopes=session.scopes)
        return BaseUseCaseResponse(
            LoginResponse(
                access_token=access_token,
                refresh_token=refresh_token
            )
        )

