"""Shared API resilience module.

This is a leaf package that provides error classification and retry logic
for API calls. It imports nothing from backend.accounts or backend.publishing
to avoid import-time side effects.
"""

from .resilience import (
    ErrorClassifier,
    ErrorClass,
    RetryConfig,
    RateLimitInfo,
    retry_with_backoff,
    get_retry_delay,
    parse_retry_after,
    extract_rate_limit_headers,
    is_retryable_status_code,
    should_retry,
)

from .constants import (
    OAUTH_AUTHORIZE_URL,
    OAUTH_TOKEN_URL,
    META_CONFIG_ID,
    DEBUG_TOKEN_URL,
    REFRESH_TOKEN_URL,
    LONG_LIVED_TOKEN_URL,
    INSTAGRAM_ME_URL,
    FACEBOOK_GRAPH_BASE_URL,
    FACEBOOK_ASSIGNED_IG_URL,
    FACEBOOK_ME_ACCOUNTS_URL,
    INSTAGRAM_GRAPH_BASE_URL,
    DEFAULT_API_VERSION,
    get_facebook_graph_url,
    get_instagram_graph_url,
)

from .paths import (
    PathConfig,
    get_paths,
    set_paths,
    reset_paths,
    ensure_all_directories,
)

__all__ = [
    'ErrorClassifier',
    'ErrorClass',
    'RetryConfig',
    'RateLimitInfo',
    'retry_with_backoff',
    'get_retry_delay',
    'parse_retry_after',
    'extract_rate_limit_headers',
    'is_retryable_status_code',
    'should_retry',
    'OAUTH_AUTHORIZE_URL',
    'OAUTH_TOKEN_URL',
    'META_CONFIG_ID',
    'DEBUG_TOKEN_URL',
    'REFRESH_TOKEN_URL',
    'LONG_LIVED_TOKEN_URL',
    'INSTAGRAM_ME_URL',
    'FACEBOOK_GRAPH_BASE_URL',
    'FACEBOOK_ASSIGNED_IG_URL',
    'FACEBOOK_ME_ACCOUNTS_URL',
    'INSTAGRAM_GRAPH_BASE_URL',
    'DEFAULT_API_VERSION',
    'get_facebook_graph_url',
    'get_instagram_graph_url',
    'PathConfig',
    'get_paths',
    'set_paths',
    'reset_paths',
    'ensure_all_directories',
]