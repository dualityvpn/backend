"""The partner commands of the customer bot: what a partner sends and what the bot answers."""
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from duality_config.catalog import InstalledConfig

from adapters.notifications.telegram_messages import TelegramNotice, local_date, notice_text
from model.partner import (INVITE_START_PREFIX, Partner, PartnerLink, PartnerLinkEntry, PartnerSale, PayoutStatus,
                           TermsChannel)
from model.referral import CodeType, ReferralCode
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from tests.partner.partners import (BROKEN_WALLET, CAMPAIGN, TRC20_WALLET, WALLET, a_sale, partner_database,
                                   partner_terms, stored_acceptances, stored_partners, stored_payouts)
from tests.telegram.bot_fakes import bot_environment, callback_update, handle, message_update, said
from tests.telegram.telegram_fakes import TELEGRAM_ID
from usecases.api.admin.partners.invite import CreatePartnerInviteUseCase
from usecases.api.partner import invite as invite_module
from usecases.api.partner import request_payout as request_module
from usecases.api.partner import signup as signup_module
from usecases.api.partner import wallet as wallet_module
from usecases.api.partner.models import CreatePartnerInviteRequest

PAST = datetime(2026, 3, 10, tzinfo=UTC)
SITE = "https://example.com"
TERMS_LINK = f"{SITE}/en/partners/terms"


@pytest.fixture
def partner_bot():
    """
    The webhook with the partner collections in memory and the operators' alerts caught. The partner use cases read
    the account the bot made for the sender.
    """
    alerts = AsyncMock()
    with bot_environment(None) as env, partner_database() as database, \
            patch.object(invite_module, "alert", alerts), patch.object(wallet_module, "alert", alerts), \
            patch.object(request_module, "alert", alerts), \
            patch("usecases.api.partner.base.get_user_storage", return_value=env.accounts):
        env.database, env.alerts = database, alerts
        yield env


def bind(env, wallet: str | None = WALLET) -> None:
    env.database[Partner.identity()].docs.append(Partner(
        campaign_id=CAMPAIGN, telegram_id=TELEGRAM_ID, language_code="en", invite_id=uuid4(), bound_at=PAST,
        wallet=wallet).serialize())


def earn(env, share_usd: str) -> None:
    env.database[PartnerSale.identity()].docs.append(a_sale(at=PAST, share_usd=Decimal(share_usd)).serialize())


def text(notice: TelegramNotice, **params) -> str:
    return notice_text(notice, "en", **params)


async def send(env, message: str):
    env.bot.send_message.reset_mock()
    response = await handle(message_update(message, language="en"))
    return response.value.handled, said(env)["text"]


@pytest.mark.asyncio
class TestInviteLink:

    async def test_the_link_binds_the_sender_and_is_no_signup_source(self, partner_bot):
        with patch("settings.Settings.TELEGRAM_CUSTOMER_BOT_USERNAME", "Bot"):
            link = (await CreatePartnerInviteUseCase().execute(CreatePartnerInviteRequest(
                campaign_id=CAMPAIGN, operator="op"))).value.link
        start = link.split("?start=")[1]
        handled, answer = await send(partner_bot, f"/start {start}")
        assert handled == "partner_invite"
        assert answer == text(TelegramNotice.PARTNER_BOUND, campaign=CAMPAIGN)
        assert said(partner_bot).get("reply_markup") is None
        assert stored_partners(partner_bot.database)[CAMPAIGN].telegram_id == TELEGRAM_ID
        assert partner_bot.user.telegram_id == TELEGRAM_ID and partner_bot.user.signup_source is None

    async def test_a_used_or_unknown_link_is_explained(self, partner_bot):
        handled, answer = await send(partner_bot, f"/start {INVITE_START_PREFIX}nothing")
        assert handled == "partner_invite"
        assert answer == text(TelegramNotice.PARTNER_INVITE_INVALID)
        assert not stored_partners(partner_bot.database)


