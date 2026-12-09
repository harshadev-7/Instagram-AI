"""Tests for OAuth manager functionality."""

import pytest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch, MagicMock
from pydantic import HttpUrl

from backend.accounts import (
    AccountStatus,
    OAuthTokenInfo,
    OAuthConfig,
    OAuthManager,
    TokenExpiryChecker,
)


class TestOAuthConfig:
    """Tests for OAuthConfig model."""

    def test_create_basic_config(self):
        """Test creating a basic OAuth configuration with Unified Login defaults."""
        config = OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
        )
        assert config.client_id == "test_client_id"
        assert config.client_secret == "test_client_secret"
        assert str(config.redirect_uri) == "https://example.com/callback"
        # Updated for Instagram Login - uses business API scopes
        assert "instagram_business_basic" in config.scope
        # Default config_id for Unified Login
        assert config.config_id == "1733472154803177"

    def test_config_with_custom_scope(self):
        """Test configuration with custom scope."""
        config = OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
            scope="instagram_basic,pages_manage_posts",
        )
        assert config.scope == "instagram_basic,pages_manage_posts"

    def test_default_scope_includes_publishing_scopes(self):
        """Test that default scope includes required publishing scopes."""
        config = OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
        )
        # Updated for Instagram Login - uses business API scopes
        scopes = set(config.scope.split(','))
        required_scopes = {
            "instagram_business_basic",
            "instagram_business_content_publish",
        }
        assert required_scopes.issubset(scopes), f"Missing scopes: {required_scopes - scopes}"

    def test_config_with_custom_config_id(self):
        """Test configuration with custom config_id."""
        config = OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
            config_id="custom_config_id_123",
        )
        assert config.config_id == "custom_config_id_123"

    def test_unified_login_config_id_default(self):
        """Test that config_id defaults to Meta Unified Login configuration ID."""
        config = OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
        )
        assert config.config_id == "1733472154803177"


