"""OAuth management for Instagram account connections.

This module provides OAuth flow support for connecting Instagram accounts
using Meta Instagram Unified Login with the Instagram Graph API for Business/Creator accounts.

IMPORTANT: Requires Meta developer app with Instagram Login enabled.
Uses Facebook-hosted authorization endpoints for Unified Login.

Meta Instagram Unified Login Configuration:
- Configuration ID: 1733472154803177
- Redirect URI: https://trailing-florist-runway.ngrok-free.dev/oauth/callback
"""

from datetime import datetime, timedelta
from typing import Optional, Dict, Any
from pydantic import BaseModel, HttpUrl
import secrets
import hashlib
import urllib.parse

from .models import AccountStatus, OAuthTokenInfo
from backend.common import (
    OAUTH_AUTHORIZE_URL,
    OAUTH_TOKEN_URL,
    DEBUG_TOKEN_URL,
    REFRESH_TOKEN_URL,
    LONG_LIVED_TOKEN_URL,
    INSTAGRAM_ME_URL,
    INSTAGRAM_GRAPH_BASE_URL,
    FACEBOOK_ASSIGNED_IG_URL,
    FACEBOOK_ME_ACCOUNTS_URL,
    META_CONFIG_ID,
)


class OAuthConfig(BaseModel):
    """Configuration for OAuth integration.

    Required OAuth scopes for Instagram publishing workflow:
    - instagram_business_basic: Read basic Instagram Business account data
    - instagram_business_content_publish: Publish content to Instagram

    These are the MINIMUM required scopes for Phase 1 - connecting accounts.
    Additional scopes may be required for analytics and other features.

    Meta Instagram Unified Login Configuration:
    - config_id: 1733472154803177 (configured in Meta dashboard)
    - Uses Facebook-hosted authorization endpoint
    """
    client_id: str  # Meta App ID
    client_secret: str  # Meta App Secret
    redirect_uri: HttpUrl
    # Meta Configuration ID for Unified Login (from Meta dashboard)
    config_id: str = META_CONFIG_ID
    # Scopes for Instagram Login (using Instagram Business API)
    # These scopes are REQUIRED for publishing reels/content
    scope: str = "instagram_business_basic,instagram_business_content_publish"
    # For testing/development: allow insecure connections
    allow_insecure: bool = False