@pytest.fixture
def no_partner_terms():
    """A catalogue that names no Partner Terms version: nothing to accept."""
    with partner_terms(terms_version=None):
        yield


@pytest.mark.asyncio
@pytest.mark.usefixtures("no_partner_terms")
class TestPartnerCommands:

    @pytest.mark.parametrize("command", ["/partner", "/partner_wallet " + WALLET, "/partner_payout"])
    async def test_someone_who_is_no_partner_is_told_so(self, partner_bot, command):
        _, answer = await send(partner_bot, command)
        assert answer == text(TelegramNotice.PARTNER_NOT_BOUND)

    async def test_the_overview_says_what_to_do_next(self, partner_bot):
        bind(partner_bot, wallet=None)
        earn(partner_bot, "25")
        handled, answer = await send(partner_bot, "/partner")
        assert handled == "partner"
        assert "Earned: 25.00 USD" in answer and "Available now: 25.00 USD" in answer
        assert answer.endswith(text(TelegramNotice.PARTNER_SET_WALLET))
        assert f"Payout wallet (USDC on Polygon PoS): {text(TelegramNotice.PARTNER_NO_WALLET)}" in answer

    async def test_a_stored_trc20_wallet_is_shown_as_none_and_a_usdc_one_is_asked_for(self, partner_bot):
        bind(partner_bot, wallet=TRC20_WALLET)
        earn(partner_bot, "25")
        _, answer = await send(partner_bot, "/partner")
        assert f"Payout wallet (USDC on Polygon PoS): {text(TelegramNotice.PARTNER_NO_WALLET)}" in answer
        assert TRC20_WALLET not in answer
        assert answer.endswith(text(TelegramNotice.PARTNER_WALLET_OUTDATED))

    async def test_the_overview_below_the_minimum(self, partner_bot):
        terms = InstalledConfig.partners()
        bind(partner_bot)
        earn(partner_bot, "1")
        _, answer = await send(partner_bot, "/partner@DualityBot")
        assert answer.endswith(text(TelegramNotice.PARTNER_BELOW_MINIMUM,
                                    minimum=f"{terms.minimum_payout_usd:.2f} USD", delay=terms.payout_delay_days))

    async def test_the_overview_when_a_payout_can_be_requested(self, partner_bot):
        bind(partner_bot)
        earn(partner_bot, "50")
        _, answer = await send(partner_bot, "/partner")
        assert answer.endswith(text(TelegramNotice.PARTNER_CAN_REQUEST,
                                    days=InstalledConfig.partners().payout_within_days))

    async def test_a_wallet_is_set(self, partner_bot):
        bind(partner_bot, wallet=None)
        handled, answer = await send(partner_bot, f"/partner_wallet {WALLET}")
        assert handled == "partner_wallet"
        assert answer == text(TelegramNotice.PARTNER_WALLET_SET, wallet=WALLET)
        assert stored_partners(partner_bot.database)[CAMPAIGN].wallet == WALLET

    async def test_an_invalid_wallet_is_refused(self, partner_bot):
        bind(partner_bot, wallet=None)
        _, answer = await send(partner_bot, f"/partner_wallet {BROKEN_WALLET}")
        assert answer == text(TelegramNotice.PARTNER_WALLET_INVALID)
        assert stored_partners(partner_bot.database)[CAMPAIGN].wallet is None

    async def test_the_wallet_command_without_an_address_explains_it(self, partner_bot):
        bind(partner_bot)
        _, answer = await send(partner_bot, "/partner_wallet")
        assert answer == text(TelegramNotice.PARTNER_SET_WALLET)

    async def test_a_payout_is_requested_with_its_due_date(self, partner_bot):
        within = InstalledConfig.partners().payout_within_days
        bind(partner_bot)
        earn(partner_bot, "50")
        handled, answer = await send(partner_bot, "/partner_payout")
        (request,) = stored_payouts(partner_bot.database)
        assert handled == "partner_payout" and request.status == PayoutStatus.REQUESTED
        assert answer == text(TelegramNotice.PARTNER_PAYOUT_REQUESTED, amount="50.00 USD", wallet=WALLET,
                              days=within, date=local_date(request.due_by(within), "en"))

    async def test_a_refused_payout_shows_the_overview_with_the_reason(self, partner_bot):
        within = InstalledConfig.partners().payout_within_days
        bind(partner_bot)
        earn(partner_bot, "50")
        await send(partner_bot, "/partner_payout")
        _, answer = await send(partner_bot, "/partner_payout")
        (request,) = stored_payouts(partner_bot.database)
        assert answer.startswith(f"<b>Partner: {CAMPAIGN}</b>")
        assert answer.endswith(text(TelegramNotice.PARTNER_REQUEST_OPEN, amount="50.00 USD",
                                    date=local_date(request.due_by(within), "en")))


