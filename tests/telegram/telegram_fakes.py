"""What the Telegram tests share: signed initData, fakes of the stores, Adapty and Redis, and time helpers."""
import copy
import hashlib
import hmac
import json
import re
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from time import time
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode
from uuid import UUID, uuid4

from duality_config.catalog import CatalogBuilder, InstalledConfig, Product, ProductCatalog, TelegramStars

from model.account.account import ProfileTier, UserAccount
from model.payments.telegram_stars import StarsPaymentStatus, TelegramStarsPayment
from model.vpn.access import (
    ServerAccess, TLSRouteConfig, VPNAUserAccess, VPNTrojanClientConfig, VPNXrayDualityClientConfig, WSRouteConfig,
)
from model.vpn.protocols import VPNProtocol
from model.vpn.server import VPNServer, VPNXRAYDualityNodeManagement, VPNXrayDualityTrojanMode
from sdk.security.model import Token
from tests.fakes.accounts import Accounts, FakeAccountStore
from tests.fakes.catalog import BASIC_YEAR, PREMIUM_YEAR, STARS_PRODUCT, Catalogue
from tests.fakes.locks import FakeLock
from usecases.api.partner.follower_discount import FollowerDiscountResponse, FollowerDiscountUseCase

BOT_TOKEN = "123456:TEST-customer-bot-token"
WEBHOOK_SECRET = "test-webhook-secret_0123456789-abcdef"
MINI_APP_URL = "https://app.example.test/tg"
TELEGRAM_ID = 424242


def sign_init_data(fields: dict, bot_token: str = BOT_TOKEN) -> str:
    """Build initData the way Telegram does: sign the fields, append the hash."""
    data_check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    signature = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": signature})


def make_init_data(
        telegram_id: int = TELEGRAM_ID,
        auth_date: int | None = None,
        bot_token: str = BOT_TOKEN,
        language_code: str = "ru",
        start_param: str | None = None,
        **user_fields,
) -> str:
    user = {"id": telegram_id, "first_name": "Тест", "language_code": language_code, **user_fields}
    fields = {
        "query_id": "AAF0",
        "user": json.dumps(user, ensure_ascii=False, separators=(",", ":")),
        "auth_date": str(int(time()) if auth_date is None else auth_date),
    }
    if start_param is not None:
        fields["start_param"] = start_param
    return sign_init_data(fields, bot_token=bot_token)


class FakeUserStorage:
    """In-memory user collection: create, get_single by the test's lookup, and recorded updates."""

    def __init__(self, existing=None):
        self.existing = existing
        self.created = []
        self.updates = []
        self.create = AsyncMock(side_effect=self._create)
        self.update = AsyncMock(side_effect=self._update)
        self.update_custom = AsyncMock(side_effect=self._update_custom)
        self.get_single = AsyncMock(side_effect=self._get_single)

    async def _create(self, item):
        self.created.append(item)
        self.existing = item

    async def _update(self, item, spec, upsert=True, custom_update_set=None):
        self.updates.append({"item": item, "upsert": upsert, "custom_update_set": custom_update_set})

    async def _update_custom(self, spec, custom_update_set):
        self.updates.append({"spec": spec, "custom_update_set": custom_update_set})

    async def _get_single(self, spec=None, sort=None):
        return self.existing


UTC = timezone.utc
STARS = "usecases.api.subscription.telegram_stars"

# The product the catalogue sells for Stars and its price.
STARS_PRICE = Catalogue.stars_price(STARS_PRODUCT)
# The catalogue as it is: the one product it sells for Stars.
STARS_PRICES_AS_SOLD = {STARS_PRODUCT.id: STARS_PRICE}
# The bot selling several subscriptions: the Stars product and two yearly ones, at its Stars per dollar.
STARS_PRICES = {
    product.id: round(product.price_usd * STARS_PRICE / STARS_PRODUCT.price_usd)
    for product in (STARS_PRODUCT, BASIC_YEAR, PREMIUM_YEAR)
}


def config_products_with_stars(prices: dict[str, int] = STARS_PRICES) -> list[Product]:
    """The catalogue's products with exactly these Stars prices (STARS_PRICES by default)."""
    return [
        replace(product, stores=replace(
            product.stores,
            telegram_stars=TelegramStars(price_stars=prices[product.id]) if product.id in prices else None,
        ))
        for product in InstalledConfig.products()
    ]


