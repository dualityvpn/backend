"""Operator use case: a one-time link of the customer bot that binds a partner campaign to whoever opens it."""
import secrets
from datetime import UTC, datetime
from typing import Self

from duality_config.catalog import InstalledConfig

from model.partner import INVITE_LIFETIME, INVITE_START_PREFIX, PartnerInvite, invite_token_hash
from sdk.usecase.use_case import BaseUseCaseResponse
from settings import Settings
from usecases.api.partner.base import BasePartnerUseCase
from usecases.api.partner.exceptions import BotUsernameMissing, NotAPartnerCampaign
from usecases.api.partner.models import CreatePartnerInviteRequest, CreatePartnerInviteResponse
from usecases.storage.shortcuts import get_partner_invite_storage

# Bytes of randomness of an invite token: 32 characters of base64url, within the 64 of a /start parameter.
INVITE_TOKEN_BYTES = 24


class CreatePartnerInviteUseCase(BasePartnerUseCase):
    """
    Makes an invite of a partner campaign: a random token, of which only the hash is stored, in the customer bot's
    deep link ``https://t.me/<bot>?start=partner_<token>``. It binds once, within INVITE_LIFETIME. Refused for a
    campaign without the partners' prefix and while TELEGRAM_CUSTOMER_BOT_USERNAME is not set.
    """

    async def __execute__(
            self: Self,
            request: CreatePartnerInviteRequest,
    ) -> BaseUseCaseResponse[CreatePartnerInviteResponse]:
        if not InstalledConfig.partners().is_partner(request.campaign_id):
            raise NotAPartnerCampaign()
        bot_username = str(Settings.TELEGRAM_CUSTOMER_BOT_USERNAME or "").lstrip("@")
        if not bot_username:
            raise BotUsernameMissing()
        token = secrets.token_urlsafe(INVITE_TOKEN_BYTES)
        expires_at = datetime.now(UTC) + INVITE_LIFETIME
        invite = PartnerInvite(campaign_id=request.campaign_id, token_hash=invite_token_hash(token),
                               created_by=request.operator, expires_ts=int(expires_at.timestamp()))
        await get_partner_invite_storage().create(invite)
        self.logger.info(f"Partner invite {invite.uuid} of {invite.campaign_id} made")
        return BaseUseCaseResponse(CreatePartnerInviteResponse(
            campaign_id=request.campaign_id, link=f"https://t.me/{bot_username}?start={INVITE_START_PREFIX}{token}",
            expires_at=expires_at,
        ))
