"""Use case: the account of the Telegram user who opens a partner invite becomes the campaign's partner."""
from datetime import UTC, datetime
from typing import Self

from pymongo.errors import DuplicateKeyError

from adapters.telegram.alert import alert
from model.partner import Partner, PartnerInvite, invite_token_hash
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.storage.shortcuts import get_partner_invite_storage, get_partner_storage

from .base import BasePartnerUseCase
from .exceptions import BoundToAnotherCampaign, PartnerInviteNotValid
from .models import AcceptPartnerInviteRequest, AcceptPartnerInviteResponse

PARTNER_BOUND_ALERT = "PARTNER_BOUND"


class AcceptPartnerInviteUseCase(BasePartnerUseCase):
    """
    Binds the invite's campaign to the sender's account (and its Telegram id) and uses the invite up. Refused for an
    unknown, used or expired invite, and for an account that is the partner of another campaign (the invite stays
    unused). A campaign bound to another account before moves to this one, without its wallet.
    """

    async def __execute__(
            self: Self,
            request: AcceptPartnerInviteRequest,
    ) -> BaseUseCaseResponse[AcceptPartnerInviteResponse]:
        now = datetime.now(UTC)
        invite = await get_partner_invite_storage().get_single(
            spec=QueryBuilder({"token_hash": invite_token_hash(request.token)}))
        if invite is None or invite.used_ts is not None or invite.expires_ts <= now.timestamp():
            raise PartnerInviteNotValid()
        bound = await self.find_partner_of(request.user_id)
        if bound is not None and bound.campaign_id != invite.campaign_id:
            raise BoundToAnotherCampaign()
        if await self.use_up(invite, int(now.timestamp())) is None:
            raise PartnerInviteNotValid()

        previous = await self.find_partner(invite.campaign_id)
        same_account = previous is not None and (previous.user_id == request.user_id
                                                 or previous.telegram_id == request.telegram_id)
        partner = Partner(
            campaign_id=invite.campaign_id, user_id=request.user_id, telegram_id=request.telegram_id,
            language_code=request.language_code,
            invite_id=invite.uuid, bound_at=now,
            wallet=previous.wallet if same_account else None,
            wallet_set_at=previous.wallet_set_at if same_account else None,
        )
        try:
            await get_partner_storage().update(item=partner, spec=QueryBuilder({"campaign_id": invite.campaign_id}))
        except DuplicateKeyError:
            # Another invite bound this account at the same moment.
            raise BoundToAnotherCampaign()
        await alert(self.logger, PARTNER_BOUND_ALERT, "an account was bound to a partner campaign",
                    campaign=invite.campaign_id, rebound="yes" if previous is not None else "no")
        return BaseUseCaseResponse(AcceptPartnerInviteResponse(campaign_id=invite.campaign_id))

    @classmethod
    async def use_up(cls, invite: PartnerInvite, now_ts: int) -> PartnerInvite | None:
        """Mark the invite used while it is unused and unexpired, in one write; None when it no longer was."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(invite.uuid)}))
        spec.add(QueryBuilder({"used_ts": None}))
        spec.add(QueryBuilder({"expires_ts": {"$gt": now_ts}}))
        return await get_partner_invite_storage().update_matching(spec=spec,
                                                                  custom_update_set={"$set": {"used_ts": now_ts}})
