"""Use case: an account becomes a partner (site cabinet or customer bot) and gets a campaign and a code."""
from datetime import UTC, datetime
from typing import Self

from duality_config.catalog import InstalledConfig, Partners
from pymongo.errors import DuplicateKeyError

from adapters.telegram.alert import alert
from model.partner import PARTNER_CODE_MAX_USES, Partner, campaign_of_code, code_candidates
from model.traffic import PackageID
from sdk.repository.mongo.query_builder import QueryBuilder
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.referral.exceptions import PromoCodeAlreadyExists, UniqueCodeGenerationFailed
from usecases.api.referral.service import ReferralService
from usecases.storage.shortcuts import get_partner_storage

from .base import BasePartnerUseCase
from .exceptions import BoundToAnotherCampaign, PartnerAccountNotFound
from .models import SignUpPartnerRequest, SignUpPartnerResponse

PARTNER_SIGNED_UP_ALERT = "PARTNER_SIGNED_UP"


class SignUpPartnerUseCase(BasePartnerUseCase):
    """
    Makes the account a partner without an operator: a code (the Telegram username the customer bot gives, when it
    makes a free, clean one, else random symbols of the referral alphabet), the campaign
    ``<campaignPrefix><code lower case>`` of the account, and the code as a promo code of that campaign giving
    ``codeBonusPackage``. An account that is a partner already (signed up, invited, or bound to its Telegram id
    before partners were accounts) gets its campaign back and nothing is made: one campaign per account, kept by the
    unique index ``partners.partner_user_unique``. An account whose Telegram login is another account's partner
    is refused.

    When the catalogue names a Partner Terms version (``partners.termsVersion``), a new partner must accept it
    (``request.terms``) and the acceptance is recorded; a partner already who sends one has it recorded too. An
    acceptance of another version is refused (PartnerTermsNotAccepted).
    """

    async def __execute__(
            self: Self,
            request: SignUpPartnerRequest,
    ) -> BaseUseCaseResponse[SignUpPartnerResponse]:
        terms: Partners = InstalledConfig.partners()
        accepts = request.terms is not None and terms.terms_version is not None
        if request.terms is not None:
            self.require_current_terms(request.terms)
        bound = await self.find_partner_of(request.user_id)
        if bound is not None:
            if accepts:
                await self.record_terms_acceptance(request.user_id, bound.campaign_id, request.terms)
            return await self.existing(bound)
        account = await self.find_account_of(request.user_id)
        if account is None:
            raise PartnerAccountNotFound()
        telegram_id = account.telegram_id or None
        if telegram_id is not None and await self.find_partner_by_telegram(telegram_id) is not None:
            raise BoundToAnotherCampaign()
        self.require_current_terms(request.terms)
        package = PackageID(terms.code_bonus_package)
        referrals = ReferralService()
        for code in code_candidates(request.username):
            if await referrals.get_referral_code_by_code(code) is not None:
                continue
            partner = Partner(campaign_id=campaign_of_code(terms.campaign_prefix, code), user_id=request.user_id,
                              telegram_id=telegram_id, language_code=request.language_code or account.language_code,
                              bound_at=datetime.now(UTC))
            try:
                await get_partner_storage().create(partner)
            except DuplicateKeyError:
                # The account signed up at the same moment (its campaign is the answer), or the campaign is taken.
                bound = await self.find_partner_by_account(request.user_id)
                if bound is not None:
                    return await self.existing(bound)
                continue
            try:
                await referrals.create_promo_code(code=code, campaign_id=partner.campaign_id,
                                                  referred_package_id=package, max_uses=PARTNER_CODE_MAX_USES)
            except PromoCodeAlreadyExists:
                # Someone made the same code in between: the campaign goes, the next code is tried.
                await get_partner_storage().delete(spec=QueryBuilder({"campaign_id": partner.campaign_id}))
                continue
            if accepts:
                await self.record_terms_acceptance(request.user_id, partner.campaign_id, request.terms)
            await alert(self.logger, PARTNER_SIGNED_UP_ALERT, "an account signed up as a partner",
                        campaign=partner.campaign_id, code=code)
            return BaseUseCaseResponse(SignUpPartnerResponse(campaign_id=partner.campaign_id, code=code,
                                                             share_link=self.share_link_of(code), created=True))
        raise UniqueCodeGenerationFailed()

    @classmethod
    async def existing(cls, partner: Partner) -> BaseUseCaseResponse[SignUpPartnerResponse]:
        """The campaign the account is the partner of already, with its code."""
        code = await cls.campaign_code(partner.campaign_id)
        return BaseUseCaseResponse(SignUpPartnerResponse(campaign_id=partner.campaign_id, code=code,
                                                         share_link=cls.share_link_of(code), created=False))
