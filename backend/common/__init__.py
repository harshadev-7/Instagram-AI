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
]