class OAuthManager:
    """Manages OAuth flows for Instagram account connections.

    This class handles:
    - Authorization URL generation for Meta Instagram Unified Login OAuth
    - Token exchange via graph.facebook.com/oauth/access_token
    - Token validation via graph.instagram.com/debug_token
    - Token refresh via graph.instagram.com/refresh_access_token
    - Long-lived token exchange via graph.instagram.com/access_token

    Requires Meta developer credentials configured via environment
    or config file.

    Meta Instagram Unified Login:
    - Authorization URL: https://www.facebook.com/dialog/oauth
    - Configuration ID: 1733472154803177
    - Uses Facebook Graph API for token exchange

    See: https://developers.facebook.com/docs/instagram-login
    """

    OAUTH_BASE_URL = OAUTH_AUTHORIZE_URL
    TOKEN_URL = OAUTH_TOKEN_URL
    DEBUG_TOKEN_URL = DEBUG_TOKEN_URL
    REFRESH_TOKEN_URL = REFRESH_TOKEN_URL
    INSTAGRAM_ME_URL = INSTAGRAM_ME_URL
    LONG_LIVED_TOKEN_URL = LONG_LIVED_TOKEN_URL

    def __init__(self, config: OAuthConfig):
        """Initialize OAuth manager.

        Args:
            config: OAuth configuration with client credentials.
        """
        self.config = config

    def get_authorization_url(self, state: Optional[str] = None) -> str:
        """Generate authorization URL for Instagram account connection.

        Uses Meta Instagram Unified Login with Facebook-hosted authorization endpoint.
        The authorization URL follows the dashboard-generated template:

        https://www.facebook.com/dialog/oauth?client_id={client_id}&config_id={config_id}
        &display=popup&override_default_response_type=true&redirect_uri={redirect_uri}
        &response_type=code&state={state}&prompt=login

        Args:
            state: Optional state parameter for CSRF protection.
                    If not provided, a random state is generated.

        Returns:
            Authorization URL to redirect user to.
        """
        if state is None:
            state = secrets.token_urlsafe(32)

        # Build the Unified Login authorization URL
        # Using the exact template from Meta dashboard
        params = {
            'client_id': self.config.client_id,
            'config_id': self.config.config_id,
            'display': 'popup',
            'override_default_response_type': 'true',
            'redirect_uri': str(self.config.redirect_uri),
            'response_type': 'code',
            'state': state,
            'prompt': 'login',
        }
        # Unified Login binds permissions via config_id; passing instagram_business_*
        # on facebook.com/dialog/oauth causes an Invalid Scopes error.
        if self.config.scope and "instagram_business_" not in self.config.scope:
            params['scope'] = self.config.scope
        elif not self.config.config_id and self.config.scope:
            params['scope'] = self.config.scope

        return f"{self.OAUTH_BASE_URL}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str, state: str) -> OAuthTokenInfo:
        """Exchange authorization code for short-lived access token.

        Uses Facebook Graph API (/oauth/access_token) endpoint for token exchange.
        This is the standard OAuth2.0 token exchange endpoint.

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

        Supports both:
        - Instagram Login tokens (IG*): graph.instagram.com/access_token?grant_type=ig_exchange_token
        - Unified Login / Facebook tokens (EAA*): graph.facebook.com/v27.0/oauth/access_token
          (if token is already a System User Access Token, returns it directly).

        Args:
            short_lived_token: Short-lived access token from initial exchange.

        Returns:
            OAuthTokenInfo with long-lived access token.
        """
        import httpx

        if short_lived_token.startswith("EAA"):
            params = {
                'grant_type': 'fb_exchange_token',
                'client_id': self.config.client_id,
                'client_secret': self.config.client_secret,
                'fb_exchange_token': short_lived_token,
            }
            with httpx.Client(timeout=30.0) as client:
                response = client.get(self.TOKEN_URL, params=params)

            if response.status_code == 200:
                token_data = response.json()
                return OAuthTokenInfo(
                    access_token=token_data.get('access_token', short_lived_token),
                    token_type=token_data.get('token_type', 'bearer'),
                    expires_in=token_data.get('expires_in', 5184000),
                    refresh_token=None,
                    scope=token_data.get('scope'),
                )
            # Unified Login Business Integration System User tokens are already
            # long-lived/non-expiring and cannot be exchanged via fb_exchange_token.
            validation = self.validate_token(short_lived_token)
            if validation.get('valid'):
                return OAuthTokenInfo(
                    access_token=short_lived_token,
                    token_type='bearer',
                    expires_in=5184000,
                    refresh_token=None,
                    scope=','.join(validation.get('scopes', [])) or None,
                )
            raise ValueError(f"Long-lived token exchange failed: {response.text}")

        data = {
            'grant_type': 'ig_exchange_token',
            'client_secret': self.config.client_secret,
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
        Returns debug token info for the given access token.

        Args:
            access_token: Access token to validate.

        Returns:
            Token validation info including app ID, user ID, expires_at.
        """
        import httpx

        # Use Facebook Graph API for debug_token with app_id parameter
        params = {
            'input_token': access_token,
            'access_token': f"{self.config.client_id}|{self.config.client_secret}",
        }

        with httpx.Client(timeout=30.0) as client:
            response = client.get(DEBUG_TOKEN_URL, params=params)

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

        if refresh_token.startswith("EAA"):
            data = {
                'grant_type': 'fb_exchange_token',
                'client_id': self.config.client_id,
                'client_secret': self.config.client_secret,
                'fb_exchange_token': refresh_token,
            }
            url = self.TOKEN_URL
        else:
            data = {
                'grant_type': 'ig_refresh_token',
                'access_token': refresh_token,
            }
            url = self.REFRESH_TOKEN_URL

        with httpx.Client(timeout=30.0) as client:
            response = client.get(url, params=data)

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

        Supports Instagram Login (/me on graph.instagram.com) and Meta Unified Login
        (/me/assigned_instagram_accounts or /me/accounts on graph.facebook.com).
        """
        info = self.get_ig_account_info(access_token, fields="id,username")
        return info.get('id')

    def get_ig_account_info(self, access_token: str, fields: str = "id,username") -> Dict[str, Any]:
        """Get Instagram account information.

        Tries graph.instagram.com/me first for IG tokens, and falls back to
        graph.facebook.com/v27.0/me/assigned_instagram_accounts (and /me/accounts)
        for Unified Login System User tokens.
        """
        import httpx

        params = {
            'access_token': access_token,
            'fields': fields,
        }

        with httpx.Client(timeout=30.0) as client:
            if not access_token.startswith("EAA"):
                response = client.get(self.INSTAGRAM_ME_URL, params=params)
                if response.status_code == 200:
                    data = response.json()
                    if data.get('id'):
                        return data

            # Unified Login: check assigned Instagram accounts
            assigned_resp = client.get(FACEBOOK_ASSIGNED_IG_URL, params=params)
            if assigned_resp.status_code == 200:
                assigned_data = assigned_resp.json().get('data', [])
                if assigned_data:
                    return assigned_data[0]

            # Fallback: Facebook Pages -> connected instagram_business_account
            pages_resp = client.get(
                FACEBOOK_ME_ACCOUNTS_URL,
                params={
                    'access_token': access_token,
                    'fields': f'instagram_business_account{{{fields}}}',
                },
            )
            if pages_resp.status_code == 200:
                for page in pages_resp.json().get('data', []):
                    ig_biz = page.get('instagram_business_account')
                    if ig_biz and ig_biz.get('id'):
                        return ig_biz

        return {}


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