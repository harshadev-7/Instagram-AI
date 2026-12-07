"""Accounts interface protocol for the Instagram AI Source Manager.

This module defines the Protocol interface that the source manager uses
to interact with the accounts module. The accounts module implements
this interface.
"""

from typing import Protocol, Optional, List, Dict, Any
from pydantic import BaseModel


class AccountProfile(BaseModel):
    """Account profile data structure."""
    handle: str
    display_name: str
    is_active: bool = True
    config: Dict[str, Any] = {}
    id: Optional[str] = None
    instagram_user_id: Optional[str] = None


class AccountsInterface(Protocol):
    """Protocol for accounts module integration.

    Implementations of this protocol should be provided by the accounts module.
    The source manager uses this interface to validate accounts and retrieve
    account profiles without owning the account database.
    """

    def get_account(self, handle: str) -> Optional[AccountProfile]:
        """Get account profile by handle.

        Args:
            handle: Instagram handle (e.g., '@mybrand' or 'mybrand').

        Returns:
            AccountProfile if found and active, None otherwise.
        """
        ...

    def list_active_accounts(self) -> List[AccountProfile]:
        """List all active account profiles.

        Returns:
            List of AccountProfile instances.
        """
        ...

    def validate_account(self, handle: str) -> bool:
        """Check if an account exists and is active.

        Args:
            handle: Instagram handle.

        Returns:
            True if account exists and is active.
        """
        ...

    def get_account_config(self, handle: str) -> Dict[str, Any]:
        """Get configuration for an account.

        Args:
            handle: Instagram handle.

        Returns:
            Account-specific configuration dictionary.
        """
        ...


# Default implementation for when accounts module is not available
class NoopAccountsInterface:
    """No-op implementation when accounts module is not available."""

    def get_account(self, handle: str) -> Optional[AccountProfile]:
        """Get account profile by handle - always returns None."""
        return None

    def list_active_accounts(self) -> List[AccountProfile]:
        """List all active accounts - always empty list."""
        return []

    def validate_account(self, handle: str) -> bool:
        """Validate account - always returns False."""
        return False

    def get_account_config(self, handle: str) -> Dict[str, Any]:
        """Get account config - always empty dict."""
        return {}


# Global accounts interface instance (set by accounts module)
_accounts_interface: Optional[AccountsInterface] = None


def set_accounts_interface(interface: AccountsInterface) -> None:
    """Set the global accounts interface instance.

    This should be called by the accounts module during initialization.

    Args:
        interface: AccountsInterface implementation instance.
    """
    global _accounts_interface
    _accounts_interface = interface


def get_accounts_interface() -> AccountsInterface:
    """Get the global accounts interface instance.

    Returns:
        The accounts interface, or NoopAccountsInterface if not set.
    """
    return _accounts_interface or NoopAccountsInterface()


def validate_target_account(handle: str) -> bool:
    """Validate that a target account is configured and active.

    This function is used by source_manager to validate the target_account
    field in VideoSource models.

    Args:
        handle: The target Instagram handle.

    Returns:
        True if the account is valid and active.
    """
    interface = get_accounts_interface()
    return interface.validate_account(handle)


def get_target_account_profile(handle: str) -> Optional[AccountProfile]:
    """Get the account profile for a target account.

    Args:
        handle: The target Instagram handle.

    Returns:
        AccountProfile if found and active, None otherwise.
    """
    interface = get_accounts_interface()
    return interface.get_account(handle)