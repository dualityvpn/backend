"""Admin use case for creating promo codes for marketing campaigns."""

from typing import Self, Optional
from datetime import datetime, UTC
from pydantic import Field, field_validator

from sdk.usecase import BaseUseCase, BaseUseCaseRequest, BaseUseCaseResponse, BaseUseCaseResponseData
from model.traffic.package_code import StoredPackageID, package_code
from usecases.api.referral.service import ReferralService
from usecases.api.referral.exceptions import PromoCodeAlreadyExists


class CreatePromoCodeRequest(BaseUseCaseRequest):
    """Request to create a new promo code."""

    code: str = Field(
        description="Promo code (will be converted to uppercase, alphanumeric only)",
        min_length=3,
        max_length=50
    )
    campaign_id: str = Field(
        description="Campaign identifier for tracking (alphanumeric and underscores)",
        min_length=3,
        max_length=100
    )
    referred_package_id: StoredPackageID = Field(
        description="Package ID that users will receive when applying this promo code"
    )
    max_uses: int = Field(
        default=1000,
        description="Maximum number of times this promo code can be used",
        ge=1,
        le=100000
    )
    expires_at: Optional[datetime] = Field(
        default=None,
        description="Optional expiration date (UTC). If not provided, code never expires"
    )

    @field_validator('code')
    @classmethod
    def validate_code_format(cls, v: str) -> str:
        """Validate code format - alphanumeric only."""
        if not v.replace('_', '').replace('-', '').isalnum():
            raise ValueError("Code must contain only alphanumeric characters, hyphens, or underscores")
        return v.upper()

    @field_validator('campaign_id')
    @classmethod
    def validate_campaign_id_format(cls, v: str) -> str:
        """Validate campaign ID format - alphanumeric and underscores."""
        if not v.replace('_', '').isalnum():
            raise ValueError("Campaign ID must contain only alphanumeric characters and underscores")
        return v

    @field_validator('expires_at')
    @classmethod
    def validate_expiration_date(cls, v: Optional[datetime]) -> Optional[datetime]:
        """Validate expiration date is in the future."""
        if v is not None:
            if v.tzinfo is None:
                raise ValueError("Expiration date must include timezone information (use UTC)")
            if v <= datetime.now(UTC):
                raise ValueError("Expiration date must be in the future")
        return v


class CreatePromoCodeResponse(BaseUseCaseResponseData):
    """Response after creating a promo code."""

    code: str = Field(description="The created promo code (uppercase)")
    campaign_id: str = Field(description="Campaign identifier")
    referred_package_id: str = Field(description="Package ID users will receive")
    max_uses: int = Field(description="Maximum number of uses")
    current_uses: int = Field(description="Current number of uses (0 for new codes)")
    expires_at: Optional[str] = Field(default=None, description="Expiration date (ISO format) if set")
    state: str = Field(description="Code state (active/expired/limit_reached)")
    created_at: str = Field(description="Creation timestamp (ISO format)")


class CreatePromoCodeUseCase(BaseUseCase):
    """
    Admin use case for creating promo codes for marketing campaigns.

    Promo codes differ from user referral codes:
    - Created by admins (via this endpoint) instead of users
    - Use system user UUID as referrer
    - No referrer reward (only referred user gets reward)
    - High max_uses (1000+ vs 1 for user referrals)
    - Campaign-based tracking
    - Users can use multiple promo codes from different campaigns

    Use this for:
    - Marketing campaigns (e.g., "WELCOME2024")
    - Partnership promotions (e.g., "TECHBLOG50")
    - Influencer codes (e.g., "STREAMER_VPN")
    - Time-limited offers
    """

    async def __execute__(
        self: Self,
        request: CreatePromoCodeRequest,
    ) -> BaseUseCaseResponse[CreatePromoCodeResponse]:
        """
        Execute promo code creation.

        Raises:
            PromoCodeAlreadyExists: If a code with this name already exists
            PromoCodeHasVoucherForm: If the code has the form of a voucher key
        """
        service = ReferralService()

        # Create promo code using existing service method
        promo_code = await service.create_promo_code(
            code=request.code,
            campaign_id=request.campaign_id,
            referred_package_id=request.referred_package_id,
            max_uses=request.max_uses,
            expires_at=request.expires_at
        )

        # Build response
        response = CreatePromoCodeResponse(
            code=promo_code.code,
            campaign_id=promo_code.campaign_id,
            referred_package_id=package_code(promo_code.referred_package_id),
            max_uses=promo_code.max_uses,
            current_uses=promo_code.current_uses,
            expires_at=promo_code.expires_at.isoformat() if promo_code.expires_at else None,
            state=promo_code.state.value,
            created_at=promo_code.created_at.isoformat()
        )

        return BaseUseCaseResponse(response)
