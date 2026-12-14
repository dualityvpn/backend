"""
The partner cabinet of the site: an account (signed in with e-mail, Telegram or a store login) becomes a partner,
sees its code, sales and balance, sets a wallet and requests payouts. The bot calls the same use cases; a campaign
bound to a Telegram id before partners were accounts is claimed by the account of that Telegram id.
"""
import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from duality_config.catalog import InstalledConfig
from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.web.endpoints import partner as partner_endpoints
from model.partner import Partner, PartnerPayout, PartnerSale, PartnerSaleKind, PayoutStatus
from model.partner.code import RANDOM_CODE_LENGTH
from tests.partner.partners import (BROKEN_WALLET, CAMPAIGN, NOW, WALLET, a_sale, accepted_terms, account,
                                   entered_code, partner_database, stored_partners, stored_payouts, stored_sales,
                                   webhook)
from settings import Settings
from tests.voucher.test_endpoints import CountingRedis, user_token
from usecases.api.admin.partners.payouts import MarkPartnerPayoutPaidUseCase
from usecases.api.partner import notices as notices_module
from usecases.api.partner import request_payout as request_module
from usecases.api.partner import signup as signup_module
from usecases.api.partner import wallet as wallet_module
from usecases.api.partner.counting import payable_at
from usecases.api.partner.exceptions import (BoundToAnotherCampaign, InvalidWallet, PartnerNotBound,
                                             PayoutNotAvailable)
from usecases.api.partner.models import (MarkPayoutPaidRequest, PartnerAccountRequest, SetPartnerWalletRequest,
                                         SignUpPartnerRequest)
from usecases.api.partner.overview import PartnerOverviewUseCase
from usecases.api.partner.record_sale import RecordPartnerSaleUseCase
from usecases.api.partner.request_payout import RequestPartnerPayoutUseCase
from usecases.api.partner.signup import SignUpPartnerUseCase
from usecases.api.partner.wallet import SetPartnerWalletUseCase

SITE = "https://example.com"
TELEGRAM_ID = 880001
# Long before any run of the suite: a sale then is payable.
PAST = datetime(2026, 3, 10, tzinfo=UTC)
MINIMUM = Decimal(str(InstalledConfig.partners().minimum_payout_usd))


@pytest.fixture(autouse=True)
def quiet():
    """The operators' alerts caught, the share link on a known site."""
    alerts = AsyncMock()
    with patch.object(signup_module, "alert", alerts), patch.object(wallet_module, "alert", alerts), \
            patch.object(request_module, "alert", alerts), patch("settings.Settings.TELEGRAM_SITE_URL", SITE):
        yield alerts


def error_of(response):
    assert response.has_errors(), response.value
    return response.get_error()


async def sign_up(user_id):
    return await SignUpPartnerUseCase().execute(SignUpPartnerRequest(user_id=user_id, language_code="en",
                                                                     terms=accepted_terms()))


async def overview(user_id):
    return await PartnerOverviewUseCase().execute(PartnerAccountRequest(user_id=user_id))


async def set_wallet(user_id, wallet: str):
    return await SetPartnerWalletUseCase().execute(SetPartnerWalletRequest(user_id=user_id, wallet=wallet))


async def request_payout(user_id):
    return await RequestPartnerPayoutUseCase().execute(PartnerAccountRequest(user_id=user_id))


def web_partner(database, wallet: str | None = WALLET, telegram_id: int | None = None) -> Partner:
    """A partner who signed up on the site: an account of its own, a Telegram id only when the account has one."""
    user = account(database, telegram_id)
    partner = Partner(campaign_id=CAMPAIGN, user_id=user.uuid, telegram_id=telegram_id, bound_at=PAST, wallet=wallet)
    database[Partner.identity()].docs.append(partner.serialize())
    return partner


def sold(database, share_usd: str, at: datetime = PAST, kind: PartnerSaleKind = PartnerSaleKind.SALE,
         campaign_id: str = CAMPAIGN) -> PartnerSale:
    sale = a_sale(campaign_id=campaign_id, at=at, share_usd=Decimal(share_usd), kind=kind)
    database[PartnerSale.identity()].docs.append(sale.serialize())
    return sale