def signup_update(username: str | None) -> dict:
    update = message_update("/start partner", language="en")
    update["message"]["from"]["username"] = username
    return update


@pytest.fixture
def signup_bot(partner_bot):
    with patch.object(signup_module, "alert", partner_bot.alerts), patch("settings.Settings.TELEGRAM_SITE_URL", SITE):
        yield partner_bot


def terms_offer(version: str) -> dict:
    """The Partner Terms of ``version`` and the button that accepts them."""
    return {"text": text(TelegramNotice.PARTNER_TERMS, version=version, link=TERMS_LINK),
            "button": {"text": text(TelegramNotice.PARTNER_TERMS_BUTTON, version=version),
                       "callback_data": f"partner_terms:{version}"}}


def buttons(env) -> list[dict]:
    return [button for row in (said(env).get("reply_markup") or {}).get("inline_keyboard", []) for button in row]


async def accept(env, version: str | None = None):
    """The sender presses "I accept the Partner Terms" (of the catalogue's version by default)."""
    env.bot.send_message.reset_mock()
    return await handle(callback_update(f"partner_terms:{version or InstalledConfig.partners().terms_version}",
                                        language="en", username="annablog"))


@pytest.mark.asyncio
class TestSignUp:

    async def test_start_partner_shows_the_terms_and_the_button_and_makes_nothing(self, signup_bot):
        version = InstalledConfig.partners().terms_version
        response = await handle(signup_update("annablog"))
        answer = said(signup_bot)
        assert response.value.handled == "partner_signup"
        assert answer["text"] == "\n\n".join([text(TelegramNotice.PARTNER_TERMS_FIRST),
                                               terms_offer(version)["text"]])
        assert buttons(signup_bot) == [terms_offer(version)["button"]]
        assert not stored_partners(signup_bot.database) and not stored_acceptances(signup_bot.database)

    async def test_the_button_accepts_the_terms_and_makes_a_partner_with_his_code_and_link(self, signup_bot):
        version = InstalledConfig.partners().terms_version
        await handle(signup_update("annablog"))
        response = await accept(signup_bot)
        assert response.value.handled == "partner_terms"
        signup_bot.bot.answer_callback_query.assert_awaited_once()
        assert said(signup_bot)["text"] == "\n\n".join([
            text(TelegramNotice.PARTNER_TERMS_ACCEPTED, version=version),
            text(TelegramNotice.PARTNER_SIGNED_UP, campaign="creator_annablog"),
            text(TelegramNotice.PARTNER_SHARE, code="ANNABLOG", link="https://example.com/r/ANNABLOG"),
            text(TelegramNotice.PARTNER_COMMANDS),
        ])
        assert buttons(signup_bot) == []
        assert stored_partners(signup_bot.database)["creator_annablog"].telegram_id == TELEGRAM_ID
        (acceptance,) = stored_acceptances(signup_bot.database)
        assert (acceptance.user_id, acceptance.campaign_id, acceptance.terms_version, acceptance.channel) == (
            signup_bot.user.uuid, "creator_annablog", version, TermsChannel.BOT)
        assert (acceptance.client_ip, acceptance.user_agent) == (None, None)
        assert signup_bot.user.signup_source is None

    async def test_a_button_of_an_older_version_shows_the_current_terms(self, signup_bot):
        version = InstalledConfig.partners().terms_version
        await accept(signup_bot, version="0.9")
        assert said(signup_bot)["text"].endswith(terms_offer(version)["text"])
        assert not stored_partners(signup_bot.database) and not stored_acceptances(signup_bot.database)

    async def test_a_second_start_partner_tells_the_same_code(self, signup_bot):
        await accept(signup_bot)
        signup_bot.bot.send_message.reset_mock()
        await handle(signup_update("annablog"))
        assert said(signup_bot)["text"].startswith(text(TelegramNotice.PARTNER_ALREADY, campaign="creator_annablog"))
        assert len(stored_partners(signup_bot.database)) == 1 and len(stored_acceptances(signup_bot.database)) == 1

    async def test_the_overview_shows_the_code_and_the_link(self, signup_bot):
        await handle(signup_update("annablog"))
        await accept(signup_bot)
        _, answer = await send(signup_bot, "/partner")
        assert text(TelegramNotice.PARTNER_SHARE, code="ANNABLOG", link="https://example.com/r/ANNABLOG") in answer
        assert buttons(signup_bot) == []

    async def test_a_partner_from_before_the_terms_is_asked_in_the_overview_and_accepts(self, signup_bot):
        version = InstalledConfig.partners().terms_version
        bind(signup_bot)
        _, answer = await send(signup_bot, "/partner")
        assert answer.endswith(terms_offer(version)["text"]) and buttons(signup_bot) == [terms_offer(version)["button"]]
        await accept(signup_bot)
        assert said(signup_bot)["text"].startswith(text(TelegramNotice.PARTNER_TERMS_ACCEPTED, version=version))
        (acceptance,) = stored_acceptances(signup_bot.database)
        assert acceptance.campaign_id == CAMPAIGN
        _, answer = await send(signup_bot, "/partner")
        assert buttons(signup_bot) == [] and TERMS_LINK not in answer

    async def test_without_a_version_in_the_catalogue_start_partner_makes_the_partner(self, signup_bot):
        with partner_terms(terms_version=None):
            await handle(signup_update("annablog"))
        assert said(signup_bot)["text"].startswith(text(TelegramNotice.PARTNER_SIGNED_UP, campaign="creator_annablog"))
        assert not stored_acceptances(signup_bot.database)

    async def test_another_button_is_only_answered(self, signup_bot):
        response = await handle(callback_update("something_else", language="en"))
        assert response.value.handled == "ignored"
        signup_bot.bot.answer_callback_query.assert_awaited_once()
        signup_bot.bot.send_message.assert_not_awaited()

    async def test_the_invite_link_still_binds(self, signup_bot):
        with patch("settings.Settings.TELEGRAM_CUSTOMER_BOT_USERNAME", "Bot"):
            link = (await CreatePartnerInviteUseCase().execute(CreatePartnerInviteRequest(
                campaign_id=CAMPAIGN, operator="op"))).value.link
        handled, _ = await send(signup_bot, f"/start {link.split('?start=')[1]}")
        assert handled == "partner_invite" and CAMPAIGN in stored_partners(signup_bot.database)


