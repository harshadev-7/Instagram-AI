"""Shared constants for Instagram API endpoints.

This module provides a single source of truth for all Instagram/Meta API endpoints
to ensure consistency across the codebase.

Meta Instagram Unified Login Configuration:
- Configuration ID: 1733472154803177
- Redirect URI: https://trailing-florist-runway.ngrok-free.dev/oauth/callback
"""

# Meta Instagram Unified Login OAuth endpoints
# For Unified Login, authorization uses Facebook's dialog/oauth endpoint
OAUTH_AUTHORIZE_URL = "https://www.facebook.com/dialog/oauth"
OAUTH_TOKEN_URL = "https://graph.facebook.com/v27.0/oauth/access_token"

# Meta Configuration ID for Instagram Unified Login
META_CONFIG_ID = "1733472154803177"

# Default API version
DEFAULT_API_VERSION = "v27.0"

# Facebook Graph API endpoints (for publishing, media operations, and debug_token)
# This is the official Graph API endpoint for media publishing and Unified Login
FACEBOOK_GRAPH_BASE_URL = "https://graph.facebook.com"
FACEBOOK_ASSIGNED_IG_URL = f"{FACEBOOK_GRAPH_BASE_URL}/{DEFAULT_API_VERSION}/me/assigned_instagram_accounts"
FACEBOOK_ME_ACCOUNTS_URL = f"{FACEBOOK_GRAPH_BASE_URL}/{DEFAULT_API_VERSION}/me/accounts"

# Instagram Graph API endpoints (via graph.instagram.com for Instagram-specific)
INSTAGRAM_GRAPH_BASE_URL = "https://graph.instagram.com"
DEBUG_TOKEN_URL = f"{FACEBOOK_GRAPH_BASE_URL}/debug_token"
REFRESH_TOKEN_URL = f"{INSTAGRAM_GRAPH_BASE_URL}/refresh_access_token"
LONG_LIVED_TOKEN_URL = f"{INSTAGRAM_GRAPH_BASE_URL}/access_token"
INSTAGRAM_ME_URL = f"{INSTAGRAM_GRAPH_BASE_URL}/me"


def get_facebook_graph_url(endpoint: str, version: str = DEFAULT_API_VERSION) -> str:
    """Build Facebook Graph API URL.

    Args:
        endpoint: API endpoint path (e.g., "{ig_user_id}/media")
        version: API version (default: v27.0)

    Returns:
        Full API URL
    """
    return f"{FACEBOOK_GRAPH_BASE_URL}/{version}/{endpoint}"


def get_instagram_graph_url(endpoint: str, version: str = DEFAULT_API_VERSION) -> str:
    """Build Instagram Graph API URL.

    Args:
        endpoint: API endpoint path (e.g., "me")
        version: API version (default: v27.0)

    Returns:
        Full API URL
    """
    return f"{INSTAGRAM_GRAPH_BASE_URL}/{version}/{endpoint}"