@pytest.mark.asyncio
class TestSignUpOnTheSite:

    async def test_an_account_without_telegram_gets_a_random_code_and_its_own_campaign(self):
        with partner_database() as database:
            user = account(database)
            response = (await sign_up(user.uuid)).value
            (partner,) = stored_partners(database).values()
        assert response.created and len(response.code) == RANDOM_CODE_LENGTH
        assert response.share_link == f"{SITE}/r/{response.code}"
        assert (partner.campaign_id, partner.user_id, partner.telegram_id) == (response.campaign_id, user.uuid, None)

    async def test_an_account_with_a_telegram_login_keeps_it_for_the_bots_notices(self):
        with partner_database() as database:
            user = account(database, TELEGRAM_ID)
            await sign_up(user.uuid)
            (partner,) = stored_partners(database).values()
        assert (partner.user_id, partner.telegram_id) == (user.uuid, TELEGRAM_ID)

    async def test_signing_up_again_gives_the_same_campaign_and_makes_nothing(self):
        with partner_database() as database:
            user = account(database)
            first = (await sign_up(user.uuid)).value
            again = (await sign_up(user.uuid)).value
            assert len(stored_partners(database)) == 1
        assert again.model_dump() == {**first.model_dump(), "created": False}

    async def test_two_signups_of_one_account_at_once_make_one_campaign(self):
        with partner_database(indexed=True) as database:
            user = account(database)
            first, second = await asyncio.gather(sign_up(user.uuid), sign_up(user.uuid))
            assert len(stored_partners(database)) == 1
        assert {first.value.created, second.value.created} == {True, False}
        assert first.value.campaign_id == second.value.campaign_id

    async def test_accounts_without_telegram_do_not_collide_on_the_telegram_index(self):
        with partner_database(indexed=True) as database:
            for _ in range(3):
                assert (await sign_up(account(database).uuid)).value.created
            assert len(stored_partners(database)) == 3

    async def test_an_account_whose_telegram_is_another_accounts_partner_is_refused(self):
        with partner_database() as database:
            web_partner(database, telegram_id=TELEGRAM_ID)
            other = account(database, TELEGRAM_ID, user_id=uuid4())
            assert isinstance(error_of(await sign_up(other.uuid)), BoundToAnotherCampaign)
            assert len(stored_partners(database)) == 1


@pytest.mark.asyncio
class TestTelegramPartnersBecomeAccounts:

    def legacy(self, database) -> None:
        """A campaign bound in the customer bot before partners were accounts: a Telegram id, no account."""
        database[Partner.identity()].docs.append(Partner(campaign_id=CAMPAIGN, telegram_id=TELEGRAM_ID,
                                                         invite_id=uuid4(), bound_at=PAST, wallet=WALLET).serialize())

    async def test_the_account_of_its_telegram_id_claims_it_at_its_first_use(self):
        with partner_database() as database:
            self.legacy(database)
            user = account(database, TELEGRAM_ID)
            response = await overview(user.uuid)
            partner = stored_partners(database)[CAMPAIGN]
        assert response.value.stats.campaign_id == CAMPAIGN and response.value.wallet == WALLET
        assert (partner.user_id, partner.telegram_id) == (user.uuid, TELEGRAM_ID)

    async def test_signing_up_on_the_site_gives_the_claimed_campaign(self):
        with partner_database() as database:
            self.legacy(database)
            user = account(database, TELEGRAM_ID)
            response = (await sign_up(user.uuid)).value
            assert len(stored_partners(database)) == 1
        assert (response.campaign_id, response.created) == (CAMPAIGN, False)

    async def test_an_account_of_another_telegram_id_or_none_is_no_partner(self):
        with partner_database() as database:
            self.legacy(database)
            for user in (account(database), account(database, TELEGRAM_ID + 1)):
                assert isinstance(error_of(await overview(user.uuid)), PartnerNotBound)
            assert stored_partners(database)[CAMPAIGN].user_id is None


