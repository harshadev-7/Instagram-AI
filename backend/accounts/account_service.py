"""Account service layer for Instagram account management.

This module provides the main service interface for:
- Account registration and profile management
- OAuth flow integration
- Account connection and disconnection
- Status and health monitoring
- Multiple account isolation
"""

import secrets
from datetime import datetime
from typing import Optional, Dict, Any, List
from pathlib import Path
from dataclasses import dataclass

from .models import (
    AccountProfile,
    AccountStatus,
    InstagramAccount,
    AccountConnectionRequest,
    AccountValidationResult,
    TokenRefreshResult,
    OAuthTokenInfo,
)
from .database import AccountsDatabase
from .oauth_manager import OAuthManager, OAuthConfig, TokenExpiryChecker
from .oauth_state_store import get_state_store
from .callback_server import OAuthCallbackResult


class AccountService:
    """Service for Instagram account management.

    Provides multi-account support with proper isolation and
    implements the AccountsInterface protocol for source_manager integration.
    """

    def __init__(
        self,
        db_path: str = "data/accounts.db",
        oauth_config: Optional[OAuthConfig] = None,
    ):
        """Initialize the account service.

        Args:
            db_path: Path to SQLite database.
            oauth_config: Optional OAuth configuration for API connections.
        """
        self.db = AccountsDatabase(db_path)
        self.oauth_manager = OAuthManager(oauth_config) if oauth_config else None

    # ===== Account Creation and Connection =====

    def create_account(
        self,
        handle: str,
        display_name: str,
        config: Optional[Dict[str, Any]] = None,
    ) -> InstagramAccount:
        """Create a new account registration record.

        This does NOT connect the account - just prepares it for OAuth flow.

        Args:
            handle: Instagram handle (without @).
            display_name: Display name for the account.
            config: Optional account-specific configuration.

        Returns:
            Created InstagramAccount instance.
        """
        # Normalize handle
        handle = handle.lstrip('@').lower()

        # Check if already exists
        existing = self.db.get_by_handle(handle)
        if existing:
            raise ValueError(f"Account '{handle}' already exists")

        account = InstagramAccount(
            handle=handle,
            display_name=display_name,
            account_status=AccountStatus.PENDING_AUTH,
            config=config or {},
        )

        return self.db.add(account)

    def initiate_connection(
        self,
        handle: str,
        redirect_uri: Optional[str] = None,
    ) -> str:
        """Initiate OAuth connection flow for an account.

        Uses SQLite-based state storage for persistence with 5-minute expiration.

        Args:
            handle: Instagram handle.
            redirect_uri: Optional redirect URI override.

        Returns:
            Authorization URL to redirect user to.
        """
        if not self.oauth_manager:
            raise RuntimeError("OAuth not configured")

        # Get or create account
        account = self.db.get_by_handle(handle)
        if not account:
            account = self.create_account(handle, handle)

        # Generate a secure state for CSRF protection
        state = secrets.token_urlsafe(32)

        # Store state in SQLite with 5-minute expiration (single-use)
        state_store = get_state_store()
        state_store.save_state(state, handle)

        # Build authorization URL with the stored state
        config = OAuthConfig(
            client_id=self.oauth_manager.config.client_id,
            client_secret=self.oauth_manager.config.client_secret,
            redirect_uri=redirect_uri or str(self.oauth_manager.config.redirect_uri),
            scope=self.oauth_manager.config.scope,
            config_id=self.oauth_manager.config.config_id,
        )

        return OAuthManager(config).get_authorization_url(state=state)

    def complete_connection(
        self,
        code: str,
        state: str,
    ) -> AccountValidationResult:
        """Complete OAuth connection with authorization code.

        Uses SQLite-based state verification and exchanges for a
        long-lived token (60 days) as required for persistent connections.

        The state parameter is validated atomically - state is consumed
        exactly once via OAuthStateStore.get_state() which uses
        SQLite IMMEDIATE transactions to prevent race conditions.

        Args:
            code: Authorization code from OAuth callback.
            state: State parameter for verification (single-use).

        Returns:
            AccountValidationResult with connection status.
        """
        if not self.oauth_manager:
            return AccountValidationResult(
                valid=False,
                error_message="OAuth not configured",
            )

        # Verify state from SQLite store (single-use, atomic)
        state_store = get_state_store()
        state_data = state_store.get_state(state)

        if state_data is None:
            return AccountValidationResult(
                valid=False,
                error_message="Invalid, expired, or already used state parameter",
            )

        expected_handle = state_data['handle']

        try:
            # Exchange code for short-lived token
            short_lived_token = self.oauth_manager.exchange_code(code, state)

            # Exchange for long-lived token (60 days)
            long_lived_token = self.oauth_manager.exchange_long_lived_token(
                short_lived_token.access_token
            )

            # Validate token
            validation = self.oauth_manager.validate_token(long_lived_token.access_token)
            if not validation.get('valid'):
                return AccountValidationResult(
                    valid=False,
                    error_message=f"Token validation failed: {validation.get('error')}",
                )

            # Get Instagram user ID using /me endpoint
            ig_info = self.oauth_manager.get_ig_account_info(
                long_lived_token.access_token, fields="id,username"
            )
            ig_user_id = ig_info.get('id')

            # Update account
            account = self.db.get_by_handle(expected_handle)
            if not account:
                account = self.create_account(expected_handle, expected_handle)

            expires_at = TokenExpiryChecker.calculate_expires_at(
                long_lived_token.expires_in
            )

            account.instagram_user_id = ig_user_id or validation.get('user_id')
            account.access_token = long_lived_token.access_token
            account.refresh_token = None  # Long-lived tokens don't have separate refresh tokens
            account.token_expires_at = expires_at
            account.account_status = AccountStatus.CONNECTED
            account.last_validated_at = datetime.now()
            account.connection_error = None

            # Store username if available
            if ig_info.get('username'):
                account.config['username'] = ig_info['username']

            self.db.update(account)

            return AccountValidationResult(
                valid=True,
                account_profile=self._to_profile(account),
            )

        except Exception as e:
            # Update account with error
            account = self.db.get_by_handle(expected_handle)
            if account:
                account.account_status = AccountStatus.ERROR
                account.connection_error = str(e)
                self.db.update(account)

            return AccountValidationResult(
                valid=False,
                error_message=str(e),
            )

    def disconnect(self, handle: str) -> bool:
        """Disconnect an Instagram account.

        Args:
            handle: Instagram handle.

        Returns:
            True if disconnected, False if not found.
        """
        account = self.db.get_by_handle(handle)
        if not account:
            return False

        # Clear tokens but keep profile
        account.account_status = AccountStatus.UNCONNECTED
        account.access_token = None
        account.refresh_token = None
        account.token_expires_at = None
        account.instagram_user_id = None
        account.connection_error = None

        self.db.update(account)
        return True

    # ===== Account Status and Health =====

    def get_account(self, handle: str) -> Optional[AccountProfile]:
        """Get account profile by handle.

        Implements AccountsInterface.get_account.

        Args:
            handle: Instagram handle (with or without @).

        Returns:
            AccountProfile if found and active, None otherwise.
        """
        account = self.db.get_by_handle(handle)
        if not account:
            return None

        if account.account_status not in (AccountStatus.CONNECTED, AccountStatus.TOKEN_REFRESHING):
            return None

        return self._to_profile(account)

    def list_active_accounts(self) -> List[AccountProfile]:
        """List all active account profiles.

        Implements AccountsInterface.list_active_accounts.

        Returns:
            List of AccountProfile instances.
        """
        accounts = self.db.list_active()
        return [self._to_profile(acc) for acc in accounts]

    def validate_account(self, handle: str) -> bool:
        """Check if an account exists and is active.

        Implements AccountsInterface.validate_account.

        Args:
            handle: Instagram handle.

        Returns:
            True if account exists and is active.
        """
        account = self.db.get_by_handle(handle)
        if not account:
            return False

        is_active = account.account_status == AccountStatus.CONNECTED

        # Check token expiry
        if is_active and account.access_token:
            if TokenExpiryChecker.needs_refresh(account.token_expires_at, buffer_minutes=60):
                # Try to refresh token
                if self.oauth_manager and account.refresh_token:
                    result = self._attempt_token_refresh(account)
                    if result.success:
                        is_active = True
                    else:
                        is_active = False

        return is_active

    def get_account_config(self, handle: str) -> Dict[str, Any]:
        """Get configuration for an account.

        Implements AccountsInterface.get_account_config.

        Args:
            handle: Instagram handle.

        Returns:
            Account-specific configuration dictionary.
        """
        account = self.db.get_by_handle(handle)
        if not account:
            return {}

        return account.config

    def get_account_status(self, handle: str) -> Dict[str, Any]:
        """Get detailed status information for an account.

        Args:
            handle: Instagram handle.

        Returns:
            Dictionary with status details.
        """
        account = self.db.get_by_handle(handle)
        if not account:
            return {'found': False}

        result = {
            'found': True,
            'status': account.account_status.value,
            'is_connected': account.account_status == AccountStatus.CONNECTED,
            'handle': account.handle,
            'display_name': account.display_name,
            'instagram_user_id': account.instagram_user_id,
            'account_type': account.account_type,
            'media_count': account.media_count,
            'follower_count': account.follower_count,
            'token_expires_at': account.token_expires_at.isoformat() if account.token_expires_at else None,
            'last_validated_at': account.last_validated_at.isoformat() if account.last_validated_at else None,
            'connection_error': account.connection_error,
            'permissions': account.permissions,
        }

        # Check if token needs refresh
        if account.access_token:
            result['token_needs_refresh'] = TokenExpiryChecker.needs_refresh(
                account.token_expires_at, buffer_minutes=60
            )

        return result

    def health_check(self) -> Dict[str, Any]:
        """Perform health check on all connected accounts.

        Returns:
            Health check results for all accounts.
        """
        accounts = self.db.list_active()
        results = []

        for account in accounts:
            validation = self.validate_account(account.handle)
            results.append({
                'handle': account.handle,
                'healthy': validation,
                'status': account.account_status.value,
            })

        return {
            'total_accounts': len(accounts),
            'healthy_count': sum(1 for r in results if r['healthy']),
            'account_checks': results,
        }

    # ===== Token Management =====

    def _attempt_token_refresh(self, account: InstagramAccount) -> TokenRefreshResult:
        """Attempt to refresh an expired token.

        Args:
            account: Account with expired token.

        Returns:
            TokenRefreshResult.
        """
        if not self.oauth_manager or not account.refresh_token:
            return TokenRefreshResult(
                success=False,
                error_message="OAuth manager not configured or no refresh token",
            )

        try:
            token_info = self.oauth_manager.refresh_token(account.refresh_token)

            account.access_token = token_info.access_token
            if token_info.refresh_token:
                account.refresh_token = token_info.refresh_token
            account.token_expires_at = TokenExpiryChecker.calculate_expires_at(
                token_info.expires_in
            )
            account.last_validated_at = datetime.now()
            account.account_status = AccountStatus.CONNECTED
            account.connection_error = None

            self.db.update(account)

            return TokenRefreshResult(
                success=True,
                access_token=token_info.access_token,
                refresh_token=token_info.refresh_token,
                expires_in=token_info.expires_in,
            )

        except Exception as e:
            account.account_status = AccountStatus.ERROR
            account.connection_error = str(e)
            self.db.update(account)

            return TokenRefreshResult(
                success=False,
                error_message=str(e),
            )

    def refresh_all_tokens(self) -> Dict[str, Any]:
        """Refresh tokens for all connected accounts.

        Returns:
            Results of token refresh operations.
        """
        accounts = self.db.list_by_status(AccountStatus.CONNECTED)
        results = {
            'refreshed': [],
            'failed': [],
            'skipped': [],
        }

        for account in accounts:
            if TokenExpiryChecker.needs_refresh(account.token_expires_at, buffer_minutes=30):
                result = self._attempt_token_refresh(account)
                if result.success:
                    results['refreshed'].append(account.handle)
                else:
                    results['failed'].append({
                        'handle': account.handle,
                        'error': result.error_message,
                    })

        return results

    def get_access_tokens(self, account: InstagramAccount) -> Dict[str, str]:
        """Get decrypted access tokens for an account.

        Note: Access tokens are sensitive - ensure this is only used
        where necessary and tokens are cleared from memory when done.

        Args:
            account: InstagramAccount instance.

        Returns:
            Dictionary with access_token (and refresh_token if available).
        """
        return self.db.get_decrypted_tokens(account)

    # ===== Cleanup =====

    def delete_account(self, handle: str) -> bool:
        """Delete an account permanently.

        Args:
            handle: Instagram handle.

        Returns:
            True if deleted, False if not found.
        """
        account = self.db.get_by_handle(handle)
        if not account:
            return False

        # Clear tokens before deletion for security
        account.access_token = None
        account.refresh_token = None
        account.account_status = AccountStatus.UNCONNECTED
        account.connection_error = None

        return self.db.delete(account.id)

    def clear_all_accounts(self) -> int:
        """Delete all accounts.

        Returns:
            Number of deleted accounts.
        """
        # Clear all tokens first
        accounts = self.db.list_all()
        for account in accounts:
            account.access_token = None
            account.refresh_token = None
            account.account_status = AccountStatus.UNCONNECTED
            self.db.update(account)

        return self.db.clear_all()

    # ===== Private Helpers =====

    def _to_profile(self, account: InstagramAccount) -> AccountProfile:
        """Convert InstagramAccount to AccountProfile (without sensitive data).

        Args:
            account: InstagramAccount instance.

        Returns:
            AccountProfile instance.
        """
        return AccountProfile(
            id=account.id,
            handle=account.handle,
            display_name=account.display_name,
            is_active=account.account_status == AccountStatus.CONNECTED,
            instagram_user_id=account.instagram_user_id,
            account_status=account.account_status,
            account_type=account.account_type,
            media_count=account.media_count,
            follower_count=account.follower_count,
            config=account.config,
        )