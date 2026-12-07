"""Platform detection for the Instagram AI Source Manager.

This module provides pattern-based platform identification from URLs,
extracting platform, confidence score, and identifiers (video ID, etc.).
"""

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from .models import Platform


@dataclass
class PlatformDetectionResult:
    """Result of platform detection."""
    platform: Platform
    confidence: float  # 0.0 to 1.0
    identifiers: dict  # Extracted identifiers (video_id, username, shortcode, etc.)


# Platform detection patterns
PLATFORM_PATTERNS = {
    Platform.YOUTUBE: [
        # Standard YouTube watch URL
        re.compile(r'(?:www\.)?youtube\.com/watch\?v=[a-zA-Z0-9_-]{11}', re.IGNORECASE),
        # YouTube short URL
        re.compile(r'(?:www\.)?youtu\.be/[a-zA-Z0-9_-]{11}', re.IGNORECASE),
        # YouTube Shorts
        re.compile(r'(?:www\.)?youtube\.com/shorts/[a-zA-Z0-9_-]{11}', re.IGNORECASE),
        # YouTube Live
        re.compile(r'(?:www\.)?youtube\.com/live/[a-zA-Z0-9_-]{11}', re.IGNORECASE),
        # YouTube embed
        re.compile(r'(?:www\.)?youtube\.com/embed/[a-zA-Z0-9_-]{11}', re.IGNORECASE),
    ],
    Platform.INSTAGRAM: [
        # Instagram Reel
        re.compile(r'(?:www\.)?instagram\.com/reel/[a-zA-Z0-9_-]+', re.IGNORECASE),
        # Instagram Post
        re.compile(r'(?:www\.)?instagram\.com/p/[a-zA-Z0-9_-]+', re.IGNORECASE),
        # Instagram TV/Reels
        re.compile(r'(?:www\.)?instagram\.com/tv/[a-zA-Z0-9_-]+', re.IGNORECASE),
        # Instagram Stories
        re.compile(r'(?:www\.)?instagram\.com/stories/[^/]+/[0-9]+', re.IGNORECASE),
    ],
    Platform.TIKTOK: [
        # TikTok @ style
        re.compile(r'(?:www\.)?tiktok\.com/@[^/]+/video/[0-9]+', re.IGNORECASE),
        # TikTok VM short URL
        re.compile(r'vm\.tiktok\.com/[Zyza-zA-Z0-9]+', re.IGNORECASE),
        # TikTok VT short URL
        re.compile(r'vt\.tiktok\.com/[Zyza-zA-Z0-9]+', re.IGNORECASE),
        # TikTok t/ style
        re.compile(r'(?:www\.)?tiktok\.com/t/[^/]+', re.IGNORECASE),
    ],
}


def extract_identifiers(url: str, platform: Platform) -> dict:
    """Extract platform-specific identifiers from a URL.

    Args:
        url: The normalized URL.
        platform: The detected platform.

    Returns:
        Dictionary of extracted identifiers.
    """
    identifiers = {}
    parsed = urlparse(url)

    if platform == Platform.YOUTUBE:
        # Extract video ID
        match = re.search(r'[?&]v=([a-zA-Z0-9_-]{11})', url)
        if match:
            identifiers['video_id'] = match.group(1)

        # Check for Shorts
        if '/shorts/' in parsed.path:
            match = re.search(r'/shorts/([a-zA-Z0-9_-]{11})', url)
            if match:
                identifiers['video_id'] = match.group(1)
                identifiers['is_short'] = True

        # Check for playlist
        match = re.search(r'[?&]list=([^&]+)', url)
        if match:
            identifiers['playlist_id'] = match.group(1)

        # Check for channel
        match = re.search(r'(?:youtube\.com)/(?:c|channel|user)/([^/?]+)', url)
        if match:
            identifiers['channel'] = match.group(1)

    elif platform == Platform.INSTAGRAM:
        # Extract shortcode for reels/posts
        match = re.search(r'/reel/([a-zA-Z0-9_-]+)', url)
        if match:
            identifiers['shortcode'] = match.group(1)

        match = re.search(r'/p/([a-zA-Z0-9_-]+)', url)
        if match:
            identifiers['shortcode'] = match.group(1)

        match = re.search(r'/tv/([a-zA-Z0-9_-]+)', url)
        if match:
            identifiers['shortcode'] = match.group(1)

        # Extract username from profile URL
        match = re.search(r'instagram\.com/([^/]+)(?:/|$)', url)
        if match and match.group(1) not in ('stories', 'reel', 'p', 'tv', 'explore', 'tagged', 'saved'):
            identifiers['username'] = match.group(1)

        # Extract user from stories URL
        match = re.search(r'/stories/([^/]+)/', url)
        if match:
            identifiers['user'] = match.group(1)

    elif platform == Platform.TIKTOK:
        # Extract video ID
        match = re.search(r'/video/([0-9]+)', url)
        if match:
            identifiers['video_id'] = match.group(1)

        # Extract username
        match = re.search(r'@([^/]+)', url)
        if match:
            identifiers['username'] = match.group(1)

    elif platform == Platform.DIRECT:
        # Extract filename
        path = parsed.path
        identifiers['filename'] = path.split('/')[-1]

        # Extract extension
        if '.' in identifiers['filename']:
            identifiers['extension'] = identifiers['filename'].rsplit('.', 1)[-1].lower()

    return identifiers


