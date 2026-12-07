"""URL validation and normalization for the Instagram AI Source Manager.

This module provides RFC 3986 validation and normalization of video URLs,
stripping tracking parameters and validating scheme and format.
"""

from dataclasses import dataclass
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse
from typing import Optional, List, Set
import re
import socket
import httpx

from .config import DownloadConfig
from .models import Platform


@dataclass
class ValidationResult:
    """Result of URL validation."""
    valid: bool
    normalized_url: Optional[str] = None
    error: Optional[str] = None
    redirect_chain: List[str] = None

    def __post_init__(self):
        if self.redirect_chain is None:
            self.redirect_chain = []


# Schemes that are allowed
ALLOWED_SCHEMES: Set[str] = {'https'}

# Schemes that are explicitly blocked
BLOCKED_SCHEMES: Set[str] = {'file', 'ftp', 'javascript', 'data', 'vbscript'}

# Tracking parameters to strip from URLs
TRACKING_PARAMS: Set[str] = {
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
    'fbclid', 'igshid', 'si', 'feature', 'ref', 'mc_eid', 'mc_cid',
    'mpxid', 'ref_platform', 'ref_app',
}


def normalize_url(url: str) -> str:
    """Normalize a URL by stripping tracking parameters.

    Args:
        url: The URL to normalize.

    Returns:
        Normalized URL with tracking parameters removed.
    """
    parsed = urlparse(url)

    if parsed.scheme.lower() == 'https' and parsed.netloc:
        # Strip tracking parameters from query string
        params = parse_qs(parsed.query, keep_blank_values=True)
        cleaned_params = {
            k: v for k, v in params.items()
            if k.lower() not in TRACKING_PARAMS
        }

        # Rebuild query string
        if cleaned_params:
            # Flatten single-value lists and encode
            encoded_params = []
            for key, values in cleaned_params.items():
                for val in (values if isinstance(values, list) else [values]):
                    encoded_params.append((key, val))
            query = urlencode(encoded_params)
        else:
            query = ''

        # Rebuild URL
        normalized = urlunparse((
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            query,
            parsed.fragment
        ))
        return normalized

    return url


def validate_scheme(url: str) -> tuple[bool, Optional[str]]:
    """Validate the URL scheme.

    Args:
        url: The URL to validate.

    Returns:
        Tuple of (is_valid, error_message).
    """
    try:
        parsed = urlparse(url)
    except Exception as e:
        return False, f"Invalid URL format: {e}"

    scheme = parsed.scheme.lower()

    if scheme in BLOCKED_SCHEMES:
        return False, f"Blocked scheme: {scheme}"

    if scheme not in ALLOWED_SCHEMES:
        return False, f"Scheme must be https, got: {scheme}"

    return True, None


def validate_domain(url: str) -> tuple[bool, Optional[str]]:
    """Validate the URL domain (not private IP).

    Args:
        url: The URL to validate.

    Returns:
        Tuple of (is_valid, error_message).
    """
    parsed = urlparse(url)

    if not parsed.netloc:
        return False, "Empty or invalid domain"

    # Check for common patterns
    hostname = parsed.netloc.split(':')[0]  # Remove port

    # Check for localhost variations
    if hostname.lower() in ('localhost', '127.0.0.1', '0.0.0.0'):
        return False, f"Localhost URL not allowed: {hostname}"

    # Check for private IP range patterns in hostname
    private_patterns = [
        r'^10\.',           # 10.0.0.0/8
        r'^172\.(1[6-9]|2[0-9]|3[01])\.',  # 172.16.0.0/12
        r'^192\.168\.',     # 192.168.0.0/16
        r'^127\.',          # 127.0.0.0/8 (loopback)
        r'^169\.254\.',     # Link-local
        r'^\[::',           # IPv6 loopback
        r'^localhost',      # hostname-based localhost
        r'^metadata\.googleinternal\.com',  # Internal
    ]

    for pattern in private_patterns:
        if re.match(pattern, hostname, re.IGNORECASE):
            return False, f"Private/internal host not allowed: {hostname}"

    return True, None


