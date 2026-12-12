"""Pydantic models for Adapty Server API requests and responses."""
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


# Request Models

class TransactionPrice(BaseModel):
    """Price information for a transaction."""
    country: str = "US"
    currency: str
    value: float


class SetTransactionRequest(BaseModel):
    """
    Request payload for setTransaction API: a purchase in a custom store, one-time
    or (``purchase_type="subscription"``) one period of a subscription.
    """
    purchase_type: str = Field(default="one_time_purchase")
    store: str  # Adapty store id: "telegram_stars", "voucher", a payment method's custom store
    environment: str  # "Production" or "Sandbox"
    store_product_id: str
    store_transaction_id: str  # at most 50 characters (Adapty's limit)
    store_original_transaction_id: str
    is_family_shared: bool = False
    price: TransactionPrice
    purchased_at: str  # ISO format: "2024-01-15T10:30:00Z"
    # Set on a refund: the same transaction sent again with these.
    refunded_at: Optional[str] = None
    cancellation_reason: Optional[str] = None
    # Subscription only (required there): when the subscription was first bought,
    # when this period ends, whether it renews.
    originally_purchased_at: Optional[str] = None
    expires_at: Optional[str] = None
    renew_status: Optional[bool] = None
    renew_status_changed_at: Optional[str] = None
    billing_issue_detected_at: Optional[str] = None
    grace_period_expires_at: Optional[str] = None


class CustomAttributeValue(BaseModel):
    """
    One custom attribute of a profile as updateProfile takes it: a number, or None to remove the attribute
    (server-side API objects: "Send an empty value or null to delete the attribute").
    """
    key: str = Field(max_length=30, pattern=r"^[A-Za-z0-9_.-]+$")
    value: float | None


class UpdateProfileRequest(BaseModel):
    """Request payload of updateProfile (PATCH /profile/) as user-api sends it: custom attributes only."""
    custom_attributes: list[CustomAttributeValue] = Field(min_length=1)


@dataclass(frozen=True)
class SubscriptionTerms:
    """One period of a custom-store subscription, as setTransaction takes it."""
    original_transaction_id: str
    originally_purchased_at: datetime
    expires_at: datetime
    renews: bool
    renew_status_changed_at: Optional[datetime] = None
    billing_issue_detected_at: Optional[datetime] = None
    grace_period_expires_at: Optional[datetime] = None


# Response Models

class AccessLevel(BaseModel):
    """Access level granted to user."""
    access_level_id: str
    store: str
    store_product_id: str
    store_base_plan_id: Optional[str] = None
    store_transaction_id: Optional[str] = None
    store_original_transaction_id: Optional[str] = None
    offer: Optional[str] = None
    starts_at: Optional[datetime] = None
    purchased_at: Optional[datetime] = None
    originally_purchased_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    renewal_cancelled_at: Optional[datetime] = None
    billing_issue_detected_at: Optional[datetime] = None
    is_in_grace_period: Optional[bool] = None
    cancellation_reason: Optional[str] = None


class Subscription(BaseModel):
    """Subscription information."""
    store: str
    store_product_id: str
    store_base_plan_id: Optional[str] = None
    store_transaction_id: Optional[str] = None
    store_original_transaction_id: Optional[str] = None
    offer: Optional[str] = None
    environment: Optional[str] = None
    purchased_at: Optional[datetime] = None
    originally_purchased_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    renewal_cancelled_at: Optional[datetime] = None
    billing_issue_detected_at: Optional[datetime] = None
    is_in_grace_period: Optional[bool] = None
    cancellation_reason: Optional[str] = None


class NonSubscription(BaseModel):
    """Non-subscription (one-time purchase) information."""
    purchase_id: Optional[str] = None
    store: str
    store_product_id: str
    store_base_plan_id: Optional[str] = None
    store_transaction_id: Optional[str] = None
    store_original_transaction_id: Optional[str] = None
    purchased_at: Optional[datetime] = None
    environment: Optional[str] = None
    is_refund: Optional[bool] = None
    is_consumable: Optional[bool] = None


class CustomAttribute(BaseModel):
    """Custom attribute on a profile: Adapty keeps strings and floats."""
    key: str
    value: str | float


class AdaptyProfile(BaseModel):
    """A profile of the server-side API: what GET /profile/ answers, and setTransaction too."""
    app_id: str
    profile_id: str
    customer_user_id: Optional[str] = None
    total_revenue_usd: float
    segment_hash: Optional[str] = None
    timestamp: Optional[int] = None
    custom_attributes: list[CustomAttribute] = Field(default_factory=list)
    access_levels: Optional[list[AccessLevel]] = None
    subscriptions: Optional[list[Subscription]] = None
    non_subscriptions: Optional[list[NonSubscription]] = None


class SetTransactionResponse(AdaptyProfile):
    """Response from setTransaction API: the profile after the transaction."""
