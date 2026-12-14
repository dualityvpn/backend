"""Simple test to verify the test setup works correctly."""

import pytest
import sys
from uuid import uuid4

def test_basic_setup():
    """Test that basic test setup works."""
    assert True


def test_uuid_generation():
    """Test UUID generation works."""
    user_id = uuid4()
    assert user_id is not None
    assert str(user_id) != str(uuid4())  # Should be unique


@pytest.mark.asyncio
async def test_async_setup():
    """Test that async testing works."""
    result = await async_function()
    assert result == "success"


async def async_function():
    """Simple async function for testing."""
    return "success"


def test_imports():
    """Test that we can import the referral modules."""
    try:
        from model.referral.referral import ReferralCode, CodeType
        from model.traffic.package import PackageID
        assert True  # If we get here, imports worked
    except ImportError as e:
        pytest.fail(f"Import failed: {e}")


class TestBasicReferralCode:
    """Basic test class to verify model creation."""
    
    def test_create_referral_code_enum(self):
        """Test creating referral code with enum values."""
        try:
            from model.referral.referral import CodeType, ReferralCodeState
            from model.traffic.package import PackageID
            
            # Test enum values
            assert CodeType.USER_REFERRAL.value == "user_referral"
            assert CodeType.PROMO_CODE.value == "promo_code"
            assert PackageID["SMALL"] is PackageID.SMALL
            
        except ImportError as e:
            pytest.skip(f"Skipping due to import error: {e}")
    
    def test_create_referral_code_object(self):
        """Test creating a referral code object."""
        try:
            from model.referral.referral import ReferralCode, CodeType
            from model.traffic.package import PackageID
            
            user_id = uuid4()
            code = ReferralCode(
                code="TEST123",
                referrer_id=user_id,
                code_type=CodeType.USER_REFERRAL,
                referrer_package_id=PackageID.SMALL,
                referred_package_id=PackageID.SMALL
            )
            
            assert code.code == "TEST123"
            assert code.referrer_id == user_id
            assert code.code_type == CodeType.USER_REFERRAL
            
        except ImportError as e:
            pytest.skip(f"Skipping due to import error: {e}")


if __name__ == "__main__":
    # Run this file directly to test basic functionality
    print("Testing basic setup...")
    
    # Test imports
    try:
        from model.referral.referral import ReferralCode, CodeType
        from model.traffic.package import PackageID
        print("✅ All imports successful")
    except ImportError as e:
        print(f"❌ Import failed: {e}")
        print("Make sure PYTHONPATH includes the src directory")
        sys.exit(1)
    
    # Test basic object creation
    try:
        user_id = uuid4()
        code = ReferralCode(
            code="TEST123",
            referrer_id=user_id,
            code_type=CodeType.USER_REFERRAL,
            referrer_package_id=PackageID.SMALL,
            referred_package_id=PackageID.SMALL
        )
        print("✅ ReferralCode object creation successful")
    except Exception as e:
        print(f"❌ Object creation failed: {e}")
        sys.exit(1)
    
    print("🎉 Basic setup test completed successfully!")
    print("You can now run the full test suite with:")
    print("  python run_referral_tests.py")
