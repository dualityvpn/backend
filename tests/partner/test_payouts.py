"""
Partners in the customer bot: an operator's invite binds a campaign to a Telegram account, the partner sets a payout
wallet and requests payouts of the available balance, and operators mark them paid or rejected.
"""
import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from aiogram.filters import CommandObject
from duality_config.catalog import InstalledConfig

from adapters.notifications.telegram_messages import TelegramNotice, notice_text
from adapters.telegram.customer_bot import TelegramDeliveryError
from adapters.telegram.handlers import partner as partner_handlers
from model.partner import (INVITE_LIFETIME, INVITE_START_PREFIX, Partner, PartnerInvite, PartnerPayout, PartnerSale,
                           PayoutBalance, PayoutFlag, PayoutState, PayoutStatus, invite_token_hash, is_evm_address,
                           is_evm_transaction_hash, wallet_flags)
from model.partner.wallet import keccak_256
from tests.partner.partners import (BROKEN_WALLET, CAMPAIGN, NOT_A_PARTNER, OTHER_CAMPAIGN, OTHER_WALLET, TRC20_WALLET,
                                   WALLET, a_sale,
                                   account_id, entered_code, partner_database, partner_terms, stored_partners,
                                   stored_payouts)
from usecases.api.admin.partners.invite import CreatePartnerInviteUseCase
from usecases.api.admin.partners.payouts import (MarkPartnerPayoutPaidUseCase, OpenPartnerPayoutsUseCase,
                                                 RejectPartnerPayoutUseCase)
from usecases.api.partner import invite as invite_module
from usecases.api.partner import notices as notices_module
from usecases.api.partner import request_payout as request_module
from usecases.api.partner import wallet as wallet_module
from usecases.api.partner.exceptions import (BoundToAnotherCampaign, BotUsernameMissing, InvalidTransactionHash,
                                             InvalidWallet, NotAPartnerCampaign, PartnerInviteNotValid,
                                             PartnerNotBound, PayoutNotAvailable, PayoutNotFound, PayoutNotOpen)
from usecases.api.partner.invite import AcceptPartnerInviteUseCase
from usecases.api.partner.models import (AcceptPartnerInviteRequest, CreatePartnerInviteRequest,
                                         MarkPayoutPaidRequest, OpenPayoutsRequest, PartnerAccountRequest,
                                         RejectPayoutRequest, SetPartnerWalletRequest)
from usecases.api.partner.overview import PartnerOverviewUseCase
from usecases.api.partner.request_payout import RequestPartnerPayoutUseCase
from usecases.api.partner.wallet import SetPartnerWalletUseCase

PARTNER_ID = 5001
OTHER_ID = 5002
BOT = "DualityTestBot"
# Long before any run of the suite: a sale then is payable (its month ended more than payoutDelayDays ago).
PAST = datetime(2026, 3, 10, tzinfo=UTC)
TX = "0x" + "a" * 64
MINIMUM = Decimal(str(InstalledConfig.partners().minimum_payout_usd))


def error_of(response):
    assert response.has_errors(), response.value
    return response.get_error()


@pytest.fixture
def alerts():
    """The operators' alerts of the partner use cases, by marker."""
    sent = AsyncMock()
    with patch.object(invite_module, "alert", sent), patch.object(wallet_module, "alert", sent), \
            patch.object(request_module, "alert", sent):
        yield sent


@pytest.fixture
def customer_bot():
    """The customer bot the partner is told through, outside a conversation."""
    bot = MagicMock(send_message=AsyncMock(), close=AsyncMock())
    with patch.object(notices_module, "TelegramCustomerBotClient", MagicMock(return_value=bot)):
        yield bot


def markers(alerts: AsyncMock) -> list[str]:
    return [call.args[1] for call in alerts.await_args_list]


async def invite(campaign_id: str = CAMPAIGN) -> str:
    """An operator's invite of ``campaign_id``: the token of its link."""
    with patch("settings.Settings.TELEGRAM_CUSTOMER_BOT_USERNAME", f"@{BOT}"):
        response = await CreatePartnerInviteUseCase().execute(CreatePartnerInviteRequest(campaign_id=campaign_id,
                                                                                         operator="op"))
    assert not response.has_errors(), response.get_error()
    (start,) = parse_qs(urlparse(response.value.link).query)["start"]
    return start.removeprefix(INVITE_START_PREFIX)


async def accept(token: str, telegram_id: int = PARTNER_ID):
    return await AcceptPartnerInviteUseCase().execute(AcceptPartnerInviteRequest(
        user_id=account_id(telegram_id), telegram_id=telegram_id, token=token, language_code="en"))


