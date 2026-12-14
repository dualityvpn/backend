"""The partner report: per partner campaign, the period's code entries, sales, refunds, net revenue and share."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from aiogram.filters import CommandObject
from fastapi import FastAPI
from fastapi.testclient import TestClient

from adapters.telegram.handlers import partner as partner_handlers
from adapters.telegram.handlers.base import UsernameWhitelist
from application.web.endpoints import admin as admin_endpoints
from model.partner import PartnerSale, PartnerSaleKind, SaleRevenue
from settings import Settings
from tests.partner.partners import (CAMPAIGN, NOT_A_PARTNER, OTHER_CAMPAIGN, REVENUE, a_sale, entered_code,
                                   partner_database, partner_terms)
from usecases.api.admin.partners import stats as stats_module
from usecases.api.admin.partners.stats import PartnerStatsUseCase
from usecases.api.partner.models import PartnerStatsRequest

ADMIN = (Settings.MANAGEMENT_USER, Settings.MANAGEMENT_PASSWORD)
TODAY = datetime(2027, 2, 10, 9, 0, tzinfo=UTC)
NOVEMBER = PartnerStatsRequest(start=date(2026, 11, 1), end=date(2026, 12, 1))
IN_NOVEMBER = datetime(2026, 11, 20, tzinfo=UTC)


def store(database, *sales: PartnerSale) -> None:
    database[PartnerSale.identity()].docs.extend(sale.serialize() for sale in sales)


class OnToday(datetime):
    @classmethod
    def now(cls, tz=None) -> datetime:
        return TODAY


@pytest.fixture
def today(monkeypatch):
    """The report is made on TODAY."""
    monkeypatch.setattr(stats_module, "datetime", OnToday)
    return TODAY


async def report(request: PartnerStatsRequest = NOVEMBER):
    response = await PartnerStatsUseCase().execute(request)
    assert not response.has_errors(), response.get_error()
    return response.value


@pytest.mark.asyncio
class TestPayableBefore:

    @pytest.mark.parametrize("now,payable", [
        (datetime(2027, 1, 14, 23, 59, tzinfo=UTC), False),  # November ended 44 days and a minute ago
        (datetime(2027, 1, 15, 0, 0, tzinfo=UTC), True),  # 45 days after 1 December 00:00
    ])
    def test_a_sale_is_payable_the_delay_after_the_end_of_its_month(self, now, payable):
        sale_at = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)

        assert (sale_at < stats_module.payable_before(now, 45)) is payable

    def test_the_last_moment_of_a_month_waits_as_long_as_its_first(self):
        cutoff = stats_module.payable_before(datetime(2027, 1, 15, tzinfo=UTC), 45)

        assert cutoff == datetime(2026, 12, 1, tzinfo=UTC)
        assert datetime(2026, 11, 1, tzinfo=UTC) < cutoff and datetime(2026, 11, 30, 23, 59, tzinfo=UTC) < cutoff
        assert not datetime(2026, 12, 1, tzinfo=UTC) < cutoff

    @pytest.mark.parametrize("now,payable", [
        (datetime(2027, 2, 14, 23, 59, tzinfo=UTC), False),
        (datetime(2027, 2, 15, 0, 0, tzinfo=UTC), True),  # 45 days after 1 January 00:00
    ])
    def test_december_is_payable_the_delay_after_the_new_year(self, now, payable):
        assert (datetime(2026, 12, 31, 23, 59, tzinfo=UTC) < stats_module.payable_before(now, 45)) is payable

    async def test_a_december_report_made_in_february_pays_december(self, monkeypatch):
        class OnFifteenthOfFebruary(datetime):
            @classmethod
            def now(cls, tz=None) -> datetime:
                return datetime(2027, 2, 15, 9, 0, tzinfo=UTC)

        monkeypatch.setattr(stats_module, "datetime", OnFifteenthOfFebruary)
        with partner_terms(payout_delay_days=45, minimum_payout_usd=1), partner_database() as database:
            store(database, a_sale(at=datetime(2026, 12, 31, 23, 59, tzinfo=UTC), share_usd=Decimal("3.00")))
            value = await report(PartnerStatsRequest.of_month("2026-12"))

        (campaign,) = value.campaigns
        assert (value.start, value.end) == (date(2026, 12, 1), date(2027, 1, 1))
        assert value.payable_before == datetime(2027, 1, 1, tzinfo=UTC)
        assert (campaign.payable_usd, campaign.payout_due) == (Decimal("3.00"), True)


class TestPeriod:

    def test_without_dates_it_is_the_last_full_month(self):
        assert PartnerStatsRequest().period(date(2027, 1, 5)) == (date(2026, 12, 1), date(2027, 1, 1))
        assert PartnerStatsRequest().period(date(2026, 3, 31)) == (date(2026, 2, 1), date(2026, 3, 1))

    def test_a_month_is_its_days(self):
        assert PartnerStatsRequest.of_month("2026-12").period(date(2027, 6, 1)) == (date(2026, 12, 1),
                                                                                   date(2027, 1, 1))

    @pytest.mark.parametrize("fields", [{"start": date(2026, 11, 1)}, {"start": date(2026, 11, 2),
                                                                       "end": date(2026, 11, 1)}])
    def test_half_or_backward_period_is_refused(self, fields):
        with pytest.raises(ValueError):
            PartnerStatsRequest(**fields)


@pytest.mark.asyncio
class TestReport:

    async def test_a_campaign_counts_its_entries_payers_sales_refunds_and_net(self, today):
        payer, other = uuid4(), uuid4()
        with partner_database() as database:
            entered_code(database, payer, IN_NOVEMBER)
            entered_code(database, other, IN_NOVEMBER)
            entered_code(database, uuid4(), datetime(2026, 10, 31, 23, 59, tzinfo=UTC))
            refunded = a_sale(user_id=payer, at=IN_NOVEMBER, transaction_id="tx-a")
            store(database, refunded, a_sale(user_id=payer, at=IN_NOVEMBER, transaction_id="tx-b"),
                  a_sale(user_id=other, at=IN_NOVEMBER),
                  a_sale(user_id=payer, at=IN_NOVEMBER + timedelta(days=2), kind=PartnerSaleKind.REFUND,
                         revenue=REVENUE.negated(), transaction_id="tx-a"),
                  a_sale(at=datetime(2026, 12, 1, tzinfo=UTC)))
            value = await report()

        (campaign,) = value.campaigns
        net = REVENUE.net_revenue_usd * 2
        assert (campaign.campaign_id, campaign.accounts_entered, campaign.paying_accounts) == (CAMPAIGN, 2, 2)
        assert (campaign.sales, campaign.refunds, campaign.net_revenue_usd, campaign.share_usd) == (3, 1, net, net)
        assert (value.start, value.end) == (NOVEMBER.start, NOVEMBER.end)

    async def test_campaigns_are_reported_apart_and_with_entries_only(self, today):
        with partner_database() as database:
            entered_code(database, uuid4(), IN_NOVEMBER, campaign_id=OTHER_CAMPAIGN)
            entered_code(database, uuid4(), IN_NOVEMBER, campaign_id=NOT_A_PARTNER)
            store(database, a_sale(at=IN_NOVEMBER))
            value = await report()

        assert [(c.campaign_id, c.sales, c.accounts_entered) for c in value.campaigns] == [(CAMPAIGN, 1, 0),
                                                                                          (OTHER_CAMPAIGN, 0, 1)]

    async def test_only_entries_whose_month_ended_the_delay_ago_are_payable(self, today):
        with partner_terms(minimum_payout_usd=1) as terms:
            # TODAY less the delay falls in a month: the months before it ended at least the delay ago.
            month_start = (TODAY - timedelta(days=terms.payout_delay_days)).replace(day=1, hour=0)
            with partner_database() as database:
                store(database, a_sale(at=month_start - timedelta(seconds=1), share_usd=Decimal("2.00")),
                      a_sale(at=month_start, share_usd=Decimal("0.60")))
                value = await report(PartnerStatsRequest(start=date(2026, 10, 1), end=date(2027, 2, 1)))

        (campaign,) = value.campaigns
        assert (campaign.share_usd, campaign.payable_usd, campaign.payout_due) == (Decimal("2.60"),
                                                                                   Decimal("2.00"), True)
        assert value.payable_before == month_start
        assert (value.full_share_payments, value.later_share_percent) == (terms.full_share_payments,
                                                                          terms.later_share_percent)

    async def test_a_payable_share_under_the_minimum_is_not_due(self, today):
        with partner_terms(minimum_payout_usd=1000), partner_database() as database:
            store(database, a_sale(at=IN_NOVEMBER))
            (campaign,) = (await report()).campaigns

        assert campaign.payable_usd > 0 and campaign.payout_due is False

    async def test_a_payment_without_revenue_is_no_sale_and_no_payer(self, today):
        nothing = SaleRevenue(price_usd=Decimal(0), proceeds_usd=Decimal(0), net_revenue_usd=Decimal(0))
        zero = a_sale(at=IN_NOVEMBER, revenue=nothing).model_copy(update={"payment_number": None,
                                                                          "share_percent": 0.0})
        with partner_database() as database:
            store(database, zero)
            (campaign,) = (await report()).campaigns

        assert (campaign.sales, campaign.paying_accounts, campaign.share_usd) == (0, 0, Decimal(0))

    async def test_a_period_without_anything_is_empty(self, today):
        with partner_database():
            assert (await report()).campaigns == []


@pytest.mark.asyncio
class TestOperatorBot:

    @staticmethod
    def message() -> MagicMock:
        return MagicMock(answer=AsyncMock())

    async def test_the_report_names_campaigns_and_amounts_not_accounts(self, today):
        payer = uuid4()
        message = self.message()
        with partner_database() as database:
            entered_code(database, payer, IN_NOVEMBER)
            store(database, a_sale(user_id=payer, at=IN_NOVEMBER))
            await partner_handlers.cmd_partner_stats(message, CommandObject(args="2026-11"))

        (text,), sent = message.answer.await_args
        assert sent["parse_mode"] == "HTML"
        assert "2026-11-01 to 2026-11-30" in text and CAMPAIGN in text
        assert f"net {REVENUE.net_revenue_usd:.2f} USD" in text
        assert str(payer) not in text and "@" not in text

    async def test_without_a_month_it_is_the_last_full_month(self, today):
        message = self.message()
        with partner_database():
            await partner_handlers.cmd_partner_stats(message, CommandObject(args=None))

        (text,), _ = message.answer.await_args
        assert "2027-01-01 to 2027-01-31" in text and "No partner code entries or sales" in text

    @pytest.mark.parametrize("args", ["november", "2026-13", "2026-11 2026-12"])
    async def test_a_wrong_month_gets_the_usage(self, args):
        message = self.message()
        await partner_handlers.cmd_partner_stats(message, CommandObject(args=args))

        (text,), _ = message.answer.await_args
        assert text.startswith("Usage: /partner_stats")

    def test_the_command_is_for_super_users_only(self):
        (whitelist,) = [f.callback for f in partner_handlers.router.message._handler.filters
                        if isinstance(f.callback, UsernameWhitelist)]
        assert whitelist.allowed == {UsernameWhitelist.normalize(u) for u in Settings.TELEGRAM_SUPER_USERS}


class TestEndpoint:

    @pytest.fixture
    def client(self) -> TestClient:
        app = FastAPI()
        app.include_router(admin_endpoints.router_v1)
        return TestClient(app)

    def test_the_report_needs_the_admin_credential(self, client):
        with patch.object(admin_endpoints.PartnerStatsUseCase, "execute", new=AsyncMock()) as execute:
            assert client.get("/v1/admin/partners/stats").status_code == 401
            assert client.get("/v1/admin/partners/stats", auth=("intruder", "guess")).status_code == 401
        execute.assert_not_awaited()

    def test_the_admin_gets_the_period_asked(self, client, today):
        with partner_database() as database:
            store(database, a_sale(at=IN_NOVEMBER))
            response = client.get("/v1/admin/partners/stats", auth=ADMIN,
                                  params={"start": "2026-11-01", "end": "2026-12-01"})

        assert response.status_code == 200, response.text
        (campaign,) = response.json()["data"]["campaigns"]
        assert (campaign["campaign_id"], campaign["sales"]) == (CAMPAIGN, 1)
