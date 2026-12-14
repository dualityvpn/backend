"""
Shared harness for the LIFETIME tests: real event processors, TierHandler,
UserHandler and PackageHandler against an in-memory user store and an in-memory
traffic store.

`fixtures/non_lifetime_baseline.json` holds what every event did to every NON-LIFETIME
starting tier before the LIFETIME rule. `test_lifetime_sticky.py` replays the matrix on the
current code and requires an identical result. The catalogue's values in an outcome (the event's
product id, the package that product gives and its size, that size added to the starting limit,
the default package's size) are stored as labels, so the baseline holds for any catalogue.
"""
import copy
import json
from datetime import datetime, timedelta, timezone

from adapters.adapty.event import AdaptyEventType
from tests.adapty_v2.adapty_fakes import DASHBOARD_BASIC, DASHBOARD_PREMIUM, SERVER_SIDE, build_request, stripe_product
from tests.fakes.catalog import BASIC_MONTH, PREMIUM_YEAR, SMALL_PACKAGE
from tests.fakes.accounts import Accounts, FakeUserStore
from model.account.account import ProfileTier, UserAccount
from duality_config.catalog import InstalledConfig
from model.payment.product_package import ProductPackage
from model.traffic.package import PackageID
from model.traffic.package_code import package_code, package_of_code
from model.traffic.catalogue import package_factory
from usecases.api.subscription.adapty_v2.events.access_events import AccessEventProcessor
from usecases.api.subscription.adapty_v2.events.billing_events import BillingEventProcessor
from usecases.api.subscription.adapty_v2.events.purchase_events import PurchaseEventProcessor
from usecases.api.subscription.adapty_v2.events.subscription_events import SubscriptionEventProcessor
from usecases.api.subscription.adapty_v2.events.trial_events import TrialEventProcessor
from usecases.api.subscription.adapty_v2.handlers import package_handler as package_handler_module
from usecases.api.subscription.adapty_v2.handlers import user_handler as user_handler_module

UTC = timezone.utc
E = AdaptyEventType

STRIPE_BASIC_MONTH = stripe_product(BASIC_MONTH)
STRIPE_PREMIUM_YEAR = stripe_product(PREMIUM_YEAR)
STRIPE_DATA_PACK = stripe_product(SMALL_PACKAGE)

# Fixed clock anchors: far enough from "now" that a test run never crosses them.
NOW = datetime.now(UTC).replace(microsecond=0)
FUTURE = NOW + timedelta(days=30)
FAR_FUTURE = NOW + timedelta(days=400)
PAST = NOW - timedelta(days=2)
_LABELS = {FUTURE: "FUTURE", FAR_FUTURE: "FAR_FUTURE", PAST: "PAST"}

PROCESSORS = {
    E.SUBSCRIPTION_STARTED: SubscriptionEventProcessor,
    E.SUBSCRIPTION_RENEWED: SubscriptionEventProcessor,
    E.SUBSCRIPTION_EXPIRED: SubscriptionEventProcessor,
    E.SUBSCRIPTION_RENEWAL_CANCELLED: SubscriptionEventProcessor,
    E.SUBSCRIPTION_RENEWAL_REACTIVATED: SubscriptionEventProcessor,
    E.TRIAL_STARTED: TrialEventProcessor,
    E.TRIAL_CONVERTED: TrialEventProcessor,
    E.TRIAL_EXPIRED: TrialEventProcessor,
    E.TRIAL_RENEWAL_CANCELLED: TrialEventProcessor,
    E.TRIAL_RENEWAL_REACTIVATED: TrialEventProcessor,
    E.NON_SUBSCRIPTION_PURCHASE: PurchaseEventProcessor,
    E.NON_SUBSCRIPTION_PURCHASE_REFUNDED: PurchaseEventProcessor,
    E.BILLING_ISSUE_DETECTED: BillingEventProcessor,
    E.ENTERED_GRACE_PERIOD: BillingEventProcessor,
    E.SUBSCRIPTION_REFUNDED: BillingEventProcessor,
    E.SUBSCRIPTION_PAUSED: BillingEventProcessor,
    E.ACCESS_LEVEL_UPDATED: AccessEventProcessor,
}

