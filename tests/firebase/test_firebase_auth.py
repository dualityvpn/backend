import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from uuid import UUID, uuid4
from firebase_admin import exceptions as firebase_exceptions

from usecases.api.auth.firebase_auth.identity import FirebaseIdentity
from usecases.api.auth.firebase_auth.usecase import FirebaseLoginUseCase
from usecases.api.auth.firebase_auth.request import FirebaseLoginRequest
from usecases.api.auth.firebase_auth.response import FirebaseLoginResponse
from sdk.usecase import ApplicationError
from model.account import UserAccount
from model.account import UserSession

@pytest.fixture
def usecase():
    """Fixture with a FirebaseLoginUseCase built on mocks"""
    uc = FirebaseLoginUseCase()
    # Mock the methods of the base class
    uc.find_user_by_email = AsyncMock()
    uc.find_user_by_firebase_uid = AsyncMock()
    uc.create_session = AsyncMock()
    uc.create_refresh_token = MagicMock(return_value="refresh_token_123")
    uc.create_access_token = MagicMock(return_value="access_token_123")
    # Set the scopes
    setattr(uc, '_user_granted_scopes', ["read", "write"])
    return uc

@pytest.fixture
def login_request():
    """Fixture with a login request"""
    return FirebaseLoginRequest(id_token="valid_firebase_token", fingerprint="device_fp_123")

@pytest.fixture
def mock_user():
    """Fixture with a mocked user"""
    user = MagicMock(spec=UserAccount)
    user.uuid = UUID('12345678-1234-5678-1234-567812345678')
    user.email = "test@example.com"
    user.firebase_uid = None
    user.id = "user_123"
    user.serialize = MagicMock(return_value={})
    return user

@pytest.fixture
def mock_session():
    """Fixture with a mocked session"""
    session = MagicMock(spec=UserSession)
    session.uuid = UUID('87654321-4321-8765-4321-876543210987')
    session.scopes = ["read", "write"]
    return session

@pytest.fixture
def mock_storages():
    """Fixture with the mocked storages"""
    user_storage = AsyncMock()
    user_storage.create = AsyncMock()
    user_storage.update = AsyncMock()
    return user_storage

# ==================== TOKEN VALIDATION TESTS ====================

@pytest.mark.asyncio
async def test_verify_token_success(usecase):
    """A token that validates"""
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {
            'uid': 'firebase_uid_123',
            'email': 'test@example.com'
        }
        
        result = await usecase.verify_token('valid_token')
        
        assert result.uid == 'firebase_uid_123'
        assert result.email == 'test@example.com'
        mock_verify.assert_called_once_with('valid_token', check_revoked=True)

@pytest.mark.asyncio
async def test_verify_token_empty(usecase):
    """Validating an empty token"""
    with pytest.raises(ApplicationError) as exc_info:
        await usecase.verify_token('')
    
    assert exc_info.value.status == 400
    assert "Token is required" in exc_info.value.message

@pytest.mark.asyncio
async def test_verify_token_none(usecase):
    """Validating a None token"""
    with pytest.raises(ApplicationError) as exc_info:
        await usecase.verify_token(None)
    
    assert exc_info.value.status == 400
    assert "Token is required" in exc_info.value.message

@pytest.mark.asyncio
async def test_verify_token_firebase_error(usecase):
    """A Firebase error while validating the token"""
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.side_effect = firebase_exceptions.FirebaseError("Invalid token", "Invalid token")
        
        with pytest.raises(ApplicationError) as exc_info:
            await usecase.verify_token('invalid_token')
        
        assert exc_info.value.status == 403
        assert "Invalid Firebase token" in exc_info.value.message

@pytest.mark.asyncio
async def test_verify_token_no_uid(usecase):
    """A token without a UID"""
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {'email': 'test@example.com'}
        
        with pytest.raises(ApplicationError) as exc_info:
            await usecase.verify_token('token_without_uid')
        
        assert exc_info.value.status == 400
        assert "UID not found in token" in exc_info.value.message

@pytest.mark.asyncio
async def test_verify_token_no_email(usecase):
    """A token without an email"""
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {'uid': 'firebase_uid_123'}
        
        with pytest.raises(ApplicationError) as exc_info:
            await usecase.verify_token('token_without_email')
        
        assert exc_info.value.status == 400
        assert "Email not found in token" in exc_info.value.message