@pytest.mark.asyncio
class TestStartCode:

    async def test_a_code_in_the_start_link_is_entered_and_told(self, partner_bot):
        partner_bot.code_field.known.add("ANNABLOG")
        response = await handle(message_update("/start annablog", language="en"))
        (code_message, welcome) = [call.kwargs for call in partner_bot.bot.send_message.await_args_list]
        assert response.value.handled == "start_code_applied"
        assert code_message["text"] == text(TelegramNotice.BOT_CODE_APPLIED, code="ANNABLOG")
        assert welcome["text"] == text(TelegramNotice.BOT_WELCOME)
        assert partner_bot.code_field.entered == [(partner_bot.user.uuid, "annablog")]
        assert partner_bot.user.signup_source == "annablog"

    async def test_a_start_tag_that_is_no_code_only_greets(self, partner_bot):
        response = await handle(message_update("/start channel_news_17", language="en"))
        assert response.value.handled == "start"
        assert said(partner_bot)["text"] == text(TelegramNotice.BOT_WELCOME)
        assert partner_bot.user.signup_source == "channel_news_17"

    @pytest.mark.parametrize("start", ["/start", "/start ABCD-EFGH-JKLM-NPQR", "/start not a tag!"])
    async def test_no_code_or_a_voucher_key_is_not_entered(self, partner_bot, start):
        await handle(message_update(start, language="en"))
        assert partner_bot.code_field.entered == []


