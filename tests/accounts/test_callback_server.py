"""Tests for OAuth callback server with AccountService integration.

These tests verify that the callback server:
1. Rejects callbacks with OAuth error parameters
2. Rejects callbacks with missing code/state
3. Rejects invalid, expired, or reused state parameters
4. Persists accounts through AccountService.complete_connection()
5. Returns only non-sensitive fields when possible (token stays encrypted at rest)
"""

import time
import secrets
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock
import backend.accounts.config as config_module

import pytest

from backend.accounts import (
    AccountStatus,
    OAuthConfig,
    OAuthTokenInfo,
    OAuthCallbackResult,
    CallbackHandler,
    AccountService,
)
from backend.accounts.callback_server import CallbackServer
from backend.accounts.oauth_state_store import reset_state_store, get_state_store


@pytest.fixture(autouse=True)
def isolated_state_store(tmp_path):
    """Give every test a fresh state store so state never leaks between tests."""
    reset_state_store()
    db_path = str(tmp_path / "oauth_states.db")
    store = get_state_store(db_path=db_path)
    store.clear_all()
    yield store
    reset_state_store()


@pytest.fixture
def oauth_config():
    """Standard test OAuth configuration."""
    return OAuthConfig(
        client_id="test_client_id",
        client_secret="test_client_secret",
        redirect_uri="https://example.com/callback",
    )


@pytest.fixture
def temp_db_path(tmp_path):
    """Temporary accounts database path."""
    return str(tmp_path / "accounts.db")


def _make_handler(oauth_config, db_path, state_store):
    """Build a CallbackHandler instance without going through HTTP."""
    # Store state_store at class level since CallbackHandler uses class attributes
    CallbackHandler.state_store = state_store
    CallbackHandler.db_path = db_path

    handler = CallbackHandler.__new__(CallbackHandler)
    handler._oauth_config = oauth_config
    handler._db_path = db_path
    handler._state_store = state_store
    return handler


def _mock_oauth_success(username="test_user", ig_user_id="ig_user_123"):
    """Patch the OAuth manager class methods used by complete_connection."""
    from backend.accounts.oauth_manager import OAuthManager
    patchers = [
        patch.object(
            OAuthManager,
            'exchange_code',
            return_value=OAuthTokenInfo(
                access_token="short_lived_token",
                token_type="bearer",
                expires_in=3600,
            ),
        ),
        patch.object(
            OAuthManager,
            'exchange_long_lived_token',
            return_value=OAuthTokenInfo(
                access_token="long_lived_token",
                token_type="bearer",
                expires_in=5184000,  # 60 days
            ),
        ),
        patch.object(
            OAuthManager,
            'validate_token',
            return_value={'valid': True, 'user_id': ig_user_id},
        ),
        patch.object(
            OAuthManager,
            'get_ig_account_info',
            return_value={'id': ig_user_id, 'username': username},
        ),
    ]
    for p in patchers:
        p.start()
    return patchers