def stars_catalog(prices: dict[str, int] = STARS_PRICES) -> ProductCatalog:
    return CatalogBuilder(config_products_with_stars(prices)).build()


# The account the tests' invoices are made for (telegram_user's default id).
OWNER = UUID("0b0e7a5c-9d3f-4c1e-8a2b-6d7e9f001122")


def payload(product_id: str = STARS_PRODUCT.id, owner: UUID = OWNER) -> str:
    """The invoice payload of ``product_id`` for ``owner``, as the backend writes it into an invoice."""
    from usecases.api.subscription.telegram_stars.payload import InvoicePayload
    return str(InvoicePayload(product_id, owner))


def telegram_user(**tier) -> UserAccount:
    tier.setdefault("uuid", OWNER)
    user = Accounts.with_tier(**tier)
    user.telegram_id = TELEGRAM_ID
    user.language_code = "ru"
    user.email = f"tg{TELEGRAM_ID}@telegram.invalid"
    return user


def with_subscription(user: UserAccount, active_until: datetime, level: str = "basic") -> UserAccount:
    """Give the account a timed SUBSCRIPTION tier (as any store's purchase writes it)."""
    user.tier.tier = ProfileTier.SUBSCRIPTION
    user.tier.active_until = active_until
    user.tier.access_level_id = level
    return user


class FakePaymentStore:
    """telegram_stars_payments in memory, keyed by charge id; stores serialized documents."""

    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.fail_next_update: Exception | None = None

    async def get_single(self, spec=None, sort=None):
        charge_id = spec.build_query()["$and"][0]["telegram_payment_charge_id"] if spec else None
        doc = self.docs.get(charge_id)
        return TelegramStarsPayment.model_validate(copy.deepcopy(doc)) if doc else None

    async def update(self, item, spec, upsert=True, custom_update_set=None):
        if custom_update_set and custom_update_set.get("$setOnInsert"):
            self.docs.setdefault(item.telegram_payment_charge_id, copy.deepcopy(custom_update_set["$setOnInsert"]))
            return
        if custom_update_set and custom_update_set.get("$set"):
            doc = self.docs.get(item.telegram_payment_charge_id)
            if doc is not None:
                doc.update(copy.deepcopy(custom_update_set["$set"]))
            elif upsert:
                self.docs[item.telegram_payment_charge_id] = item.serialize()
            return
        self.docs[item.telegram_payment_charge_id] = item.serialize()

    async def list(self, spec=None, sort=None, limit=0, skip=0):
        """Understands the queries the code makes: equality, $in, $ne and $lt, and a sort."""
        query: dict = {}
        for part in spec.build_query()["$and"]:
            query.update(part)
        docs = [doc for doc in self.docs.values() if all(matches(doc.get(key), condition)
                                                         for key, condition in query.items())]
        for field, direction in reversed(sort or []):
            docs.sort(key=lambda doc: doc[field], reverse=direction < 0)
        return [TelegramStarsPayment.model_validate(copy.deepcopy(doc)) for doc in docs]

    async def update_custom(self, spec, custom_update_set):
        """update_many: ``$set`` on every document matching ``spec``."""
        query: dict = {}
        for part in spec.build_query()["$and"]:
            query.update(part)
        for doc in self.docs.values():
            if all(matches(doc.get(key), condition) for key, condition in query.items()):
                doc.update(copy.deepcopy(custom_update_set["$set"]))

    def all(self):
        return [TelegramStarsPayment.model_validate(copy.deepcopy(doc)) for doc in self.docs.values()]


def matches(value, condition) -> bool:
    """One condition of a Mongo filter on one stored value."""
    if not isinstance(condition, dict):
        return value == condition
    if "$in" in condition and value not in condition["$in"]:
        return False
    if "$ne" in condition and value == condition["$ne"]:
        return False
    if "$regex" in condition and not re.search(condition["$regex"], value or ""):
        return False
    return "$lt" not in condition or value < condition["$lt"]