@pytest.mark.asyncio
class TestStartLink:
    """The Telegram button of a partner link's page: t.me/<bot>?start=<CODE>-<slug>."""

    @staticmethod
    def a_link(env, slug: str = "abcde") -> PartnerLink:
        env.database[Partner.identity()].docs.append(Partner(
            campaign_id=CAMPAIGN, user_id=uuid4(), bound_at=PAST).serialize())
        env.database[ReferralCode.identity()].docs.append(ReferralCode(
            code="ANNA", code_type=CodeType.PROMO_CODE, campaign_id=CAMPAIGN,
            referred_package_id=package_code(PackageID.SMALL)).serialize())
        link = PartnerLink(campaign_id=CAMPAIGN, slug=slug, name="Video")
        env.database[PartnerLink.identity()].docs.append(link.serialize())
        env.code_field.known.add("ANNA")
        return link

    async def test_the_code_is_entered_and_the_account_recorded_for_the_link(self, partner_bot):
        link = self.a_link(partner_bot)
        response = await handle(message_update("/start ANNA-abcde", language="en"))
        (entry,) = [PartnerLinkEntry.model_validate(doc)
                    for doc in partner_bot.database[PartnerLinkEntry.identity()].docs]
        assert response.value.handled == "start_code_applied"
        assert partner_bot.code_field.entered == [(partner_bot.user.uuid, "ANNA")]
        assert (entry.link_id, entry.campaign_id, entry.user_id) == (link.uuid, CAMPAIGN, partner_bot.user.uuid)
        assert partner_bot.user.signup_source == "ANNA-abcde"

    async def test_a_code_the_account_cannot_take_records_nothing(self, partner_bot):
        self.a_link(partner_bot)
        partner_bot.code_field.known.clear()
        await handle(message_update("/start ANNA-abcde", language="en"))
        assert partner_bot.database[PartnerLinkEntry.identity()].docs == []

    async def test_an_unknown_link_is_taken_as_a_whole_code(self, partner_bot):
        self.a_link(partner_bot)
        partner_bot.code_field.known.add("MY-CODE-ZZZZZ")
        response = await handle(message_update("/start MY-CODE-zzzzz", language="en"))
        assert response.value.handled == "start_code_applied"
        assert partner_bot.code_field.entered == [(partner_bot.user.uuid, "MY-CODE-zzzzz")]
        assert partner_bot.database[PartnerLinkEntry.identity()].docs == []

    async def test_a_code_with_a_hyphen_still_works(self, partner_bot):
        self.a_link(partner_bot)
        partner_bot.code_field.known.add("SPRING-26")
        response = await handle(message_update("/start SPRING-26", language="en"))
        assert response.value.handled == "start_code_applied"
        assert partner_bot.code_field.entered == [(partner_bot.user.uuid, "SPRING-26")]