def bound(database, campaign_id: str = CAMPAIGN, telegram_id: int = PARTNER_ID,
          wallet: str | None = WALLET) -> Partner:
    partner = Partner(campaign_id=campaign_id, user_id=account_id(telegram_id), telegram_id=telegram_id,
                      language_code="en", invite_id=uuid4(),
                      bound_at=PAST, wallet=wallet)
    database[Partner.identity()].docs.append(partner.serialize())
    return partner


def sold(database, share_usd: Decimal, at: datetime = PAST, campaign_id: str = CAMPAIGN) -> None:
    sale = a_sale(campaign_id=campaign_id, at=at, share_usd=share_usd)
    database[PartnerSale.identity()].docs.append(sale.serialize())


def payout(database, amount: str, status: PayoutStatus = PayoutStatus.REQUESTED, at: datetime = PAST,
           campaign_id: str = CAMPAIGN, wallet: str = WALLET) -> PartnerPayout:
    stored = PartnerPayout(campaign_id=campaign_id, amount_usd=Decimal(amount), wallet=wallet, status=status,
                           requested_at=at, requested_ts=int(at.timestamp()))
    database[PartnerPayout.identity()].docs.append(stored.serialize())
    return stored


async def overview(telegram_id: int = PARTNER_ID):
    return await PartnerOverviewUseCase().execute(PartnerAccountRequest(user_id=account_id(telegram_id)))


async def request_payout(telegram_id: int = PARTNER_ID):
    return await RequestPartnerPayoutUseCase().execute(PartnerAccountRequest(user_id=account_id(telegram_id)))


async def set_wallet(wallet: str, telegram_id: int = PARTNER_ID):
    return await SetPartnerWalletUseCase().execute(SetPartnerWalletRequest(user_id=account_id(telegram_id),
                                                                                    wallet=wallet))


async def paid(payout_id, tx_hash: str = TX):
    return await MarkPartnerPayoutPaidUseCase().execute(MarkPayoutPaidRequest(payout_id=payout_id, tx_hash=tx_hash,
                                                                              operator="op"))


async def rejected(payout_id, reason: str = "wallet frozen"):
    return await RejectPartnerPayoutUseCase().execute(RejectPayoutRequest(payout_id=payout_id, reason=reason,
                                                                          operator="op"))


class TestValidators:

    def test_keccak_256_is_the_one_ethereum_uses(self):
        assert keccak_256(b"").hex() == "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
        assert keccak_256(b"abc").hex() == "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45"

    @pytest.mark.parametrize("address", [
        WALLET,
        OTHER_WALLET,
        "0xdbF03B407c01E7cD3CBea99509d93f8DDDC8C6FB",
        "0xD1220A0cf47c7B9Be7A2E6BA89F429762e7b9aDb",
    ])
    def test_an_address_with_a_valid_checksum_is_valid(self, address):
        assert is_evm_address(address)

    def test_an_address_in_one_case_has_no_checksum_and_is_valid(self):
        assert is_evm_address(WALLET.lower())
        assert is_evm_address("0x" + WALLET[2:].upper())

    @pytest.mark.parametrize("address", [
        BROKEN_WALLET,  # mixed case with a wrong checksum
        TRC20_WALLET,  # USDT on Tron
        WALLET[:-1],  # 41 characters
        WALLET + "a",  # 43 characters
        WALLET[2:] + "ab",  # no 0x
        "0X" + WALLET[2:],  # 0X is not 0x
        WALLET[:10] + "g" + WALLET[11:],  # g is no hex digit
        "0x" + "0" * 40,  # the zero address
        "",
    ])
    def test_anything_else_is_not(self, address):
        assert not is_evm_address(address)

    def test_a_transaction_id_is_0x_and_64_hex_digits(self):
        assert is_evm_transaction_hash("0x" + "0123456789abcdef" * 4)
        assert is_evm_transaction_hash("0x" + "ABCDEF0123456789" * 4)
        assert not is_evm_transaction_hash("0x" + "a" * 63)
        assert not is_evm_transaction_hash("0x" + "g" * 64)
        assert not is_evm_transaction_hash("a" * 64)  # a Tron transaction id

    def test_a_stored_trc20_wallet_is_no_payout_wallet(self):
        partner = Partner(campaign_id=CAMPAIGN, bound_at=PAST, wallet=TRC20_WALLET)
        assert (partner.payout_wallet, partner.wallet_outdated) == (None, True)
        assert (partner.model_copy(update={"wallet": WALLET}).payout_wallet,
                partner.model_copy(update={"wallet": WALLET}).wallet_outdated) == (WALLET, False)
        assert not partner.model_copy(update={"wallet": None}).wallet_outdated

    def test_a_request_to_a_trc20_wallet_is_flagged(self):
        assert wallet_flags(TRC20_WALLET) == [PayoutFlag.WALLET_NOT_PAYABLE]
        assert wallet_flags(WALLET) == []


