"""Configuration management for Instagram Accounts module.

Handles OAuth configuration loading from environment variables
and manages the Meta Instagram Unified Login client credentials.
"""

import os
from typing import Optional
from pathlib import Path

from .oauth_manager import OAuthConfig


# Environment variable names
META_CLIENT_ID_ENV = "META_CLIENT_ID"
META_CLIENT_SECRET_ENV = "META_CLIENT_SECRET"
META_REDIRECT_URI_ENV = "META_REDIRECT_URI"
META_CONFIG_ID_ENV = "META_CONFIG_ID"
DEFAULT_REDIRECT_URI = "http://localhost:8081/oauth/callback"


def get_oauth_config() -> Optional[OAuthConfig]:
    """Load OAuth configuration from environment variables.

    Required environment variables:
    - META_CLIENT_ID: Meta App ID for Instagram Login
    - META_CLIENT_SECRET: Meta App Secret

    Optional:
    - META_REDIRECT_URI: OAuth redirect URI (default: http://localhost:8081/oauth/callback)
    - META_CONFIG_ID: Meta Configuration ID for Unified Login (default: 1733472154803177)

    Returns:
        OAuthConfig instance if all required variables are set, None otherwise.
    """
    client_id = os.environ.get(META_CLIENT_ID_ENV)
    client_secret = os.environ.get(META_CLIENT_SECRET_ENV)

    if not client_id or not client_secret:
        return None

    redirect_uri = os.environ.get(META_REDIRECT_URI_ENV, DEFAULT_REDIRECT_URI)
    config_id = os.environ.get(META_CONFIG_ID_ENV, "1733472154803177")

    try:
        return OAuthConfig(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
            config_id=config_id,
        )
    except Exception:
        return None


def create_oauth_config(
    client_id: str,
    client_secret: str,
    redirect_uri: str = DEFAULT_REDIRECT_URI,
    config_id: str = "1733472154803177",
) -> OAuthConfig:
    """Create OAuth configuration with explicit parameters.

    Args:
        client_id: Meta App ID.
        client_secret: Meta App Secret.
        redirect_uri: OAuth redirect URI.
        config_id: Meta Configuration ID for Unified Login (default: 1733472154803177).

    Returns:
        OAuthConfig instance.
    """
    return OAuthConfig(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        config_id=config_id,
    )


def validate_oauth_config() -> tuple[bool, str]:
    """Validate that OAuth configuration is properly set up.

    Returns:
        Tuple of (is_valid, message).
    """
    client_id = os.environ.get(META_CLIENT_ID_ENV)
    client_secret = os.environ.get(META_CLIENT_SECRET_ENV)

    if not client_id:
        return False, "META_CLIENT_ID environment variable not set"

    if not client_secret:
        return False, "META_CLIENT_SECRET environment variable not set"

    # Check if they look like valid values
    if len(client_id) < 10:
        return False, "META_CLIENT_ID appears to be invalid (too short)"

    if len(client_secret) < 10:
        return False, "META_CLIENT_SECRET appears to be invalid (too short)"

    return True, "OAuth configuration valid - Meta Instagram Unified Login ready"