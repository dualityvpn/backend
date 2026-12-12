"""Use cases: the name a partner shows on his follower page, set in the cabinet and read by the page."""
from typing import Self

from model.partner import DisplayNameNotValid, normalized_display_name
from sdk.repository.mongo.query_builder import QueryBuilder
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.storage.shortcuts import get_partner_storage

from .base import BasePartnerUseCase
from .exceptions import InvalidDisplayName
from .models import (PartnerPublicRequest, PartnerPublicResponse, SetPartnerDisplayNameRequest,
                     SetPartnerDisplayNameResponse)
from .premium_trial import premium_trial_days


class SetPartnerDisplayNameUseCase(BasePartnerUseCase):
    """
    The follower page of the partner's code says "<display name> recommends Duality VPN" from now on; a blank name
    clears it, and the page names nobody. Refused for an account that is no partner and for text that is no display
    name (model/partner/display_name.py).
    """

    async def __execute__(
            self: Self,
            request: SetPartnerDisplayNameRequest,
    ) -> BaseUseCaseResponse[SetPartnerDisplayNameResponse]:
        partner = await self.partner_of(request.user_id)
        try:
            name = normalized_display_name(request.display_name)
        except DisplayNameNotValid:
            raise InvalidDisplayName()
        if name == partner.display_name:
            return BaseUseCaseResponse(SetPartnerDisplayNameResponse(campaign_id=partner.campaign_id,
                                                                     display_name=name, changed=False))
        await get_partner_storage().update_custom(spec=QueryBuilder({"campaign_id": partner.campaign_id}),
                                                  custom_update_set={"$set": {"display_name": name}})
        return BaseUseCaseResponse(SetPartnerDisplayNameResponse(campaign_id=partner.campaign_id, display_name=name,
                                                                 changed=True))


class PartnerPublicUseCase(BasePartnerUseCase):
    """
    What the follower page of a code shows of its partner: the display name, and the days of Premium a partner's
    code gives (the catalogue's, the same for every code). Every other case (text of no code's form, an unknown
    code, a code of no partner, a partner without a name) answers the same, with no name, so the answer tells
    nobody which codes exist.
    """

    async def __execute__(
            self: Self,
            request: PartnerPublicRequest,
    ) -> BaseUseCaseResponse[PartnerPublicResponse]:
        partner = await self.partner_of_code(request.code)
        return BaseUseCaseResponse(PartnerPublicResponse(display_name=partner.display_name if partner else None,
                                                         premium_trial_days=premium_trial_days()))
