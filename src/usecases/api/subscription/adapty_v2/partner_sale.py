"""An Adapty webhook as a partner sale is recorded from it: the typed request of RecordPartnerSaleUseCase."""
from adapters.adapty.event import AdaptyEventType, EventModel
from model.partner import SaleRevenue, usd
from usecases.api.partner.models import PartnerEventKind, RecordPartnerSaleRequest

from .models.requests import ProcessAdaptyEventV2Request

PRODUCTION = "Production"

# The webhooks of a payment or of its refund. access_level_updated also follows a purchase, without its amounts.
PARTNER_EVENT_KINDS: dict[AdaptyEventType, PartnerEventKind] = {
    AdaptyEventType.SUBSCRIPTION_STARTED: PartnerEventKind.PURCHASE,
    AdaptyEventType.TRIAL_CONVERTED: PartnerEventKind.PURCHASE,
    AdaptyEventType.NON_SUBSCRIPTION_PURCHASE: PartnerEventKind.PURCHASE,
    AdaptyEventType.SUBSCRIPTION_RENEWED: PartnerEventKind.RENEWAL,
    AdaptyEventType.SUBSCRIPTION_REFUNDED: PartnerEventKind.REFUND,
    AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED: PartnerEventKind.REFUND,
}


def sale_revenue(event: EventModel) -> SaleRevenue | None:
    """The amounts of the event; None unless it carries all three."""
    properties = event.event_properties
    if properties.price_usd is None or properties.proceeds_usd is None or properties.net_revenue_usd is None:
        return None
    return SaleRevenue(price_usd=usd(properties.price_usd), proceeds_usd=usd(properties.proceeds_usd),
                       net_revenue_usd=usd(properties.net_revenue_usd))


def partner_sale_request(request: ProcessAdaptyEventV2Request) -> RecordPartnerSaleRequest | None:
    """The partner sale request of a payment or refund webhook; None for any other webhook."""
    kind = PARTNER_EVENT_KINDS.get(request.event_type)
    if kind is None:
        return None
    event = request.event
    properties = event.event_properties
    return RecordPartnerSaleRequest(
        user_id=request.user_id,
        kind=kind,
        production=properties.environment == PRODUCTION,
        event_id=properties.profile_event_id,
        event_type=event.event_type.value,
        store=properties.store,
        vendor_product_id=properties.vendor_product_id,
        transaction_id=properties.transaction_id,
        original_transaction_id=properties.original_transaction_id,
        occurred_at=event.event_datetime,
        revenue=sale_revenue(event),
    )