class TestBalance:

    def test_paid_and_requested_are_taken_from_the_payable_share_and_rejected_is_not(self):
        payouts = [PartnerPayout(campaign_id=CAMPAIGN, amount_usd=Decimal(amount), wallet=WALLET, status=status,
                                 requested_at=PAST, requested_ts=0)
                   for amount, status in (("30", PayoutStatus.PAID), ("20", PayoutStatus.REQUESTED),
                                          ("15", PayoutStatus.REJECTED))]
        balance = PayoutBalance.of(Decimal("100"), payouts)
        assert (balance.paid_usd, balance.requested_usd, balance.available_usd) == (30, 20, 50)

    @pytest.mark.parametrize("requested, wallet, available, state", [
        ("20", WALLET, "100", PayoutState.REQUESTED),
        ("20", None, "100", PayoutState.REQUESTED),
        ("0", None, "100", PayoutState.NO_WALLET),
        ("0", WALLET, "19.99", PayoutState.BELOW_MINIMUM),
        ("0", WALLET, "-5", PayoutState.BELOW_MINIMUM),
        ("0", WALLET, "20", PayoutState.AVAILABLE),
    ])
    def test_the_state(self, requested, wallet, available, state):
        balance = PayoutBalance(payable_usd=Decimal(available) + Decimal(requested), paid_usd=Decimal(0),
                                requested_usd=Decimal(requested))
        assert balance.state(wallet, minimum_payout_usd=20) == state

    def test_a_minimum_of_zero_still_needs_something_to_pay(self):
        balance = PayoutBalance(payable_usd=Decimal(0), paid_usd=Decimal(0), requested_usd=Decimal(0))
        assert balance.state(WALLET, minimum_payout_usd=0) == PayoutState.BELOW_MINIMUM

    def test_a_request_is_due_payoutWithinDays_after_it_was_made(self):  # noqa: N802
        request = PartnerPayout(campaign_id=CAMPAIGN, amount_usd=Decimal(1), wallet=WALLET, requested_at=PAST,
                                requested_ts=0)
        assert request.due_by(7) == PAST + timedelta(days=7)
        assert not request.is_overdue(PAST + timedelta(days=7), 7)
        assert request.is_overdue(PAST + timedelta(days=7, seconds=1), 7)
        assert not request.model_copy(update={"status": PayoutStatus.PAID}).is_overdue(PAST + timedelta(days=30), 7)