class FakeAdapty:
    """
    Adapty's server-side API as the Stars grant uses it: profiles, and one-time
    transactions of a custom store. Like the real one (see the PR's verification),
    a transaction id sent again updates that transaction, and the access level of
    a period product runs one period from the purchase date.
    """

    def __init__(self):
        self.profiles: set[str] = set()
        self.created_profiles: list[str] = []
        self.transactions: dict[str, dict] = {}
        self.calls: list[dict] = []
        self.fail: Exception | None = None
        self.fail_profile: Exception | None = None
        # What setTransaction reports back: the access level active (default) or not reported.
        self.report_access_level = True

    def client(self, **_):
        adapty = self

        class Client:
            async def find_profile(self, user_id):
                if adapty.fail:
                    raise adapty.fail
                return {"profile_id": "p"} if str(user_id) in adapty.profiles else None

            async def create_profile(self, user_id):
                if adapty.fail_profile:
                    raise adapty.fail_profile
                adapty.profiles.add(str(user_id))
                adapty.created_profiles.append(str(user_id))

            async def set_transaction(self, **call):
                from adapters.adapty.models import AccessLevel, SetTransactionResponse
                if adapty.fail:
                    raise adapty.fail
                adapty.calls.append(call)
                adapty.transactions[call["store_transaction_id"]] = call
                product = stars_catalog().get_by_vendor_product_id(call["store_product_id"], call["store"])
                months = product.period_months if product else 1
                purchased = call["purchased_at"]
                subscription = call.get("subscription")
                ends = subscription.expires_at if subscription else purchased + timedelta(days=30 * months)
                return SetTransactionResponse(
                    app_id="app", profile_id="p", total_revenue_usd=call["price_value"],
                    access_levels=[] if not adapty.report_access_level else [AccessLevel(
                        access_level_id=product.access_level if product else "basic",
                        store=call["store"], store_product_id=call["store_product_id"],
                        expires_at=None if call.get("refunded_at") else ends,
                    )],
                )

            async def close(self):
                pass

        return Client()


class StarsEnvironment:
    def __init__(self, accounts, payments, herald, queued, adapty, telegram=None, follower_discount=None):
        self.accounts: FakeAccountStore = accounts
        self.payments: FakePaymentStore = payments
        self.herald = herald
        self.queued = queued
        self.adapty: FakeAdapty = adapty
        # The customer bot client renewals are cancelled with (editUserStarSubscription).
        self.telegram = telegram
        # The partner follower's discount the account holds (FollowerDiscountUseCase.follower_discount_of): none.
        self.follower_discount: AsyncMock = follower_discount

    def holds_follower_discount(self, percent: int, telegram_stars: bool = True) -> None:
        """From now on the account holds a partner follower's discount of ``percent``."""
        self.follower_discount.return_value = FollowerDiscountResponse(active=True, percent=percent,
                                                                       telegram_stars=telegram_stars)

    def loses_follower_discount(self) -> None:
        self.follower_discount.return_value = FollowerDiscountResponse.none()

    @property
    def user(self) -> UserAccount:
        return self.accounts.user


@contextmanager
def stars_environment(user: UserAccount | None):
    """
    Everything the Stars grant touches, in memory: the account document (real
    serialisation and $set), the payments, a catalog that has Stars prices, and
    Adapty. The herald and the message queue are recorders.
    """
    accounts = FakeAccountStore(user) if user else FakeAccountStore(Accounts.with_tier())
    if not user:
        accounts.doc = None
    payments = FakePaymentStore()
    herald = MagicMock()
    herald.send_server_event = AsyncMock()
    queued = AsyncMock(return_value=True)
    adapty = FakeAdapty()
    telegram = MagicMock()
    telegram.return_value.edit_user_star_subscription = AsyncMock()
    telegram.return_value.refund_star_payment = AsyncMock()
    telegram.return_value.close = AsyncMock()
    with ExitStack() as stack:
        for module in ("usecases.api.auth.base", "usecases.api.auth.telegram_auth.base",
                       "usecases.api.profile.base", "usecases.api.subscription.adapty_v2.handlers.user_handler"):
            stack.enter_context(patch(f"{module}.get_user_storage", return_value=accounts))
        stack.enter_context(patch(f"{STARS}.payments.get_telegram_stars_payment_storage", return_value=payments))
        stack.enter_context(patch("usecases.storage.shortcuts.get_telegram_stars_payment_storage", return_value=payments))
        stack.enter_context(patch(f"{STARS}.registration.DMELock", FakeLock.factory()))
        stack.enter_context(patch("usecases.api.subscription.adapty_purchase.AdaptyClient", adapty.client))
        stack.enter_context(patch(f"{STARS}.renewal.TelegramCustomerBotClient", telegram))
        stack.enter_context(patch(f"{STARS}.refund.TelegramCustomerBotClient", telegram))
        packages = MagicMock()
        packages.return_value.reset_to_default = AsyncMock(return_value=(None, None))
        stack.enter_context(patch(f"{STARS}.void.PackageHandler", packages))
        for module in (f"{STARS}.grant", f"{STARS}.void", "adapters.telegram.alert"):
            stack.enter_context(patch(f"{module}.get_herald", return_value=herald))
        stack.enter_context(patch("tasks.notifications.send_telegram.SendTelegramEvent.raise_background", new=queued))
        stack.enter_context(patch.object(InstalledConfig, "catalog", return_value=stars_catalog()))
        follower_discount = AsyncMock(return_value=FollowerDiscountResponse.none())
        stack.enter_context(patch.object(FollowerDiscountUseCase, "follower_discount_of", follower_discount))
        yield StarsEnvironment(accounts, payments, herald, queued, adapty, telegram, follower_discount)


