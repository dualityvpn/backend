"""Use case: a partner accepts the current Partner Terms (site cabinet), e.g. one who signed up before they existed."""
from typing import Self

from duality_config.catalog import InstalledConfig

from sdk.usecase.use_case import BaseUseCaseResponse

from .base import BasePartnerUseCase
from .exceptions import PartnerTermsNotAccepted
from .models import AcceptPartnerTermsRequest, AcceptPartnerTermsResponse


class AcceptPartnerTermsUseCase(BasePartnerUseCase):
    """
    Records the partner's acceptance of the catalogue's current Partner Terms version (``partners.termsVersion``).
    PartnerNotBound when the account is no partner (a new partner accepts at signup), PartnerTermsNotAccepted for
    another version or when the catalogue names none. Every acceptance is a new entry.
    """

    async def __execute__(
            self: Self,
            request: AcceptPartnerTermsRequest,
    ) -> BaseUseCaseResponse[AcceptPartnerTermsResponse]:
        partner = await self.partner_of(request.user_id)
        if InstalledConfig.partners().terms_version is None:
            # Nothing to accept: no version is asked.
            raise PartnerTermsNotAccepted()
        self.require_current_terms(request.terms)
        acceptance = await self.record_terms_acceptance(request.user_id, partner.campaign_id, request.terms)
        return BaseUseCaseResponse(AcceptPartnerTermsResponse(campaign_id=acceptance.campaign_id,
                                                              terms_version=acceptance.terms_version,
                                                              accepted_at=acceptance.accepted_at))