class TestCallbackHandlerProcessCallback:
    """Tests for CallbackHandler._process_callback."""

    def test_error_parameter_returns_failure(self, oauth_config, temp_db_path, isolated_state_store):
        """Callback with error parameter fails without touching OAuth."""
        with patch('backend.accounts.oauth_state_store.get_state_store', return_value=isolated_state_store):
            handler = _make_handler(oauth_config, temp_db_path, isolated_state_store)

            result = handler._process_callback({
                'error': ['access_denied'],
                'error_description': ['User denied access'],
            })

        assert result.success is False
        assert 'access_denied' in result.error_message
        assert 'User denied access' in result.error_message

    def test_missing_code_returns_failure(self, oauth_config, temp_db_path, isolated_state_store):
        """Callback missing the code parameter fails."""
        with patch('backend.accounts.oauth_state_store.get_state_store', return_value=isolated_state_store):
            handler = _make_handler(oauth_config, temp_db_path, isolated_state_store)

            result = handler._process_callback({'state': ['some_state']})

        assert result.success is False
        assert 'code' in result.error_message.lower()

    def test_missing_state_returns_failure(self, oauth_config, temp_db_path, isolated_state_store):
        """Callback missing the state parameter fails."""
        with patch('backend.accounts.oauth_state_store.get_state_store', return_value=isolated_state_store):
            handler = _make_handler(oauth_config, temp_db_path, isolated_state_store)

            result = handler._process_callback({'code': ['some_code']})

        assert result.success is False
        assert 'state' in result.error_message.lower()

    def test_invalid_state_returns_failure(self, oauth_config, temp_db_path, isolated_state_store):
        """Callback with an unknown state fails the single-use check."""
        # State validation happens inside complete_connection(), which is only
        # reached when OAuth is configured - patch the config so the flow
        # gets to the state check.
        with patch.object(config_module, 'get_oauth_config', return_value=oauth_config):
            with patch('backend.accounts.oauth_state_store.get_state_store', return_value=isolated_state_store):
                with patch('backend.accounts.account_service.get_state_store', return_value=isolated_state_store):
                    handler = _make_handler(oauth_config, temp_db_path, isolated_state_store)

                    result = handler._process_callback({
                        'code': ['some_code'],
                        'state': ['never_seen_before'],
                    })

        assert result.success is False
        assert 'state' in result.error_message.lower()

    def test_expired_state_returns_failure(self, oauth_config, temp_db_path, isolated_state_store):
        """Callback with an expired state fails."""
        isolated_state_store.save_state("expired_state", "test_user", expires_in_minutes=-1)

        # Patch the config so the flow reaches the state check instead of
        # bailing on the earlier config check.
        with patch.object(config_module, 'get_oauth_config', return_value=oauth_config):
            with patch('backend.accounts.oauth_state_store.get_state_store', return_value=isolated_state_store):
                with patch('backend.accounts.account_service.get_state_store', return_value=isolated_state_store):
                    handler = _make_handler(oauth_config, temp_db_path, isolated_state_store)
                    result = handler._process_callback({
                        'code': ['some_code'],
                        'state': ['expired_state'],
                    })

        assert result.success is False
        assert 'state' in result.error_message.lower()

    def test_state_is_single_use(self, oauth_config, temp_db_path, isolated_state_store):
        """A state consumed by a failed attempt cannot be reused."""
        from backend.accounts.oauth_manager import OAuthManager

        isolated_state_store.save_state("used_state", "test_user")

        # State consumption happens inside complete_connection(), which is only
        # reached when OAuth is configured - patch the config so the flow gets
        # to the state check, and fail the token exchange so no real HTTP call
        # is made after the state has been consumed.
        with patch.object(config_module, 'get_oauth_config', return_value=oauth_config):
            with patch.object(
                OAuthManager,
                'exchange_code',
                side_effect=ValueError("Token exchange failed: invalid code"),
            ):
                with patch('backend.accounts.oauth_state_store.get_state_store', return_value=isolated_state_store):
                    with patch('backend.accounts.account_service.get_state_store', return_value=isolated_state_store):
                        handler = _make_handler(oauth_config, temp_db_path, isolated_state_store)

                        # First use: state is consumed atomically inside
                        # complete_connection(), then the exchange fails.
                        first = handler._process_callback({'code': ['c1'], 'state': ['used_state']})

                        # Second use: state is gone.
                        second = handler._process_callback({'code': ['c2'], 'state': ['used_state']})

        # First attempt got past state validation and failed on the exchange.
        assert first.success is False
        assert 'Token exchange failed' in first.error_message

        # Second attempt must fail on the already-consumed state.
        assert second.success is False
        assert 'state' in second.error_message.lower()

    def test_successful_connection_persists_account(self, oauth_config, temp_db_path, isolated_state_store):
        """Successful callback persists the account with CONNECTED status."""
        service = AccountService(db_path=temp_db_path, oauth_config=oauth_config)
        service.create_account(handle="test_user", display_name="Test User")

        # Generate a test state and store it directly in isolated_state_store
        import secrets
        state = secrets.token_urlsafe(32)
        isolated_state_store.save_state(state, "test_user")

        with patch.object(config_module, 'get_oauth_config', return_value=oauth_config):
            with patch('backend.accounts.oauth_state_store.get_state_store', return_value=isolated_state_store):
                with patch('backend.accounts.account_service.get_state_store', return_value=isolated_state_store):
                    patchers = _mock_oauth_success()

                    handler = _make_handler(oauth_config, temp_db_path, isolated_state_store)
                    # Pass state_store explicitly since we're calling _process_callback directly
                    result = handler._process_callback({
                        'code': ['mock_code'],
                        'state': [state],
                    }, state_store=isolated_state_store, db_path=temp_db_path)

                    for p in patchers:
                        p.stop()

        assert result.success is True
        assert result.username == "test_user"
        assert result.user_id == "ig_user_123"

        # Account persisted with encrypted tokens
        account = service.db.get_by_handle("test_user")
        assert account is not None
        assert account.account_status == AccountStatus.CONNECTED
        assert account.access_token is not None
        assert account.access_token != "long_lived_token"  # encrypted, not plaintext
        assert account.token_expires_at is not None

        # Token in DB decrypts to the real token
        tokens = service.get_access_tokens(account)
        assert tokens.get('access_token') == "long_lived_token"

    def test_successful_result_expires_in_is_positive_int(self, oauth_config, temp_db_path, isolated_state_store):
        """expires_in reflects seconds remaining, not a datetime object."""
        service = AccountService(db_path=temp_db_path, oauth_config=oauth_config)
        service.create_account(handle="test_user", display_name="Test User")

        import secrets
        state = secrets.token_urlsafe(32)
        isolated_state_store.save_state(state, "test_user")

        with patch.object(config_module, 'get_oauth_config', return_value=oauth_config):
            with patch('backend.accounts.oauth_state_store.get_state_store', return_value=isolated_state_store):
                with patch('backend.accounts.account_service.get_state_store', return_value=isolated_state_store):
                    patchers = _mock_oauth_success()

                    handler = _make_handler(oauth_config, temp_db_path, isolated_state_store)
                    # Pass state_store explicitly since we're calling _process_callback directly
                    result = handler._process_callback({
                        'code': ['mock_code'],
                        'state': [state],
                    }, state_store=isolated_state_store, db_path=temp_db_path)

                    for p in patchers:
                        p.stop()

        assert result.success is True
        assert isinstance(result.expires_in, int)
        # Long-lived token: 60 days minus a tiny epsilon of test runtime
        assert 5183000 < result.expires_in <= 5184000

    def test_token_exchange_failure_marks_account_error(self, oauth_config, temp_db_path, isolated_state_store):
        """When token exchange fails, the account is marked ERROR with message."""
        service = AccountService(db_path=temp_db_path, oauth_config=oauth_config)
        service.create_account(handle="test_user", display_name="Test User")

        import secrets
        state = secrets.token_urlsafe(32)
        isolated_state_store.save_state(state, "test_user")

        with patch.object(config_module, 'get_oauth_config', return_value=oauth_config):
            with patch('backend.accounts.oauth_state_store.get_state_store', return_value=isolated_state_store):
                with patch('backend.accounts.account_service.get_state_store', return_value=isolated_state_store):
                    from backend.accounts.oauth_manager import OAuthManager
                    with patch.object(
                        OAuthManager,
                        'exchange_code',
                        side_effect=ValueError("Token exchange failed: invalid code"),
                    ):
                        handler = _make_handler(oauth_config, temp_db_path, isolated_state_store)
                        # Pass state_store explicitly since we're calling _process_callback directly
                        result = handler._process_callback({
                            'code': ['bad_code'],
                            'state': [state],
                        }, state_store=isolated_state_store, db_path=temp_db_path)

        assert result.success is False
        assert 'Token exchange failed' in result.error_message

        account = service.db.get_by_handle("test_user")
        assert account.account_status == AccountStatus.ERROR
        assert 'Token exchange failed' in account.connection_error

    def test_unconfigured_oauth_returns_failure(self, temp_db_path, isolated_state_store):
        """When OAuth env vars are missing, callback reports configuration error."""
        import secrets
        state = secrets.token_urlsafe(32)
        isolated_state_store.save_state(state, "test_user")

        # Create a mock config with oauth_config patched to return None
        with patch.object(config_module, 'get_oauth_config', return_value=None):
            with patch('backend.accounts.oauth_state_store.get_state_store', return_value=isolated_state_store):
                with patch('backend.accounts.account_service.get_state_store', return_value=isolated_state_store):
                    handler = _make_handler(None, temp_db_path, isolated_state_store)

                    result = handler._process_callback({
                        'code': ['some_code'],
                        'state': [state],
                    })

        assert result.success is False
        assert 'not configured' in result.error_message.lower()


class TestOAuthCallbackResult:
    """Sanity checks on the result dataclass used for callback delivery."""

    def test_defaults_are_none(self):
        result = OAuthCallbackResult(success=True)
        assert result.access_token is None
        assert result.refresh_token is None
        assert result.expires_in is None
        assert result.error_message is None
        assert result.user_id is None
        assert result.username is None

    def test_failure_with_message(self):
        result = OAuthCallbackResult(success=False, error_message="boom")
        assert result.success is False
        assert result.error_message == "boom"


class TestCallbackServerLifecycle:
    """Tests for the CallbackServer context manager and waiting logic."""

    def test_wait_for_callback_returns_result(self):
        server = CallbackServer(host="localhost", port=0)
        expected = OAuthCallbackResult(success=True, username="someone")

        # Simulate the HTTP thread delivering a result
        server._handle_result(expected)

        result = server.wait_for_callback(timeout=1)
        assert result is expected

    def test_wait_for_callback_timeout(self):
        server = CallbackServer(host="localhost", port=0)

        result = server.wait_for_callback(timeout=0.1)
        assert result.success is False
        assert 'timeout' in result.error_message.lower()
