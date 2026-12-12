"""Test suite for magic link authentication use cases."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from datetime import datetime, UTC

from model.account import UserAccount, UserSession, AccessScopes
from usecases.api.auth.magic_link import (
    GenerateMagicLinkUseCase,
    VerifyMagicLinkUseCase,
    GenerateMagicLinkRequest,
    VerifyMagicLinkRequest,
    GenerateMagicLinkResponse,
    MagicLinkTokenData,
    MagicLinkConstants,
)
from usecases.api.auth.login.response import LoginResponse
from fastapi import HTTPException


@pytest.fixture
def test_user_id():
    """Fixture for test user UUID."""
    return uuid4()


@pytest.fixture
def test_user(test_user_id):
    """Fixture for test user account."""
    user = MagicMock(spec=UserAccount)
    user.uuid = test_user_id
    user.email = "test@example.com"
    user.is_active = True
    user.devices = []
    return user


@pytest.fixture
def test_session(test_user_id):
    """Fixture for test user session."""
    session = MagicMock(spec=UserSession)
    session.uuid = uuid4()
    session.user_uuid = test_user_id
    session.scopes = [
        AccessScopes.profile_write,
        AccessScopes.profile_read,
        AccessScopes.vpn
    ]
    session.is_active = True
    return session


@pytest.fixture
def mock_redis():
    """Fixture for mocked Redis storage."""
    redis = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    redis.set = AsyncMock()
    redis.setex = AsyncMock()
    redis.delete = AsyncMock()
    return redis


@pytest.mark.asyncio
class TestGenerateMagicLinkUseCase:
    """Test cases for GenerateMagicLinkUseCase."""

    async def test_generate_magic_link_success(self, test_user_id, test_user, mock_redis):
        """Test successful magic link generation."""
        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = GenerateMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=test_user)

            request = GenerateMagicLinkRequest(
                user_id=test_user_id,
                fingerprint="mobile_to_web"
            )

            response = await use_case.__execute__(request)

            # Verify response
            assert not response.has_errors()
            assert isinstance(response.value, GenerateMagicLinkResponse)
            assert response.value.magic_token is not None
            assert len(response.value.magic_token) > 0
            assert response.value.expires_in == MagicLinkConstants.TOKEN_EXPIRATION_SECONDS

            # Verify Redis was called
            mock_redis.set.assert_called_once()
            call_args = mock_redis.set.call_args
            # call_args[0] contains positional args: (key, value)
            assert call_args[0][0].startswith(MagicLinkConstants.REDIS_KEY_PREFIX)
            # call_args[1] contains keyword args: {'ex': 300}
            assert call_args[1]['ex'] == MagicLinkConstants.TOKEN_EXPIRATION_SECONDS

            # Verify stored data structure using Pydantic model
            stored_value = call_args[0][1]
            stored_data = MagicLinkTokenData.model_validate_json(stored_value)
            assert stored_data.user_id == test_user_id
            assert stored_data.fingerprint == MagicLinkConstants.DEFAULT_FINGERPRINT
            assert stored_data.used is False
            assert stored_data.created_at is not None

    async def test_generate_magic_link_user_not_found(self, test_user_id, mock_redis):
        """Test magic link generation with non-existent user."""
        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = GenerateMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=None)

            request = GenerateMagicLinkRequest(
                user_id=test_user_id,
                fingerprint="mobile_app"
            )

            with pytest.raises(HTTPException) as exc_info:
                await use_case.__execute__(request)

            assert exc_info.value.status_code == 404
            assert "User not found" in str(exc_info.value.detail)

            # Verify Redis was not called
            mock_redis.set.assert_not_called()

    async def test_generate_magic_link_custom_fingerprint(self, test_user_id, test_user, mock_redis):
        """Test magic link generation with custom fingerprint."""
        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = GenerateMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=test_user)

            request = GenerateMagicLinkRequest(
                user_id=test_user_id,
                fingerprint="custom_device_fingerprint"
            )

            response = await use_case.__execute__(request)

            assert not response.has_errors()

            # Verify fingerprint in stored data
            call_args = mock_redis.set.call_args
            stored_value = call_args[0][1]
            stored_data = MagicLinkTokenData.model_validate_json(stored_value)
            assert stored_data.fingerprint == "custom_device_fingerprint"

    async def test_generate_magic_link_unique_tokens(self, test_user_id, test_user, mock_redis):
        """Test that generated tokens are unique."""
        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = GenerateMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=test_user)

            request = GenerateMagicLinkRequest(user_id=test_user_id)

            # Generate multiple tokens
            tokens = []
            for _ in range(5):
                response = await use_case.__execute__(request)
                tokens.append(response.value.magic_token)

            # Verify all tokens are unique
            assert len(tokens) == len(set(tokens))


@pytest.mark.asyncio
class TestVerifyMagicLinkUseCase:
    """Test cases for VerifyMagicLinkUseCase."""

    async def test_verify_magic_link_success(self, test_user_id, test_user, test_session, mock_redis):
        """Test successful magic link verification."""
        magic_token = "test_magic_token_12345"
        token_data = MagicLinkTokenData(
            user_id=test_user_id,
            fingerprint="mobile_to_web",
            created_at=datetime.now(UTC),
            used=False
        )
        stored_data = token_data.model_dump_json()

        mock_redis.get = AsyncMock(return_value=stored_data)

        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = VerifyMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=test_user)
            use_case.create_session = AsyncMock(return_value=test_session)
            use_case.create_access_token = MagicMock(return_value="access_token_123")
            use_case.create_refresh_token = MagicMock(return_value="refresh_token_456")

            request = VerifyMagicLinkRequest(magic_token=magic_token)

            response = await use_case.__execute__(request)

            # Verify response
            assert not response.has_errors()
            assert isinstance(response.value, LoginResponse)
            assert response.value.access_token == "access_token_123"
            assert response.value.refresh_token == "refresh_token_456"
            assert response.value.token_type == "Bearer"

            # Verify Redis operations
            mock_redis.get.assert_called_once_with(f"magic_link:{magic_token}")
            mock_redis.delete.assert_called_once_with(f"magic_link:{magic_token}")

            # Verify session creation
            use_case.create_session.assert_called_once()
            session_args = use_case.create_session.call_args[1]
            assert session_args['user'] == test_user
            assert session_args['fingerprint'] == "mobile_to_web"
            assert AccessScopes.profile_read in session_args['scopes']

    async def test_verify_magic_link_invalid_token(self, mock_redis):
        """Test magic link verification with invalid token."""
        mock_redis.get = AsyncMock(return_value=None)

        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = VerifyMagicLinkUseCase()

            request = VerifyMagicLinkRequest(magic_token="invalid_token")

            with pytest.raises(HTTPException) as exc_info:
                await use_case.__execute__(request)

            assert exc_info.value.status_code == 400
            assert "Invalid or expired magic link" in str(exc_info.value.detail)

            # Verify delete was not called
            mock_redis.delete.assert_not_called()

    async def test_verify_magic_link_already_used(self, test_user_id, mock_redis):
        """Test magic link verification with already used token."""
        magic_token = "used_magic_token"
        token_data = MagicLinkTokenData(
            user_id=test_user_id,
            fingerprint="mobile_to_web",
            created_at=datetime.now(UTC),
            used=True  # Already used
        )
        stored_data = token_data.model_dump_json()

        mock_redis.get = AsyncMock(return_value=stored_data)

        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = VerifyMagicLinkUseCase()

            request = VerifyMagicLinkRequest(magic_token=magic_token)

            with pytest.raises(HTTPException) as exc_info:
                await use_case.__execute__(request)

            assert exc_info.value.status_code == 400
            assert "Magic link already used" in str(exc_info.value.detail)

            # Verify delete was not called (token already consumed)
            mock_redis.delete.assert_not_called()

    async def test_verify_magic_link_user_not_found(self, test_user_id, mock_redis):
        """Test magic link verification when user no longer exists."""
        magic_token = "valid_token_orphaned_user"
        token_data = MagicLinkTokenData(
            user_id=test_user_id,
            fingerprint="mobile_to_web",
            created_at=datetime.now(UTC),
            used=False
        )
        stored_data = token_data.model_dump_json()

        mock_redis.get = AsyncMock(return_value=stored_data)

        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = VerifyMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=None)

            request = VerifyMagicLinkRequest(magic_token=magic_token)

            with pytest.raises(HTTPException) as exc_info:
                await use_case.__execute__(request)

            assert exc_info.value.status_code == 400
            assert "User not found or inactive" in str(exc_info.value.detail)

            # Verify token was deleted (cleanup)
            mock_redis.delete.assert_called_once()

    async def test_verify_magic_link_inactive_user(self, test_user_id, test_user, mock_redis):
        """Test magic link verification with inactive user."""
        magic_token = "valid_token_inactive_user"
        token_data = MagicLinkTokenData(
            user_id=test_user_id,
            fingerprint="mobile_to_web",
            created_at=datetime.now(UTC),
            used=False
        )
        stored_data = token_data.model_dump_json()

        mock_redis.get = AsyncMock(return_value=stored_data)
        test_user.is_active = False  # User is inactive

        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = VerifyMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=test_user)

            request = VerifyMagicLinkRequest(magic_token=magic_token)

            with pytest.raises(HTTPException) as exc_info:
                await use_case.__execute__(request)

            assert exc_info.value.status_code == 400
            assert "User not found or inactive" in str(exc_info.value.detail)

    async def test_verify_magic_link_one_time_use(self, test_user_id, test_user, test_session, mock_redis):
        """Test that magic link can only be used once."""
        magic_token = "one_time_token"
        token_data = MagicLinkTokenData(
            user_id=test_user_id,
            fingerprint="mobile_to_web",
            created_at=datetime.now(UTC),
            used=False
        )
        stored_data = token_data.model_dump_json()

        # First verification succeeds
        mock_redis.get = AsyncMock(side_effect=[stored_data, None])

        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = VerifyMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=test_user)
            use_case.create_session = AsyncMock(return_value=test_session)
            use_case.create_access_token = MagicMock(return_value="access_token")
            use_case.create_refresh_token = MagicMock(return_value="refresh_token")

            request = VerifyMagicLinkRequest(magic_token=magic_token)

            # First use succeeds
            response = await use_case.__execute__(request)
            assert not response.has_errors()

            # Second use fails
            with pytest.raises(HTTPException) as exc_info:
                await use_case.__execute__(request)

            assert exc_info.value.status_code == 400
            assert "Invalid or expired" in str(exc_info.value.detail)

    async def test_verify_magic_link_preserves_fingerprint(
        self, test_user_id, test_user, test_session, mock_redis
    ):
        """Test that verification preserves the original fingerprint."""
        magic_token = "fingerprint_test_token"
        custom_fingerprint = "iPhone_14_Pro_iOS_17"
        token_data = MagicLinkTokenData(
            user_id=test_user_id,
            fingerprint=custom_fingerprint,
            created_at=datetime.now(UTC),
            used=False
        )
        stored_data = token_data.model_dump_json()

        mock_redis.get = AsyncMock(return_value=stored_data)

        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = VerifyMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=test_user)
            use_case.create_session = AsyncMock(return_value=test_session)
            use_case.create_access_token = MagicMock(return_value="access_token")
            use_case.create_refresh_token = MagicMock(return_value="refresh_token")

            request = VerifyMagicLinkRequest(magic_token=magic_token)

            await use_case.__execute__(request)

            # Verify session was created with correct fingerprint
            session_args = use_case.create_session.call_args[1]
            assert session_args['fingerprint'] == custom_fingerprint


class TestMagicLinkRequestModels:
    """Test request/response model validation."""

    def test_generate_magic_link_request_valid(self, test_user_id):
        """Test valid GenerateMagicLinkRequest creation."""
        request = GenerateMagicLinkRequest(
            user_id=test_user_id,
            fingerprint="test_device"
        )
        assert request.user_id == test_user_id
        assert request.fingerprint == "test_device"

    def test_generate_magic_link_request_default_fingerprint(self, test_user_id):
        """Test GenerateMagicLinkRequest with default fingerprint."""
        request = GenerateMagicLinkRequest(user_id=test_user_id)
        assert request.fingerprint == MagicLinkConstants.DEFAULT_FINGERPRINT

    def test_verify_magic_link_request_valid(self):
        """Test valid VerifyMagicLinkRequest creation."""
        request = VerifyMagicLinkRequest(magic_token="test_token_123")
        assert request.magic_token == "test_token_123"

    def test_generate_magic_link_response_valid(self):
        """Test GenerateMagicLinkResponse creation."""
        response = GenerateMagicLinkResponse(
            magic_token="test_token",
            expires_in=MagicLinkConstants.TOKEN_EXPIRATION_SECONDS
        )
        assert response.magic_token == "test_token"
        assert response.expires_in == MagicLinkConstants.TOKEN_EXPIRATION_SECONDS


@pytest.mark.asyncio
class TestMagicLinkSecurityFeatures:
    """Test security-related features of magic link implementation."""

    async def test_token_cryptographic_strength(self, test_user_id, test_user, mock_redis):
        """Test that generated tokens are cryptographically secure."""
        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = GenerateMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=test_user)

            request = GenerateMagicLinkRequest(user_id=test_user_id)
            response = await use_case.__execute__(request)

            token = response.value.magic_token
            # Token should be URL-safe and sufficiently long
            assert len(token) >= 32  # At least 32 characters
            assert all(c.isalnum() or c in '-_' for c in token)  # URL-safe characters

    async def test_replay_attack_prevention(self, test_user_id, mock_redis):
        """Test prevention of replay attacks."""
        magic_token = "replay_test_token"
        token_data = MagicLinkTokenData(
            user_id=test_user_id,
            fingerprint="mobile_to_web",
            created_at=datetime.now(UTC),
            used=True
        )
        stored_data = token_data.model_dump_json()

        mock_redis.get = AsyncMock(return_value=stored_data)

        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = VerifyMagicLinkUseCase()

            request = VerifyMagicLinkRequest(magic_token=magic_token)

            with pytest.raises(HTTPException) as exc_info:
                await use_case.__execute__(request)

            assert exc_info.value.status_code == 400
            assert "already used" in str(exc_info.value.detail).lower()

    async def test_token_expiration_time(self, test_user_id, test_user, mock_redis):
        """Test that token expiration is properly set."""
        with patch('usecases.api.auth.magic_link.usecase.cache_storage', return_value=mock_redis):
            use_case = GenerateMagicLinkUseCase()
            use_case.find_user_by_uuid = AsyncMock(return_value=test_user)

            request = GenerateMagicLinkRequest(user_id=test_user_id)
            response = await use_case.__execute__(request)

            # Verify expiration matches constant
            assert response.value.expires_in == MagicLinkConstants.TOKEN_EXPIRATION_SECONDS

            # Verify Redis set was called with correct TTL
            call_args = mock_redis.set.call_args
            assert call_args[1]['ex'] == MagicLinkConstants.TOKEN_EXPIRATION_SECONDS
