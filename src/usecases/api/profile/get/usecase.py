from typing import Self
from sdk.usecase.use_case import BaseUseCaseResponse
from model.account import UserAccount
from .request import GetProfileRequest
from .response import GetProfileResponse, ProfileSubscription

from usecases.api.profile.base import BaseProfileUseCase


class GetProfileUseCase(BaseProfileUseCase):

    async def __execute__(
        self: Self,
        request: GetProfileRequest,
    ) -> BaseUseCaseResponse[GetProfileResponse]:
        user: UserAccount = await self.find_user(request.token.user_id)

        return BaseUseCaseResponse(GetProfileResponse(
            user_id=user.uuid,
            email=user.email,
            has_email=user.has_deliverable_email,
            telegram_id=user.telegram_id,
            is_verified=user.email_approved,
            type=user.type,
            status=ProfileSubscription(
                is_premium=user.tier.is_premium,
                is_lifetime=user.tier.is_life_time,
                active_until=self._shift_datetime(user.tier.active_until),
                access_level_id=user.tier.access_level_id
            ),
            legal=user.legal_info
        ))
