from enum import Enum

"""
Events

Event Name	Description
subscription_started	A user has activated a subscription without a trial period i.e. he was billed instantly.
subscription_renewed	A subscription was renewed and the user was charged. For both trial and non-trial subscriptions,
 this event is sent starting from the second billing.
subscription_expired	A user has canceled a subscription and it is completely finished.
trial_started	A user has activated a trial subscription.
trial_converted	A trial period has ended and the user was billed, i.e. first purchase was made.
trial_expired	A trial has expired without converting to a subscription.
non_subscription_purchase	Any non-subscription purchase e.g. lifetime access or consumable product such as coins.
billing_issue_detected	An attempt to charge the user was made, but a billing issue happened. Usually, it means the 
user doesn't have enough card balance.
entered_grace_period	The payment was not successful and the user entered into a grace period. The user still has 
access to the premium features of your app until the grace period is finished.
trial_renewal_cancelled	A user turned off subscription auto-renewal during the trial. A user still has access to the 
premium features of your app until the end of the trial period.
trial_renewal_reactivated	A user turned on subscription auto-renewal during the trial period.
subscription_renewal_cancelled	A user turned off subscription auto-renewal. A user still has access to the premium 
features of your app until the end of the subscription period.
subscription_renewal_reactivated	A user turned on subscription auto-renewal.
subscription_refunded	A subscription was refunded (e.g. by Apple support).
non_subscription_purchase_refunded	Non-subscription purchase was refunded.
subscription_paused	User activated subscription pause (Android only).
subscription_deferred	A user's subscription has been deferred, ie they were granted free usage time (Android only). 
Usually, it happens in response to an API call from your servers.
access_level_updated	User's access level updated (Webhook only).
"""


class AdaptyEventType(Enum):
    ACCESS_LEVEL_UPDATED = "access_level_updated"

    # Trials
    TRIAL_STARTED = "trial_started"
    TRIAL_CONVERTED = "trial_converted"
    TRIAL_RENEWAL_CANCELLED = "trial_renewal_cancelled"
    TRIAL_RENEWAL_REACTIVATED = "trial_renewal_reactivated"
    TRIAL_EXPIRED = "trial_expired"

    # SUBSCRIPTIONS
    SUBSCRIPTION_STARTED = "subscription_started"
    SUBSCRIPTION_RENEWED = "subscription_renewed"
    SUBSCRIPTION_RENEWAL_CANCELLED = "subscription_renewal_cancelled"
    SUBSCRIPTION_RENEWAL_REACTIVATED = "subscription_renewal_reactivated"
    SUBSCRIPTION_EXPIRED = "subscription_expired"
    SUBSCRIPTION_PAUSED = "subscription_paused"
    NON_SUBSCRIPTION_PURCHASE = "non_subscription_purchase"

    # ISSUES
    ENTERED_GRACE_PERIOD = "entered_grace_period"
    BILLING_ISSUE_DETECTED = "billing_issue_detected"
    SUBSCRIPTION_REFUNDED = "subscription_refunded"
    NON_SUBSCRIPTION_PURCHASE_REFUNDED = "non_subscription_purchase_refunded"


class AdaptyCancellationReason(Enum):
    VOLUNTARILLY_CANCELLED = "voluntarily_cancelled"
    BILLING_ERROR = "billing_error"
    REFUND = "refund"
    PRICE_INCREASE = "price_increase"
    PRODUCT_WAS_NOT_AVAILABLE = "product_was_not_available"
    UNKNOWN = "unknown"


class AdaptyStoreID(Enum):
    APP_STORE = "app_store"
    PLAY_STORE = "play_store"
    STRIPE = "stripe"