class TestOAuthManager:
    """Tests for OAuthManager class."""

    @pytest.fixture
    def mock_config(self):
        """Create a mock OAuth configuration."""
        return OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
        )

    @pytest.fixture
    def oauth_manager(self, mock_config):
        """Create an OAuthManager instance."""
        return OAuthManager(mock_config)

    def test_initialization(self, oauth_manager, mock_config):
        """Test OAuthManager initializes correctly."""
        assert oauth_manager.config == mock_config

    def test_get_authorization_url_with_state(self, oauth_manager):
        """Test authorization URL generation with state."""
        state = "test_state_123"
        url = oauth_manager.get_authorization_url(state)

        # Meta Instagram Unified Login endpoint uses Facebook dialog
        assert "https://www.facebook.com/dialog/oauth" in url
        assert "client_id=test_client_id" in url
        assert "config_id=1733472154803177" in url
        assert "redirect_uri=https%3A%2F%2Fexample.com%2Fcallback" in url
        assert f"state={state}" in url
        assert "response_type=code" in url
        assert "prompt=login" in url

    def test_get_authorization_url_without_state(self, oauth_manager):
        """Test authorization URL generation generates state if not provided."""
        url = oauth_manager.get_authorization_url()

        assert "state=" in url
        # Verify it's the Meta Unified Login endpoint
        assert "https://www.facebook.com/dialog/oauth" in url
        # Extract state parameter from URL
        import urllib.parse
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        assert len(params.get('state', [''])[0]) > 0

    def test_get_authorization_url_scopes(self, oauth_manager):
        """Test authorization URL handles scopes/config_id properly for Unified Login."""
        url = oauth_manager.get_authorization_url("test_state")
        import urllib.parse
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)

        # With Unified Login config_id set, instagram_business_* is omitted so Meta
        # doesn't reject it on facebook.com/dialog/oauth; config_id supplies scopes.
        assert params.get("config_id", [""])[0] == "1733472154803177"
        assert "instagram_business_basic" not in params.get("scope", [""])[0]

        # Custom Facebook Business scopes are passed through when configured
        custom_config = OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
            scope="instagram_basic,instagram_content_publish",
        )
        custom_url = OAuthManager(custom_config).get_authorization_url("test_state")
        custom_params = urllib.parse.parse_qs(urllib.parse.urlparse(custom_url).query)
        assert "instagram_basic" in custom_params.get("scope", [""])[0]

    def test_get_authorization_url_unified_login_params(self, oauth_manager):
        """Test authorization URL includes all Unified Login required parameters."""
        url = oauth_manager.get_authorization_url("test_state")
        import urllib.parse
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)

        # Unified Login specific parameters
        assert "config_id" in params
        assert params.get("config_id", [""])[0] == "1733472154803177"
        assert params.get("display", [""])[0] == "popup"
        assert params.get("override_default_response_type", [""])[0] == "true"
        assert params.get("prompt", [""])[0] == "login"

    @patch('httpx.Client')
    def test_exchange_code_success(self, mock_client_class, oauth_manager):
        """Test successful code exchange using Facebook Graph API."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'access_token': 'test_access_token_123',
            'token_type': 'bearer',
            'expires_in': 5184000,
            'refresh_token': 'test_refresh_token',
            'scope': 'instagram_basic',
        }

        mock_client = Mock()
        mock_client.post.return_value = mock_response
        mock_client_class.return_value.__enter__.return_value = mock_client

        token_info = oauth_manager.exchange_code("test_code", "test_state")

        assert token_info.access_token == "test_access_token_123"
        assert token_info.token_type == "bearer"
        assert token_info.expires_in == 5184000
        assert token_info.refresh_token == "test_refresh_token"
        # Verify the correct Facebook Graph API endpoint was used
        call_args = mock_client.post.call_args
        assert "graph.facebook.com" in str(call_args[0][0])

    def test_exchange_code_failure(self, oauth_manager):
        """Test code exchange failure."""
        with patch('httpx.Client') as mock_client_class:
            mock_response = Mock()
            mock_response.status_code = 400
            mock_response.text = '{"error": "invalid_code"}'

            mock_client = Mock()
            mock_client.post.return_value = mock_response
            mock_client_class.return_value.__enter__.return_value = mock_client

            with pytest.raises(ValueError, match="Token exchange failed"):
                oauth_manager.exchange_code("bad_code", "test_state")

    @patch('httpx.Client.request')
    def test_validate_token_success(self, mock_request, oauth_manager):
        """Test token validation success using Facebook Graph API format."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'data': {
                'valid': True,
                'app_id': 'test_app_id',
                'user_id': 'test_user_id',
                'expires_at': 1234567890,
                'scopes': ['instagram_basic'],
            }
        }

        mock_request.return_value = mock_response

        result = oauth_manager.validate_token("test_token")

        assert result['valid'] is True
        assert result['app_id'] == 'test_app_id'
        assert result['user_id'] == 'test_user_id'

    def test_validate_token_failure(self, oauth_manager):
        """Test token validation failure."""
        with patch('httpx.Client.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                'data': {
                    'valid': False,
                    'error': {'message': 'Invalid token'}
                }
            }

            mock_get.return_value = mock_response

            result = oauth_manager.validate_token("bad_token")

            assert result['valid'] is False
            assert 'error' in result

    def test_get_ig_account_id_success(self, oauth_manager):
        """Test getting Instagram account ID using /me endpoint."""
        with patch('httpx.Client.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 200
            # Instagram Login uses /me endpoint to get user info directly
            mock_response.json.return_value = {
                'id': 'ig_user_123',
                'username': 'test_user',
            }

            mock_get.return_value = mock_response

            result = oauth_manager.get_ig_account_id("test_token")

            assert result == "ig_user_123"
            # Verify the correct graph.instagram.com endpoint was used
            call_args = mock_get.call_args
            assert "graph.instagram.com" in str(call_args[0][0])

    def test_get_ig_account_id_no_account(self, oauth_manager):
        """Test when no Instagram account is found."""
        with patch('httpx.Client.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {'data': []}

            mock_get.return_value = mock_response

            result = oauth_manager.get_ig_account_id("test_token")

            assert result is None

    def test_get_ig_account_id_failure(self, oauth_manager):
        """Test Instagram account ID retrieval failure."""
        with patch('httpx.Client.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 400

            mock_get.return_value = mock_response

            result = oauth_manager.get_ig_account_id("bad_token")

            assert result is None


class TestTokenExpiryChecker:
    """Tests for TokenExpiryChecker utility."""

    def test_is_expired_valid_token(self):
        """Test checking expiration of a valid token."""
        future_time = datetime.now() + timedelta(hours=1)
        assert TokenExpiryChecker.is_expired(future_time) is False

    def test_is_expired_expired_token(self):
        """Test checking expiration of an expired token."""
        past_time = datetime.now() - timedelta(minutes=1)
        assert TokenExpiryChecker.is_expired(past_time) is True

    def test_is_expired_none_time(self):
        """Test checking expiration of None time."""
        assert TokenExpiryChecker.is_expired(None) is True

    def test_is_expired_with_buffer(self):
        """Test expiration check with buffer."""
        # Token expires in 10 minutes
        token_time = datetime.now() + timedelta(minutes=10)
        # Buffer is 15 minutes - should be considered expired
        assert TokenExpiryChecker.is_expired(token_time, buffer_minutes=15) is True

    def test_calculate_expires_at(self):
        """Test calculating expiration time."""
        expires_in = 3600  # 1 hour
        result = TokenExpiryChecker.calculate_expires_at(expires_in)

        expected = datetime.now() + timedelta(seconds=3600)
        # Allow 2 second tolerance for test execution time
        delta = abs((result - expected).total_seconds())
        assert delta < 2

    def test_needs_refresh_expired(self):
        """Test needs_refresh returns True for expired tokens."""
        past_time = datetime.now() - timedelta(minutes=1)
        assert TokenExpiryChecker.needs_refresh(past_time) is True

    def test_needs_refresh_valid(self):
        """Test needs_refresh returns False for valid tokens."""
        future_time = datetime.now() + timedelta(hours=1)
        assert TokenExpiryChecker.needs_refresh(future_time) is False

    def test_needs_refresh_none(self):
        """Test needs_refresh returns True for None token."""
        assert TokenExpiryChecker.needs_refresh(None) is True

    def test_needs_refresh_with_buffer(self):
        """Test needs_refresh with buffer time."""
        # Token expires in 30 minutes
        token_time = datetime.now() + timedelta(minutes=30)
        # Buffer of 60 minutes - should return True (needs refresh)
        assert TokenExpiryChecker.needs_refresh(token_time, buffer_minutes=60) is True


class TestOAuthTokenInfo:
    """Tests for OAuthTokenInfo model."""

    def test_create_token_info(self):
        """Test creating OAuthTokenInfo."""
        token = OAuthTokenInfo(
            access_token="test_token",
            expires_in=3600,
        )
        assert token.access_token == "test_token"
        assert token.token_type == "bearer"
        assert token.expires_in == 3600

    def test_token_info_with_expiry(self):
        """Test token info stores expires_in correctly."""
        token = OAuthTokenInfo(
            access_token="test_token",
            expires_in=7200,
        )
        # Token stores expires_in which can be used to calculate expiry
        assert token.expires_in == 7200
        assert token.access_token == "test_token"

    def test_token_info_with_refresh_token(self):
        """Test token info with refresh token."""
        token = OAuthTokenInfo(
            access_token="test_token",
            expires_in=3600,
            refresh_token="refresh_token_123",
            scope="instagram_basic",
        )
        assert token.refresh_token == "refresh_token_123"
        assert token.scope == "instagram_basic"


class TestSSLVerification:
    """Tests for SSL verification behavior in OAuthManager.

    Security requirement: certificate verification is enabled by default.
    Insecure mode (verify=False) is only permitted when explicitly configured.
    """

    def test_ssl_verification_enabled_by_default(self):
        """Test that SSL verification is enabled when allow_insecure=False (default)."""
        config = OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
            allow_insecure=False,  # explicit false or default
        )
        manager = OAuthManager(config)

        # The manager's config stores allow_insecure; verify logic is inverted (not allow_insecure)
        assert manager.config.allow_insecure is False

    def test_ssl_verify_parameter_is_true_when_allow_insecure_false(self):
        """Test that verify=True (SSL enforced) when allow_insecure=False."""
        config = OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
            allow_insecure=False,
        )
        manager = OAuthManager(config)

        with patch('httpx.Client') as mock_client_class:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                'access_token': 'test_access_token_123',
                'token_type': 'bearer',
                'expires_in': 5184000,
            }

            mock_client = Mock()
            mock_client.post.return_value = mock_response
            mock_client_class.return_value.__enter__.return_value = mock_client

            manager.exchange_code("test_code", "test_state")

            # Verify that httpx.Client was called with verify=True
            mock_client_class.assert_called_once()
            call_kwargs = mock_client_class.call_args[1]
            assert call_kwargs.get('verify') is True, \
                "SSL verification must be enabled when allow_insecure=False"

    def test_ssl_verification_disabled_when_allow_insecure_true(self):
        """Test that verify=False is honored when allow_insecure=True is explicitly set."""
        config = OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
            allow_insecure=True,  # explicitly allow insecure
        )
        manager = OAuthManager(config)

        with patch('httpx.Client') as mock_client_class:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                'access_token': 'test_access_token_123',
                'token_type': 'bearer',
                'expires_in': 5184000,
            }

            mock_client = Mock()
            mock_client.post.return_value = mock_response
            mock_client_class.return_value.__enter__.return_value = mock_client

            manager.exchange_code("test_code", "test_state")

            # Verify that httpx.Client was called with verify=False
            mock_client_class.assert_called_once()
            call_kwargs = mock_client_class.call_args[1]
            assert call_kwargs.get('verify') is False, \
                "SSL verification must be disabled when allow_insecure=True"

    def test_ssl_verification_default_is_true(self):
        """Test that omiting allow_insecure results in SSL verification enabled."""
        # Create config without specifying allow_insecure - it should default to False
        config = OAuthConfig(
            client_id="test_client_id",
            client_secret="test_client_secret",
            redirect_uri="https://example.com/callback",
            # allow_insecure not specified, defaults to False
        )
        manager = OAuthManager(config)

        # Verify the logic: verify_ssl = not allow_insecure = not False = True
        expected_verify = not config.allow_insecure
        assert expected_verify is True, \
            "Default mode must enable SSL verification (verify=True)"


