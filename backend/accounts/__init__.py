# Instagram AI - Accounts Module Package
"""Instagram account management module with official API support."""

from .models import (
    AccountProfile,
    AccountStatus,
    TokenType,
    InstagramAccount,
    OAuthTokenInfo,
    AccountConnectionRequest,
    AccountValidationResult,
    TokenRefreshResult,
)
from .database import AccountsDatabase
from .oauth_manager import OAuthManager, OAuthConfig, TokenExpiryChecker
from .oauth_state_store import OAuthStateStore, get_state_store, reset_state_store
from .callback_server import CallbackServer, CallbackHandler, OAuthCallbackResult
from .account_service import AccountService

# Register the AccountService as the accounts interface for source_manager
# This allows source_manager to validate accounts and retrieve profiles
try:
    from backend.source_manager.accounts_interface import set_accounts_interface
    # Create a service instance with default config (OAuth must be configured separately)
    # The service implements the AccountsInterface protocol via its methods
    _default_service = AccountService()
    set_accounts_interface(_default_service)
except ImportError:
    # source_manager not available, skip registration
    pass

__all__ = [
    "AccountProfile",
    "AccountStatus",
    "TokenType",
    "InstagramAccount",
    "OAuthTokenInfo",
    "AccountConnectionRequest",
    "AccountValidationResult",
    "TokenRefreshResult",
    "AccountsDatabase",
    "OAuthManager",
    "OAuthConfig",
    "TokenExpiryChecker",
    "OAuthStateStore",
    "get_state_store",
    "reset_state_store",
    "CallbackServer",
    "CallbackHandler",
    "OAuthCallbackResult",
    "AccountService",
]