@pytest.mark.asyncio
class TestCabinet:

    async def test_an_account_that_is_no_partner_is_told_so(self):
        with partner_database() as database:
            assert isinstance(error_of(await overview(account(database).uuid)), PartnerNotBound)

    async def test_the_overview_has_the_terms_the_pending_share_and_when_it_is_payable(self):
        terms = InstalledConfig.partners()
        now = datetime.now(UTC)
        with partner_database() as database:
            partner = web_partner(database)
            sold(database, "25")
            recent = sold(database, "4.50", at=now - timedelta(days=1))
            response = (await overview(partner.user_id)).value
        assert (response.full_share_payments, response.full_share_percent, response.later_share_percent) == (
            terms.full_share_payments, terms.full_share_percent, terms.later_share_percent)
        assert response.stats.payable_usd == Decimal("25") and response.pending_usd == Decimal("4.50")
        assert response.next_payable_at == payable_at(recent.occurred_at, terms.payout_delay_days)
        assert response.next_payable_at > now

    async def test_nothing_pending_has_no_next_date_and_a_new_partner_has_empty_lists(self):
        with partner_database() as database:
            partner = web_partner(database, wallet=None)
            response = (await overview(partner.user_id)).value
        assert (response.pending_usd, response.next_payable_at) == (0, None)
        assert (response.recent_sales, response.payouts) == ([], [])

    async def test_recent_sales_are_newest_first_without_the_customers(self):
        with partner_database() as database:
            partner = web_partner(database)
            for day in range(25):
                sold(database, "1", at=PAST + timedelta(days=day))
            sold(database, "-1", at=PAST + timedelta(days=30), kind=PartnerSaleKind.REFUND)
            response = (await overview(partner.user_id)).value
        sales = response.recent_sales
        assert len(sales) == 20 and sales[0].kind == PartnerSaleKind.REFUND and sales[0].share_usd == Decimal("-1")
        assert [sale.occurred_at for sale in sales] == sorted((sale.occurred_at for sale in sales), reverse=True)
        assert not {"user_id", "transaction_id", "original_transaction_id"} & set(sales[0].model_dump())

    async def test_payouts_are_newest_first_without_the_operator(self):
        with partner_database() as database:
            partner = web_partner(database)
            for days, status in ((0, PayoutStatus.PAID), (10, PayoutStatus.REJECTED)):
                at = PAST + timedelta(days=days)
                database[PartnerPayout.identity()].docs.append(PartnerPayout(
                    campaign_id=CAMPAIGN, amount_usd=Decimal(30), wallet=WALLET, status=status, requested_at=at,
                    requested_ts=int(at.timestamp()), decided_by="operator").serialize())
            payouts = (await overview(partner.user_id)).value.payouts
        assert [payout.status for payout in payouts] == [PayoutStatus.REJECTED, PayoutStatus.PAID]
        assert payouts[0].due_by == PAST + timedelta(days=10 + InstalledConfig.partners().payout_within_days)
        assert "decided_by" not in payouts[0].model_dump()


@pytest.mark.asyncio
class TestWalletAndPayout:

    async def test_a_wallet_that_is_no_trc20_address_is_refused_and_nothing_is_written(self):
        with partner_database() as database:
            partner = web_partner(database, wallet=None)
            assert isinstance(error_of(await set_wallet(partner.user_id, BROKEN_WALLET)), InvalidWallet)
            assert stored_partners(database)[CAMPAIGN].wallet is None

    async def test_a_wallet_is_set_by_the_account(self):
        with partner_database() as database:
            partner = web_partner(database, wallet=None)
            response = (await set_wallet(partner.user_id, f"  {WALLET} ")).value
            assert stored_partners(database)[CAMPAIGN].wallet == WALLET
        assert (response.wallet, response.changed) == (WALLET, True)

    async def test_a_payout_below_the_minimum_is_refused(self):
        with partner_database() as database:
            partner = web_partner(database)
            sold(database, str(MINIMUM - Decimal("0.01")))
            assert isinstance(error_of(await request_payout(partner.user_id)), PayoutNotAvailable)
            assert not stored_payouts(database)

    async def test_a_payout_of_the_available_balance_is_recorded_once(self):
        with partner_database(indexed=True) as database:
            partner = web_partner(database)
            sold(database, str(MINIMUM + 5))
            response = (await request_payout(partner.user_id)).value
            again = await request_payout(partner.user_id)
            (stored,) = stored_payouts(database)
        assert (response.payout.amount_usd, response.payout.wallet) == (MINIMUM + 5, WALLET)
        assert stored.uuid == response.payout.uuid and isinstance(error_of(again), PayoutNotAvailable)

    async def test_a_partner_without_telegram_is_not_told_and_the_payout_is_still_paid(self):
        bot = MagicMock(send_message=AsyncMock(), close=AsyncMock())
        with partner_database() as database, \
                patch.object(notices_module, "TelegramCustomerBotClient", MagicMock(return_value=bot)):
            partner = web_partner(database)
            sold(database, str(MINIMUM))
            payout = (await request_payout(partner.user_id)).value.payout
            response = await MarkPartnerPayoutPaidUseCase().execute(MarkPayoutPaidRequest(
                payout_id=payout.uuid, tx_hash="0x" + "a" * 64, operator="op"))
            (stored,) = stored_payouts(database)
        assert response.value.partner_notified is False and stored.status == PayoutStatus.PAID
        bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