@pytest.mark.asyncio
class TestInvite:

    async def test_the_link_opens_the_customer_bot_and_only_the_hash_of_its_token_is_kept(self):
        with partner_database() as database, \
                patch("settings.Settings.TELEGRAM_CUSTOMER_BOT_USERNAME", f"@{BOT}"):
            response = await CreatePartnerInviteUseCase().execute(CreatePartnerInviteRequest(campaign_id=CAMPAIGN,
                                                                                             operator="op"))
            link = urlparse(response.value.link)
            (start,) = parse_qs(link.query)["start"]
            (stored,) = [PartnerInvite.model_validate(doc) for doc in database[PartnerInvite.identity()].docs]
        assert (link.scheme, link.netloc, link.path) == ("https", "t.me", f"/{BOT}")
        assert start.startswith(INVITE_START_PREFIX) and len(start) <= 64
        token = start.removeprefix(INVITE_START_PREFIX)
        assert stored.token_hash == invite_token_hash(token) and token not in str(stored.serialize())
        assert (stored.campaign_id, stored.created_by, stored.used_ts) == (CAMPAIGN, "op", None)
        assert abs(stored.expires_ts - (datetime.now(UTC) + INVITE_LIFETIME).timestamp()) < 5
        assert abs((response.value.expires_at - datetime.now(UTC)) - INVITE_LIFETIME) < timedelta(seconds=5)

    async def test_each_invite_has_its_own_token(self):
        with partner_database():
            assert await invite() != await invite()

    async def test_a_campaign_without_the_prefix_gets_none(self):
        with partner_database() as database, patch("settings.Settings.TELEGRAM_CUSTOMER_BOT_USERNAME", BOT):
            response = await CreatePartnerInviteUseCase().execute(CreatePartnerInviteRequest(
                campaign_id=NOT_A_PARTNER, operator="op"))
            assert isinstance(error_of(response), NotAPartnerCampaign)
            assert not database[PartnerInvite.identity()].docs

    async def test_without_the_bot_username_there_is_no_link(self):
        with partner_database() as database, patch("settings.Settings.TELEGRAM_CUSTOMER_BOT_USERNAME", ""):
            response = await CreatePartnerInviteUseCase().execute(CreatePartnerInviteRequest(campaign_id=CAMPAIGN,
                                                                                             operator="op"))
            assert isinstance(error_of(response), BotUsernameMissing)
            assert not database[PartnerInvite.identity()].docs

    async def test_opening_it_binds_the_campaign_to_the_telegram_account(self, alerts):
        with partner_database() as database:
            response = await accept(await invite())
            assert response.value.campaign_id == CAMPAIGN
            partner = stored_partners(database)[CAMPAIGN]
        assert (partner.telegram_id, partner.language_code, partner.wallet) == (PARTNER_ID, "en", None)
        assert markers(alerts) == ["PARTNER_BOUND"]
        assert alerts.await_args.kwargs == {"campaign": CAMPAIGN, "rebound": "no"}

    async def test_it_binds_once(self, alerts):
        with partner_database() as database:
            token = await invite()
            await accept(token)
            assert isinstance(error_of(await accept(token, telegram_id=OTHER_ID)), PartnerInviteNotValid)
            assert stored_partners(database)[CAMPAIGN].telegram_id == PARTNER_ID

    async def test_two_openings_at_once_bind_once(self, alerts):
        with partner_database(indexed=True) as database:
            token = await invite()
            # Both read the invite unused before either marks it used: only the one write that uses it up decides.
            reads = asyncio.Barrier(2)
            use_up = AcceptPartnerInviteUseCase.use_up.__func__

            async def read_then_use_up(cls, *args):
                await reads.wait()
                return await use_up(cls, *args)

            with patch.object(AcceptPartnerInviteUseCase, "use_up", classmethod(read_then_use_up)):
                first, second = await asyncio.gather(accept(token), accept(token, telegram_id=OTHER_ID))
            assert [first.has_errors(), second.has_errors()].count(True) == 1
            assert len(database[Partner.identity()].docs) == 1

    async def test_an_expired_invite_binds_nothing(self, alerts):
        with partner_database() as database:
            token = await invite()
            database[PartnerInvite.identity()].docs[0]["expires_ts"] = int(datetime.now(UTC).timestamp()) - 1
            assert isinstance(error_of(await accept(token)), PartnerInviteNotValid)
            assert not database[Partner.identity()].docs

    async def test_an_unknown_token_binds_nothing(self, alerts):
        with partner_database() as database:
            await invite()
            assert isinstance(error_of(await accept("not-the-token")), PartnerInviteNotValid)
            assert not database[Partner.identity()].docs

    async def test_an_account_of_another_campaign_is_refused_and_the_invite_stays_unused(self, alerts):
        with partner_database() as database:
            bound(database, campaign_id=OTHER_CAMPAIGN)
            token = await invite()
            assert isinstance(error_of(await accept(token)), BoundToAnotherCampaign)
            assert CAMPAIGN not in stored_partners(database)
            assert database[PartnerInvite.identity()].docs[0]["used_ts"] is None
            assert not alerts.await_count

    async def test_a_new_invite_moves_the_campaign_to_another_account_without_the_wallet(self, alerts):
        with partner_database() as database:
            bound(database, wallet=WALLET)
            await accept(await invite(), telegram_id=OTHER_ID)
            partner = stored_partners(database)[CAMPAIGN]
        assert (partner.telegram_id, partner.wallet) == (OTHER_ID, None)
        assert alerts.await_args.kwargs["rebound"] == "yes"

    async def test_the_same_account_opening_a_new_invite_keeps_its_wallet(self, alerts):
        with partner_database() as database:
            bound(database, wallet=WALLET)
            await accept(await invite())
            assert stored_partners(database)[CAMPAIGN].wallet == WALLET


