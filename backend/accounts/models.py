"""Data models for the Instagram AI Accounts Module.

This module defines Pydantic models for Instagram account management
with secure token handling and status tracking.
"""

from enum import Enum
from datetime import datetime
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
import uuid


class AccountStatus(str, Enum):
    """Status of an Instagram account connection."""
    UNCONNECTED = "unconnected"  # No authentication configured
    PENDING_AUTH = "pending_auth"  # Authorization in progress
    CONNECTED = "connected"  # Successfully authenticated
    TOKEN_EXPIRED = "token_expired"  # Access token expired
    TOKEN_REFRESHING = "token_refreshing"  # Refreshing token
    ERROR = "error"  # Authentication error
    INELIGIBLE = "ineligible"  # Not eligible for Instagram Graph API


class TokenType(str, Enum):
    """Type of authentication token."""
    ACCESS_TOKEN = "access_token"
    REFRESH_TOKEN = "refresh_token"


class InstagramAccount(BaseModel):
    """Internal model for Instagram account data storage."""
    id: Optional[str] = None
    handle: str
    display_name: str
    instagram_user_id: Optional[str] = None
    account_status: AccountStatus = AccountStatus.UNCONNECTED
    access_token: Optional[str] = None  # Encrypted in storage
    refresh_token: Optional[str] = None  # Encrypted in storage
    token_expires_at: Optional[datetime] = None
    last_validated_at: Optional[datetime] = None
    connection_error: Optional[str] = None
    permissions: List[str] = []
    account_type: Optional[str] = None  # personal, business, creator
    media_count: Optional[int] = None
    follower_count: Optional[int] = None
    config: Dict[str, Any] = {}
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class AccountProfile(BaseModel):
    """Account profile returned to consumers (sensitive fields excluded)."""
    id: Optional[str] = None
    handle: str
    display_name: str
    is_active: bool = True
    instagram_user_id: Optional[str] = None
    account_status: AccountStatus = AccountStatus.UNCONNECTED
    account_type: Optional[str] = None
    media_count: Optional[int] = None
    follower_count: Optional[int] = None
    config: Dict[str, Any] = {}


class OAuthTokenInfo(BaseModel):
    """OAuth token information structure."""
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_token: Optional[str] = None
    scope: Optional[str] = None


class AccountConnectionRequest(BaseModel):
    """Request to connect an Instagram account."""
    redirect_uri: str
    state: Optional[str] = None


class AccountValidationResult(BaseModel):
    """Result of account validation."""
    valid: bool
    account_profile: Optional[AccountProfile] = None
    error_message: Optional[str] = None
    needs_reauth: bool = False


class TokenRefreshResult(BaseModel):
    """Result of token refresh operation."""
    success: bool
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    expires_in: Optional[int] = None
    error_message: Optional[str] = None