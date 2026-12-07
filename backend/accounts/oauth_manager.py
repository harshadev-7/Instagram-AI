"""OAuth management for Instagram account connections.

This module provides OAuth flow support for connecting Instagram accounts
using Instagram Login with the Instagram Graph API for Business/Creator accounts.

IMPORTANT: Requires Meta developer app with Instagram Login enabled.
Uses Instagram Login OAuth endpoints for authentication.
"""

from datetime import datetime, timedelta
from typing import Optional, Dict, Any
from pydantic import BaseModel, HttpUrl
import secrets
import hashlib
import urllib.parse

from .models import AccountStatus, OAuthTokenInfo


class OAuthConfig(BaseModel):
    """Configuration for OAuth integration.

    Required OAuth scopes for Instagram publishing workflow:
    - instagram_business_basic: Read basic Instagram Business account data
    - instagram_business_content_publish: Publish content to Instagram

    These are the MINIMUM required scopes for Phase 1 - connecting accounts.
    Additional scopes may be required for analytics and other features.
    """
    client_id: str  # Meta App ID
    client_secret: str  # Meta App Secret
    redirect_uri: HttpUrl
    # Scopes for Instagram Login (using Instagram Business API)
    # These scopes are REQUIRED for publishing reels/content
    scope: str = "instagram_business_basic,instagram_business_content_publish"
    # For testing/development: allow insecure connections
    allow_insecure: bool = False


