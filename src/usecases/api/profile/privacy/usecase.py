from usecases.storage.shortcuts import set_user_fields
from usecases.api.auth.base import BaseAuthUseCase
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.auth.exceptions import (
    TermsOfServiceNotAcceptedException, PrivacyPolicyNotAcceptedException, BandwidthPolicyNotAcceptedException
)
from sdk.usecase import ApplicationError
from usecases.api.profile.privacy.request import AcceptTermsRequest
from usecases.api.profile.privacy.response import AcceptTermsResponse


class AcceptTermsUseCase(BaseAuthUseCase):

    async def __execute__(
        self,
        request: AcceptTermsRequest
    ) -> BaseUseCaseResponse[AcceptTermsResponse]:
        
        if not request.is_accepted_tos:
            raise TermsOfServiceNotAcceptedException()
        if not request.is_accepted_privacy_policy:
            raise PrivacyPolicyNotAcceptedException()
        if not request.is_accepted_bandwidth_policy:
            raise BandwidthPolicyNotAcceptedException()
        
        user = await self.find_user_by_uuid(uuid=request.token.user_id)
        if not user:
            raise ApplicationError(status=404, message="User not found")
        
        user.legal_info.is_accepted_tos = request.is_accepted_tos
        user.legal_info.is_accepted_privacy_policy = request.is_accepted_privacy_policy
        user.legal_info.is_accepted_bandwidth_policy = request.is_accepted_bandwidth_policy
        await set_user_fields(user.uuid, {
            "legal_info.is_accepted_tos": user.legal_info.is_accepted_tos,
            "legal_info.is_accepted_privacy_policy": user.legal_info.is_accepted_privacy_policy,
            "legal_info.is_accepted_bandwidth_policy": user.legal_info.is_accepted_bandwidth_policy,
        })

        return BaseUseCaseResponse(
            AcceptTermsResponse(
                is_accepted_tos=user.legal_info.is_accepted_tos,
                is_accepted_privacy_policy=user.legal_info.is_accepted_privacy_policy,
            )
        )