# name -> (event type, event properties). Everything a store or a purchase can send.
STORE_EVENTS = {
    "subscription_started": (E.SUBSCRIPTION_STARTED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)),
    "subscription_renewed": (E.SUBSCRIPTION_RENEWED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)),
    "subscription_renewed_premium_year": (
        E.SUBSCRIPTION_RENEWED, dict(STRIPE_PREMIUM_YEAR, subscription_expires_at=FAR_FUTURE)
    ),
    "subscription_renewed_already_expired": (
        E.SUBSCRIPTION_RENEWED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=PAST)
    ),
    "subscription_expired": (E.SUBSCRIPTION_EXPIRED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=PAST)),
    "subscription_renewal_cancelled": (
        E.SUBSCRIPTION_RENEWAL_CANCELLED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)
    ),
    "subscription_renewal_reactivated": (
        E.SUBSCRIPTION_RENEWAL_REACTIVATED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)
    ),
    "billing_issue_detected": (E.BILLING_ISSUE_DETECTED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)),
    "entered_grace_period": (E.ENTERED_GRACE_PERIOD, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)),
    "subscription_refunded": (E.SUBSCRIPTION_REFUNDED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)),
    "subscription_paused": (E.SUBSCRIPTION_PAUSED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)),
    "trial_started": (E.TRIAL_STARTED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)),
    "trial_started_already_expired": (E.TRIAL_STARTED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=PAST)),
    "trial_converted": (E.TRIAL_CONVERTED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)),
    "trial_expired": (E.TRIAL_EXPIRED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=PAST)),
    "trial_renewal_cancelled": (E.TRIAL_RENEWAL_CANCELLED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)),
    "trial_renewal_reactivated": (
        E.TRIAL_RENEWAL_REACTIVATED, dict(STRIPE_BASIC_MONTH, subscription_expires_at=FUTURE)
    ),
    "data_pack_purchase": (E.NON_SUBSCRIPTION_PURCHASE, dict(STRIPE_DATA_PACK, access_level_id="premium")),
    "lifetime_purchase": (
        E.NON_SUBSCRIPTION_PURCHASE, dict(STRIPE_DATA_PACK, access_level_id="premium", is_lifetime=True)
    ),
    "data_pack_refunded": (E.NON_SUBSCRIPTION_PURCHASE_REFUNDED, dict(STRIPE_DATA_PACK)),
    "store_access_level_active_basic": (
        E.ACCESS_LEVEL_UPDATED,
        dict(STRIPE_BASIC_MONTH, access_level_id="basic", is_active=True, is_lifetime=False, expires_at=FUTURE),
    ),
    "store_access_level_active_premium": (
        E.ACCESS_LEVEL_UPDATED,
        dict(STRIPE_PREMIUM_YEAR, access_level_id="premium", is_active=True, is_lifetime=False, expires_at=FAR_FUTURE),
    ),
    "store_access_level_inactive": (
        E.ACCESS_LEVEL_UPDATED,
        dict(STRIPE_BASIC_MONTH, access_level_id="basic", is_active=False, is_lifetime=False, expires_at=PAST),
    ),
}

# Store events that carry a manual-grant product id. The catalog indexes the
# dashboard ids under every store, so these resolve to a manual product; without
# store "adapty" they are still store events and never touch a LIFETIME user.
STORE_EVENTS_WITH_MANUAL_PRODUCT = {
    "stripe_inactive_with_dashboard_product": (
        E.ACCESS_LEVEL_UPDATED,
        dict(store="stripe", vendor_product_id=DASHBOARD_PREMIUM, access_level_id="premium",
             is_active=False, is_lifetime=True),
    ),
    "stripe_inactive_with_dashboard_base_plan": (
        E.ACCESS_LEVEL_UPDATED,
        dict(STRIPE_BASIC_MONTH, base_plan_id=DASHBOARD_PREMIUM,
             access_level_id="premium", is_active=False, is_lifetime=True),
    ),
    "app_store_inactive_with_dashboard_product": (
        E.ACCESS_LEVEL_UPDATED,
        dict(store="app_store", vendor_product_id=DASHBOARD_PREMIUM, access_level_id="premium",
             is_active=False, is_lifetime=True),
    ),
    "play_store_inactive_with_server_side_product": (
        E.ACCESS_LEVEL_UPDATED,
        dict(store="play_store", vendor_product_id=SERVER_SIDE, access_level_id="premium",
             is_active=False, is_lifetime=True),
    ),
    "play_store_lifetime_with_dashboard_basic_product": (
        E.ACCESS_LEVEL_UPDATED,
        dict(store="play_store", vendor_product_id=DASHBOARD_BASIC, access_level_id="basic",
             is_active=True, is_lifetime=True),
    ),
}
STORE_EVENTS.update(STORE_EVENTS_WITH_MANUAL_PRODUCT)