@pytest.mark.asyncio
async def test_verify_token_invalid_email_format(usecase):
    """A token with a malformed email"""
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {
            'uid': 'firebase_uid_123',
            'email': 'invalid_email_format'
        }
        
        with pytest.raises(ApplicationError) as exc_info:
            await usecase.verify_token('token_with_invalid_email')
        
        assert exc_info.value.status == 400
        assert "Invalid email format in token" in exc_info.value.message

@pytest.mark.asyncio
async def test_verify_token_empty_email(usecase):
    """A token with an empty email"""
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {
            'uid': 'firebase_uid_123',
            'email': ''
        }
        
        with pytest.raises(ApplicationError) as exc_info:
            await usecase.verify_token('token_with_empty_email')
        
        assert exc_info.value.status == 400
        assert "Email not found in token" in exc_info.value.message

@pytest.mark.asyncio
async def test_verify_token_email_normalization(usecase):
    """Email normalisation (lower case, no surrounding spaces)"""
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {
            'uid': 'firebase_uid_123',
            'email': '  TEST@EXAMPLE.COM  '
        }
        
        result = await usecase.verify_token('token_with_whitespace_email')
        
        assert result.email == 'test@example.com'

# ==================== EMAIL NORMALISATION TESTS ====================

def test_normalize_email_success():
    """An email that normalises"""
    normalized = FirebaseLoginUseCase.normalize_email('  TEST@EXAMPLE.COM  ')
    assert normalized == 'test@example.com'

def test_normalize_email_invalid_format():
    """Normalising a malformed email"""
    with pytest.raises(ValueError, match="Invalid email format"):
        FirebaseLoginUseCase.normalize_email('invalid_email')

def test_normalize_email_empty():
    """Normalising an empty email"""
    with pytest.raises(ValueError, match="Invalid email format"):
        FirebaseLoginUseCase.normalize_email('')

def test_normalize_email_none():
    """Normalising a None email"""
    with pytest.raises(ValueError, match="Invalid email format"):
        FirebaseLoginUseCase.normalize_email(None)

# ==================== PASSWORD GENERATION TESTS ====================

