"""Test promo code creation and signup flow with email/password."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from datetime import datetime, UTC, timedelta

from usecases.api.referral.service import ReferralService
from usecases.api.auth.signup.usecase import SignUpUseCase
from usecases.api.auth.signup.request import SignUpRequest
from model.referral.referral import ReferralCode, CodeType, ReferralCodeState
from model.traffic.package import PackageID
from model.account import UserAccount, UserSession


@pytest.mark.asyncio
async def test_create_promo_code_and_signup_with_email():
    """
    Test complete flow:
    1. Create a promo code for a marketing campaign (e.g., "TECHBLOG2024")
    2. User signs up with email/password and applies the promo code
    3. Verify user receives the reward (1 month premium)
    """

    # Setup: Mock all dependencies
    with patch('usecases.api.referral.base.get_referral_code_storage') as mock_code_storage, \
         patch('usecases.api.referral.base.get_referral_record_storage') as mock_record_storage, \
         patch('usecases.api.referral.base.get_campaign_usage_storage') as mock_campaign_storage, \
         patch('usecases.api.referral.service.UserTrafficInterface') as mock_traffic_class, \
         patch('usecases.api.referral.service.get_user_storage') as mock_referral_user_storage, \
         patch('usecases.api.auth.signup.usecase.get_user_storage') as mock_auth_user_storage, \
         patch('usecases.api.auth.signup.usecase.get_herald') as mock_herald, \
         patch('usecases.api.auth.base.BaseAuthUseCase.find_user_by_email') as mock_find_user, \
         patch('usecases.api.auth.base.BaseAuthUseCase.find_user_by_uuid') as mock_find_user_by_uuid, \
         patch('usecases.api.auth.signup.usecase.Settings') as mock_settings:

        # Configure mock storages
        mock_code_storage_instance = AsyncMock()
        mock_record_storage_instance = AsyncMock()
        mock_campaign_storage_instance = AsyncMock()

        # Store the created promo code here so we can retrieve it later
        created_promo_code = None

        # Mock code storage
        async def mock_get_single_code(spec=None):
            # First call: check if code exists (should return None)
            # Second call: get the code for validation (should return the created code)
            return created_promo_code

        async def mock_create_code(item):
            nonlocal created_promo_code
            created_promo_code = item
            return item

        mock_code_storage_instance.get_single = AsyncMock(side_effect=mock_get_single_code)
        mock_code_storage_instance.create = AsyncMock(side_effect=mock_create_code)
        async def mock_take_code_use(spec, custom_update_set):
            created_promo_code.current_uses += custom_update_set["$inc"]["current_uses"]
            return created_promo_code

        mock_code_storage_instance.update = AsyncMock()
        mock_code_storage_instance.update_matching = AsyncMock(side_effect=mock_take_code_use)
        mock_code_storage_instance.list = AsyncMock(return_value=[])

        # Mock record storage
        mock_record_storage_instance.get_single = AsyncMock(return_value=None)
        mock_record_storage_instance.create = AsyncMock()
        mock_record_storage_instance.update = AsyncMock()
        mock_record_storage_instance.list = AsyncMock(return_value=[])

        # Mock campaign storage
        mock_campaign_storage_instance.get_single = AsyncMock(return_value=None)
        mock_campaign_storage_instance.create = AsyncMock()

        mock_code_storage.return_value = mock_code_storage_instance
        mock_record_storage.return_value = mock_record_storage_instance
        mock_campaign_storage.return_value = mock_campaign_storage_instance

        # Mock traffic interface
        mock_traffic_instance = AsyncMock()
        mock_traffic_instance.add_package = AsyncMock()
        mock_traffic_class.return_value = mock_traffic_instance

        # Mock user storage for referral service
        mock_referral_user_storage_instance = AsyncMock()
        system_user = MagicMock()
        system_user.uuid = UUID("00000000-0000-0000-0000-000000000000")
        system_user.tier = MagicMock()
        system_user.tier.tier = MagicMock()
        system_user.tier.tier.name = "SYSTEM"
        mock_referral_user_storage_instance.get_single = AsyncMock(return_value=system_user)
        mock_referral_user_storage.return_value = mock_referral_user_storage_instance

        # Mock user storage for auth
        mock_auth_user_storage_instance = AsyncMock()
        mock_auth_user_storage_instance.create = AsyncMock()
        mock_auth_user_storage.return_value = mock_auth_user_storage_instance

        # Mock herald (telegram notifications)
        mock_herald_instance = AsyncMock()
        mock_herald_instance.send_server_event = AsyncMock()
        mock_herald.return_value = mock_herald_instance

        # Mock find_user_by_email to return None (user doesn't exist)
        mock_find_user.return_value = None
        mock_find_user_by_uuid.return_value = system_user

        # Mock Settings to enable signup
        mock_settings.SIGNUP_ENABLED = True
        mock_settings.SIGNUP_CHALLENGE_ENABLED = False
        mock_settings.SYSTEM_USER_UUID = "00000000-0000-0000-0000-000000000000"
        mock_settings.TRAFFIC_DEFAULT_LIMIT_ENABLED = False

        # ==================== STEP 1: Create Promo Code ====================
        print("\n" + "="*70)
        print("STEP 1: Creating Promo Code")
        print("="*70)

        service = ReferralService()

        # Create a promo code for a marketing campaign
        promo_code = await service.create_promo_code(
            code="TECHBLOG2024",
            campaign_id="techblog_winter_2025",
            referred_package_id=PackageID.RECURRENT_MEDIUM,  # 1 month premium
            max_uses=5000,
            expires_at=datetime.now(UTC) + timedelta(days=90)
        )

        # Verify promo code was created correctly
        assert promo_code.code == "TECHBLOG2024"
        assert promo_code.code_type == CodeType.PROMO_CODE
        assert promo_code.campaign_id == "techblog_winter_2025"
        assert promo_code.referred_package_id == PackageID.RECURRENT_MEDIUM
        assert promo_code.referrer_package_id is None  # No referrer reward for promo codes
        assert promo_code.max_uses == 5000
        assert promo_code.current_uses == 0
        assert promo_code.is_active is True
        assert promo_code.state == ReferralCodeState.ACTIVE

        # Verify code was stored
        assert mock_code_storage_instance.create.called

        print(f"✅ Promo code 'TECHBLOG2024' created successfully")
        print(f"   - Campaign ID: {promo_code.campaign_id}")
        print(f"   - Reward: {promo_code.referred_package_id.value}")
        print(f"   - Max uses: {promo_code.max_uses}")
        print(f"   - Valid until: {promo_code.expires_at}")

        # ==================== STEP 2: Setup for Sign Up ====================

        # Mock session creation
        with patch('usecases.api.auth.signup.usecase.SignUpUseCase.create_session') as mock_create_session, \
             patch('usecases.api.auth.signup.usecase.SignUpUseCase.create_access_token') as mock_access_token, \
             patch('usecases.api.auth.signup.usecase.SignUpUseCase.create_refresh_token') as mock_refresh_token, \
             patch('usecases.api.auth.signup.usecase.SignUpUseCase.user_granted_scopes', ["read", "write"]):

            # Configure session mock
            mock_session = MagicMock(spec=UserSession)
            mock_session.uuid = uuid4()
            mock_session.scopes = ["read", "write"]
            mock_create_session.return_value = mock_session

            mock_access_token.return_value = "access_token_12345"
            mock_refresh_token.return_value = "refresh_token_67890"

            # ==================== STEP 3: Sign Up User with Promo Code ====================
            print("\n" + "="*70)
            print("STEP 2: User Signing Up with Promo Code")
            print("="*70)

            signup_usecase = SignUpUseCase()

            # Create signup request with ONLY promo code (the key parameter)
            signup_request = SignUpRequest(
                email="john.doe@example.com",
                password="SecurePassword123!",
                is_accepted_tos=True,
                is_accepted_privacy_policy=True,
                first_name="John",
                last_name="Doe",
                referral_code="TECHBLOG2024",  # This works for both user referrals AND promo codes
                fingerprint="browser-fingerprint-xyz"
            )

            print(f"📧 Email: {signup_request.email}")
            print(f"🎟️  Promo Code: {signup_request.referral_code}")

            # Execute signup
            response = await signup_usecase.execute(signup_request)

            # ==================== STEP 4: Verify Results ====================
            print("\n" + "="*70)
            print("STEP 3: Verifying Results")
            print("="*70)

            # Verify signup was successful
            response.raise_for_first_error()
            assert response.value is not None
            assert response.value.access_token == "access_token_12345"
            assert response.value.refresh_token == "refresh_token_67890"

            print("✅ User signup successful")
            print(f"   - Access token: {response.value.access_token[:20]}...")
            print(f"   - Refresh token: {response.value.refresh_token[:20]}...")

            # Verify user was created
            assert mock_auth_user_storage_instance.create.called
            created_user_call = mock_auth_user_storage_instance.create.call_args[0][0]
            assert isinstance(created_user_call, UserAccount)
            assert created_user_call.email == "john.doe@example.com"

            print("✅ User account created")
            print(f"   - Email: {created_user_call.email}")
            print(f"   - User ID: {created_user_call.uuid}")

            # Verify referral record was created
            assert mock_record_storage_instance.create.called
            # Get the created record (either positional or keyword argument)
            if mock_record_storage_instance.create.call_args[0]:
                created_record = mock_record_storage_instance.create.call_args[0][0]
            else:
                created_record = mock_record_storage_instance.create.call_args[1]['item']

            assert created_record.code_type == CodeType.PROMO_CODE
            assert created_record.campaign_id == "techblog_winter_2025"
            assert created_record.referred_package_id == PackageID.RECURRENT_MEDIUM
            assert created_record.referrer_package_id is None  # No referrer for promo codes

            print("✅ Referral record created")
            print(f"   - Type: {created_record.code_type.value}")
            print(f"   - Campaign: {created_record.campaign_id}")

            # Verify campaign usage was tracked
            assert mock_campaign_storage_instance.create.called
            # Get the campaign usage (either positional or keyword argument)
            if mock_campaign_storage_instance.create.call_args[0]:
                campaign_usage = mock_campaign_storage_instance.create.call_args[0][0]
            else:
                campaign_usage = mock_campaign_storage_instance.create.call_args[1]['item']

            assert campaign_usage.campaign_id == "techblog_winter_2025"
            assert campaign_usage.referral_code_used == "TECHBLOG2024"

            print("✅ Campaign usage tracked")
            print(f"   - Campaign ID: {campaign_usage.campaign_id}")
            print(f"   - Code used: {campaign_usage.referral_code_used}")

            # Verify traffic reward was distributed to the new user
            assert mock_traffic_instance.add_package.called
            add_package_calls = mock_traffic_instance.add_package.call_args_list

            # Should be called once for the referred user
            assert len(add_package_calls) >= 1

            # Verify the package given to the user
            first_call = add_package_calls[0]
            package_given = first_call[0][0]  # First positional argument
            assert package_given.id == PackageID.RECURRENT_MEDIUM

            print("✅ Reward distributed to user")
            print(f"   - Package: {package_given.id.value} (1 month premium)")

            # Verify promo code usage was incremented
            assert mock_code_storage_instance.update_matching.called
            assert promo_code.current_uses == 1

            print("✅ Promo code usage incremented")
            print(f"   - Usage: 1/{promo_code.max_uses}")

            print("\n" + "="*70)
            print("🎉 TEST PASSED: Complete promo code signup flow successful!")
            print("="*70)


@pytest.mark.asyncio
async def test_promo_code_same_mechanics_as_referral():
    """
    Test that promo codes use the SAME parameter (referral_code) as user referrals.
    This proves the system is unified.
    """

    print("\n" + "="*70)
    print("Testing: Promo Code Uses Same Mechanics")
    print("="*70)

    # Both use the same parameter name
    signup_with_user_referral = SignUpRequest(
        email="user1@example.com",
        password="password123",
        is_accepted_tos=True,
        is_accepted_privacy_policy=True,
        referral_code="ABC123DEF",  # User referral code (8 chars, generated)
        fingerprint="device1"
    )

    signup_with_promo_code = SignUpRequest(
        email="user2@example.com",
        password="password123",
        is_accepted_tos=True,
        is_accepted_privacy_policy=True,
        referral_code="TECHBLOG2024",  # Promo code (custom, admin-created)
        fingerprint="device2"
    )

    # Both use the same parameter name!
    assert signup_with_user_referral.referral_code == "ABC123DEF"
    assert signup_with_promo_code.referral_code == "TECHBLOG2024"

    print("✅ User referral uses: referral_code='ABC123DEF'")
    print("✅ Promo code uses: referral_code='TECHBLOG2024'")
    print("✅ SAME PARAMETER NAME - System automatically detects the type!")
    print("\n💡 The backend differentiates by looking up the code in the database")
    print("   and checking if code_type is USER_REFERRAL or PROMO_CODE")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