def detect_platform(url: str) -> PlatformDetectionResult:
    """Detect the platform from a URL.

    Args:
        url: The normalized URL.

    Returns:
        PlatformDetectionResult with platform, confidence, and identifiers.
    """
    if not url:
        return PlatformDetectionResult(
            platform=Platform.UNKNOWN,
            confidence=0.0,
            identifiers={}
        )

    parsed = urlparse(url)
    hostname = parsed.netloc.lower()

    # Check for direct video files first (high confidence)
    video_extensions = ['.mp4', '.mov', '.webm', '.mkv', '.m4v', '.avi', '.flv']
    for ext in video_extensions:
        if url.lower().endswith(ext):
            return PlatformDetectionResult(
                platform=Platform.DIRECT,
                confidence=0.95,
                identifiers=extract_identifiers(url, Platform.DIRECT)
            )

    # Check platform patterns (in order of expected popularity)
    for platform in [Platform.YOUTUBE, Platform.INSTAGRAM, Platform.TIKTOK]:
        if platform in PLATFORM_PATTERNS:
            for pattern in PLATFORM_PATTERNS[platform]:
                if pattern.search(url):
                    return PlatformDetectionResult(
                        platform=platform,
                        confidence=0.9,
                        identifiers=extract_identifiers(url, platform)
                    )

    # Check for specific domains (lower confidence)
    if 'youtube.com' in hostname or 'youtu.be' in hostname:
        return PlatformDetectionResult(
            platform=Platform.YOUTUBE,
            confidence=0.6,
            identifiers=extract_identifiers(url, Platform.YOUTUBE)
        )

    if 'instagram.com' in hostname:
        return PlatformDetectionResult(
            platform=Platform.INSTAGRAM,
            confidence=0.6,
            identifiers=extract_identifiers(url, Platform.INSTAGRAM)
        )

    if 'tiktok.com' in hostname or 'vm.tiktok.com' in hostname or 'vt.tiktok.com' in hostname:
        return PlatformDetectionResult(
            platform=Platform.TIKTOK,
            confidence=0.6,
            identifiers=extract_identifiers(url, Platform.TIKTOK)
        )

    # Check for embed URLs
    if '/embed/' in url:
        # Common embed patterns
        if 'youtube.com' in hostname:
            return PlatformDetectionResult(
                platform=Platform.YOUTUBE,
                confidence=0.7,
                identifiers={'embed': True}
            )

    return PlatformDetectionResult(
        platform=Platform.UNKNOWN,
        confidence=0.0,
        identifiers={}
    )


def detect_platform_confidence(url: str, validation_error: bool = False) -> float:
    """Calculate the confidence score for platform detection.

    Args:
        url: The URL to analyze.
        validation_error: Whether the URL failed validation.

    Returns:
        Confidence score (0.0 to 1.0).
    """
    if validation_error:
        return 0.0

    result = detect_platform(url)

    if result.platform == Platform.UNKNOWN:
        return 0.0

    # Boost confidence if URL has validation error
    base_confidence = result.confidence

    # Check if URL matches multiple patterns (higher confidence)
    pattern_count = 0
    for platform, patterns in PLATFORM_PATTERNS.items():
        for pattern in patterns:
            if pattern.search(url):
                pattern_count += 1

    if pattern_count > 1:
        base_confidence = min(1.0, base_confidence + 0.1)

    return base_confidence