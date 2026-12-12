from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from model.account import UserAccount
from sdk.geolocation import LocationInfo
from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase.response import BaseUseCaseResponseData


class ServeSubscriptionRequest(BaseUseCaseRequest):
    model_config = {"arbitrary_types_allowed": True}

    user: UserAccount = Field(description="The account of the subscription token")
    requested_format: str | None = Field(default=None, description="?format=, when the client chose one")
    user_agent: str | None = Field(default=None)
    location: LocationInfo | None = Field(default=None, description="Where the request came from (geo-IP)")
    bridge: bool | None = Field(default=None, description="?bridge=: force the bridge chain on or off")


class SubscriptionContent(BaseUseCaseResponseData):
    """An HTTP response for a VPN client: not the JSON envelope of the API."""
    body: str
    media_type: str
    headers: dict[str, str]


class GetSubscriptionInfoRequest(BaseUseCaseRequest):
    token: Token


class RotateSubscriptionRequest(BaseUseCaseRequest):
    token: Token


class PlanInfo(BaseModel):
    is_premium: bool
    is_lifetime: bool
    access_level_id: str | None = None
    active_until: datetime | None = None
    source: str = Field(description='"telegram_stars" (a Stars subscription), "store" (App Store, Google Play, '
                                    'Stripe, a payment method, a grant) or "free"')
    will_renew: bool = Field(
        default=False, description="A Telegram Stars subscription that renews at the end of the period (not cancelled)"
    )


class UsageInfo(BaseModel):
    current_usage: int
    max_usage: int | None
    next_reset: datetime | None
    is_suspended: bool


class SubscriptionInfoResponse(BaseUseCaseResponseData):
    user_id: UUID
    plan: PlanInfo
    usage: UsageInfo
    subscription_url: str = Field(description="URL to import into a VPN client")
    subscription_url_xray_json: str = Field(
        description="The same subscription, always as full xray JSON configs (for Xray-core clients)"
    )


class RotateSubscriptionResponse(SubscriptionInfoResponse):
    credentials_revoked: int = Field(description="Node credentials removed, so links already handed out stop working")
    credentials_not_revoked: int = Field(description="Node credentials a node did not confirm removing; rotate again")
