"""
The partner commands of the customer bot: each runs the partner use case the site's cabinet runs, for the sender's
account, and answers with the partner's text (and, to accept the Partner Terms, a button).
"""
from dataclasses import dataclass
from uuid import UUID

from duality_config.catalog import InstalledConfig

from adapters.notifications.telegram_messages import TelegramNotice, local_date, notice_text
from model.partner import PayoutState, TermsChannel
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.partner.exceptions import (BoundToAnotherCampaign, InvalidWallet, PartnerInviteNotValid,
                                             PartnerNotBound, PartnerTermsNotAccepted, PayoutNotAvailable)
from usecases.api.partner.invite import AcceptPartnerInviteUseCase
from usecases.api.partner.models import (AcceptPartnerInviteRequest, PartnerAccountRequest, PartnerOverviewResponse,
                                         PartnerTermsConsent, SetPartnerWalletRequest, SignUpPartnerRequest)
from usecases.api.partner.notices import amount_text
from usecases.api.partner.overview import PartnerOverviewUseCase
from usecases.api.partner.request_payout import RequestPartnerPayoutUseCase
from usecases.api.partner.signup import SignUpPartnerUseCase
from usecases.api.partner.wallet import SetPartnerWalletUseCase

from .models import UpdateUser
from .notices import site_url

PARTNER_COMMAND = "/partner"
WALLET_COMMAND = "/partner_wallet"
PAYOUT_COMMAND = "/partner_payout"
# The callback data of the button that accepts the Partner Terms: the prefix and the version shown.
TERMS_CALLBACK_PREFIX = "partner_terms:"
# A refusal of a partner use case, as the partner reads it. Any other failure: PARTNER_UNAVAILABLE.
REFUSALS: dict[type, TelegramNotice] = {
    PartnerInviteNotValid: TelegramNotice.PARTNER_INVITE_INVALID,
    BoundToAnotherCampaign: TelegramNotice.PARTNER_OTHER_CAMPAIGN,
    PartnerNotBound: TelegramNotice.PARTNER_NOT_BOUND,
    InvalidWallet: TelegramNotice.PARTNER_WALLET_INVALID,
}


def terms_version_of(callback_data: str | None) -> str | None:
    """The Partner Terms version a button's callback data accepts; None for the data of no such button."""
    if not callback_data or not callback_data.startswith(TERMS_CALLBACK_PREFIX):
        return None
    return callback_data.removeprefix(TERMS_CALLBACK_PREFIX) or None


@dataclass(frozen=True)
class ChatReply:
    """What the bot answers: a text, and the buttons under it when there are any."""
    text: str
    reply_markup: dict | None = None


