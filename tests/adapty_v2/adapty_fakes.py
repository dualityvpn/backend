"""What the Adapty tests share (tests/adapty_v2 and tests/adapty): events and product ids."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from adapters.adapty.event import AdaptyEventType, EventModel, EventProperties
from duality_config.catalog import Product, Store
from model.payment.adapty_pseudo_product import AdaptyPseudoProduct
from model.traffic.package import PackageID
from model.traffic.catalogue import package_factory
from tests.fakes.catalog import BASIC_MONTH, Catalogue
from usecases.api.subscription.adapty_v2.models.requests import ProcessAdaptyEventV2Request

UTC = timezone.utc


class AccessLevel:
    """The paid access levels of Duality VPN's plans, which these tests are about."""

    BASIC = "basic"
    PREMIUM = "premium"


# Vendor product ids of manual grants (store "adapty"), from the catalogue.
SERVER_SIDE = AdaptyPseudoProduct.SERVER_SIDE
DASHBOARD_PREMIUM = Catalogue.manual_grant(AccessLevel.PREMIUM).adapty_product_id
BASIC_GRANT = Catalogue.manual_grant(AccessLevel.BASIC)
DASHBOARD_BASIC = BASIC_GRANT.adapty_product_id

# A Play Store subscription as the app sends it.
PLAY_STORE_BASIC_MONTH = dict(
    store=Store.PLAY_STORE.value,
    vendor_product_id=BASIC_MONTH.stores.play_store,
    base_plan_id=Catalogue.play_base_plan_id(BASIC_MONTH),
    access_level_id=AccessLevel.BASIC,
)


def stripe_product(product: Product) -> dict:
    """Event properties that name a live Stripe product of the catalogue, at its current price."""
    stripe = product.stores.stripe
    return dict(store=Store.STRIPE.value, vendor_product_id=stripe.product_id, base_plan_id=stripe.price_id)


_event_counter = 0


def build_event(event_type: AdaptyEventType, user_id, **props) -> EventModel:
    """An Adapty webhook event for `user_id`; `props` are its event properties."""
    global _event_counter
    _event_counter += 1
    properties = EventProperties(**{
        "profile_event_id": f"evt_{_event_counter:06d}",
        "profile_id": "prof",
        "store_country": "US",
        "profile_total_revenue_usd": 0.0,
        "environment": "Production",
        "transaction_id": "tx_1",
        "original_transaction_id": "tx_0",
        **props,
    })
    now = datetime.now(UTC)
    return EventModel(
        profile_id="prof",
        customer_user_id=str(user_id),
        idfv="",
        idfa=None,
        advertising_id=None,
        profile_install_datetime=now,
        email=None,
        user_agent=None,
        integration_ids=None,
        event_type=event_type,
        event_datetime=now,
        event_properties=properties,
        event_api_version=1,
        attributions={"apple_search_ads": None},
        user_attributes={},
        profiles_sharing_access_level=None,
    )


def build_request(event_type: AdaptyEventType, user_id, **props) -> ProcessAdaptyEventV2Request:
    return ProcessAdaptyEventV2Request(event=build_event(event_type, user_id, **props))


def build_store_request(
    event_type: AdaptyEventType, user_id=None, expires_at: datetime | None = None, **props
) -> ProcessAdaptyEventV2Request:
    """A request for a Play Store basic subscription event; `props` override its properties."""
    return build_request(event_type, user_id or uuid4(), **{
        **PLAY_STORE_BASIC_MONTH,
        "environment": "sandbox",
        "subscription_expires_at": expires_at,
        "is_lifetime": False,
        "is_active": True,
        **props,
    })


def stub_package_handler() -> MagicMock:
    """A PackageHandler that records its calls and touches no traffic store."""
    package_handler = MagicMock()
    package_handler.set_unlimited = AsyncMock(return_value=(0, None))
    package_handler.add_package = AsyncMock(return_value=(0, 100))
    package_handler.reset_to_default = AsyncMock(return_value=(None, package_factory(PackageID.DEFAULT).size))
    return package_handler

