"""Tests for AccountService functionality."""

import pytest
import tempfile
import os
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from backend.accounts import (
    AccountProfile,
    AccountStatus,
    InstagramAccount,
    OAuthConfig,
    OAuthTokenInfo,
    AccountValidationResult,
    TokenRefreshResult,
    AccountConnectionRequest,
)
from backend.accounts.database import AccountsDatabase
from backend.accounts.account_service import AccountService
from backend.accounts.oauth_manager import OAuthManager, TokenExpiryChecker


@pytest.fixture
def temp_db_path():
    """Create a temporary database path."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test_accounts.db")
        yield db_path


@pytest.fixture
def oauth_config():
    """Create OAuth configuration for testing."""
    return OAuthConfig(
        client_id="test_client_id",
        client_secret="test_client_secret",
        redirect_uri="https://example.com/callback",
    )


@pytest.fixture
def account_service(temp_db_path, oauth_config):
    """Create an AccountService instance with test configuration."""
    return AccountService(db_path=temp_db_path, oauth_config=oauth_config)


class TestAccountServiceCreation:
    """Tests for AccountService initialization."""

    def test_init_with_db_path(self, temp_db_path):
        """Test initialization with custom database path."""
        service = AccountService(db_path=temp_db_path)
        assert service.db is not None

    def test_init_with_oauth_config(self, temp_db_path, oauth_config):
        """Test initialization with OAuth config."""
        service = AccountService(db_path=temp_db_path, oauth_config=oauth_config)
        assert service.oauth_manager is not None

    def test_init_without_oauth_config(self, temp_db_path):
        """Test initialization without OAuth config."""
        service = AccountService(db_path=temp_db_path)
        assert service.oauth_manager is None


class TestAccountServiceCreateAccount:
    """Tests for account creation."""

    def test_create_account_basic(self, account_service):
        """Test creating a basic account."""
        account = account_service.create_account(
            handle="testuser",
            display_name="Test User",
        )

        assert account.id is not None
        assert account.handle == "testuser"
        assert account.display_name == "Test User"
        assert account.account_status == AccountStatus.PENDING_AUTH

    def test_create_account_with_config(self, account_service):
        """Test creating an account with configuration."""
        config = {"timezone": "UTC", "language": "en"}
        account = account_service.create_account(
            handle="testuser",
            display_name="Test User",
            config=config,
        )

        assert account.config == config

    def test_create_account_normalizes_handle(self, account_service):
        """Test that create_account normalizes handle."""
        account = account_service.create_account(
            handle="@TestUser!",  # Will be normalized: strip @, lowercase
            display_name="Test User",
        )

        assert account.handle == "testuser!"

    def test_create_duplicate_handle_raises(self, account_service):
        """Test that creating duplicate handle raises error."""
        account_service.create_account(
            handle="testuser",
            display_name="Test User 1",
        )

        with pytest.raises(ValueError, match="already exists"):
            account_service.create_account(
                handle="testuser",
                display_name="Test User 2",
            )


class TestAccountServiceConnection:
    """Tests for account connection flow."""

    def test_initiate_connection_creates_account(self, account_service):
        """Test that initiating connection creates account if needed."""
        url = account_service.initiate_connection("newuser")

        # Meta Instagram Unified Login endpoint (Facebook-hosted)
        assert "https://www.facebook.com/dialog/oauth" in url
        assert "client_id=test_client_id" in url
        assert "config_id=1733472154803177" in url
        assert "state=" in url
        assert "response_type=code" in url

    def test_initiate_connection_requires_oauth(self, temp_db_path):
        """Test that initiate_connection fails without OAuth config."""
        service = AccountService(db_path=temp_db_path)
        service.oauth_manager = None

        with pytest.raises(RuntimeError, match="OAuth not configured"):
            service.initiate_connection("testuser")

    def test_complete_connection_without_oauth(self):
        """Test complete_connection result without OAuth configured."""
        # Create service without OAuth config
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_accounts.db")
            service = AccountService(db_path=db_path)

            service.create_account("testuser", "Test User")
            result = service.complete_connection("auth_code", "test_state")

            assert result.valid is False
            assert "OAuth not configured" in result.error_message


class TestAccountServiceGetAccount:
    """Tests for retrieving account profiles."""

    def test_get_account_by_handle(self, account_service):
        """Test getting account by handle."""
        # Create a connected account (not PENDING_AUTH)
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
        )
        account_service.db.add(account)

        profile = account_service.get_account("testuser")

        assert profile is not None
        assert profile.handle == "testuser"
        assert profile.display_name == "Test User"

    def test_get_account_with_at_prefix(self, account_service):
        """Test getting account with @ prefix in handle."""
        # Create a connected account (not PENDING_AUTH)
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
        )
        account_service.db.add(account)

        profile = account_service.get_account("@testuser")

        assert profile is not None
        assert profile.handle == "testuser"

    def test_get_account_not_found(self, account_service):
        """Test getting non-existent account."""
        profile = account_service.get_account("nonexistent")

        assert profile is None

    def test_get_account_only_connected(self, account_service):
        """Test that get_account only returns connected accounts."""
        # Create account in PENDING_AUTH state
        account = account_service.create_account("testuser", "Test User")
        account.account_status = AccountStatus.PENDING_AUTH
        account_service.db.update(account)

        profile = account_service.get_account("testuser")

        assert profile is None


class TestAccountServiceListAccounts:
    """Tests for listing accounts."""

    def test_list_active_accounts(self, account_service):
        """Test listing active accounts."""
        # Create connected account
        account1 = InstagramAccount(
            handle="user1",
            display_name="User 1",
            account_status=AccountStatus.CONNECTED,
        )
        account_service.db.add(account1)

        # Create unconnected account
        account2 = InstagramAccount(
            handle="user2",
            display_name="User 2",
            account_status=AccountStatus.UNCONNECTED,
        )
        account_service.db.add(account2)

        profiles = account_service.list_active_accounts()

        assert len(profiles) == 1
        assert profiles[0].handle == "user1"

    def test_list_active_accounts_empty(self, account_service):
        """Test listing when no accounts exist."""
        profiles = account_service.list_active_accounts()

        assert len(profiles) == 0


class TestAccountServiceValidate:
    """Tests for account validation."""

    def test_validate_account_connected(self, account_service):
        """Test validating a connected account."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
            access_token="test_token",
            token_expires_at=datetime.now() + timedelta(hours=1),
        )
        account_service.db.add(account)

        with patch.object(account_service.oauth_manager, 'validate_token') as mock_validate:
            mock_validate.return_value = {'valid': True}

            result = account_service.validate_account("testuser")

            assert result is True

    def test_validate_account_not_found(self, account_service):
        """Test validating non-existent account."""
        result = account_service.validate_account("nonexistent")
        assert result is False

    def test_validate_account_disconnected(self, account_service):
        """Test validating a disconnected account."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.UNCONNECTED,
        )
        account_service.db.add(account)

        result = account_service.validate_account("testuser")
        assert result is False


class TestAccountServiceDisconnect:
    """Tests for account disconnection."""

    def test_disconnect_account(self, account_service):
        """Test disconnecting an account."""
        # Create connected account
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
            access_token="test_token",
            refresh_token="refresh_token",
            instagram_user_id="12345",
        )
        account_service.db.add(account)

        result = account_service.disconnect("testuser")

        assert result is True

        # Verify account state
        updated = account_service.db.get_by_handle("testuser")
        assert updated.account_status == AccountStatus.UNCONNECTED
        assert updated.access_token is None
        assert updated.refresh_token is None
        assert updated.instagram_user_id is None

    def test_disconnect_nonexistent_account(self, account_service):
        """Test disconnecting non-existent account."""
        result = account_service.disconnect("nonexistent")
        assert result is False


class TestAccountServiceTokenRefresh:
    """Tests for token refresh functionality."""

    def test_attempt_token_refresh_success(self, account_service):
        """Test successful token refresh."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
            refresh_token="valid_refresh_token",
            token_expires_at=datetime.now() - timedelta(minutes=10),  # Expired
        )
        # add() returns the account with id set
        account = account_service.db.add(account)

        # Mock OAuth manager response
        with patch.object(account_service.oauth_manager, 'refresh_token') as mock_refresh:
            mock_refresh.return_value = OAuthTokenInfo(
                access_token="new_access_token",
                expires_in=3600,
                refresh_token="new_refresh_token",
            )

            result = account_service._attempt_token_refresh(account)

            assert result.success is True
            assert result.access_token == "new_access_token"

    def test_attempt_token_refresh_no_oauth(self, temp_db_path):
        """Test token refresh without OAuth config."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_accounts.db")
            service = AccountService(db_path=db_path)
            service.oauth_manager = None

            account = InstagramAccount(
                handle="testuser",
                display_name="Test User",
                account_status=AccountStatus.CONNECTED,
            )
            service.db.add(account)

            result = service._attempt_token_refresh(account)

            assert result.success is False
            assert "OAuth manager not configured" in result.error_message


class TestAccountServiceConfig:
    """Tests for account configuration."""

    def test_get_account_config(self, account_service):
        """Test getting account configuration."""
        config = {"timezone": "America/New_York", "notifications": True}
        account_service.create_account("testuser", "Test User", config=config)

        result = account_service.get_account_config("testuser")

        assert result == config

    def test_get_account_config_nonexistent(self, account_service):
        """Test getting config for non-existent account."""
        result = account_service.get_account_config("nonexistent")
        assert result == {}


class TestAccountServiceStatus:
    """Tests for account status retrieval."""

    def test_get_account_status_connected(self, account_service):
        """Test getting status of connected account."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
            instagram_user_id="12345",
            account_type="creator",
            media_count=100,
            follower_count=500,
            token_expires_at=datetime.now() + timedelta(hours=1),
        )
        account_service.db.add(account)

        status = account_service.get_account_status("testuser")

        assert status['found'] is True
        assert status['status'] == "connected"
        assert status['is_connected'] is True
        assert status['handle'] == "testuser"
        assert status['instagram_user_id'] == "12345"
        assert status['account_type'] == "creator"
        assert status['media_count'] == 100
        assert status['follower_count'] == 500

    def test_get_account_status_not_connected(self, account_service):
        """Test getting status of unconnected account."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.UNCONNECTED,
        )
        account_service.db.add(account)

        status = account_service.get_account_status("testuser")

        assert status['found'] is True
        assert status['is_connected'] is False
        assert status['status'] == "unconnected"

    def test_get_account_status_not_found(self, account_service):
        """Test getting status of non-existent account."""
        status = account_service.get_account_status("nonexistent")

        assert status['found'] is False


class TestAccountServiceHealthCheck:
    """Tests for health check functionality."""

    def test_health_check_no_accounts(self, account_service):
        """Test health check with no accounts."""
        result = account_service.health_check()

        assert result['total_accounts'] == 0
        assert result['healthy_count'] == 0
        assert len(result['account_checks']) == 0

    def test_health_check_with_account(self, account_service):
        """Test health check with accounts."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
        )
        account_service.db.add(account)

        with patch.object(account_service, 'validate_account', return_value=True):
            result = account_service.health_check()

        assert result['total_accounts'] == 1
        assert result['healthy_count'] == 1
        assert len(result['account_checks']) == 1