class TestSelfDealing:

    async def buys(self, database, buyer) -> str | None:
        entered_code(database, buyer.uuid, NOW - timedelta(days=1))
        return (await RecordPartnerSaleUseCase().execute(webhook(buyer.uuid))).value.campaign_id

    async def test_the_partners_own_account_is_never_his_customer(self):
        with partner_database() as database:
            partner = web_partner(database)
            own = account(database, user_id=partner.user_id)
            assert await self.buys(database, own) is None
            assert not stored_sales(database)

    async def test_another_account_with_the_partners_telegram_login_is_not_either(self):
        with partner_database() as database:
            web_partner(database, telegram_id=TELEGRAM_ID)
            assert await self.buys(database, account(database, TELEGRAM_ID, user_id=uuid4())) is None

    async def test_any_other_account_is(self):
        with partner_database() as database:
            web_partner(database, telegram_id=TELEGRAM_ID)
            assert await self.buys(database, account(database)) == CAMPAIGN


@contextmanager
def cabinet():
    """The partner endpoints on an app of their own, over the in-memory partner collections and rate counter."""
    app = FastAPI()
    app.include_router(partner_endpoints.router_v1)
    with partner_database() as database, patch("sdk.security.rate_limiter.cache_storage", return_value=CountingRedis()):
        yield TestClient(app), database


class TestEndpoints:

    @pytest.mark.parametrize("method,path", [("get", "/v1/partner"), ("post", "/v1/partner/signup"),
                                             ("put", "/v1/partner/wallet"), ("post", "/v1/partner/payout"),
                                             ("post", "/v1/partner/terms")])
    def test_every_route_needs_a_user_token(self, method, path):
        with cabinet() as (client, _):
            assert client.request(method.upper(), path, json={"wallet": WALLET}).status_code in (401, 403)

    def test_the_cabinet_from_signup_to_a_refused_payout(self):
        with cabinet() as (client, database):
            user = account(database)
            headers = user_token(user.uuid)
            not_yet = client.get("/v1/partner", headers=headers)
            signed_up = client.post("/v1/partner/signup", headers=headers, json={
                "language_code": "en", "terms_version": InstalledConfig.partners().terms_version})
            bad_wallet = client.put("/v1/partner/wallet", json={"wallet": BROKEN_WALLET}, headers=headers)
            wallet = client.put("/v1/partner/wallet", json={"wallet": WALLET}, headers=headers)
            refused = client.post("/v1/partner/payout", headers=headers)
            sold(database, "3.5", at=datetime.now(UTC), campaign_id=signed_up.json()["data"]["campaign_id"])
            cabinet_page = client.get("/v1/partner", headers=headers)

        assert not_yet.status_code == 404 and not_yet.json()["errors"][0]["code"] == PartnerNotBound.code
        assert signed_up.status_code == 200 and signed_up.json()["data"]["created"] is True
        assert bad_wallet.status_code == 422 and bad_wallet.json()["errors"][0]["code"] == InvalidWallet.code
        assert wallet.status_code == 200 and wallet.json()["data"]["wallet"] == WALLET
        assert refused.status_code == 409 and refused.json()["errors"][0]["code"] == PayoutNotAvailable.code
        data = cabinet_page.json()["data"]
        assert data["code"] == signed_up.json()["data"]["code"] and data["payout_state"] == "below_minimum"
        assert data["pending_usd"] == "3.5" and data["recent_sales"][0]["kind"] == "sale"
        assert data["next_payable_at"] is not None and data["payouts"] == []

    def test_changes_are_limited_per_account(self):
        limit = Settings.RATE_LIMIT_PARTNER_CHANGE_REQUESTS
        with cabinet() as (client, database):
            headers = user_token(account(database).uuid)
            statuses = [client.put("/v1/partner/wallet", json={"wallet": BROKEN_WALLET}, headers=headers).status_code
                        for _ in range(limit + 1)]
            other_account = client.put("/v1/partner/wallet", json={"wallet": BROKEN_WALLET},
                                       headers=user_token(account(database).uuid)).status_code
            reading = client.get("/v1/partner", headers=headers).status_code

        assert statuses == [404] * limit + [429]
        assert other_account == 404
        assert reading == 404
