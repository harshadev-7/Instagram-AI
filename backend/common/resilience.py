"""API resilience module for retry logic and error classification.

This module provides:
- Error classification (auth/authz/rate-limit/temporary-server/network/timeout/invalid/permanent/unknown)
- RetryConfig dataclass with exponential backoff + jitter
- Retry-After header parsing and honoring
- Rate-limit header capture for x-app-usage AND x-business-use-case
- Credential-safe structured logging (never logs tokens/secrets)
- Non-retryable classification for auth failures (401/403)
"""

import random
import time
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from datetime import timezone
from enum import Enum
from typing import Optional, Dict, Any, List, Callable, TypeVar, Tuple
import json

# Logger that never logs sensitive data
logger = logging.getLogger(__name__)


class ErrorClass(Enum):
    """Classification of API errors for retry decisions."""
    AUTH = "auth"              # 401, 403 - authentication/authorization failures
    RATE_LIMIT = "rate_limit"  # 429 - rate limited
    TEMPORARY_SERVER = "temporary_server"  # 503 - service unavailable
    NETWORK = "network"        # Connection errors, DNS failures
    TIMEOUT = "timeout"        # Request timeout
    INVALID = "invalid"        # 400, 422 - client errors (bad request, validation)
    PERMANENT = "permanent"    # 4xx client errors (permanent for this request)
    UNKNOWN = "unknown"        # Unclassifiable errors


@dataclass
class RateLimitInfo:
    """Rate limit information captured from API response headers."""
    app_usage_remaining: int = 100
    app_usage_limit: int = 100
    app_usage_reset: Optional[datetime] = None
    business_usage_remaining: int = 100
    business_usage_limit: int = 100
    business_usage_reset: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            'app_usage_remaining': self.app_usage_remaining,
            'app_usage_limit': self.app_usage_limit,
            'business_usage_remaining': self.business_usage_remaining,
            'business_usage_limit': self.business_usage_limit,
        }


@dataclass
class RetryConfig:
    """Configuration for retry behavior.

    Attributes:
        max_attempts: Maximum number of retry attempts (default 3)
        initial_delay: Initial delay in seconds (default 1.0)
        max_delay: Maximum delay in seconds (default 60.0)
        multiplier: Exponential base for delay calculation (default 2.0)
        jitter: Maximum random jitter to add to delay in seconds (default 0.5)
        retryable_codes: HTTP status codes that should trigger retry
    """
    max_attempts: int = 3
    initial_delay: float = 1.0
    max_delay: float = 60.0
    multiplier: float = 2.0
    jitter: float = 0.5
    retryable_codes: List[int] = field(default_factory=lambda: [429, 500, 502, 503, 504])


class ErrorClassifier:
    """Classifies API errors into categories for appropriate retry decisions."""

    @staticmethod
    def classify(status_code: Optional[int], error_message: Optional[str] = None) -> ErrorClass:
        """Classify an error by HTTP status code and message.

        Args:
            status_code: HTTP status code (None for network/connection errors)
            error_message: Optional error message for additional context

        Returns:
            ErrorClass classification
        """
        if status_code is None:
            return ErrorClass.NETWORK

        if status_code in (401, 403):
            return ErrorClass.AUTH

        if status_code == 429:
            return ErrorClass.RATE_LIMIT

        if status_code == 400:
            # Bad request - could be invalid parameter, invalid media, etc.
            # These are generally not retryable without modification
            return ErrorClass.INVALID

        if status_code == 422:
            # Unprocessable entity - validation error, not retryable
            return ErrorClass.INVALID

        if status_code in (404, 409, 410):
            # Not found, conflict, gone - permanent errors
            return ErrorClass.PERMANENT

        if status_code >= 500 and status_code < 600:
            if status_code == 503:
                return ErrorClass.TEMPORARY_SERVER
            return ErrorClass.TEMPORARY_SERVER

        if status_code >= 400:
            return ErrorClass.PERMANENT

        return ErrorClass.UNKNOWN

    @staticmethod
    def is_retryable(error_class: ErrorClass) -> bool:
        """Determine if an error class is retryable.

        Auth failures (401/403) are NEVER retryable as they indicate
        authorization problems that won't be fixed by retrying.

        Args:
            error_class: The classified error

        Returns:
            True if the error is potentially retryable
        """
        if error_class == ErrorClass.AUTH:
            return False
        if error_class == ErrorClass.INVALID:
            return False
        if error_class == ErrorClass.PERMANENT:
            return False
        if error_class == ErrorClass.UNKNOWN:
            return False
        # RATE_LIMIT, TEMPORARY_SERVER, NETWORK, TIMEOUT are retryable
        return True


def get_retry_delay(config: RetryConfig, attempt: int) -> float:
    """Calculate retry delay with exponential backoff and random jitter.

    Args:
        config: Retry configuration
        attempt: Current attempt number (1-indexed, already failed once)

    Returns:
        Delay in seconds
    """
    # Exponential backoff
    delay = config.initial_delay * (config.multiplier ** (attempt - 1))
    delay = min(delay, config.max_delay)

    # Add random jitter (0 to jitter range)
    if config.jitter > 0:
        delay += random.uniform(0, config.jitter)

    return delay