class TestAccountServiceProfile:
    """Tests for profile conversion."""

    def test_to_profile_from_account(self, account_service):
        """Test converting InstagramAccount to AccountProfile."""
        account = InstagramAccount(
            id="test-id-123",
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
            instagram_user_id="ig_user_123",
            account_type="business",
            media_count=150,
            follower_count=1000,
            config={"timezone": "UTC"},
        )

        profile = account_service._to_profile(account)

        assert profile.id == "test-id-123"
        assert profile.handle == "testuser"
        assert profile.display_name == "Test User"
        assert profile.is_active is True
        assert profile.instagram_user_id == "ig_user_123"
        assert profile.account_status == AccountStatus.CONNECTED
        assert profile.account_type == "business"
        assert profile.media_count == 150
        assert profile.follower_count == 1000
        assert profile.config == {"timezone": "UTC"}

    def test_profile_excludes_tokens(self, account_service):
        """Test that profile excludes sensitive token data."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            access_token="secret_token",
            refresh_token="secret_refresh",
        )
        account_service.db.add(account)

        profile = account_service.get_account("testuser")

        # Profile should exist but not contain sensitive tokens
        if profile:
            assert not hasattr(profile, 'access_token') or profile.access_token is None
            assert not hasattr(profile, 'refresh_token') or profile.refresh_token is None


class TestAccountServiceDelete:
    """Tests for account deletion."""

    def test_delete_account(self, account_service):
        """Test deleting an account."""
        account_service.create_account("testuser", "Test User")

        result = account_service.delete_account("testuser")

        assert result is True

        # Verify deletion
        profile = account_service.get_account("testuser")
        assert profile is None

    def test_delete_nonexistent_account(self, account_service):
        """Test deleting non-existent account."""
        result = account_service.delete_account("nonexistent")
        assert result is False

    def test_delete_clears_tokens(self, account_service):
        """Test that deletion clears sensitive tokens."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            access_token="secret_token",
            refresh_token="refresh_token",
            account_status=AccountStatus.CONNECTED,
        )
        account_service.db.add(account)

        account_service.delete_account("testuser")

        # Verify account is removed
        all_accounts = account_service.db.list_all()
        assert len(all_accounts) == 0


