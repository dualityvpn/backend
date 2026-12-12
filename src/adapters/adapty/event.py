from adapters.adapty.event_type import AdaptyEventType


from pydantic import BaseModel, EmailStr
from typing import Optional, Dict, Any
from datetime import datetime


class IntegrationIds(BaseModel):
    appsflyer_id: Optional[str] = None
    adjust_device_id: Optional[str] = None
    amplitude_user_id: Optional[str] = None
    amplitude_device_id: Optional[str] = None
    appmetrica_profile_id: Optional[str] = None
    appmetrica_device_id: Optional[str] = None
    branch_id: Optional[str] = None
    facebook_anonymous_id: Optional[str] = None
    mixpanel_user_id: Optional[str] = None
    one_signal_player_id: Optional[str] = None
    one_signal_subscription_id: Optional[str] = None
    pushwoosh_hwid: Optional[str] = None
    firebase_app_instance_id: Optional[str] = None
    airbridge_device_id: Optional[str] = None
    tenjin_analytics_installation_id: Optional[str] = None
    posthog_distinct_user_id: Optional[str] = None


class EventProperties(BaseModel):
    profile_event_id: str
    profile_id: str
    store_country: str | None = None
    profile_total_revenue_usd: float
    environment: str
    store: str
    vendor_product_id: str
    base_plan_id: Optional[str] = None
    transaction_id: str
    original_transaction_id: str
    purchase_date: Optional[datetime] = None
    original_purchase_date: Optional[datetime] = None
    event_datetime: Optional[datetime] = None
    currency: Optional[str] = None
    # What the transaction brought, in USD: charged, after the store's cut, after the cut and taxes.
    # Purchase, renewal and refund events carry them; access_level_updated does not.
    price_usd: float | None = None
    proceeds_usd: float | None = None
    net_revenue_usd: float | None = None
    subscription_expires_at: Optional[datetime] = None
    developer_id: Optional[str] = None
    cohort_name: Optional[str] = None
    paywall_name: Optional[str] = None
    paywall_revision: Optional[str] = None
    variation_id: Optional[str] = None
    access_level_id: Optional[str] = None
    is_active: Optional[bool] = None
    will_renew: Optional[bool] = None
    is_refund: Optional[bool] = None
    is_lifetime: Optional[bool] = None
    is_in_grace_period: Optional[bool] = None
    renewed_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    activated_at: Optional[datetime] = None
    profile_has_access_level: Optional[bool] = None
    cancellation_reason: Optional[str] = None


class AppleSearchAdsAttribution(BaseModel):
    network_user_id: Optional[str] = None
    status: Optional[str] = None
    created_at: datetime | None = None
    channel: Optional[str] = None
    campaign: Optional[str] = None
    ad_group: Optional[str] = None
    ad_set: Optional[str] = None
    creative: Optional[str] = None


class Attributions(BaseModel):
    apple_search_ads: AppleSearchAdsAttribution | None = None


class EventModel(BaseModel):
    profile_id: str
    customer_user_id: str
    idfv: str
    idfa: Optional[str]
    advertising_id: Optional[str]
    profile_install_datetime: datetime
    email: Optional[EmailStr]
    user_agent: Optional[str]
    integration_ids: IntegrationIds | None = None
    event_type: AdaptyEventType
    event_datetime: datetime
    event_properties: EventProperties
    event_api_version: int
    attributions: Attributions
    user_attributes: Dict[str, Any]
    profiles_sharing_access_level: Optional[Any] = None