DAY = timedelta(days=1)


def now() -> datetime:
    return datetime.now(UTC)


def access_token(user) -> Token:
    return Token(exp=0, jwt_string="x", scopes=["profile.read", "profile.write"], user_id=user.uuid)


def make_charge(charge_id: str = "c1", **fields) -> TelegramStarsPayment:
    """An APPLIED Basic monthly charge of the test account, registered in Adapty; ``fields`` override."""
    values = dict(
        telegram_payment_charge_id=charge_id, user_id=OWNER, telegram_id=TELEGRAM_ID, product_id=STARS_PRODUCT.id,
        amount_stars=STARS_PRICE, status=StarsPaymentStatus.APPLIED, adapty_transaction_id=charge_id,
    )
    values.update(fields)
    return TelegramStarsPayment(**values)


def close(a: datetime, b: datetime, seconds: float = 5) -> bool:
    return abs((a - b).total_seconds()) < seconds


async def grant_charge(product_id: str = STARS_PRODUCT.id, charge_id: str = "c1", amount: int | None = None,
                       owner: UUID = OWNER):
    """Report a paid charge to the grant, as the webhook does."""
    from usecases.api.subscription.telegram_stars.grant import GrantStarsPaymentUseCase
    from usecases.api.subscription.telegram_stars.models import GrantStarsPaymentRequest
    return await GrantStarsPaymentUseCase().execute(GrantStarsPaymentRequest(
        telegram_id=TELEGRAM_ID, invoice_payload=payload(product_id, owner), telegram_payment_charge_id=charge_id,
        total_amount=STARS_PRICES[product_id] if amount is None else amount,
    ))


async def void_charge(charge_id: str, refunded: bool = True, refund_in_telegram: bool = False):
    from usecases.api.subscription.telegram_stars.void import VoidStarsPaymentRequest, VoidStarsPaymentUseCase
    return await VoidStarsPaymentUseCase().execute(VoidStarsPaymentRequest(
        telegram_payment_charge_id=charge_id, refunded=refunded, refund_in_telegram=refund_in_telegram,
    ))


def stored_charge(env, charge_id: str) -> TelegramStarsPayment:
    return [p for p in env.payments.all() if p.telegram_payment_charge_id == charge_id][0]


def make_server(is_premium: bool, is_bridge: bool = False) -> VPNServer:
    server_id = uuid4()
    return VPNServer(
        uuid=server_id,
        protocol=VPNProtocol.xray_duality,
        is_premium=is_premium,
        is_bridge=is_bridge,
        is_available=True,
        is_deployed=True,
        country_code="DE",
        server=VPNXRAYDualityNodeManagement(
            server_id=server_id,
            address="192.0.2.1",
            domain_name=f"n{server_id.hex[:6]}.example.com",
            cdn_domain_name="cdn.example.com",
            user="node-admin",
            password="node-password",
            mode=VPNXrayDualityTrojanMode(ws_path="/ws"),
        ),
    )


def make_access(user_id, server: VPNServer) -> VPNAUserAccess:
    node_user = uuid4()
    host = server.server.domain_name
    return VPNAUserAccess(
        user_id=user_id,
        server_id=server.uuid,
        is_active=True,
        server=ServerAccess(
            protocol=VPNProtocol.xray_duality,
            settings=VPNXrayDualityClientConfig(
                user_id=node_user,
                direct_domain=host,
                cdn_domain="cdn.example.com",
                tls_route=TLSRouteConfig(server_name=host, insecure=False, alpn=["http/1.1"]),
                ws_route=WSRouteConfig(path="/ws"),
                trojan=VPNTrojanClientConfig(address=host, port=443, password=str(uuid4())),
            ),
        ),
    )