@pytest.mark.asyncio
class TestOverview:

    async def test_an_account_that_is_no_partner_is_refused(self):
        with partner_database():
            assert isinstance(error_of(await overview()), PartnerNotBound)

    async def test_the_campaign_over_all_time_counted_as_the_report_counts(self):
        recent = datetime.now(UTC)
        with partner_database() as database:
            bound(database)
            user_id = uuid4()
            entered_code(database, user_id, PAST - timedelta(days=1))
            entered_code(database, uuid4(), PAST, campaign_id=OTHER_CAMPAIGN)
            sales = [a_sale(at=PAST, user_id=user_id, share_usd=Decimal("30")),
                     a_sale(at=PAST - timedelta(days=200), share_usd=Decimal("12.50")),
                     a_sale(at=recent, share_usd=Decimal("7")),
                     a_sale(campaign_id=OTHER_CAMPAIGN, at=PAST, share_usd=Decimal("99"))]
            database[PartnerSale.identity()].docs.extend(sale.serialize() for sale in sales)
            payout(database, "10", PayoutStatus.PAID)
            payout(database, "5", PayoutStatus.REJECTED)
            value = (await overview()).value
        assert (value.stats.campaign_id, value.stats.accounts_entered, value.stats.sales) == (CAMPAIGN, 1, 3)
        assert value.stats.share_usd == Decimal("49.50")
        assert value.stats.payable_usd == Decimal("42.50"), "the recent sale is not payable yet"
        assert (value.paid_usd, value.requested_usd, value.available_usd) == (10, 0, Decimal("32.50"))
        assert value.payout_state == PayoutState.AVAILABLE and value.open_request is None
        assert value.payout_within_days == InstalledConfig.partners().payout_within_days

    async def test_an_open_request_is_shown(self):
        with partner_database() as database:
            bound(database)
            sold(database, Decimal("50"))
            request = payout(database, "50")
            value = (await overview()).value
        assert value.payout_state == PayoutState.REQUESTED
        assert value.open_request.uuid == request.uuid and value.available_usd == 0


@pytest.mark.asyncio
class TestWallet:

    async def test_an_account_that_is_no_partner_is_refused(self, alerts):
        with partner_database():
            assert isinstance(error_of(await set_wallet(WALLET)), PartnerNotBound)
            assert not alerts.await_count

    @pytest.mark.parametrize("wallet", [BROKEN_WALLET, TRC20_WALLET, "hello", WALLET[:-1]])
    async def test_a_text_that_is_no_usdc_polygon_address_is_refused(self, alerts, wallet):
        with partner_database() as database:
            bound(database, wallet=None)
            assert isinstance(error_of(await set_wallet(wallet)), InvalidWallet)
            assert stored_partners(database)[CAMPAIGN].wallet is None
            assert not alerts.await_count

    async def test_the_first_wallet_is_stored_and_alerted(self, alerts):
        with partner_database() as database:
            bound(database, wallet=None)
            response = await set_wallet(f"  {WALLET} ")
            partner = stored_partners(database)[CAMPAIGN]
        assert response.value.changed and partner.wallet == WALLET and partner.wallet_set_at is not None
        assert markers(alerts) == ["PARTNER_WALLET_CHANGE"]
        assert alerts.await_args.kwargs == {"campaign": CAMPAIGN, "wallet": WALLET, "previous": "none"}

    async def test_a_change_is_alerted_with_the_previous_wallet(self, alerts):
        with partner_database() as database:
            bound(database, wallet=WALLET)
            await set_wallet(OTHER_WALLET)
            assert stored_partners(database)[CAMPAIGN].wallet == OTHER_WALLET
        assert alerts.await_args.kwargs == {"campaign": CAMPAIGN, "wallet": OTHER_WALLET, "previous": WALLET}

    async def test_the_same_wallet_again_changes_nothing(self, alerts):
        with partner_database() as database:
            bound(database, wallet=WALLET)
            response = await set_wallet(WALLET)
        assert not response.value.changed and not alerts.await_count

    async def test_an_open_request_keeps_the_wallet_it_was_made_with(self, alerts):
        with partner_database() as database:
            bound(database, wallet=WALLET)
            sold(database, Decimal("50"))
            await request_payout()
            await set_wallet(OTHER_WALLET)
            (request,) = stored_payouts(database)
        assert request.wallet == WALLET