def parse_retry_after(header_value: Optional[str]) -> Optional[int]:
    """Parse Retry-After header value to seconds.

    Handles both:
    - Delta-seconds format: "120"
    - HTTP-date format: "Fri, 31 Dec 1999 23:59:59 GMT"

    Args:
        header_value: The Retry-After header value

    Returns:
        Delay in seconds, or None if unparseable
    """
    if not header_value:
        return None

    try:
        # Try delta-seconds format
        delta_seconds = int(header_value)
        return max(0, delta_seconds)
    except ValueError:
        pass

    try:
        # Try HTTP-date format
        # Parse RFC 7231 HTTP-date (e.g., "Fri, 31 Dec 1999 23:59:59 GMT")
        from email.utils import parsedate_to_datetime
        retry_date = parsedate_to_datetime(header_value)

        # Make timezone-aware if naive
        if retry_date.tzinfo is None:
            retry_date = retry_date.replace(tzinfo=timezone.utc)

        now = datetime.now(timezone.utc)
        delta = (retry_date - now).total_seconds()
        return max(0, int(delta))
    except (ValueError, TypeError):
        pass

    return None


def extract_rate_limit_headers(headers: Dict[str, str]) -> RateLimitInfo:
    """Extract rate limit information from response headers.

    Extracts both x-app-usage and x-business-use-case headers.
    These headers contain JSON with usage metrics.

    Args:
        headers: HTTP response headers dictionary

    Returns:
        RateLimitInfo with extracted values
    """
    info = RateLimitInfo()

    # Parse x-app-usage header (Facebook Graph API)
    if 'x-app-usage' in headers:
        try:
            usage = json.loads(headers['x-app-usage'])
            info.app_usage_remaining = usage.get('remaining', info.app_usage_remaining)
            info.app_usage_limit = usage.get('limit', info.app_usage_limit)
            # Reset time not typically provided, but could be calculated
            info.app_usage_reset = None
        except (json.JSONDecodeError, TypeError):
            pass

    # Parse x-business-use-case header (Instagram Graph API)
    if 'x-business-use-case' in headers:
        try:
            usage = json.loads(headers['x-business-use-case'])
            # x-business-use-case is an array of objects
            if isinstance(usage, list) and len(usage) > 0:
                # Take the first entry or sum them
                if isinstance(usage[0], dict):
                    info.business_usage_remaining = usage[0].get('remaining', info.business_usage_remaining)
                    info.business_usage_limit = usage[0].get('limit', info.business_usage_limit)
        except (json.JSONDecodeError, TypeError, IndexError):
            pass

    return info


def _safe_log(message: str, **kwargs) -> None:
    """Log a message safely, never including sensitive data.

    Filters out common sensitive parameter names like:
    - access_token
    - refresh_token
    - client_secret
    - password
    - secret

    Args:
        message: Log message
        **kwargs: Additional context (filtered for sensitive data)
    """
    sensitive_patterns = [
        r'.*token.*',
        r'.*secret.*',
        r'.*password.*',
        r'.*key.*',
        r'.*credential.*',
    ]

    def is_sensitive(key: str) -> bool:
        key_lower = key.lower()
        for pattern in sensitive_patterns:
            if re.match(pattern, key_lower):
                return True
        return False

    safe_kwargs = {
        k: v for k, v in kwargs.items()
        if not is_sensitive(k)
    }

    logger.debug(message, extra=safe_kwargs)