class OAuthManager:
    """Manages OAuth flows for Instagram account connections.

    This class handles:
    - Authorization URL generation for Instagram Login OAuth
    - Token exchange via api.instagram.com/oauth/access_token
    - Token validation via graph.instagram.com/debug_token
    - Token refresh via graph.instagram.com/refresh_access_token
    - Long-lived token exchange via graph.instagram.com/access_token

    Requires Meta developer credentials configured via environment
    or config file.

    See: https://developers.facebook.com/docs/instagram-login
    """

    # Instagram Login OAuth endpoint for Instagram Graph API
    # Use instagram.com/oauth/authorize for Instagram Login flow
    OAUTH_BASE_URL = "https://www.instagram.com/oauth/authorize"
    TOKEN_URL = "https://api.instagram.com/oauth/access_token"
    DEBUG_TOKEN_URL = "https://graph.facebook.com/debug_token"
    REFRESH_TOKEN_URL = "https://graph.instagram.com/refresh_access_token"
    INSTAGRAM_ME_URL = "https://graph.instagram.com/me"
    LONG_LIVED_TOKEN_URL = "https://graph.instagram.com/access_token"

    def __init__(self, config: OAuthConfig):
        """Initialize OAuth manager.

        Args:
            config: OAuth configuration with client credentials.
        """
        self.config = config

    def get_authorization_url(self, state: Optional[str] = None) -> str:
        """Generate authorization URL for Instagram account connection.

        Args:
            state: Optional state parameter for CSRF protection.
                    If not provided, a random state is generated.

        Returns:
            Authorization URL to redirect user to.
        """
        if state is None:
            state = secrets.token_urlsafe(32)

        params = {
            'client_id': self.config.client_id,
            'redirect_uri': str(self.config.redirect_uri),
            'scope': self.config.scope,
            'state': state,
            'response_type': 'code',
        }

        return f"{self.OAUTH_BASE_URL}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str, state: str) -> OAuthTokenInfo:
        """Exchange authorization code for short-lived access token.

        Uses api.instagram.com/oauth/access_token endpoint as per
        Instagram Login documentation.

        Args:
            code: Authorization code from callback.
            state: State parameter (should match what was sent).

        Returns:
            OAuthTokenInfo with access token and expiration.

        Raises:
            ValueError: If exchange fails.

        Note:
            State validation is performed upstream in
            AccountService.complete_connection() (single-use, atomic
            consumption via OAuthStateStore.get_state()). By the time this
            method runs, the state has already been consumed, so no
            validation occurs here — this method only performs the HTTP
            exchange.
        """
        import httpx

        data = {
            'client_id': self.config.client_id,
            'client_secret': self.config.client_secret,
            'redirect_uri': str(self.config.redirect_uri),
            'code': code,
        }

        # Insecure mode is opt-in only; security verification is enabled by default.
        # allow_insecure=True explicitly disables certificate verification.
        verify_ssl = not self.config.allow_insecure

        with httpx.Client(verify=verify_ssl, timeout=30.0) as client:
            response = client.post(self.TOKEN_URL, data=data)

        if response.status_code != 200:
            raise ValueError(f"Token exchange failed: {response.text}")

        token_data = response.json()

        return OAuthTokenInfo(
            access_token=token_data['access_token'],
            token_type=token_data.get('token_type', 'bearer'),
            expires_in=token_data.get('expires_in', 5184000),  # Default 60 days
            refresh_token=token_data.get('refresh_token'),
            scope=token_data.get('scope'),
        )

    def exchange_long_lived_token(self, short_lived_token: str) -> OAuthTokenInfo:
        """Exchange short-lived token for long-lived token (60 days).

        Long-lived tokens are obtained via graph.instagram.com/access_token
        and last 60 days. Required for persistent account connections.

        Args:
            short_lived_token: Short-lived access token from initial exchange.

        Returns:
            OAuthTokenInfo with long-lived access token.
        """
        import httpx

        data = {
            'access_token': short_lived_token,
        }

        with httpx.Client(timeout=30.0) as client:
            response = client.get(self.LONG_LIVED_TOKEN_URL, params=data)

        if response.status_code != 200:
            raise ValueError(f"Long-lived token exchange failed: {response.text}")

        token_data = response.json()

        return OAuthTokenInfo(
            access_token=token_data['access_token'],
            token_type=token_data.get('token_type', 'bearer'),
            expires_in=token_data.get('expires_in', 5184000),  # ~60 days (5184000 seconds)
            refresh_token=None,  # Long-lived tokens don't have separate refresh tokens
            scope=token_data.get('scope'),
        )

    def validate_token(self, access_token: str) -> Dict[str, Any]:
        """Validate an access token.

        Uses graph.instagram.com/debug_token endpoint.
        The access_token parameter format: {token}|{app_secret}

        Args:
            access_token: Access token to validate.

        Returns:
            Token validation info including app ID, user ID, expires_at.
        """
        import httpx

        # For debug_token, access_token must be in format: {token}|{app_secret}
        debug_token = f"{access_token}|{self.config.client_secret}"

        params = {
            'input_token': debug_token,
        }

        with httpx.Client(timeout=30.0) as client:
            response = client.get(self.DEBUG_TOKEN_URL, params=params)

        if response.status_code != 200:
            return {'valid': False, 'error': response.text}

        data = response.json()

        if 'error' in data.get('data', {}):
            return {'valid': False, 'error': data['data']['error']}

        return {
            'valid': True,
            'app_id': data.get('data', {}).get('app_id'),
            'user_id': data.get('data', {}).get('user_id'),
            'expires_at': data.get('data', {}).get('expires_at'),
            'scopes': data.get('data', {}).get('scopes', []),
        }

    def refresh_token(self, refresh_token: str) -> OAuthTokenInfo:
        """Refresh an expired access token.

        For Instagram Login tokens, we use the refresh_access_token endpoint
        which returns a new long-lived token.

        Args:
            refresh_token: Long-lived access token to refresh.

        Returns:
            New OAuthTokenInfo with refreshed token.
        """
        import httpx

        data = {
            'access_token': refresh_token,
        }

        with httpx.Client(timeout=30.0) as client:
            response = client.get(self.REFRESH_TOKEN_URL, params=data)

        if response.status_code != 200:
            raise ValueError(f"Token refresh failed: {response.text}")

        token_data = response.json()

        return OAuthTokenInfo(
            access_token=token_data['access_token'],
            token_type=token_data.get('token_type', 'bearer'),
            expires_in=token_data.get('expires_in', 5184000),
            refresh_token=None,  # Refresh returns new long-lived token
            scope=token_data.get('scope'),
        )

    def get_ig_account_id(self, access_token: str) -> Optional[str]:
        """Get Instagram account ID from access token.

        Uses graph.instagram.com/me endpoint to identify the connected
        Instagram Business/Creator account.

        Args:
            access_token: Valid access token.

        Returns:
            Instagram account ID or None if not found.
        """
        import httpx

        params = {
            'access_token': access_token,
            'fields': 'id,username',
        }

        with httpx.Client(timeout=30.0) as client:
            response = client.get(self.INSTAGRAM_ME_URL, params=params)

        if response.status_code != 200:
            return None

        data = response.json()

        return data.get('id')

    def get_ig_account_info(self, access_token: str, fields: str = "id,username") -> Dict[str, Any]:
        """Get Instagram account information.

        Uses graph.instagram.com/me endpoint with specified fields.

        Args:
            access_token: Valid access token.
            fields: Comma-separated list of fields to retrieve.

        Returns:
            Dictionary with account info (id, username, etc.)
        """
        import httpx

        params = {
            'access_token': access_token,
            'fields': fields,
        }

        with httpx.Client(timeout=30.0) as client:
            response = client.get(self.INSTAGRAM_ME_URL, params=params)

        if response.status_code != 200:
            return {}

        return response.json()


class TokenExpiryChecker:
    """Helper to check and manage token expiry."""

    @staticmethod
    def is_expired(expires_at: Optional[datetime], buffer_minutes: int = 5) -> bool:
        """Check if a token is expired or about to expire.

        Args:
            expires_at: Token expiration datetime.
            buffer_minutes: Minutes before expiry to consider as "about to expire".

        Returns:
            True if expired or about to expire.
        """
        if expires_at is None:
            return True

        buffer = timedelta(minutes=buffer_minutes)
        return datetime.now() > (expires_at - buffer)

    @staticmethod
    def calculate_expires_at(expires_in_seconds: int) -> datetime:
        """Calculate expiration datetime from seconds.

        Args:
            expires_in_seconds: Seconds until expiration.

        Returns:
            Expiration datetime.
        """
        return datetime.now() + timedelta(seconds=expires_in_seconds)

    @staticmethod
    def needs_refresh(expires_at: Optional[datetime], buffer_minutes: int = 5) -> bool:
        """Check if token needs refreshing.

        Args:
            expires_at: Token expiration datetime.
            buffer_minutes: Minutes before expiry to start refresh.

        Returns:
            True if refresh is needed.
        """
        return TokenExpiryChecker.is_expired(expires_at, buffer_minutes)