@pytest.mark.asyncio
class TestRequestPayout:

    async def test_an_account_that_is_no_partner_is_refused(self, alerts):
        with partner_database():
            assert isinstance(error_of(await request_payout()), PartnerNotBound)

    async def test_the_available_balance_is_requested_to_the_wallet_and_alerted(self, alerts):
        with partner_database() as database:
            bound(database)
            sold(database, Decimal("30"))
            sold(database, Decimal("12.34"))
            payout(database, "10", PayoutStatus.PAID)
            response = await request_payout()
            stored = stored_payouts(database)[-1]
        within = InstalledConfig.partners().payout_within_days
        assert (stored.amount_usd, stored.wallet, stored.status) == (Decimal("32.34"), WALLET,
                                                                      PayoutStatus.REQUESTED)
        assert response.value.payout.uuid == stored.uuid and response.value.payout_within_days == within
        assert markers(alerts) == ["PARTNER_PAYOUT_REQUESTED"]
        assert alerts.await_args.kwargs == {
            "request": stored.uuid, "campaign": CAMPAIGN, "amount": "32.34 USD", "wallet": WALLET,
            "pay_by": f"{stored.due_by(within):%Y-%m-%d}"}

    async def test_without_a_wallet_nothing_is_requested(self, alerts):
        with partner_database() as database:
            bound(database, wallet=None)
            sold(database, Decimal("50"))
            assert isinstance(error_of(await request_payout()), PayoutNotAvailable)
            assert not stored_payouts(database) and not alerts.await_count

    async def test_with_a_stored_trc20_wallet_nothing_is_requested(self, alerts):
        with partner_database() as database:
            bound(database, wallet=TRC20_WALLET)
            sold(database, Decimal("50"))
            assert isinstance(error_of(await request_payout()), PayoutNotAvailable)
            assert not stored_payouts(database) and not alerts.await_count
            value = (await overview()).value
        assert (value.payout_state, value.wallet, value.wallet_outdated) == (PayoutState.NO_WALLET, None, True)

    async def test_a_usdc_wallet_set_over_a_trc20_one_is_requested_to(self, alerts):
        with partner_database() as database:
            bound(database, wallet=TRC20_WALLET)
            sold(database, Decimal("50"))
            await set_wallet(WALLET)
            await request_payout()
            (stored,) = stored_payouts(database)
        assert stored.wallet == WALLET

    async def test_below_the_minimum_nothing_is_requested(self, alerts):
        with partner_database() as database:
            bound(database)
            sold(database, MINIMUM - Decimal("0.01"))
            assert isinstance(error_of(await request_payout()), PayoutNotAvailable)
            assert not stored_payouts(database)

    async def test_exactly_the_minimum_is_requested(self, alerts):
        with partner_database() as database:
            bound(database)
            sold(database, MINIMUM)
            assert not (await request_payout()).has_errors()

    async def test_a_minimum_from_the_catalogue(self, alerts):
        with partner_database() as database, partner_terms(minimum_payout_usd=100):
            bound(database)
            sold(database, Decimal("99.99"))
            assert isinstance(error_of(await request_payout()), PayoutNotAvailable)

    async def test_a_share_not_payable_yet_cannot_be_requested(self, alerts):
        with partner_database() as database:
            bound(database)
            sold(database, Decimal("500"), at=datetime.now(UTC))
            assert isinstance(error_of(await request_payout()), PayoutNotAvailable)

    async def test_a_second_request_while_one_is_open_is_refused(self, alerts):
        with partner_database(indexed=True) as database:
            bound(database)
            sold(database, Decimal("50"))
            await request_payout()
            sold(database, Decimal("50"))
            assert isinstance(error_of(await request_payout()), PayoutNotAvailable)
            assert len(stored_payouts(database)) == 1

    async def test_of_two_requests_at_once_the_index_of_open_requests_keeps_one(self, alerts):
        with partner_database(indexed=True) as database:
            bound(database)
            sold(database, Decimal("50"))
            # Both read the balance before either writes: only the unique index of open requests tells them apart.
            reads = asyncio.Barrier(2)
            overview_of = RequestPartnerPayoutUseCase.overview_of.__func__

            async def overview_then_wait(cls, *args):
                read = await overview_of(cls, *args)
                await reads.wait()
                return read

            with patch.object(RequestPartnerPayoutUseCase, "overview_of", classmethod(overview_then_wait)):
                first, second = await asyncio.gather(request_payout(), request_payout())
            assert sorted([first.has_errors(), second.has_errors()]) == [False, True]
            assert isinstance((first if first.has_errors() else second).get_error(), PayoutNotAvailable)
            assert len(stored_payouts(database)) == 1
            assert markers(alerts) == ["PARTNER_PAYOUT_REQUESTED"]

    async def test_after_a_payout_only_what_came_since_is_requested(self, alerts, customer_bot):
        with partner_database() as database:
            bound(database)
            sold(database, Decimal("50"))
            first = (await request_payout()).value.payout
            await paid(first.uuid)
            sold(database, Decimal("25"))
            second = (await request_payout()).value.payout
        assert (first.amount_usd, second.amount_usd) == (50, 25)

    async def test_after_a_rejection_the_amount_can_be_requested_again(self, alerts, customer_bot):
        with partner_database() as database:
            bound(database)
            sold(database, Decimal("50"))
            first = (await request_payout()).value.payout
            await rejected(first.uuid)
            second = (await request_payout()).value.payout
        assert second.amount_usd == 50 and second.uuid != first.uuid

    async def test_a_refund_after_a_payout_leaves_the_balance_short_until_it_is_earned_back(self, alerts,
                                                                                         customer_bot):
        with partner_database() as database:
            bound(database)
            sold(database, Decimal("50"))
            await paid((await request_payout()).value.payout.uuid)
            sold(database, Decimal("-30"))
            sold(database, Decimal("40"))
            assert (await overview()).value.available_usd == 10
            assert isinstance(error_of(await request_payout()), PayoutNotAvailable)


