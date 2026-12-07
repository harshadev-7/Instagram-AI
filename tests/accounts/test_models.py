"""Tests for accounts module models."""

import pytest
from datetime import datetime

from backend.accounts import (
    AccountProfile,
    AccountStatus,
    TokenType,
    InstagramAccount,
    OAuthTokenInfo,
    AccountValidationResult,
    TokenRefreshResult,
)


class TestAccountProfile:
    """Tests for AccountProfile model."""

    def test_create_basic_profile(self):
        """Test creating a basic account profile."""
        profile = AccountProfile(
            handle="testuser",
            display_name="Test User",
        )
        assert profile.handle == "testuser"
        assert profile.display_name == "Test User"
        assert profile.is_active is True
        assert profile.account_status == AccountStatus.UNCONNECTED

    def test_profile_with_all_fields(self):
        """Test profile with all fields populated."""
        profile = AccountProfile(
            id="abc123",
            handle="testuser",
            display_name="Test User",
            is_active=True,
            instagram_user_id="123456789",
            account_status=AccountStatus.CONNECTED,
            account_type="business",
            media_count=150,
            follower_count=1000,
            config={"timezone": "UTC"},
        )
        assert profile.id == "abc123"
        assert profile.instagram_user_id == "123456789"
        assert profile.account_status == AccountStatus.CONNECTED
        assert profile.config == {"timezone": "UTC"}


class TestAccountStatus:
    """Tests for AccountStatus enum."""

    def test_status_values(self):
        """Test that all expected status values exist."""
        assert AccountStatus.UNCONNECTED.value == "unconnected"
        assert AccountStatus.PENDING_AUTH.value == "pending_auth"
        assert AccountStatus.CONNECTED.value == "connected"
        assert AccountStatus.TOKEN_EXPIRED.value == "token_expired"
        assert AccountStatus.TOKEN_REFRESHING.value == "token_refreshing"
        assert AccountStatus.ERROR.value == "error"
        assert AccountStatus.INELIGIBLE.value == "ineligible"


class TestInstagramAccount:
    """Tests for InstagramAccount model."""

    def test_create_account(self):
        """Test creating an Instagram account record."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.PENDING_AUTH,
        )
        assert account.handle == "testuser"
        assert account.account_status == AccountStatus.PENDING_AUTH
        assert account.access_token is None
        assert account.permissions == []

    def test_account_with_tokens(self):
        """Test account with tokens populated."""
        tokens_expires = datetime.now().replace(hour=23, minute=59, second=0)
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
            access_token="encrypted_token_data",
            refresh_token="encrypted_refresh_data",
            token_expires_at=tokens_expires,
            instagram_user_id="987654321",
            account_type="creator",
            media_count=50,
            follower_count=500,
        )
        assert account.account_status == AccountStatus.CONNECTED
        assert account.instagram_user_id == "987654321"
        assert account.account_type == "creator"


class TestOAuthTokenInfo:
    """Tests for OAuthTokenInfo model."""

    def test_create_token_info(self):
        """Test creating token info."""
        token = OAuthTokenInfo(
            access_token="test_access_token",
            expires_in=3600,
        )
        assert token.access_token == "test_access_token"
        assert token.token_type == "bearer"
        assert token.expires_in == 3600

    def test_token_info_with_refresh(self):
        """Test token info with refresh token."""
        token = OAuthTokenInfo(
            access_token="test_access_token",
            expires_in=3600,
            refresh_token="test_refresh_token",
            scope="instagram_basic",
        )
        assert token.refresh_token == "test_refresh_token"
        assert token.scope == "instagram_basic"


class TestAccountValidationResult:
    """Tests for AccountValidationResult model."""

    def test_successful_validation(self):
        """Test successful validation result."""
        profile = AccountProfile(handle="testuser", display_name="Test")
        result = AccountValidationResult(
            valid=True,
            account_profile=profile,
        )
        assert result.valid is True
        assert result.account_profile is not None

    def test_failed_validation(self):
        """Test failed validation result."""
        result = AccountValidationResult(
            valid=False,
            error_message="Invalid credentials",
        )
        assert result.valid is False
        assert result.error_message == "Invalid credentials"
        assert result.account_profile is None


class TestTokenRefreshResult:
    """Tests for TokenRefreshResult model."""

    def test_successful_refresh(self):
        """Test successful token refresh."""
        result = TokenRefreshResult(
            success=True,
            access_token="new_access_token",
            refresh_token="new_refresh_token",
            expires_in=7200,
        )
        assert result.success is True
        assert result.access_token == "new_access_token"

    def test_failed_refresh(self):
        """Test failed token refresh."""
        result = TokenRefreshResult(
            success=False,
            error_message="Refresh token expired",
        )
        assert result.success is False
        assert result.error_message == "Refresh token expired"