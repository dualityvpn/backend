"""
The voucher collections and the accounts in memory behind the real repository, the voucher of a key,
and a grant that records what it gave.
"""
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from typing import Iterator
from uuid import UUID, uuid4

import pytest
from duality_config.catalog import CatalogEntry

from model.account import UserAccount
from model.account.account import ProfileTier
from model.voucher import WHOLESALE_CURRENCY, VoucherBatch, VoucherKey, VoucherStatus, new_voucher_key
from sdk.repository.mongo import MongoRepository
from sdk.usecase import ApplicationError
from tests.fakes.accounts import Accounts
from tests.fakes.catalog import BASIC_YEAR
from tests.fakes.mongo import FakeDatabase
from usecases.api.voucher.grant import voucher_period_end

BASE = "usecases.api.voucher.base"
PROFILE = "usecases.api.profile.base"

# What a reseller pays for one key in these tests: below every retail price, so the two are told apart.
WHOLESALE_PRICE = Decimal("0.50")


@contextmanager
def voucher_database() -> Iterator[FakeDatabase]:
    """The voucher collections and the accounts (``find_user``) in one in-memory database."""
    database = FakeDatabase()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(f"{BASE}.get_voucher_key_storage",
                      lambda: MongoRepository(gateway=database, instance=VoucherKey))
        patch.setattr(f"{BASE}.get_voucher_batch_storage",
                      lambda: MongoRepository(gateway=database, instance=VoucherBatch))
        patch.setattr(f"{PROFILE}.get_user_storage",
                      lambda: MongoRepository(gateway=database, instance=UserAccount))
        yield database


def stored_account(database: FakeDatabase, tier: ProfileTier = ProfileTier.FREE,
                         active_until: datetime | None = None, access_level_id: str | None = None) -> UUID:
    """An active account on ``tier`` (free by default), stored as the repository stores it; its uuid."""
    account = Accounts.with_tier(tier=tier, active_until=active_until, access_level_id=access_level_id)
    database[UserAccount.identity()].docs.append(account.serialize())
    return account.uuid


def a_voucher(product_id: str = BASIC_YEAR.id, status: VoucherStatus = VoucherStatus.ACTIVE,
              **fields) -> VoucherKey:
    """A key of a batch of ``product_id``, sold at WHOLESALE_PRICE unless ``fields`` say otherwise."""
    fields = {"wholesale_price": WHOLESALE_PRICE, "wholesale_currency": WHOLESALE_CURRENCY, **fields}
    return VoucherKey(key=new_voucher_key(), product_id=product_id, batch_id=uuid4(), reseller="shop-1",
                      status=status, **fields)


def stored_keys(database: FakeDatabase) -> list[VoucherKey]:
    return [VoucherKey.model_validate(doc) for doc in database[VoucherKey.identity()].docs]


def stored_key(database: FakeDatabase, key: str) -> VoucherKey:
    (voucher,) = [voucher for voucher in stored_keys(database) if voucher.key == key]
    return voucher


class RecordingGrant:
    """Gives the product's period from the redemption, or fails with ``failure``."""

    def __init__(self, failure: Exception | None = None):
        self.failure = failure
        self.given: list[tuple[VoucherKey, CatalogEntry]] = []

    async def grant(self, voucher: VoucherKey, product: CatalogEntry) -> datetime:
        if self.failure is not None:
            raise self.failure
        self.given.append((voucher, product))
        return voucher_period_end(voucher, product)


ADAPTY_DOWN = ApplicationError(status=503, message="down", error_source="adapty")
