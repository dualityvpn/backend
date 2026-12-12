import secrets
from typing import Self
from datetime import datetime, UTC

from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.auth.base import BaseAuthUseCase
from usecases.storage.shortcuts import cache_storage
from .request import GenerateMagicLinkRequest, VerifyMagicLinkRequest
from .response import GenerateMagicLinkResponse
from .models import MagicLinkTokenData
from .constants import MagicLinkConstants
from usecases.api.auth.login.response import LoginResponse
from fastapi import HTTPException


class GenerateMagicLinkUseCase(BaseAuthUseCase):
    """Generate a one-time magic link token for mobile-to-web authentication"""

    async def __execute__(
        self: Self,
        request: GenerateMagicLinkRequest,
    ) -> BaseUseCaseResponse[GenerateMagicLinkResponse]:

        # Verify user exists
        user = await self.find_user_by_uuid(request.user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        # Generate cryptographically secure random token
        magic_token = secrets.token_urlsafe(MagicLinkConstants.TOKEN_LENGTH)

        # Create token data model
        token_data = MagicLinkTokenData(
            user_id=request.user_id,
            fingerprint=request.fingerprint,
            created_at=datetime.now(UTC),
            used=False
        )

        # Store in Redis with expiration
        cache = cache_storage()
        key = MagicLinkConstants.get_redis_key(magic_token)
        value = token_data.model_dump_json()

        # Set with expiration
        await cache.set(key, value, ex=MagicLinkConstants.TOKEN_EXPIRATION_SECONDS)

        self.logger.info(f"Magic link generated for user: {request.user_id}")

        return BaseUseCaseResponse(
            GenerateMagicLinkResponse(
                magic_token=magic_token,
                expires_in=MagicLinkConstants.TOKEN_EXPIRATION_SECONDS
            )
        )


class VerifyMagicLinkUseCase(BaseAuthUseCase):
    """Verify magic link and exchange for access tokens"""

    async def __execute__(
        self: Self,
        request: VerifyMagicLinkRequest,
    ) -> BaseUseCaseResponse[LoginResponse]:

        cache = cache_storage()
        key = MagicLinkConstants.get_redis_key(request.magic_token)

        # Get token data from Redis
        data = await cache.get(key)
        if not data:
            raise HTTPException(
                status_code=400,
                detail="Invalid or expired magic link"
            )

        # Parse stored data using Pydantic model
        token_data = MagicLinkTokenData.model_validate_json(data)

        # Check if already used (prevent replay attacks)
        if token_data.used:
            raise HTTPException(
                status_code=400,
                detail="Magic link already used"
            )

        # Delete from Redis immediately (one-time use)
        await cache.delete(key)

        # Get user
        user = await self.find_user_by_uuid(token_data.user_id)

        if not user or not user.is_active:
            raise HTTPException(
                status_code=400,
                detail="User not found or inactive"
            )

        # Create session
        session = await self.create_session(
            user=user,
            fingerprint=token_data.fingerprint,
            scopes=self.user_granted_scopes
        )

        # Generate tokens
        access_token = self.create_access_token(
            user_id=user.uuid,
            scopes=session.scopes
        )
        refresh_token = self.create_refresh_token(session_id=session.uuid)

        self.logger.info(f"Magic link verified for user: {token_data.user_id}")

        return BaseUseCaseResponse(
            LoginResponse(
                access_token=access_token,
                refresh_token=refresh_token
            )
        )