class TestOAuthRefresh:
    """Tests for token refresh functionality."""

    def test_refresh_token_success(self):
        """Test successful token refresh using refresh endpoint."""
        # Note: For Instagram Login, long-lived tokens are refreshed via GET
        # The test mocks a successful response from the refresh endpoint
        with patch('httpx.Client.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                'access_token': 'new_access_token',
                'token_type': 'bearer',
                'expires_in': 5184000,
            }

            mock_get.return_value = mock_response

            config = OAuthConfig(
                client_id="test_client_id",
                client_secret="test_client_secret",
                redirect_uri="https://example.com/callback",
            )
            manager = OAuthManager(config)

            # Long-lived token refresh
            result = manager.refresh_token("long_lived_token_to_refresh")

            assert result.access_token == "new_access_token"
            assert result.expires_in == 5184000  # 60 days

    def test_refresh_token_failure(self):
        """Test token refresh failure."""
        with patch('httpx.Client.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 400
            mock_response.text = '{"error": "invalid_grant"}'

            mock_get.return_value = mock_response

            config = OAuthConfig(
                client_id="test_client_id",
                client_secret="test_client_secret",
                redirect_uri="https://example.com/callback",
            )
            manager = OAuthManager(config)

            with pytest.raises(ValueError):
                manager.refresh_token("expired_refresh_token")