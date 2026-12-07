"""Technical accessibility checker for the Instagram AI Source Manager.

This module checks if a video source is technically accessible via HTTP,
without making rights assumptions.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Dict, Any
import re

try:
    import httpx
    HTTPX_AVAILABLE = True
except ImportError:
    HTTPX_AVAILABLE = False

from .models import Platform, TechnicalAccessibility
from .config import DownloadConfig


@dataclass
class AccessibilityResult:
    """Result of an accessibility check."""
    is_accessible: TechnicalAccessibility
    details: Dict[str, Any]
    checked_at: datetime


def check_http_accessibility(url: str, config: DownloadConfig, timeout: int = 10) -> AccessibilityResult:
    """Check if a URL is accessible via HTTP.

    Args:
        url: The URL to check.
        config: Download configuration.
        timeout: Timeout in seconds.

    Returns:
        AccessibilityResult with status and details.
    """
    details = {
        'url': url,
        'http_status': None,
        'content_type': None,
        'content_length': None,
        'headers': {},
    }

    if not HTTPX_AVAILABLE:
        return AccessibilityResult(
            is_accessible=TechnicalAccessibility.ERROR,
            details={'error': 'httpx not available', 'url': url},
            checked_at=datetime.now()
        )

    try:
        with httpx.Client(
            timeout=httpx.Timeout(
                connect=config.connect_timeout_seconds,
                read=config.read_timeout_seconds
            ),
            follow_redirects=True,
            headers={'User-Agent': config.user_agent},
            verify=True  # Always verify SSL
        ) as client:
            response = client.head(url, allow_redirects=False)

            details['http_status'] = response.status_code
            details['headers'] = dict(response.headers)

            # Check content type
            content_type = response.headers.get('content-type', '')
            details['content_type'] = content_type

            # Check if it's a video content type
            is_video = any(
                ct in content_type.lower()
                for ct in ['video/', 'application/mp4', 'application/octet-stream']
            )

            # Status code analysis
            if response.status_code == 200:
                if is_video or 'video/' in content_type.lower():
                    details['content_length'] = response.headers.get('content-length')
                    return AccessibilityResult(
                        is_accessible=TechnicalAccessibility.ACCESSIBLE,
                        details=details,
                        checked_at=datetime.now()
                    )
                else:
                    # 200 but not a video - could be a page
                    return AccessibilityResult(
                        is_accessible=TechnicalAccessibility.BLOCKED,
                        details={**details, 'error': 'URL does not point to video content'},
                        checked_at=datetime.now()
                    )

            elif response.status_code == 403:
                # Forbidden - could be age gate or other restriction
                return AccessibilityResult(
                    is_accessible=TechnicalAccessibility.BLOCKED,
                    details={**details, 'error': 'Access forbidden (403)'},
                    checked_at=datetime.now()
                )

            elif response.status_code == 401:
                # Unauthorized / Auth required
                return AccessibilityResult(
                    is_accessible=TechnicalAccessibility.AUTH_REQUIRED,
                    details={**details, 'error': 'Authentication required (401)'},
                    checked_at=datetime.now()
                )

            elif response.status_code in (403, 404, 410):
                if response.status_code == 404:
                    return AccessibilityResult(
                        is_accessible=TechnicalAccessibility.NOT_FOUND,
                        details={**details, 'error': 'Resource not found (404)'},
                        checked_at=datetime.now()
                    )
                elif response.status_code == 410:
                    return AccessibilityResult(
                        is_accessible=TechnicalAccessibility.NOT_FOUND,
                        details={**details, 'error': 'Resource gone (410)'},
                        checked_at=datetime.now()
                    )
                else:
                    return AccessibilityResult(
                        is_accessible=TechnicalAccessibility.BLOCKED,
                        details={**details, 'error': f'Status {response.status_code}'},
                        checked_at=datetime.now()
                    )

            elif response.status_code in (429, 503, 502, 503, 504):
                # Rate limited or server error
                return AccessibilityResult(
                    is_accessible=TechnicalAccessibility.BLOCKED,
                    details={**details, 'error': f'Temporary error ({response.status_code})'},
                    checked_at=datetime.now()
                )

            else:
                details['error'] = f'Unexpected status code: {response.status_code}'
                return AccessibilityResult(
                    is_accessible=TechnicalAccessibility.ERROR,
                    details=details,
                    checked_at=datetime.now()
                )

    except httpx.TimeoutException:
        return AccessibilityResult(
            is_accessible=TechnicalAccessibility.ERROR,
            details={'error': 'Request timed out', 'url': url},
            checked_at=datetime.now()
        )
    except httpx.ConnectError as e:
        return AccessibilityResult(
            is_accessible=TechnicalAccessibility.ERROR,
            details={'error': f'Connection failed: {e}', 'url': url},
            checked_at=datetime.now()
        )
    except Exception as e:
        return AccessibilityResult(
            is_accessible=TechnicalAccessibility.ERROR,
            details={'error': f'Unexpected error: {e}', 'url': url},
            checked_at=datetime.now()
        )


def check_platform_accessibility(platform: Platform, url: str, config: DownloadConfig) -> AccessibilityResult:
    """Check accessibility for a specific platform.

    Args:
        platform: The detected platform.
        url: The normalized URL.
        config: Download configuration.

    Returns:
        AccessibilityResult with status and details.
    """
    if platform == Platform.DIRECT:
        # For direct URLs, just check HTTP accessibility
        return check_http_accessibility(url, config)

    elif platform == Platform.YOUTUBE:
        return _check_youtube_accessibility(url, config)

    elif platform == Platform.INSTAGRAM:
        return _check_instagram_accessibility(url, config)

    elif platform == Platform.TIKTOK:
        return _check_tiktok_accessibility(url, config)

    else:
        return AccessibilityResult(
            is_accessible=TechnicalAccessibility.UNKNOWN,
            details={'error': f'Unknown platform: {platform}'},
            checked_at=datetime.now()
        )


def _check_youtube_accessibility(url: str, config: DownloadConfig) -> AccessibilityResult:
    """Check YouTube video accessibility.

    YouTube allows checking video availability via HTTP HEAD.
    yt-dlp is only used for metadata, not enabled by default.

    Args:
        url: The YouTube URL.
        config: Download configuration.

    Returns:
        AccessibilityResult with status.
    """
    # First check basic HTTP accessibility
    result = check_http_accessibility(url, config)

    if result.is_accessible == TechnicalAccessibility.ACCESSIBLE:
        # Additional YouTube-specific checks
        details = result.details

        # Check if video is embeddedPlayable
        if 'youtube.com/embed/' in url:
            details['format'] = 'embed'

        # Check video ID validity (11 characters)
        match = re.search(r'[?&]v=([a-zA-Z0-9_-]{11})', url)
        if match:
            details['video_id'] = match.group(1)

        # Check for age-restricted content
        content_type = details.get('content_type', '')
        if 'age-gated' in content_type.lower() or 'restricted' in content_type.lower():
            details['age_gated'] = True
            result = AccessibilityResult(
                is_accessible=TechnicalAccessibility.AUTH_REQUIRED,
                details=details,
                checked_at=datetime.now()
            )

    return result


def _check_instagram_accessibility(url: str, config: DownloadConfig) -> AccessibilityResult:
    """Check Instagram content accessibility.

    Instagram public content can be checked via HTTP, but no authentication
    is performed through API calls.

    Args:
        url: The Instagram URL.
        config: Download configuration.

    Returns:
        AccessibilityResult with status.
    """
    result = check_http_accessibility(url, config)
    details = result.details

    if result.is_accessible == TechnicalAccessibility.ACCESSIBLE:
        # Extract shortcode for reference
        match = re.search(r'/(?:reel|p|tv)/([a-zA-Z0-9_-]+)', url)
        if match:
            details['shortcode'] = match.group(1)

        # Check if the response looks like an Instagram page
        server = details.get('headers', {}).get('server', '')
        if 'instagram' in server.lower() or result.details.get('http_status') == 200:
            # Instagram returns 200 for posts/reels, but they may be private
            # This is just technical accessibility, not ownership
            details['platform'] = 'instagram'

    elif result.is_accessible == TechnicalAccessibility.BLOCKED:
        # Instagram may block certain content
        error = result.details.get('error', '')
        if '403' in error or 'blocked' in error.lower():
            # Could be private content or rate limited
            pass

    return result


def _check_tiktok_accessibility(url: str, config: DownloadConfig) -> AccessibilityResult:
    """Check TikTok video accessibility.

    TikTok public content can be checked via HTTP HEAD.

    Args:
        url: The TikTok URL.
        config: Download configuration.

    Returns:
        AccessibilityResult with status.
    """
    result = check_http_accessibility(url, config)
    details = result.details

    if result.is_accessible == TechnicalAccessibility.ACCESSIBLE:
        # Extract username and video ID
        match = re.search(r'@([^/]+)/video/([0-9]+)', url)
        if match:
            details['username'] = match.group(1)
            details['video_id'] = match.group(2)

        match = re.search(r'/video/([0-9]+)', url)
        if match:
            details['video_id'] = match.group(2)

    return result


def check_accessibility(url: str, platform: Platform, config: DownloadConfig) -> AccessibilityResult:
    """Check technical accessibility of a video URL.

    This is TECHNICAL accessibility only - no rights assumptions are made.
    A video being accessible does NOT mean it can be downloaded, edited,
    or published.

    Args:
        url: The normalized URL.
        platform: The detected platform.
        config: Download configuration.

    Returns:
        AccessibilityResult with status and details.
    """
    return check_platform_accessibility(platform, url, config)