class SafeLogger:
    """A wrapper around Python's logging that ensures sensitive data is never logged.

    This class wraps a standard logger and filters out sensitive parameters
    from log messages and context, providing a safe logging interface.
    """

    SENSITIVE_PATTERNS = [
        r'.*token.*',
        r'.*secret.*',
        r'.*password.*',
        r'.*key.*',
        r'.*credential.*',
        r'access.?token',
        r'refresh.?token',
        r'api.?key',
        r'auth.?key',
    ]

    def __init__(self, logger_instance: logging.Logger):
        """Initialize the SafeLogger.

        Args:
            logger_instance: A standard Python logger instance to wrap
        """
        self._logger = logger_instance

    def _is_sensitive(self, key: str) -> bool:
        """Check if a key indicates sensitive data."""
        key_lower = key.lower()
        for pattern in self.SENSITIVE_PATTERNS:
            if re.search(pattern, key_lower, re.IGNORECASE):
                return True
        return False

    def _filter_context(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Filter sensitive data from context dictionary."""
        if not context:
            return {}
        return {
            k: v for k, v in context.items()
            if not self._is_sensitive(k)
        }

    def _truncate_value(self, value: Any, max_length: int = 100) -> str:
        """Safely convert value to string with length limiting."""
        str_val = str(value)
        if len(str_val) > max_length:
            return str_val[:max_length] + "..."
        return str_val

    def debug(self, message: str, **kwargs) -> None:
        """Log a debug message with safe filtering."""
        safe_kwargs = self._filter_context(kwargs)
        self._logger.debug(message, extra=safe_kwargs)

    def info(self, message: str, **kwargs) -> None:
        """Log an info message with safe filtering."""
        safe_kwargs = self._filter_context(kwargs)
        self._logger.info(message, extra=safe_kwargs)

    def warning(self, message: str, **kwargs) -> None:
        """Log a warning message with safe filtering."""
        safe_kwargs = self._filter_context(kwargs)
        self._logger.warning(message, extra=safe_kwargs)

    def error(self, message: str, **kwargs) -> None:
        """Log an error message with safe filtering."""
        safe_kwargs = self._filter_context(kwargs)
        self._logger.error(message, extra=safe_kwargs)

    def critical(self, message: str, **kwargs) -> None:
        """Log a critical message with safe filtering."""
        safe_kwargs = self._filter_context(kwargs)
        self._logger.critical(message, extra=safe_kwargs)

    def exception(self, message: str, **kwargs) -> None:
        """Log an exception with safe filtering."""
        safe_kwargs = self._filter_context(kwargs)
        self._logger.exception(message, extra=safe_kwargs)


F = TypeVar('F')


def retry_with_backoff(
    config: RetryConfig,
    error_classifier: Callable[[Optional[int], Optional[str]], ErrorClass] = None,
    headers_getter: Callable[[], Dict[str, str]] = None,
    should_retry_check: Callable[[ErrorClass], bool] = None,
) -> Callable[[F], F]:
    """Decorator for retrying functions with exponential backoff.

    For module-level function usage (httpx.get/httpx.post style).

    Args:
        config: Retry configuration
        error_classifier: Optional custom error classifier
        headers_getter: Optional callable to get headers after each attempt
        should_retry_check: Optional custom retryability check

    Returns:
        Decorated function with retry logic

    Example:
        config = RetryConfig(max_attempts=3)

        @retry_with_backoff(config)
        def make_request():
            response = httpx.get(url, params=params)
            return response
    """
    if error_classifier is None:
        error_classifier = ErrorClassifier.classify
    if should_retry_check is None:
        should_retry_check = ErrorClassifier.is_retryable

    def decorator(func: F) -> F:
        def wrapper(*args, **kwargs):
            last_error = None
            last_status = None
            rate_limit_info = RateLimitInfo()

            for attempt in range(1, config.max_attempts + 1):
                try:
                    result = func(*args, **kwargs)

                    # Extract rate limit headers if available
                    if headers_getter:
                        headers = headers_getter()
                        rate_limit_info = extract_rate_limit_headers(headers)

                    return result

                except Exception as e:
                    # Try to extract HTTP status code
                    status_code = getattr(e, 'status_code', None)
                    if status_code is None and hasattr(e, 'response'):
                        status_code = getattr(e.response, 'status_code', None)

                    last_status = status_code
                    last_error = e

                    error_class = error_classifier(status_code, str(e) if e else None)

                    if not should_retry_check(error_class):
                        _safe_log(
                            f"Non-retryable error: {error_class.value}",
                            attempt=attempt,
                            error_type=error_class.value
                        )
                        raise

                    if attempt < config.max_attempts:
                        # Get Retry-After delay if available
                        retry_after = None
                        if headers_getter:
                            headers = headers_getter()
                            retry_after = parse_retry_after(headers.get('Retry-After'))

                        delay = retry_after if retry_after else get_retry_delay(config, attempt)

                        _safe_log(
                            f"Retrying ({attempt}/{config.max_attempts}) after {delay}s",
                            error_class=error_class.value,
                            status_code=status_code
                        )

                        time.sleep(delay)
                        continue

            # Max attempts reached
            _safe_log(
                f"Max retry attempts reached",
                attempt=attempt,
                final_error=str(last_error)[:100],  # Truncate for safety
                error_class=error_class.value
            )
            raise last_error

        # Preserve function metadata
        wrapper.__name__ = func.__name__
        wrapper.__doc__ = func.__doc__
        wrapper.__module__ = func.__module__

        return wrapper  # type: ignore

    return decorator


def is_retryable_status_code(
    status_code: int,
    retryable_codes: Optional[List[int]] = None
) -> bool:
    """Check if an HTTP status code is retryable.

    Args:
        status_code: HTTP status code
        retryable_codes: Optional list of retryable codes (defaults to 429, 500, 502, 503, 504)

    Returns:
        True if the status code is retryable
    """
    if retryable_codes is None:
        retryable_codes = [429, 500, 502, 503, 504]

    return status_code in retryable_codes


def should_retry(
    status_code: Optional[int],
    error_message: Optional[str] = None,
    retryable_codes: Optional[List[int]] = None,
) -> Tuple[bool, ErrorClass]:
    """Determine if a request should be retried.

    Args:
        status_code: HTTP status code (None for network errors)
        error_message: Optional error message
        retryable_codes: List of HTTP status codes that should trigger retry

    Returns:
        Tuple of (should_retry, error_class)
    """
    error_class = ErrorClassifier.classify(status_code, error_message)
    is_retryable = ErrorClassifier.is_retryable(error_class)

    # For 429 and 5xx, check specific codes if provided
    if is_retryable and status_code is not None and retryable_codes is not None:
        is_retryable = status_code in retryable_codes

    return is_retryable, error_class