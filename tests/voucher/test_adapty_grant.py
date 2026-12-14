"""
AdaptyVoucherGrant: a redemption registered like a Stars charge, as one non-renewing period of the
custom store `voucher`, at the catalogue's voucher price.
"""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from duality_config.catalog import InstalledConfig, Store

from adapters.adapty.models import SetTransactionResponse
from model.voucher import VoucherKey, VoucherStatus
from sdk.datetimes import add_months
from sdk.usecase import ApplicationError
from tests.fakes.catalog import BASIC_YEAR, Catalogue
from tests.voucher.vouchers import a_voucher
from usecases.api.subscription import adapty_purchase
from usecases.api.voucher.grant import AdaptyVoucherGrant

STORE = Store.VOUCHER


def adapty_answer(access_levels: list[dict]) -> SetTransactionResponse:
    return SetTransactionResponse.model_validate({"app_id": "app", "profile_id": "profile", "total_revenue_usd": 0,
                                                  "access_levels": access_levels})


def redeemed_voucher(**fields) -> VoucherKey:
    return a_voucher(BASIC_YEAR.id, VoucherStatus.REDEEMED, redeemed_at=datetime(2026, 12, 8, 10, tzinfo=UTC),
                     redeemed_by=uuid4(), **fields)


@pytest.fixture
def adapty():
    client = MagicMock(close=AsyncMock())
    register = AsyncMock(return_value=adapty_answer([]))
    with patch.object(adapty_purchase, "adapty_client", return_value=client), \
            patch.object(adapty_purchase, "register_external_purchase", new=register):
        yield register, client


@pytest.mark.asyncio
async def test_a_redemption_is_one_non_renewing_period_of_its_product_on_the_voucher_id(adapty):
    register, client = adapty
    voucher, product = redeemed_voucher(), Catalogue.entry(BASIC_YEAR)

    access_until = await AdaptyVoucherGrant(STORE).grant(voucher, product)

    expected_end = add_months(voucher.redeemed_at, BASIC_YEAR.period_months)
    assert access_until == expected_end
    (passed_client,), call = register.await_args
    assert passed_client is client
    assert call["store"] == STORE
    assert call["user_id"] == voucher.redeemed_by
    assert call["store_product_id"] == product.custom_store_product_id
    assert call["store_transaction_id"] == voucher.uuid.hex != voucher.key
    assert (call["price_value"], call["price_currency"]) == (InstalledConfig.voucher().reported_price,
                                                                 InstalledConfig.voucher().reported_currency)
    assert call["price_value"] != product.price_usd
    assert call["purchased_at"] == voucher.redeemed_at
    terms = call["subscription"]
    assert (terms.original_transaction_id, terms.renews, terms.expires_at) == (voucher.uuid.hex, False, expected_end)
    assert voucher.key not in repr(call)
    client.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_the_end_adapty_reports_active_is_the_one_returned(adapty):
    register, _ = adapty
    product = Catalogue.entry(BASIC_YEAR)
    reported = datetime.now(UTC) + timedelta(days=400)
    register.return_value = adapty_answer([{
        "access_level_id": product.access_level, "store": STORE.value,
        "store_product_id": product.custom_store_product_id, "expires_at": reported.isoformat(), "is_active": True,
    }])

    assert await AdaptyVoucherGrant(STORE).grant(redeemed_voucher(), product) == reported


@pytest.mark.asyncio
async def test_adapty_refusing_is_raised_and_the_client_closed(adapty):
    register, client = adapty
    register.side_effect = ApplicationError(status=400, message="unknown store", error_source="adapty")

    with pytest.raises(ApplicationError):
        await AdaptyVoucherGrant(STORE).grant(redeemed_voucher(), Catalogue.entry(BASIC_YEAR))
    client.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_adapty_gets_the_catalogues_voucher_price_not_the_wholesale_one(adapty):
    register, _ = adapty
    voucher = redeemed_voucher(wholesale_price=Decimal("12.34"), wholesale_currency="EUR")

    await AdaptyVoucherGrant(STORE).grant(voucher, Catalogue.entry(BASIC_YEAR))

    _, call = register.await_args
    assert (call["price_value"], call["price_currency"]) == (InstalledConfig.voucher().reported_price,
                                                                 InstalledConfig.voucher().reported_currency)
