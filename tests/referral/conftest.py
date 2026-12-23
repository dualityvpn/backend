"""Conftest for referral module test suite."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from datetime import datetime, UTC, timedelta

from model.referral.referral import (
    ReferralCode, ReferralRecord, CampaignUsage, ReferralStatus, 
    ReferralCodeState, CodeType, ReferralRewards
)
from model.traffic.package import PackageID
from model.account import UserAccount
from tests.fakes.mongo import apply_update, matches


@pytest.fixture
def test_user_id():
    """Test user UUID for referral tests."""
    return uuid4()


@pytest.fixture
def referrer_user_id():
    """Test referrer user UUID for referral tests."""
    return uuid4()


@pytest.fixture
def system_user_id():
    """System/admin user UUID for promo codes."""
    return UUID("00000000-0000-0000-0000-000000000000")


@pytest.fixture
def sample_user_account(test_user_id):
    """Sample user account for testing."""
    account = MagicMock()
    account.uuid = test_user_id
    account.email = "test@example.com"
    account.username = "testuser"
    return account


@pytest.fixture
def sample_user_referral_code(referrer_user_id):
    """Sample user referral code for testing."""
    return ReferralCode(
        code="TESTREF1",
        referrer_id=referrer_user_id,
        code_type=CodeType.USER_REFERRAL,
        referrer_package_id=PackageID.SMALL,
        referred_package_id=PackageID.SMALL,
        max_uses=1
    )


@pytest.fixture
def sample_completed_referral_code(referrer_user_id):
    """Sample completed referral code for testing."""
    code = ReferralCode(
        code="COMPLETED1",
        referrer_id=referrer_user_id,
        code_type=CodeType.USER_REFERRAL,
        referrer_package_id=PackageID.SMALL,
        referred_package_id=PackageID.SMALL,
        max_uses=1
    )
    code.current_uses = 1
    code.mark_as_completed()
    return code


@pytest.fixture
def sample_promo_code(system_user_id):
    """Sample promo code for testing."""
    return ReferralCode(
        code="PROMO100",
        referrer_id=system_user_id,
        code_type=CodeType.PROMO_CODE,
        campaign_id="VPN_BOOST_2025",
        referred_package_id=PackageID.LARGE,
        max_uses=100,
        expires_at=datetime.now(UTC) + timedelta(days=90)
    )


@pytest.fixture
def sample_expired_referral_code(referrer_user_id):
    """Sample expired referral code for testing."""
    code = ReferralCode(
        code="EXPIRED1",
        referrer_id=referrer_user_id,
        code_type=CodeType.USER_REFERRAL,
        referrer_package_id=PackageID.SMALL,
        referred_package_id=PackageID.SMALL,
        max_uses=1,
        expires_at=datetime.now(UTC) - timedelta(days=1)  # Expired yesterday
    )
    code.mark_as_expired()
    return code


class MockStorage:
    """Mock storage interface for testing."""
    
    def __init__(self):
        self.data = []
        self.created_items = []
        self.updated_items = []
    
    async def get_single(self, spec=None):
        """Get single item from storage."""
        return None
    
    async def list(self, spec=None):
        """List items from storage."""
        return self.data
    
    async def create(self, item):
        """Create item in storage."""
        self.created_items.append(item)
        self.data.append(item)
        return item
    
    async def update(self, item, spec=None):
        """Update item in storage."""
        self.updated_items.append(item)
        return item

    async def update_matching(self, spec, custom_update_set):
        """The first stored item matching the spec, updated in place; None when none matches."""
        query = spec.build_query()
        for index, item in enumerate(self.data):
            document = item.serialize()
            if matches(document, query):
                apply_update(document, custom_update_set)
                self.data[index] = type(item).model_validate(document)
                return self.data[index]
        return None

    async def update_custom(self, spec, custom_update_set):
        """Every stored item matching the spec, updated in place."""
        query = spec.build_query()
        for index, item in enumerate(self.data):
            document = item.serialize()
            if matches(document, query):
                apply_update(document, custom_update_set)
                self.data[index] = type(item).model_validate(document)


@pytest.fixture
def mock_storage():
    """Mock storage for referral components."""
    storage = {
        'code': MockStorage(),
        'record': MockStorage(),
        'campaign': MockStorage(),
        'user': MockStorage(),  # no account: none is the referrer's own (ReferralService.is_referrers_own_account)
    }
    
    # Patch all storage functions
    with patch('usecases.storage.shortcuts.get_referral_code_storage', return_value=storage['code']), \
         patch('usecases.storage.shortcuts.get_referral_record_storage', return_value=storage['record']), \
         patch('usecases.storage.shortcuts.get_campaign_usage_storage', return_value=storage['campaign']), \
         patch('usecases.api.referral.base.get_referral_code_storage', return_value=storage['code']), \
         patch('usecases.api.referral.base.get_referral_record_storage', return_value=storage['record']), \
         patch('usecases.api.referral.base.get_campaign_usage_storage', return_value=storage['campaign']), \
         patch('usecases.api.partner.base.get_user_storage', return_value=storage['user']):
        yield storage


@pytest.fixture
def mock_traffic_interface():
    """Mock UserTrafficInterface for testing reward distribution."""
    with patch('usecases.api.referral.service.UserTrafficInterface') as mock_traffic_class:
        # Create mock instance
        mock_instance = AsyncMock()
        mock_instance.add_package = AsyncMock()
        mock_instance.set_limit = AsyncMock()
        mock_instance.extend_limit = AsyncMock()
        mock_instance.reset_traffic = AsyncMock()
        mock_instance.current_limit = AsyncMock(return_value=1000000)  # 1MB
        mock_instance.total_used = AsyncMock(return_value=0)
        mock_instance.is_suspended = AsyncMock(return_value=False)
        mock_instance.notify_user = AsyncMock()
        mock_instance.send_telegram = AsyncMock()
        mock_instance.set_next_reset = AsyncMock()
        
        # Return the mock instance when UserTrafficInterface is instantiated
        mock_traffic_class.return_value = mock_instance
        
        yield mock_instance


@pytest.fixture
def mock_package_factory():
    """Mock package factory for creating data packages."""
    with patch('usecases.api.referral.service.package_factory') as mock_factory:
        # Create mock package
        mock_package = MagicMock()
        mock_package.id = PackageID.SMALL
        mock_package.capacity = 1000000  # 1MB
        mock_package.readable.return_value = "1MB Package"
        mock_package.time_to_live = None
        mock_package.should_fallback.return_value = False
        mock_package.is_recurrent.return_value = False
        
        mock_factory.return_value = mock_package
        yield mock_factory


@pytest.fixture
def mock_user_storage():
    """Mock user storage for testing."""
    with patch('usecases.api.referral.usecases.get_user_storage') as mock_storage:
        mock_instance = AsyncMock()
        mock_storage.return_value = mock_instance
        yield mock_instance


# Auto-use fixtures for all tests
@pytest.fixture(autouse=True)
def setup_database_mocks():
    """Automatically mock database operations for all tests."""
    # Mock the MongoDB repository and related database calls
    with patch('sdk.storage.get_db_gateway') as mock_gateway, \
         patch('sdk.repository.mongo.repository.MongoRepository') as mock_repo, \
         patch('usecases.storage.shortcuts.get_user_storage') as mock_user_storage, \
         patch('usecases.api.referral.service.get_user_storage') as mock_user_storage_service:
        
        # Configure mock repository
        mock_repo_instance = AsyncMock()
        mock_repo_instance.get_single = AsyncMock(return_value=None)
        mock_repo_instance.list = AsyncMock(return_value=[])
        mock_repo_instance.create = AsyncMock()
        mock_repo_instance.update = AsyncMock()
        mock_repo_instance.delete = AsyncMock()
        mock_repo.return_value = mock_repo_instance
        
        # Configure mock gateway
        mock_gateway_instance = MagicMock()
        mock_gateway.return_value = mock_gateway_instance
        
        # Configure mock user storage (both import paths)
        mock_user_storage_instance = AsyncMock()
        # Default: return a mock user with a FREE tier so service logic can proceed
        default_mock_user = MagicMock()
        default_mock_user.uuid = uuid4()
        default_mock_user.tier = MagicMock()
        default_mock_user.tier.tier = MagicMock()
        default_mock_user.tier.tier.name = "FREE"
        mock_user_storage_instance.get_single = AsyncMock(return_value=default_mock_user)
        mock_user_storage.return_value = mock_user_storage_instance
        mock_user_storage_service.return_value = mock_user_storage_instance
        
        yield {
            'repository': mock_repo_instance,
            'gateway': mock_gateway_instance,
            'user_storage': mock_user_storage_instance
        }


@pytest.fixture(autouse=True)
def setup_traffic_interface_mock():
    """Automatically mock UserTrafficInterface for all tests."""
    with patch('usecases.api.referral.service.UserTrafficInterface') as mock_traffic_class, \
         patch('interfaces.UserTrafficInterface') as mock_traffic_class_alt:
        
        # Create mock instance
        mock_instance = AsyncMock()
        mock_instance.add_package = AsyncMock()
        mock_instance.set_limit = AsyncMock()
        mock_instance.extend_limit = AsyncMock()
        mock_instance.reset_traffic = AsyncMock()
        mock_instance.current_limit = AsyncMock(return_value=1000000)  # 1MB
        mock_instance.total_used = AsyncMock(return_value=0)
        mock_instance.is_suspended = AsyncMock(return_value=False)
        mock_instance.notify_user = AsyncMock()
        mock_instance.send_telegram = AsyncMock()
        mock_instance.set_next_reset = AsyncMock()
        
        # Return the mock instance when UserTrafficInterface is instantiated
        mock_traffic_class.return_value = mock_instance
        mock_traffic_class_alt.return_value = mock_instance
        
        yield mock_instance


@pytest.fixture(autouse=True)
def setup_settings_mock():
    """Automatically mock Settings for all tests."""
    with patch('usecases.api.referral.service.Settings') as mock_settings_class, \
         patch('settings.Settings') as mock_settings_alt:
        
        # Configure mock settings
        mock_settings_class.MONGO_DATABASE = {
            'host': 'localhost',
            'port': 27017,
            'database': 'test_db'
        }
        mock_settings_class.REDIS_DATABASE = {
            'host': 'localhost',
            'port': 6379,
            'database': 0
        }
        mock_settings_class.TRAFFIC_DEFAULT_LIMIT_ENABLED = True
        mock_settings_class.SYSTEM_USER_UUID = "00000000-0000-0000-0000-000000000000"
        
        # Also configure the alternative import path
        mock_settings_alt.MONGO_DATABASE = mock_settings_class.MONGO_DATABASE
        mock_settings_alt.REDIS_DATABASE = mock_settings_class.REDIS_DATABASE
        mock_settings_alt.TRAFFIC_DEFAULT_LIMIT_ENABLED = mock_settings_class.TRAFFIC_DEFAULT_LIMIT_ENABLED
        mock_settings_alt.SYSTEM_USER_UUID = mock_settings_class.SYSTEM_USER_UUID
        
        yield mock_settings_class


@pytest.fixture(autouse=True)
def mock_logging():
    """Mock logging for tests."""
    with patch('logging.getLogger') as mock_logger:
        mock_logger_instance = MagicMock()
        mock_logger.return_value = mock_logger_instance
        yield mock_logger_instance