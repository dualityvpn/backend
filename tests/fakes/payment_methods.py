"""
A payment method of the catalogue with a provider, in memory: the payments collections (with their unique indexes),
the account, Adapty, the lock and the herald. The provider is the test's own (a fake, or a provider package's real one).
"""
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from duality_config.catalog import CatalogEntry, InstalledConfig, PaymentMethod

from model.account.account import UserAccount
from model.payments.external import ExternalPayment
from sdk.repository.mongo import MongoRepository
from tests.fakes.accounts import Accounts, FakeAccountStore
from tests.fakes.locks import FakeLock
from tests.fakes.mongo import IndexedFakeDatabase
from tests.telegram.telegram_fakes import FakeAdapty
from usecases.api.subscription.payment_methods.protocol import (CheckoutOrder, CheckoutSession, PaymentCallback,
                                                                PaymentNotice)
from usecases.api.subscription.payment_methods.providers import PaymentProviders

METHODS = "usecases.api.subscription.payment_methods"
PAYMENT_URL = "https://pay.example.test/checkout/1"


def a_method() -> PaymentMethod:
    """The first payment method of the catalogue that sells a product."""
    catalog = InstalledConfig.catalog()
    return next(method for method in InstalledConfig.payment_methods() if catalog.get_external_products(method.id))


def a_product(method_id: str) -> CatalogEntry:
    """The first product the method sells."""
    return InstalledConfig.catalog().get_external_products(method_id)[0]


def installed(provider=None, method_id: str | None = None):
    """The installed providers: ``provider`` for ``method_id`` (a_method() by default), or none."""
    return patch.object(PaymentProviders, "_installed", {method_id or a_method().id: provider} if provider else {})


class FakeProvider:
    """A provider whose checkouts and callbacks the test decides: a callback's body is the notice to report."""

    def __init__(self):
        self.orders: list[CheckoutOrder] = []
        self.notices: dict[bytes, PaymentNotice] = {}

    async def checkout(self, order: CheckoutOrder) -> CheckoutSession:
        self.orders.append(order)
        return CheckoutSession(payment_url=PAYMENT_URL, external_id=f"ext-{len(self.orders)}")

    async def notice(self, callback: PaymentCallback) -> PaymentNotice:
        return self.notices[callback.body]


def payments_in_memory(database: IndexedFakeDatabase):
    """The ``external_payments`` collection in ``database``."""
    return patch(f"{METHODS}.payments.get_external_payment_storage",
                 lambda: MongoRepository(gateway=database, instance=ExternalPayment))


@dataclass
class PaymentMethodEnvironment:
    database: IndexedFakeDatabase
    accounts: FakeAccountStore
    adapty: FakeAdapty
    herald: MagicMock

    @property
    def payments(self) -> list[ExternalPayment]:
        return [ExternalPayment.model_validate(doc) for doc in self.database["external_payments"].docs]

    def alerts(self, marker: str) -> list[str]:
        """The herald messages of an alert ``marker``."""
        return [call.args[0] for call in self.herald.send_server_event.await_args_list
                if call.args[0].startswith(f"{marker}:")]


@contextmanager
def payment_method_environment(provider, user: UserAccount | None = None,
                               method_id: str | None = None) -> Iterator[PaymentMethodEnvironment]:
    """``provider`` takes the payments of ``method_id`` (a_method() by default) of ``user`` (an account)."""
    database = IndexedFakeDatabase()
    accounts = FakeAccountStore(user or Accounts.with_tier(uuid=uuid4()))
    adapty = FakeAdapty()
    herald = MagicMock()
    herald.send_server_event = AsyncMock()
    with ExitStack() as stack:
        stack.enter_context(payments_in_memory(database))
        stack.enter_context(patch("usecases.api.auth.base.get_user_storage", return_value=accounts))
        stack.enter_context(patch(f"{METHODS}.ledger.DMELock", FakeLock.factory()))
        stack.enter_context(patch("usecases.api.subscription.adapty_purchase.AdaptyClient", adapty.client))
        for module in (f"{METHODS}.ledger", "adapters.telegram.alert"):
            stack.enter_context(patch(f"{module}.get_herald", return_value=herald))
        stack.enter_context(installed(provider, method_id))
        yield PaymentMethodEnvironment(database, accounts, adapty, herald)
