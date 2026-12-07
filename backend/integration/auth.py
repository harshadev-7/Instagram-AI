"""Authentication interface for Integration Pipeline approval system.

This module defines the trusted authentication provider interface for producing
verified approver identity, auth_method, and token hash for use in the
approval decision recording process.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional, Dict, Any
import hashlib
import secrets
import time


@dataclass(frozen=True)
class AuthenticatedIdentity:
    """Verified approver identity with authentication metadata.

    This is the core output of the authentication provider. It contains
    everything needed to record an approval decision with full audit trail.

    Attributes:
        identity: The verified identity string (e.g., email, username, user ID).
        auth_method: The authentication method used (e.g., "oauth2", "jwt", "api_key", "session").
        auth_token_hash: SHA-256 hash of the authentication token (never store raw tokens).
        ip_address: IP address of the approver at time of authentication.
        user_agent: User agent string of the approver's client.
        request_id: Unique identifier for this authentication request.
        authenticated_at: Unix timestamp when authentication occurred.
        metadata: Additional authentication context (scopes, roles, etc.).
    """
    identity: str
    auth_method: str
    auth_token_hash: str
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    request_id: Optional[str] = None
    authenticated_at: float = 0.0
    metadata: Optional[Dict[str, Any]] = None

    def __post_init__(self):
        if not self.identity or not self.identity.strip():
            raise ValueError("Identity cannot be empty")
        if not self.auth_method or not self.auth_method.strip():
            raise ValueError("Auth method cannot be empty")
        if not self.auth_token_hash or not self.auth_token_hash.strip():
            raise ValueError("Auth token hash cannot be empty")
        if self.authenticated_at == 0.0:
            object.__setattr__(self, 'authenticated_at', time.time())
        if self.request_id is None:
            object.__setattr__(self, 'request_id', secrets.token_urlsafe(16))


class Authenticator(ABC):
    """Abstract base class for authentication providers.

    Implementations must verify the approver's identity and produce
    an AuthenticatedIdentity with all required audit fields.
    """

    @abstractmethod
    def authenticate(self, request_context: Dict[str, Any]) -> AuthenticatedIdentity:
        """Authenticate a request and return verified identity.

        Args:
            request_context: Dictionary containing authentication context such as:
                - headers: HTTP headers (Authorization, User-Agent, etc.)
                - ip_address: Client IP address
                - token: Raw authentication token (will be hashed, not stored)
                - session_id: Session identifier
                - Any provider-specific fields

        Returns:
            AuthenticatedIdentity with verified identity and audit metadata.

        Raises:
            AuthenticationError: If authentication fails or identity cannot be verified.
        """
        pass

    @abstractmethod
    def get_supported_methods(self) -> list[str]:
        """Return list of supported authentication methods."""
        pass


class AuthenticationError(Exception):
    """Raised when authentication fails."""

    def __init__(self, message: str, auth_method: Optional[str] = None):
        super().__init__(message)
        self.auth_method = auth_method


class MockAuthenticator(Authenticator):
    """Mock authenticator for testing purposes.

    This authenticator accepts any identity in test_mode and produces
    deterministic audit metadata. MUST NOT be used in production.
    """

    def __init__(self, test_mode: bool = False):
        if not test_mode:
            raise RuntimeError("MockAuthenticator can only be used in test_mode")
        self._test_mode = test_mode

    def authenticate(self, request_context: Dict[str, Any]) -> AuthenticatedIdentity:
        """Create a mock authenticated identity for testing."""
        identity = request_context.get('identity', 'test_user')
        auth_method = request_context.get('auth_method', 'test_mock')
        token = request_context.get('token', 'test_token')

        # Hash the token for audit trail
        auth_token_hash = hashlib.sha256(token.encode()).hexdigest()

        return AuthenticatedIdentity(
            identity=identity,
            auth_method=auth_method,
            auth_token_hash=auth_token_hash,
            ip_address=request_context.get('ip_address', '127.0.0.1'),
            user_agent=request_context.get('user_agent', 'test_client'),
            request_id=request_context.get('request_id'),
            metadata=request_context.get('metadata', {'test_mode': True}),
        )

    def get_supported_methods(self) -> list[str]:
        return ['test_mock']


class NoOpAuthenticator(Authenticator):
    """No-op authenticator that always fails.

    Used to explicitly disable authentication in configurations
    where approval is not required (e.g., certain test scenarios).
    """

    def authenticate(self, request_context: Dict[str, Any]) -> AuthenticatedIdentity:
        raise AuthenticationError("Authentication disabled: NoOpAuthenticator in use")

    def get_supported_methods(self) -> list[str]:
        return []


def create_auth_token_hash(token: str) -> str:
    """Create a SHA-256 hash of an authentication token for audit storage.

    Args:
        token: Raw authentication token (Bearer token, API key, etc.)

    Returns:
        Hex-encoded SHA-256 hash.
    """
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def verify_token_hash(token: str, stored_hash: str) -> bool:
    """Verify a token against a stored hash using constant-time comparison.

    Args:
        token: Raw token to verify.
        stored_hash: Previously stored hash.

    Returns:
        True if token matches the hash.
    """
    computed = create_auth_token_hash(token)
    return secrets.compare_digest(computed, stored_hash)


# Global authenticator instance (set during initialization)
_authenticator: Optional[Authenticator] = None


def set_authenticator(authenticator: Authenticator) -> None:
    """Set the global authenticator instance."""
    global _authenticator
    _authenticator = authenticator


def get_authenticator() -> Optional[Authenticator]:
    """Get the global authenticator instance."""
    return _authenticator


def authenticate_request(request_context: Dict[str, Any]) -> AuthenticatedIdentity:
    """Authenticate a request using the global authenticator.

    Args:
        request_context: Authentication context dictionary.

    Returns:
        AuthenticatedIdentity with verified identity.

    Raises:
        RuntimeError: If no authenticator is configured.
        AuthenticationError: If authentication fails.
    """
    authenticator = get_authenticator()
    if authenticator is None:
        raise RuntimeError("No authenticator configured. Call set_authenticator() first.")
    return authenticator.authenticate(request_context)