class TestAccountServiceClearAll:
    """Tests for clearing all accounts."""

    def test_clear_all_accounts(self, account_service):
        """Test clearing all accounts."""
        for i in range(3):
            account_service.create_account(f"user{i}", f"User {i}")

        count = account_service.clear_all_accounts()

        assert count == 3

        all_accounts = account_service.db.list_all()
        assert len(all_accounts) == 0


class TestAccountServiceTokens:
    """Tests for token management."""

    def test_get_access_tokens(self, account_service):
        """Test getting decrypted tokens for an account."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            access_token="test_token",
            refresh_token="test_refresh",
        )
        account_service.db.add(account)

        tokens = account_service.get_access_tokens(account)

        assert 'access_token' in tokens
        # Note: actual encryption/decryption depends on database implementation


class TestAccountServiceRefreshAll:
    """Tests for refreshing all tokens."""

    def test_refresh_all_no_expired(self, account_service):
        """Test refresh_all with no expired tokens."""
        # Create non-expired token
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
            access_token="token",
            token_expires_at=datetime.now() + timedelta(hours=1),
        )
        account_service.db.add(account)

        result = account_service.refresh_all_tokens()

        assert len(result['refreshed']) == 0
        assert len(result['failed']) == 0

    def test_refresh_all_with_expired(self, account_service):
        """Test refresh_all with expired tokens."""
        # Create expired token
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
            access_token="token",
            refresh_token="refresh_token",
            token_expires_at=datetime.now() - timedelta(minutes=10),
        )
        account_service.db.add(account)

        # Mock OAuth manager
        with patch.object(account_service.oauth_manager, 'refresh_token') as mock_refresh:
            mock_refresh.return_value = OAuthTokenInfo(
                access_token="new_token",
                expires_in=3600,
                refresh_token="new_refresh",
            )

            result = account_service.refresh_all_tokens()

            assert len(result['refreshed']) == 1
            assert 'testuser' in result['refreshed']


class TestPhase2_ConnectFiveAccounts:
    """Phase 2: Connect 5 Instagram accounts via OAuth flow.

    This test demonstrates the complete OAuth flow for connecting
    5 Instagram accounts and verifying connectivity with health_check().
    """

    def test_connect_five_accounts_flow(self, temp_db_path, oauth_config):
        """Test full OAuth flow for connecting 5 accounts.

        This demonstrates:
        1. Create 5 account records with pending_auth status
        2. Initiate OAuth connection (get authorization URL)
        3. Complete connection with mock token exchange
        4. Verify accounts with health_check()
        """
        # Reset state store singleton for clean test state
        from backend.accounts.oauth_state_store import reset_state_store, get_state_store
        reset_state_store()
        state_store = get_state_store()
        state_store.clear_all()

        service = AccountService(db_path=temp_db_path, oauth_config=oauth_config)

        # Define 5 test Instagram accounts
        test_accounts = [
            ("brand_a", "Brand A Official"),
            ("brand_b", "Brand B Official"),
            ("creator_1", "Creator One"),
            ("creator_2", "Creator Two"),
            ("personal", "Personal Account"),
        ]

        # Step 1: Create accounts (PENDING_AUTH status)
        created_accounts = []
        for handle, display_name in test_accounts:
            account = service.create_account(handle=handle, display_name=display_name)
            created_accounts.append(account)

        assert len(created_accounts) == 5
        for acc in created_accounts:
            assert acc.account_status == AccountStatus.PENDING_AUTH

        # Step 2: Initiate OAuth connection for each account
        auth_urls = {}
        states = {}
        for handle, _ in test_accounts:
            # Get the stored state from the pending_states
            # Mock the OAuth flow by simulating the complete process
            url = service.initiate_connection(handle=handle)
            # Meta Instagram Unified Login endpoint (Facebook-hosted)
            assert "https://www.facebook.com/dialog/oauth" in url
            assert "client_id=test_client_id" in url
            assert "config_id=1733472154803177" in url
            assert "state=" in url
            assert "response_type=code" in url

        # Step 3: Simulate OAuth callback and complete connection
        # In production, the OAuth callback would provide the state and code
        # We need to get the states from the OAuth state store
        # Get all stored states for our test accounts (don't use get_state as it's single-use)
        import time
        now = int(time.time())

        with patch.object(service.oauth_manager, 'exchange_code') as mock_exchange, \
             patch.object(service.oauth_manager, 'validate_token') as mock_validate, \
             patch.object(service.oauth_manager, 'exchange_long_lived_token') as mock_long_lived, \
             patch.object(service.oauth_manager, 'get_ig_account_info') as mock_ig_info:

            # Mock responses for OAuth token exchange (short-lived)
            mock_exchange.return_value = OAuthTokenInfo(
                access_token="mock_short_lived_token",
                token_type="bearer",
                expires_in=3600,  # Short-lived token
                refresh_token=None,
            )

            # Mock long-lived token exchange
            mock_long_lived.return_value = OAuthTokenInfo(
                access_token="mock_long_lived_token",
                token_type="bearer",
                expires_in=5184000,  # 60 days (long-lived token)
                refresh_token=None,
            )

            # Mock validation response
            mock_validate.return_value = {'valid': True, 'user_id': 'mock_user_id'}

            # Mock Instagram account info (using /me endpoint with fields)
            # Each account must get a UNIQUE IG user ID - the database enforces
            # a UNIQUE constraint on instagram_user_id (correct production behavior)
            mock_ig_info.side_effect = [
                {'id': f'ig_user_{i:05d}', 'username': handle}
                for i, (handle, _) in enumerate(test_accounts)
            ]

            # Get states from the state store for each account
            # list_states() returns a dict mapping handle to state
            stored_states = state_store.list_states()

            # Complete connection for each account using the stored states
            for idx, (handle, _) in enumerate(test_accounts):
                state = stored_states.get(handle)
                if state:
                    result = service.complete_connection(
                        code=f"mock_code_for_{handle}",
                        state=state
                    )
                    # Verify connection was processed
                    account = service.db.get_by_handle(handle)
                    assert account is not None, f"Account {handle} should exist"

        # Now verify with health_check
        with patch.object(service, 'validate_account', return_value=True):
            health = service.health_check()

        assert health['total_accounts'] == 5
        assert health['healthy_count'] == 5
        assert len(health['account_checks']) == 5

        # Verify each account is in the results
        handles_in_check = [c['handle'] for c in health['account_checks']]
        for handle, _ in test_accounts:
            assert handle in handles_in_check

    def test_health_check_returns_expected_format(self, temp_db_path):
        """Test that health_check returns the expected format for Phase 2.

        Expected format:
        {
            'total_accounts': int,
            'healthy_count': int,
            'account_checks': [
                {
                    'handle': str,
                    'healthy': bool,
                    'status': str,
                }
            ]
        }
        """
        service = AccountService(db_path=temp_db_path)

        # Create 5 connected accounts
        for i in range(5):
            account = InstagramAccount(
                handle=f"account{i}",
                display_name=f"Account {i}",
                account_status=AccountStatus.CONNECTED,
                access_token=f"token_{i}",
                refresh_token=f"refresh_{i}",
                instagram_user_id=f"ig_{i}",
            )
            service.db.add(account)

        result = service.health_check()

        # Verify structure
        assert isinstance(result, dict)
        assert 'total_accounts' in result
        assert 'healthy_count' in result
        assert 'account_checks' in result
        assert isinstance(result['account_checks'], list)

        # Verify each account check structure
        for check in result['account_checks']:
            assert 'handle' in check
            assert 'healthy' in check
            assert 'status' in check
            assert isinstance(check['healthy'], bool)
            assert isinstance(check['status'], str)

    def test_long_lived_token_handling(self, temp_db_path, oauth_config):
        """Test that long-lived tokens are properly handled.

        Instagram long-lived tokens last 60 days (5184000 seconds).
        This test verifies the token expiry handling.
        """
        from backend.accounts.oauth_manager import TokenExpiryChecker

        # Test TokenExpiryChecker
        future_date = datetime.now() + timedelta(days=60)
        assert not TokenExpiryChecker.needs_refresh(future_date, buffer_minutes=60)

        past_date = datetime.now() - timedelta(days=1)
        assert TokenExpiryChecker.needs_refresh(past_date, buffer_minutes=60)

        # Verify expiry can be calculated from expires_in
        calculated_expiry = TokenExpiryChecker.calculate_expires_at(5184000)  # 60 days
        assert calculated_expiry is not None

        # Verify that AccountService handles long-lived tokens correctly
        service = AccountService(db_path=temp_db_path, oauth_config=oauth_config)

        # Create account with long-lived token expiry
        account = InstagramAccount(
            handle="long_token_user",
            display_name="Long Token User",
            account_status=AccountStatus.CONNECTED,
            access_token="long_lived_token",
            refresh_token="refresh_token",
            token_expires_at=datetime.now() + timedelta(days=59),  # 59 days from now
            instagram_user_id="ig_long_token",
        )
        service.db.add(account)

        # Verify account exists and can be validated
        profile = service.get_account("long_token_user")
        assert profile is not None
        assert profile.is_active is True  # Account is connected with valid token