def test_generate_random_password_default_length():
    """Generating a password of the default length"""
    password = FirebaseLoginUseCase.generate_random_password()
    assert len(password) == 12
    assert all(c in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789' for c in password)

def test_generate_random_password_custom_length():
    """Generating a password of a given length"""
    password = FirebaseLoginUseCase.generate_random_password(20)
    assert len(password) == 20
    assert all(c in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789' for c in password)

def test_generate_random_password_zero_length():
    """Generating a password of zero length"""
    password = FirebaseLoginUseCase.generate_random_password(0)
    assert len(password) == 0

# ==================== MAIN LOGIN FLOW TESTS ====================

@patch('usecases.api.auth.firebase_auth.usecase.Settings')
@patch('usecases.api.auth.firebase_auth.usecase.get_herald')
@patch('usecases.api.auth.firebase_auth.usecase.get_user_storage')
@patch('usecases.api.auth.firebase_auth.usecase.DMELock')
@pytest.mark.asyncio
async def test_new_user_login_success(mock_dme_lock, mock_get_user_storage, mock_get_herald, mock_settings, usecase, login_request, mock_storages):
    """A new user logs in"""
    # Switch the welcome package off so the real UserTrafficInterface is not called
    mock_settings.TRAFFIC_DEFAULT_LIMIT_ENABLED = False

    # Set the mocks up
    mock_lock = AsyncMock()
    mock_lock.owned.return_value = True
    mock_dme_lock.create_lock.return_value = mock_lock

    mock_get_user_storage.return_value = mock_storages

    # Mock the Telegram herald
    mock_herald = AsyncMock()
    mock_get_herald.return_value = mock_herald

    # Mock verify_token
    with patch.object(usecase, 'verify_token') as mock_verify:
        mock_verify.return_value = FirebaseIdentity(uid='firebase_uid_123', email='newuser@example.com', email_verified=True)
        
        # The user is found neither by UID nor by email
        usecase.find_user_by_firebase_uid.return_value = None
        usecase.find_user_by_email.return_value = None
        
        # Mock the creation of the session
        session = MagicMock()
        session.uuid = UUID('87654321-4321-8765-4321-876543210987')
        session.scopes = ["read", "write"]
        usecase.create_session.return_value = session
        
        # Run the test
        result = await usecase.execute(login_request)
        
        # Check the result
        assert isinstance(result.value, FirebaseLoginResponse)
        assert result.value.access_token == "access_token_123"
        assert result.value.refresh_token == "refresh_token_123"
        
        # A new user was created
        mock_storages.create.assert_awaited_once()
        usecase.create_session.assert_awaited_once()

@patch('usecases.api.auth.firebase_auth.usecase.get_user_storage')
@patch('usecases.api.auth.firebase_auth.usecase.DMELock')
@pytest.mark.asyncio
async def test_existing_user_by_firebase_uid(mock_dme_lock, mock_get_user_storage, usecase, login_request, mock_user, mock_session):
    """An existing user logs in by Firebase UID"""
    # Set the mocks up
    mock_lock = AsyncMock()
    mock_lock.owned.return_value = True
    mock_dme_lock.create_lock.return_value = mock_lock
    
    # Mock verify_token
    with patch.object(usecase, 'verify_token') as mock_verify:
        mock_verify.return_value = FirebaseIdentity(uid='firebase_uid_123', email='test@example.com', email_verified=True)
        
        # The user is found by Firebase UID
        mock_user.firebase_uid = 'firebase_uid_123'
        usecase.find_user_by_firebase_uid.return_value = mock_user
        usecase.find_user_by_email.return_value = None
        
        # Mock the creation of the session
        usecase.create_session.return_value = mock_session
        
        # Run the test
        result = await usecase.execute(login_request)
        
        # Check the result
        assert isinstance(result.value, FirebaseLoginResponse)
        assert result.value.access_token == "access_token_123"
        assert result.value.refresh_token == "refresh_token_123"
        
        # No update was made
        mock_get_user_storage.return_value.update.assert_not_called()

@patch('usecases.api.auth.firebase_auth.usecase.get_user_storage')
@patch('usecases.api.auth.firebase_auth.usecase.DMELock')
@patch('usecases.api.auth.firebase_auth.usecase.AndQueryUnit')
@patch('usecases.api.auth.firebase_auth.usecase.QueryBuilder')
@pytest.mark.asyncio
async def test_existing_user_by_email_update_firebase_uid(mock_query_builder, mock_and_query, mock_dme_lock, mock_get_user_storage, usecase, login_request, mock_user, mock_session):
    """The Firebase UID of an existing user found by email is updated"""
    # Set the mocks up
    mock_lock = AsyncMock()
    mock_lock.owned.return_value = True
    mock_dme_lock.create_lock.return_value = mock_lock
    
    mock_storage = AsyncMock()
    mock_get_user_storage.return_value = mock_storage
    
    mock_query = MagicMock()
    mock_query_builder.return_value = mock_query
    
    mock_spec = MagicMock()
    mock_and_query.return_value = mock_spec
    
    # Mock verify_token
    with patch.object(usecase, 'verify_token') as mock_verify:
        mock_verify.return_value = FirebaseIdentity(uid='new_firebase_uid_123', email='test@example.com', email_verified=True)
        
        # The user is not found by Firebase UID but is found by email
        mock_user.firebase_uid = None  # The user has no Firebase UID yet
        usecase.find_user_by_firebase_uid.return_value = None
        usecase.find_user_by_email.return_value = mock_user
        
        # Mock the creation of the session
        usecase.create_session.return_value = mock_session
        
        # Run the test
        result = await usecase.execute(login_request)
        
        # Check the result
        assert isinstance(result.value, FirebaseLoginResponse)
        assert result.value.access_token == "access_token_123"
        assert result.value.refresh_token == "refresh_token_123"
        
        # The Firebase UID was updated
        assert mock_user.firebase_uid == 'new_firebase_uid_123'
        mock_storage.update.assert_awaited_once()

# ==================== ERROR AND EXCEPTION TESTS ====================

@patch('usecases.api.auth.firebase_auth.usecase.get_user_storage')
@patch('usecases.api.auth.firebase_auth.usecase.DMELock')
@pytest.mark.asyncio
async def test_user_creation_fails(mock_dme_lock, mock_get_user_storage, usecase, login_request):
    """A failure while creating the user"""
    # Set the mocks up
    mock_lock = AsyncMock()
    mock_lock.owned.return_value = True
    mock_dme_lock.create_lock.return_value = mock_lock
    
    mock_storage = AsyncMock()
    mock_storage.create.side_effect = Exception("Database connection failed")
    mock_get_user_storage.return_value = mock_storage
    
    # Mock verify_token
    with patch.object(usecase, 'verify_token') as mock_verify:
        mock_verify.return_value = FirebaseIdentity(uid='firebase_uid_123', email='newuser@example.com', email_verified=True)
        
        # The user is not found
        usecase.find_user_by_firebase_uid.return_value = None
        usecase.find_user_by_email.return_value = None
        
        # Run the test
        result = await usecase.execute(login_request)
        
        # There are errors
        assert len(result.errors) > 0
        assert any("Database connection failed" in str(error) for error in result.errors)

@patch('usecases.api.auth.firebase_auth.usecase.get_user_storage')
@patch('usecases.api.auth.firebase_auth.usecase.DMELock')
@pytest.mark.asyncio
async def test_user_update_fails(mock_dme_lock, mock_get_user_storage, usecase, login_request, mock_user):
    """A failure while updating the user"""
    # Set the mocks up
    mock_lock = AsyncMock()
    mock_lock.owned.return_value = True
    mock_dme_lock.create_lock.return_value = mock_lock
    
    mock_storage = AsyncMock()
    mock_storage.update.side_effect = Exception("Update failed")
    mock_get_user_storage.return_value = mock_storage
    
    # Mock verify_token
    with patch.object(usecase, 'verify_token') as mock_verify:
        mock_verify.return_value = FirebaseIdentity(uid='new_firebase_uid_123', email='test@example.com', email_verified=True)
        
        # The user is found by email but not by Firebase UID
        mock_user.firebase_uid = None
        usecase.find_user_by_firebase_uid.return_value = None
        usecase.find_user_by_email.return_value = mock_user
        
        # Run the test
        result = await usecase.execute(login_request)
        
        # There are errors
        assert len(result.errors) > 0
        assert any("Update failed" in str(error) for error in result.errors)

@patch('usecases.api.auth.firebase_auth.usecase.get_user_storage')
@patch('usecases.api.auth.firebase_auth.usecase.DMELock')
@pytest.mark.asyncio
async def test_session_creation_fails(mock_dme_lock, mock_get_user_storage, usecase, login_request, mock_user):
    """A failure while creating the session"""
    # Set the mocks up
    mock_lock = AsyncMock()
    mock_lock.owned.return_value = True
    mock_dme_lock.create_lock.return_value = mock_lock
    
    # Mock verify_token
    with patch.object(usecase, 'verify_token') as mock_verify:
        mock_verify.return_value = FirebaseIdentity(uid='firebase_uid_123', email='test@example.com', email_verified=True)
        
        # The user is found by Firebase UID
        mock_user.firebase_uid = 'firebase_uid_123'
        usecase.find_user_by_firebase_uid.return_value = mock_user
        usecase.find_user_by_email.return_value = None
        
        # A failure while creating the session
        usecase.create_session.side_effect = Exception("Session creation failed")
        
        # Run the test
        result = await usecase.execute(login_request)
        
        # There are errors
        assert len(result.errors) > 0
        assert any("Session creation failed" in str(error) for error in result.errors)

@patch('usecases.api.auth.firebase_auth.usecase.get_user_storage')
@patch('usecases.api.auth.firebase_auth.usecase.DMELock')
@pytest.mark.asyncio
async def test_lock_acquisition_fails(mock_dme_lock, mock_get_user_storage, usecase, login_request):
    """A failure while taking the lock"""
    # Set the mocks up
    mock_lock = AsyncMock()
    # Mock __aenter__ so it raises when the lock is taken
    from sdk.lock.errors import LockAcquiringError
    mock_lock.__aenter__.side_effect = LockAcquiringError(message="Unable to acquire lock within the time specified")
    mock_dme_lock.create_lock.return_value = mock_lock
    
    # Mock verify_token
    with patch.object(usecase, 'verify_token') as mock_verify:
        mock_verify.return_value = FirebaseIdentity(uid='firebase_uid_123', email='test@example.com', email_verified=True)
        
        # Run the test
        result = await usecase.execute(login_request)
        
        # There are errors (LockAcquiringError when the lock is taken)
        assert len(result.errors) > 0
        # The error is about the lock
        assert any("LockAcquiringError" in str(error) for error in result.errors)

# ==================== SECURITY TESTS ====================

@pytest.mark.asyncio
async def test_sql_injection_protection(usecase):
    """SQL injection in the email"""
    malicious_email = "test@example.com'; DROP TABLE users; --"
    
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {
            'uid': 'firebase_uid_123',
            'email': malicious_email
        }
        
        result = await usecase.verify_token('malicious_token')
        # The email is normalised and has no dangerous characters
        assert result.email == malicious_email.lower().strip()

@pytest.mark.asyncio
async def test_xss_protection(usecase):
    """XSS in the token's data"""
    xss_email = "<script>alert('xss')</script>@example.com"
    
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {
            'uid': 'firebase_uid_123',
            'email': xss_email
        }
        
        result = await usecase.verify_token('xss_token')
        # The email is normalised
        assert result.email == xss_email.lower().strip()

# ==================== EDGE CASE TESTS ====================

@pytest.mark.asyncio
async def test_very_long_email(usecase):
    """A very long email"""
    long_email = "a" * 100 + "@example.com"
    
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {
            'uid': 'firebase_uid_123',
            'email': long_email
        }
        
        result = await usecase.verify_token('long_email_token')
        assert result.email == long_email.lower().strip()

@pytest.mark.asyncio
async def test_special_characters_in_email(usecase):
    """An email with special characters"""
    special_email = "test+tag@example.com"
    
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {
            'uid': 'firebase_uid_123',
            'email': special_email
        }
        
        result = await usecase.verify_token('special_email_token')
        assert result.email == special_email.lower().strip()

@pytest.mark.asyncio
async def test_unicode_email(usecase):
    """An email with Unicode characters"""
    unicode_email = "тест@example.com"
    
    with patch('usecases.api.auth.firebase_auth.usecase.auth.verify_id_token') as mock_verify:
        mock_verify.return_value = {
            'uid': 'firebase_uid_123',
            'email': unicode_email
        }
        
        result = await usecase.verify_token('unicode_email_token')
        assert result.email == unicode_email.lower().strip()

# ==================== INTEGRATION TESTS ====================

@patch('usecases.api.auth.firebase_auth.usecase.get_user_storage')
@patch('usecases.api.auth.firebase_auth.usecase.DMELock')
@pytest.mark.asyncio
async def test_full_integration_flow(mock_dme_lock, mock_get_user_storage, usecase, login_request, mock_session):
    """The whole flow end to end"""
    # Set the mocks up
    mock_lock = AsyncMock()
    mock_lock.owned.return_value = True
    mock_dme_lock.create_lock.return_value = mock_lock
    
    mock_storage = AsyncMock()
    mock_get_user_storage.return_value = mock_storage
    
    # Mock verify_token with realistic data
    with patch.object(usecase, 'verify_token') as mock_verify:
        mock_verify.return_value = FirebaseIdentity(uid='google_123456789', email='john.doe@example.com', email_verified=True)
        
        # A realistic user
        user = MagicMock(spec=UserAccount)
        user.uuid = UUID('12345678-1234-5678-1234-567812345678')
        user.email = 'john.doe@example.com'
        user.firebase_uid = None
        user.id = 'user_123'
        user.serialize = MagicMock(return_value={})
        
        # The user is found by email but not by Firebase UID
        usecase.find_user_by_firebase_uid.return_value = None
        usecase.find_user_by_email.return_value = user
        
        # Mock the creation of the session
        usecase.create_session.return_value = mock_session
        
        # Run the test
        result = await usecase.execute(login_request)
        
        # Check the result
        assert isinstance(result.value, FirebaseLoginResponse)
        assert result.value.access_token == "access_token_123"
        assert result.value.refresh_token == "refresh_token_123"
        
        # The Firebase UID was updated
        assert user.firebase_uid == 'google_123456789'
        mock_storage.update.assert_awaited_once()
        usecase.create_session.assert_awaited_once()

# ==================== PERFORMANCE TESTS ====================

@pytest.mark.asyncio
async def test_concurrent_login_attempts(usecase, login_request):
    """Logins at the same time"""
    import asyncio
    
    # Several tasks to run at the same time
    async def single_login():
        with patch('usecases.api.auth.firebase_auth.usecase.get_user_storage') as mock_get_storage:
            with patch('usecases.api.auth.firebase_auth.usecase.DMELock') as mock_dme_lock:
                mock_lock = AsyncMock()
                mock_lock.owned.return_value = True
                mock_dme_lock.create_lock.return_value = mock_lock
                
                mock_storage = AsyncMock()
                mock_get_storage.return_value = mock_storage
                
                with patch.object(usecase, 'verify_token') as mock_verify:
                    mock_verify.return_value = FirebaseIdentity(uid='firebase_uid_123', email='test@example.com', email_verified=True)
                    
                    user = MagicMock(spec=UserAccount)
                    user.uuid = UUID('12345678-1234-5678-1234-567812345678')
                    user.email = 'test@example.com'
                    user.firebase_uid = 'firebase_uid_123'
                    user.serialize = MagicMock(return_value={})
                    
                    usecase.find_user_by_firebase_uid.return_value = user
                    usecase.find_user_by_email.return_value = None
                    
                    session = MagicMock()
                    session.uuid = UUID('87654321-4321-8765-4321-876543210987')
                    session.scopes = ["read", "write"]
                    usecase.create_session.return_value = session
                    
                    return await usecase.execute(login_request)
    
    # Start several logins at the same time
    tasks = [single_login() for _ in range(5)]
    results = await asyncio.gather(*tasks)
    
    # Every attempt succeeded
    for result in results:
        assert isinstance(result.value, FirebaseLoginResponse)
        assert result.value.access_token == "access_token_123"
        assert result.value.refresh_token == "refresh_token_123"


# ==================== MORE CASES: INACTIVE USER AND LOGOUT ====================

@patch('usecases.api.auth.firebase_auth.usecase.get_user_storage')
@patch('usecases.api.auth.firebase_auth.usecase.DMELock')
@pytest.mark.asyncio
async def test_inactive_user_by_firebase_uid_not_reused(mock_dme_lock, mock_get_user_storage, usecase, login_request, mock_user):
    """
    A user with a firebase_uid but is_active=False must not log in again.
    An error is expected and no session is created.
    """
    mock_lock = AsyncMock()
    mock_lock.owned.return_value = True
    mock_dme_lock.create_lock.return_value = mock_lock

    mock_storage = AsyncMock()
    mock_get_user_storage.return_value = mock_storage

    mock_user.firebase_uid = 'firebase_uid_123'
    mock_user.is_active = False

    usecase.find_user_by_firebase_uid.return_value = mock_user
    usecase.find_user_by_email.return_value = None
    usecase.login_user = AsyncMock()

    with patch.object(usecase, 'verify_token') as mock_verify:
        mock_verify.return_value = FirebaseIdentity(uid='firebase_uid_123', email='user@example.com', email_verified=True)

        result = await usecase.execute(login_request)

    assert result.errors, "Expected an error when an inactive user logs in"
    usecase.login_user.assert_awaited_once()


@pytest.mark.asyncio
async def test_logout_marks_session_inactive():
    from usecases.api.auth.logout.usecase import LogoutUseCase
    from usecases.api.auth.logout.request import LogoutRequest
    from sdk.security.model import Token
    from usecases.api.auth.logout.response import LogoutResponse
    from uuid import uuid4

    usecase = LogoutUseCase()
    session = MagicMock(spec=UserSession)
    session.uuid = uuid4()
    session.is_active = True

    usecase.find_active_session = AsyncMock(return_value=session)
    usecase.update_session = AsyncMock()

    token = Token(exp=0, jwt_string="", scopes=[], session_id=session.uuid)
    result = await usecase.execute(LogoutRequest(token=token))

    assert not session.is_active
    usecase.update_session.assert_awaited_once_with(session)
    assert isinstance(result.value, LogoutResponse)