# Manual events that are NOT a lifetime grant and NOT an explicit revoke.
MANUAL_NON_REVOKE_EVENTS = {
    "dashboard_timed_grant": (
        E.ACCESS_LEVEL_UPDATED,
        dict(store="adapty", vendor_product_id=DASHBOARD_PREMIUM, access_level_id="premium",
             is_active=True, is_lifetime=False, expires_at=FUTURE),
    ),
    "dashboard_basic_timed_grant": (
        E.ACCESS_LEVEL_UPDATED,
        dict(store="adapty", vendor_product_id=DASHBOARD_BASIC, access_level_id="basic",
             is_active=True, is_lifetime=False, expires_at=FUTURE),
    ),
    "server_side_timed_grant": (
        E.ACCESS_LEVEL_UPDATED,
        dict(store="adapty", vendor_product_id=SERVER_SIDE, access_level_id="premium",
             is_active=True, is_lifetime=False, expires_at=FUTURE),
    ),
    "dashboard_event_without_is_active": (
        E.ACCESS_LEVEL_UPDATED,
        dict(store="adapty", vendor_product_id=DASHBOARD_PREMIUM, access_level_id="premium",
             is_active=None, is_lifetime=None),
    ),
    "server_side_event_without_is_active": (
        E.ACCESS_LEVEL_UPDATED,
        dict(store="adapty", vendor_product_id=SERVER_SIDE, access_level_id="premium",
             is_active=None, is_lifetime=None),
    ),
}

MANUAL_GRANT_AND_REVOKE_EVENTS = {
    f"{name}_{action}": (
        E.ACCESS_LEVEL_UPDATED,
        dict(store="adapty", vendor_product_id=vendor, access_level_id=level,
             is_active=is_active, is_lifetime=True),
    )
    for name, vendor, level in (
        ("dashboard", DASHBOARD_PREMIUM, "premium"),
        ("dashboard_basic", DASHBOARD_BASIC, "basic"),
        ("server_side", SERVER_SIDE, "premium"),
    )
    for action, is_active in (("lifetime_grant", True), ("revoke", False))
}

ALL_EVENTS = {**STORE_EVENTS, **MANUAL_NON_REVOKE_EVENTS, **MANUAL_GRANT_AND_REVOKE_EVENTS}

# The finite limit a user starts with, in bytes.
START_LIMIT = 1000

NON_LIFETIME_STARTS = {
    "free": dict(tier=ProfileTier.FREE),
    "free_with_access_level": dict(tier=ProfileTier.FREE, access_level_id="basic"),
    "subscription_active": dict(tier=ProfileTier.SUBSCRIPTION, active_until=FUTURE, access_level_id="basic"),
    "subscription_far_future": dict(tier=ProfileTier.SUBSCRIPTION, active_until=FAR_FUTURE, access_level_id="premium"),
    "subscription_lapsed": dict(tier=ProfileTier.SUBSCRIPTION, active_until=PAST, access_level_id="basic"),
    "consumable_active": dict(tier=ProfileTier.CONSUMABLE_ACTIVE, access_level_id="premium"),
    "third": dict(tier=ProfileTier.THIRD),
}


class TrafficState:
    """What Redis holds for one user's traffic. `limit=None` means unlimited."""

    def __init__(self, limit=None, package_id=None, used=0):
        self.limit = limit
        self.package_id = package_id
        self.used = used
        self.next_reset = None
        self.writes: list[str] = []

    def snapshot(self) -> dict:
        return dict(
            limit=self.limit, package_id=self.package_id, used=self.used,
            next_reset=self.next_reset, writes=list(self.writes),
        )


class FakeTrafficInterface:
    """In-memory stand-in for UserTrafficInterface, as PackageHandler uses it."""

    state: TrafficState

    def __init__(self, user_id):
        self.user_id = user_id

    async def current_limit(self):
        return self.state.limit

    async def current_package(self):
        if self.state.package_id:
            return package_factory(package_of_code(self.state.package_id))
        return package_factory(PackageID.DEFAULT)

    async def set_unlimited(self):
        self.state.writes.append("set_unlimited")
        self.state.limit = None
        self.state.package_id = None
        self.state.used = 0
        self.state.next_reset = None

    async def add_package(self, package, as_new=False):
        if package.is_unlimited():
            return await self.set_unlimited()
        self.state.writes.append(f"add_package:{package_code(package.id)}:{'new' if as_new else 'extend'}")
        if as_new or self.state.limit is None:
            self.state.limit = package.size
            self.state.used = 0 if as_new else self.state.used
        else:
            self.state.limit += package.size
        self.state.package_id = package_code(package.id)
        self.state.next_reset = "ttl" if package.time_to_live else None