@pytest.mark.asyncio
class TestOperatorDecisions:

    async def test_open_requests_with_the_overdue_ones_flagged(self):
        within = InstalledConfig.partners().payout_within_days
        with partner_database() as database:
            old = payout(database, "50", at=datetime.now(UTC) - timedelta(days=within, hours=1))
            new = payout(database, "20", at=datetime.now(UTC), campaign_id=OTHER_CAMPAIGN)
            payout(database, "10", PayoutStatus.PAID)
            payout(database, "10", PayoutStatus.REJECTED)
            value = (await OpenPartnerPayoutsUseCase().execute(OpenPayoutsRequest())).value
        assert value.payout_within_days == within
        assert [(listed.payout.uuid, listed.overdue) for listed in value.payouts] == [(old.uuid, True),
                                                                                      (new.uuid, False)]
        assert value.payouts[1].due_by == new.due_by(within)
        assert [listed.flags for listed in value.payouts] == [[], []]

    async def test_an_open_request_to_a_trc20_wallet_is_flagged_and_cannot_be_marked_paid(self, customer_bot):
        with partner_database() as database:
            bound(database)
            request = payout(database, "50", wallet=TRC20_WALLET)
            (listed,) = (await OpenPartnerPayoutsUseCase().execute(OpenPayoutsRequest())).value.payouts
            assert PayoutFlag.WALLET_NOT_PAYABLE in listed.flags
            assert isinstance(error_of(await paid(request.uuid)), InvalidWallet)
            assert stored_payouts(database)[0].status == PayoutStatus.REQUESTED
            assert not (await rejected(request.uuid, reason="set a USDC address")).has_errors()

    async def test_paid_records_the_transaction_and_tells_the_partner(self, customer_bot):
        with partner_database() as database:
            bound(database)
            request = payout(database, "50")
            response = await paid(request.uuid, tx_hash=f" {TX} ")
            (stored,) = stored_payouts(database)
        assert (stored.status, stored.tx_hash, stored.decided_by) == (PayoutStatus.PAID, TX, "op")
        assert stored.decided_at is not None and response.value.partner_notified
        call = customer_bot.send_message.await_args.kwargs
        assert call["chat_id"] == PARTNER_ID
        assert call["text"] == notice_text(TelegramNotice.PARTNER_PAYOUT_PAID, "en", amount="50.00 USD",
                                           wallet=WALLET, tx=TX)
        customer_bot.close.assert_awaited_once()

    async def test_rejected_records_the_reason_and_tells_the_partner(self, customer_bot):
        with partner_database() as database:
            bound(database)
            request = payout(database, "50")
            response = await rejected(request.uuid, reason="<b>wallet</b> frozen")
            (stored,) = stored_payouts(database)
        assert (stored.status, stored.reason, stored.decided_by) == (PayoutStatus.REJECTED, "<b>wallet</b> frozen",
                                                                     "op")
        assert response.value.partner_notified
        text = customer_bot.send_message.await_args.kwargs["text"]
        assert "&lt;b&gt;wallet&lt;/b&gt; frozen" in text, "the reason adds no markup"

    @pytest.mark.parametrize("tx_hash", ["0x" + "a" * 63, "0x" + "z" * 64, "a" * 64])
    async def test_paid_needs_a_polygon_transaction_id(self, customer_bot, tx_hash):
        with partner_database() as database:
            request = payout(database, "50")
            assert isinstance(error_of(await paid(request.uuid, tx_hash=tx_hash)), InvalidTransactionHash)
            assert stored_payouts(database)[0].status == PayoutStatus.REQUESTED

    async def test_an_unknown_request_is_not_found(self, customer_bot):
        with partner_database():
            assert isinstance(error_of(await paid(uuid4())), PayoutNotFound)
            assert isinstance(error_of(await rejected(uuid4())), PayoutNotFound)

    async def test_a_decided_request_is_not_decided_again(self, customer_bot):
        with partner_database() as database:
            bound(database)
            request = payout(database, "50")
            await paid(request.uuid)
            assert isinstance(error_of(await paid(request.uuid, tx_hash="0x" + "b" * 64)), PayoutNotOpen)
            assert isinstance(error_of(await rejected(request.uuid)), PayoutNotOpen)
            (stored,) = stored_payouts(database)
        assert (stored.status, stored.tx_hash) == (PayoutStatus.PAID, TX)
        customer_bot.send_message.assert_awaited_once()

    async def test_a_partner_who_cannot_be_reached_is_reported(self, customer_bot):
        customer_bot.send_message.side_effect = TelegramDeliveryError("status=403")
        with partner_database() as database:
            bound(database)
            response = await paid(payout(database, "50").uuid)
        assert not response.has_errors() and not response.value.partner_notified

    async def test_a_campaign_without_a_partner_is_not_told(self, customer_bot):
        with partner_database() as database:
            response = await paid(payout(database, "50").uuid)
        assert not response.value.partner_notified and not customer_bot.send_message.await_count