class PartnerChat:
    """What the customer bot answers a partner command of ``sender``, whose account is ``user_id``."""

    def __init__(self, sender: UpdateUser, user_id: UUID):
        self.sender = sender
        self.user_id = user_id
        self.language_code = sender.language_code

    def text(self, notice: TelegramNotice, **params) -> str:
        return notice_text(notice, self.language_code, **{name: str(value) for name, value in params.items()})

    def refusal(self, response: BaseUseCaseResponse) -> ChatReply:
        return ChatReply(self.text(REFUSALS.get(type(response.get_error()), TelegramNotice.PARTNER_UNAVAILABLE)))

    def terms_button(self, version: str) -> dict:
        """The button under the Partner Terms that accepts ``version``."""
        return {"inline_keyboard": [[{"text": self.text(TelegramNotice.PARTNER_TERMS_BUTTON, version=version),
                                      "callback_data": f"{TERMS_CALLBACK_PREFIX}{version}"}]]}

    def terms_text(self, version: str) -> str:
        """The link to the Partner Terms ``version`` on the site, in the sender's language, and what to do."""
        return self.text(TelegramNotice.PARTNER_TERMS, version=version,
                         link=f"{site_url(self.language_code)}/partners/terms")

    async def accept_invite(self, token: str) -> ChatReply:
        """``/start partner_<token>``: the sender becomes the invite's partner."""
        response = await AcceptPartnerInviteUseCase().execute(AcceptPartnerInviteRequest(
            user_id=self.user_id, telegram_id=self.sender.id, token=token, language_code=self.language_code))
        if response.has_errors():
            return self.refusal(response)
        return ChatReply(self.text(TelegramNotice.PARTNER_BOUND, campaign=response.value.campaign_id))

    async def sign_up(self, accepted_version: str | None = None) -> ChatReply:
        """
        ``/start partner``: the sender becomes a partner with a code of his own, or is told the one he has. While he
        has not accepted the catalogue's Partner Terms, he gets their link and the button that accepts them; the
        button (``accepted_version``) signs him up with the acceptance recorded.
        """
        terms = PartnerTermsConsent(version=accepted_version, channel=TermsChannel.BOT) if accepted_version else None
        response = await SignUpPartnerUseCase().execute(SignUpPartnerRequest(
            user_id=self.user_id, username=self.sender.username, language_code=self.language_code, terms=terms))
        current = InstalledConfig.partners().terms_version
        if isinstance(response.get_error(), PartnerTermsNotAccepted) and current is not None:
            return ChatReply("\n\n".join([self.text(TelegramNotice.PARTNER_TERMS_FIRST), self.terms_text(current)]),
                             self.terms_button(current))
        if response.has_errors():
            return self.refusal(response)
        signed_up = response.value
        welcome = TelegramNotice.PARTNER_SIGNED_UP if signed_up.created else TelegramNotice.PARTNER_ALREADY
        parts = [self.text(TelegramNotice.PARTNER_TERMS_ACCEPTED, version=accepted_version)] if terms else []
        parts.append(self.text(welcome, campaign=signed_up.campaign_id))
        if signed_up.code:
            parts.append(self.text(TelegramNotice.PARTNER_SHARE, code=signed_up.code, link=signed_up.share_link))
        parts.append(self.text(TelegramNotice.PARTNER_COMMANDS))
        return ChatReply("\n\n".join(parts))

    async def overview(self) -> ChatReply:
        """
        ``/partner``: the campaign, the earnings, the payouts and what to do next; and the Partner Terms with the
        button that accepts them while the partner has not accepted the current version.
        """
        response = await PartnerOverviewUseCase().execute(PartnerAccountRequest(user_id=self.user_id))
        if response.has_errors():
            return self.refusal(response)
        overview = response.value
        if overview.terms_accepted or overview.terms_version is None:
            return ChatReply(self.overview_text(overview))
        return ChatReply("\n\n".join([self.overview_text(overview), self.terms_text(overview.terms_version)]),
                         self.terms_button(overview.terms_version))

    async def set_wallet(self, wallet: str) -> ChatReply:
        """``/partner_wallet <address>``."""
        if not wallet:
            return ChatReply(self.text(TelegramNotice.PARTNER_SET_WALLET))
        response = await SetPartnerWalletUseCase().execute(SetPartnerWalletRequest(user_id=self.user_id,
                                                                                    wallet=wallet))
        if response.has_errors():
            return self.refusal(response)
        return ChatReply(self.text(TelegramNotice.PARTNER_WALLET_SET, wallet=response.value.wallet))

    async def request_payout(self) -> ChatReply:
        """``/partner_payout``: a request of the available balance; refused, the overview says why."""
        response = await RequestPartnerPayoutUseCase().execute(PartnerAccountRequest(user_id=self.user_id))
        if isinstance(response.get_error(), PayoutNotAvailable):
            return await self.overview()
        if response.has_errors():
            return self.refusal(response)
        payout, within_days = response.value.payout, response.value.payout_within_days
        return ChatReply(self.text(TelegramNotice.PARTNER_PAYOUT_REQUESTED, amount=amount_text(payout.amount_usd),
                                   wallet=payout.wallet, days=within_days,
                                   date=local_date(payout.due_by(within_days), self.language_code)))

    def overview_text(self, overview: PartnerOverviewResponse) -> str:
        stats = overview.stats
        summary = self.text(
            TelegramNotice.PARTNER_OVERVIEW, campaign=stats.campaign_id, entered=stats.accounts_entered,
            paying=stats.paying_accounts, sales=stats.sales, refunds=stats.refunds,
            earned=amount_text(stats.share_usd), payable=amount_text(stats.payable_usd),
            paid=amount_text(overview.paid_usd), requested=amount_text(overview.requested_usd),
            available=amount_text(overview.available_usd),
            wallet=overview.wallet or self.text(TelegramNotice.PARTNER_NO_WALLET),
        )
        parts = [summary]
        if overview.code:
            parts.append(self.text(TelegramNotice.PARTNER_SHARE, code=overview.code, link=overview.share_link))
        parts.append(self.next_step(overview))
        return "\n\n".join(parts)

    def next_step(self, overview: PartnerOverviewResponse) -> str:
        """What the partner can do now, by the payout state."""
        match overview.payout_state:
            case PayoutState.REQUESTED:
                request = overview.open_request
                return self.text(TelegramNotice.PARTNER_REQUEST_OPEN, amount=amount_text(request.amount_usd),
                                 date=local_date(request.due_by(overview.payout_within_days), self.language_code))
            case PayoutState.NO_WALLET if overview.wallet_outdated:
                return self.text(TelegramNotice.PARTNER_WALLET_OUTDATED)
            case PayoutState.NO_WALLET:
                return self.text(TelegramNotice.PARTNER_SET_WALLET)
            case PayoutState.BELOW_MINIMUM:
                return self.text(TelegramNotice.PARTNER_BELOW_MINIMUM, minimum=amount_text(overview.minimum_payout_usd),
                                 delay=overview.payout_delay_days)
            case PayoutState.AVAILABLE:
                return self.text(TelegramNotice.PARTNER_CAN_REQUEST, days=overview.payout_within_days)