def validate_url(url: str, config: Optional[DownloadConfig] = None, timeout: int = 10) -> ValidationResult:
    """Validate a URL for use in the source manager.

    Args:
        url: The URL to validate.
        config: Download configuration (unused, for future allowlist/blocklist).
        timeout: Timeout in seconds for HEAD request.

    Returns:
        ValidationResult with validation status.
    """
    # Step 1: Normalize URL
    normalized = normalize_url(url)

    # Step 2: Validate scheme
    valid, error = validate_scheme(normalized)
    if not valid:
        return ValidationResult(
            valid=False,
            normalized_url=normalized,
            error=error
        )

    # Step 3: Validate domain (not private IP)
    valid, error = validate_domain(normalized)
    if not valid:
        return ValidationResult(
            valid=False,
            normalized_url=normalized,
            error=error
        )

    # Step 4: HEAD request to verify reachability
    try:
        with httpx.Client(
            timeout=httpx.Timeout(connect=timeout, read=timeout),
            follow_redirects=True,
            headers={'User-Agent': 'InstagramAI-SourceManager/1.0'}
        ) as client:
            response = client.head(normalized, allow_redirects=False)

            # Track redirects
            if response.status_code in (301, 302, 303, 307, 308):
                redirect_chain = []
                current_url = normalized
                total_redirects = 0
                max_redirects = 5

                while total_redirects < max_redirects:
                    total_redirects += 1
                    location = response.headers.get('location')
                    if not location:
                        break

                    # Resolve relative redirect
                    redirect_url = httpx.URL(current_url).join(location)
                    redirect_chain.append(str(redirect_url))

                    # Validate redirect target
                    valid, err = validate_domain(str(redirect_url))
                    if not valid:
                        return ValidationResult(
                            valid=False,
                            normalized_url=current_url,
                            error=f"Redirect target validation failed: {err}",
                            redirect_chain=redirect_chain
                        )

                    # Check scheme of redirect
                    valid, err = validate_scheme(str(redirect_url))
                    if not valid:
                        return ValidationResult(
                            valid=False,
                            normalized_url=current_url,
                            error=f"Redirect scheme validation failed: {err}",
                            redirect_chain=redirect_chain
                        )

                    current_url = str(redirect_url)
                    response = client.head(redirect_url, allow_redirects=False)

                    if response.status_code not in (301, 302, 303, 307, 308):
                        break

                if total_redirects >= max_redirects:
                    return ValidationResult(
                        valid=False,
                        normalized_url=normalized,
                        error="Too many redirects",
                        redirect_chain=redirect_chain
                    )

                return ValidationResult(
                    valid=True,
                    normalized_url=current_url,
                    redirect_chain=redirect_chain
                )

            # GET status codes that indicate the resource exists
            if response.status_code == 200:
                return ValidationResult(
                    valid=True,
                    normalized_url=normalized
                )
            elif response.status_code == 403:
                # Forbidden but URL is valid
                return ValidationResult(
                    valid=True,
                    normalized_url=normalized
                )
            elif response.status_code in (404, 410):
                return ValidationResult(
                    valid=False,
                    normalized_url=normalized,
                    error=f"Resource not found: HTTP {response.status_code}"
                )
            elif response.status_code in (401, 405):
                # Auth required or method not allowed
                return ValidationResult(
                    valid=True,  # URL is valid, just needs auth
                    normalized_url=normalized
                )

            elif response.status_code >= 400:
                return ValidationResult(
                    valid=False,
                    normalized_url=normalized,
                    error=f"HTTP error: {response.status_code}"
                )

    except httpx.TimeoutException:
        return ValidationResult(
            valid=False,
            normalized_url=normalized,
            error="Request timed out"
        )
    except httpx.ConnectError as e:
        return ValidationResult(
            valid=False,
            normalized_url=normalized,
            error=f"Connection failed: {e}"
        )
    except httpx.RequestError as e:
        return ValidationResult(
            valid=False,
            normalized_url=normalized,
            error=f"Request error: {e}"
        )
    except Exception as e:
        return ValidationResult(
            valid=False,
            normalized_url=normalized,
            error=f"Unexpected error: {e}"
        )


def detect_platform(url: str) -> tuple[Platform, dict]:
    """Detect the platform from a URL.

    Args:
        url: The normalized URL.

    Returns:
        Tuple of (Platform, extracted_identifiers_dict).
    """
    parsed = urlparse(url)
    hostname = parsed.netloc.lower()
    path = parsed.path.lower()

    identifiers = {}

    # YouTube patterns
    if 'youtube.com' in hostname or 'youtu.be' in hostname:
        if '/watch?v=' in url or 'youtube.com' in hostname:
            # Extract video ID
            match = re.search(r'[?&]v=([a-zA-Z0-9_-]{11})', url)
            if match:
                identifiers['video_id'] = match.group(1)
        elif 'youtu.be/' in hostname:
            match = re.search(r'youtu\.be/([a-zA-Z0-9_-]{11})', url)
            if match:
                identifiers['video_id'] = match.group(1)
        elif '/shorts/' in path:
            match = re.search(r'/shorts/([a-zA-Z0-9_-]{11})', url)
            if match:
                identifiers['video_id'] = match.group(1)
        elif '/live/' in path:
            match = re.search(r'/live/([a-zA-Z0-9_-]{11})', url)
            if match:
                identifiers['video_id'] = match.group(1)
        return Platform.YOUTUBE, identifiers

    # TikTok patterns
    if 'tiktok.com' in hostname or 'vm.tiktok.com' in hostname or 'vt.tiktok.com' in hostname:
        # Extract video ID from URL
        match = re.search(r'/video/([0-9]+)', url)
        if match:
            identifiers['video_id'] = match.group(1)
        match = re.search(r'/@([^/]+)', hostname)
        if match:
            identifiers['username'] = match.group(1)
        return Platform.TIKTOK, identifiers

    # Instagram patterns
    if 'instagram.com' in hostname:
        # Reel
        match = re.search(r'/reel/([a-zA-Z0-9_-]+)', url)
        if match:
            identifiers['shortcode'] = match.group(1)
            return Platform.INSTAGRAM, identifiers

        # Post
        match = re.search(r'/p/([a-zA-Z0-9_-]+)', url)
        if match:
            identifiers['shortcode'] = match.group(1)
            return Platform.INSTAGRAM, identifiers

        # TV/Reels
        match = re.search(r'/tv/([a-zA-Z0-9_-]+)', url)
        if match:
            identifiers['shortcode'] = match.group(1)
            return Platform.INSTAGRAM, identifiers

        # Stories
        match = re.search(r'/stories/([^/]+)/([0-9]+)', url)
        if match:
            identifiers['user'] = match.group(1)
            identifiers['story_id'] = match.group(2)
            return Platform.INSTAGRAM, identifiers

        return Platform.INSTAGRAM, identifiers

    # Direct video file
    video_extensions = ['.mp4', '.mov', '.webm', '.mkv', '.m4v', '.avi', '.flv']
    for ext in video_extensions:
        if url.lower().endswith(ext):
            return Platform.DIRECT, {'filename': parsed.path.split('/')[-1]}

    return Platform.UNKNOWN, identifiers