@pytest.mark.asyncio
class TestOperatorBot:

    @staticmethod
    def message() -> MagicMock:
        return MagicMock(answer=AsyncMock(), from_user=MagicMock(username="anna_operator", id=1))

    @staticmethod
    def answered(message: MagicMock) -> str:
        return "\n".join(call.args[0] for call in message.answer.await_args_list)

    async def test_partner_invite_answers_the_link(self):
        message = self.message()
        with partner_database() as database, patch("settings.Settings.TELEGRAM_CUSTOMER_BOT_USERNAME", BOT):
            await partner_handlers.cmd_partner_invite(message, CommandObject(args=CAMPAIGN))
            (stored,) = [PartnerInvite.model_validate(doc) for doc in database[PartnerInvite.identity()].docs]
        assert f"https://t.me/{BOT}?start={INVITE_START_PREFIX}" in self.answered(message)
        assert stored.created_by == "anna_operator"

    @pytest.mark.parametrize("args", [None, "", f"{CAMPAIGN} extra"])
    async def test_partner_invite_usage(self, args):
        message = self.message()
        await partner_handlers.cmd_partner_invite(message, CommandObject(args=args))
        assert self.answered(message).startswith("Usage: /partner_invite")

    async def test_partner_invite_refused(self):
        message = self.message()
        with partner_database(), patch("settings.Settings.TELEGRAM_CUSTOMER_BOT_USERNAME", BOT):
            await partner_handlers.cmd_partner_invite(message, CommandObject(args=NOT_A_PARTNER))
        assert self.answered(message) == "No invite: Not a partner campaign"

    async def test_payouts_lists_the_open_requests(self):
        message = self.message()
        within = InstalledConfig.partners().payout_within_days
        with partner_database() as database:
            old = payout(database, "50", at=datetime.now(UTC) - timedelta(days=within + 1))
            await partner_handlers.cmd_payouts(message)
        text = self.answered(message)
        assert "Open payout requests</b>: 1, 1 overdue" in text
        assert f"<code>{old.uuid}</code>: <code>{CAMPAIGN}</code> 50.00 USD to <code>{WALLET}</code>" in text
        assert "OVERDUE since" in text

    async def test_payouts_with_none_open(self):
        message = self.message()
        with partner_database():
            await partner_handlers.cmd_payouts(message)
        assert self.answered(message).endswith("\nNone")

    async def test_payout_paid(self, customer_bot):
        message = self.message()
        with partner_database() as database:
            bound(database)
            request = payout(database, "50")
            await partner_handlers.cmd_payout_paid(message, CommandObject(args=f"{request.uuid} {TX}"))
            assert stored_payouts(database)[0].decided_by == "anna_operator"
        assert f"paid by <code>{TX}</code>; the partner was told" in self.answered(message)

    @pytest.mark.parametrize("args", [None, "not-a-uuid " + TX, str(uuid4())])
    async def test_payout_paid_usage(self, args):
        message = self.message()
        await partner_handlers.cmd_payout_paid(message, CommandObject(args=args))
        assert self.answered(message).startswith("Usage: /payout_paid")

    async def test_payout_paid_refused(self, customer_bot):
        message = self.message()
        with partner_database():
            await partner_handlers.cmd_payout_paid(message, CommandObject(args=f"{uuid4()} {TX}"))
        assert self.answered(message) == "Not marked paid: Payout request not found"

    async def test_payout_reject_takes_the_rest_of_the_line_as_the_reason(self, customer_bot):
        message = self.message()
        customer_bot.send_message.side_effect = TelegramDeliveryError("status=403")
        with partner_database() as database:
            bound(database)
            request = payout(database, "50")
            await partner_handlers.cmd_payout_reject(message, CommandObject(args=f"{request.uuid} wrong network"))
            assert stored_payouts(database)[0].reason == "wrong network"
        assert "rejected: wrong network; the partner was NOT told" in self.answered(message)

    @pytest.mark.parametrize("args", [None, str(uuid4()), f"{uuid4()}  ", "nope reason"])
    async def test_payout_reject_usage(self, args):
        message = self.message()
        await partner_handlers.cmd_payout_reject(message, CommandObject(args=args))
        assert self.answered(message).startswith("Usage: /payout_reject")