class Env:
    """One user, one user store, one traffic store, real handlers in between."""

    def __init__(self, monkeypatch, user: UserAccount, traffic: TrafficState | None = None):
        self.user_id = user.uuid
        self.store = FakeUserStore(user)
        self.traffic = traffic or TrafficState()
        traffic_cls = type("BoundFakeTraffic", (FakeTrafficInterface,), {"state": self.traffic})
        monkeypatch.setattr(user_handler_module, "get_user_storage", lambda: self.store)
        monkeypatch.setattr(package_handler_module, "UserTrafficInterface", traffic_cls)

    def tier_doc(self) -> dict:
        return copy.deepcopy(self.store.doc["tier"])

    def frozen(self) -> str:
        """Stored tier document + traffic state, as bytes to compare."""
        return json.dumps({"tier": self.tier_doc(), "traffic": self.traffic.snapshot()}, sort_keys=True)

    async def process(self, event_type: AdaptyEventType, **props):
        request = build_request(event_type, self.user_id, **props)
        return await PROCESSORS[event_type]().process(request)

    async def send(self, name: str):
        event_type, props = ALL_EVENTS[name]
        return await self.process(event_type, **props)



def _label(value):
    """Replace the run's clock anchors in a stored value with stable labels."""
    if value is None:
        return None
    for anchor, label in _LABELS.items():
        if datetime.fromisoformat(str(value)).astimezone(UTC) == anchor:
            return label
    return str(value)


def _scrub(text: str) -> str:
    for anchor, label in _LABELS.items():
        text = text.replace(anchor.isoformat(), label)
    return text


def labelled(outcome, event_name: str):
    """An outcome with the catalogue's values of the event replaced by labels (see the module docstring)."""
    _, props = ALL_EVENTS[event_name]
    texts = {props["vendor_product_id"]: "<event product>"}
    sizes = {package_factory(PackageID.DEFAULT).size: "<default package size>"}
    if props["vendor_product_id"] == SERVER_SIDE:
        product = InstalledConfig.catalog().get_manual_grant_by_access_level(props["access_level_id"])
    else:
        product = InstalledConfig.catalog().resolve_product(
            props["vendor_product_id"], props["store"], props.get("base_plan_id")
        )
    if product:
        package = package_factory(ProductPackage.of(product))
        texts[package_code(package.id)] = "<event package>"
        if not package.is_unlimited():
            sizes[package.size] = "<event package size>"
            sizes[START_LIMIT + package.size] = "<start limit + event package size>"

    def label(value):
        if isinstance(value, dict):
            return {key: label(item) for key, item in value.items()}
        if isinstance(value, list):
            return [label(item) for item in value]
        if isinstance(value, str):
            for text in sorted(texts, key=len, reverse=True):
                value = value.replace(text, texts[text])
            return value
        if isinstance(value, int) and not isinstance(value, bool):
            return sizes.get(value, value)
        return value

    return label(outcome)


async def _outcome(monkeypatch, start: dict, event_name: str) -> dict:
    traffic = TrafficState(limit=START_LIMIT, package_id=package_code(PackageID.DEFAULT), used=10)
    if start["tier"] == ProfileTier.SUBSCRIPTION and start.get("active_until") != PAST:
        traffic = TrafficState()
    env = Env(monkeypatch, Accounts.with_tier(**start), traffic)
    try:
        processed = await env.send(event_name)
        result = dict(
            action_taken=_scrub(processed.action_taken),
            tier_before=processed.tier_before.name if processed.tier_before else None,
            tier_after=processed.tier_after.name if processed.tier_after else None,
            package_added=package_code(processed.package_added) if processed.package_added else None,
            package_as_new=processed.package_as_new,
            warnings=[_scrub(w) for w in processed.metadata.warnings],
            errors=[_scrub(e) for e in processed.metadata.errors],
        )
    except Exception as e:  # noqa
        result = dict(raised=_scrub(f"{type(e).__name__}: {e}"))
    tier = env.tier_doc()
    tier["active_until"] = _label(tier["active_until"])
    outcome = dict(result=result, tier=tier, traffic=env.traffic.snapshot(), user_writes=env.store.writes)
    return labelled(outcome, event_name)


async def run_non_lifetime_matrix(monkeypatch) -> dict:
    """Every event against every non-LIFETIME starting tier."""
    matrix = {}
    for start_name, start in NON_LIFETIME_STARTS.items():
        for event_name in ALL_EVENTS:
            matrix[f"{start_name} <- {event_name}"] = await _outcome(monkeypatch, start, event_name)
    return matrix

