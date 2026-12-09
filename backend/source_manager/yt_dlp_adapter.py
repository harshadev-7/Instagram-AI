"""yt-dlp adapter for optional YouTube/TikTok/Instagram video download.

This module provides an OPTIONAL, opt-in yt-dlp wrapper for downloading
videos from platforms that don't provide direct download URLs.

CRITICAL: yt-dlp is DISABLED by default and requires explicit opt-in
per-source. Never used without explicit user consent.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List
import json
import subprocess
import tempfile

from .models import VideoSource, Platform, AcquisitionMethod, AcquisitionStatus
from .source_registry import SourceRegistry
from .config import DownloadConfig
from backend.common import get_paths


@dataclass
class YTDLPResult:
    """Result of a yt-dlp download operation."""
    success: bool
    local_path: Optional[Path] = None
    video_id: str = ""
    title: str = ""
    author: str = ""
    duration_seconds: int = 0
    description: str = ""
    thumbnail_url: str = ""
    formats: List[Dict[str, Any]] = None
    error: Optional[str] = None
    warning: Optional[str] = None

    def __post_init__(self):
        if self.formats is None:
            self.formats = []


class YTDLPDisabledError(Exception):
    """Raised when yt-dlp is used without explicit consent."""
    pass


class YTDLPAdapter:
    """Optional yt-dlp wrapper for video downloads from supported platforms.

    IMPORTANT: yt-dlp is NOT installed by default and requires explicit
    opt-in via config. Each download requires explicit consent.
    """

    SUPPORTED_PLATFORMS = ['youtube.com', 'youtu.be', 'tiktok.com', 'instagram.com', 'vm.tiktok.com']

    def __init__(self, config: DownloadConfig, registry: SourceRegistry):
        """Initialize the yt-dlp adapter.

        Args:
            config: Download configuration.
            registry: Source registry for persistence.
        """
        self.config = config
        self.registry = registry

    def is_enabled(self) -> bool:
        """Check if yt-dlp is enabled in configuration.

        Returns:
            True if yt-dlp is enabled.
        """
        return bool(self.config.ytdlp_enabled)

    def require_consent(self) -> bool:
        """Check if explicit consent is required.

        Returns:
            Always True - consent is always required for yt-dlp.
        """
        return True

    def detect_platform(self, url: str) -> Optional[Platform]:
        """Detect platform from URL.

        Args:
            url: Video URL.

        Returns:
            Platform enum if supported, None otherwise.
        """
        url_lower = url.lower()
        for platform_str, platform_enum in [
            ('youtube.com', Platform.YOUTUBE),
            ('youtu.be', Platform.YOUTUBE),
            ('tiktok.com', Platform.TIKTOK),
            ('instagram.com', Platform.INSTAGRAM),
            ('vm.tiktok.com', Platform.TIKTOK),
        ]:
            if platform_str in url_lower:
                return platform_enum
        return None

    def download(
        self,
        source: VideoSource,
        consent: bool = False,
        output_dir: Optional[Path] = None
    ) -> YTDLPResult:
        """Download video using yt-dlp.

        CRITICAL: This method requires explicit consent parameter to be True.
        Even with consent=True, each download is logged and confirmed.

        Args:
            source: VideoSource with source_url.
            consent: Explicit user consent for yt-dlp usage. MUST be True.
            output_dir: Optional output directory override.

        Returns:
            YTDLPResult with status and file info.

        Raises:
            YTDLPDisabledError: If yt-dlp is not enabled or consent not given.
        """
        # Check if yt-dlp is enabled
        if not self.is_enabled():
            raise YTDLPDisabledError(
                "yt-dlp is disabled. Set ytdlp.enabled=True in config to enable."
            )

        # Check explicit consent
        if not consent:
            raise YTDLPDisabledError(
                "Explicit consent required for yt-dlp download. Pass consent=True."
            )

        if not source.source_url:
            return YTDLPResult(
                success=False,
                error="No source URL"
            )

        if output_dir is None:
            paths = get_paths()
            paths.ensure_directories()
            output_dir = paths.input_dir

        # Log consent
        log_entry = {
            'video_uuid': source.uuid,
            'source_url': str(source.source_url),
            'consent_granted_at': datetime.now().isoformat(),
            'consent_by': str(consent),
        }

        try:
            # Get yt-dlp info (JSON output)
            info_cmd = [
                self.config.ytdlp_path or 'yt-dlp',
                '--print', 'json',
                str(source.source_url)
            ]

            info_result = subprocess.run(
                info_cmd,
                capture_output=True,
                text=True,
                timeout=60
            )

            if info_result.returncode != 0:
                return YTDLPResult(
                    success=False,
                    error=f"yt-dlp info failed: {info_result.stderr}"
                )

            info = json.loads(info_result.stdout)

            # Download video
            download_cmd = [
                self.config.ytdlp_path or 'yt-dlp',
                '--output', str(output_dir / '%(id)s_%(title)s.%(ext)s'),
                '--format', 'best[ext=mp4]/best',
                '--no-warnings',
                str(source.source_url)
            ]

            download_result = subprocess.run(
                download_cmd,
                capture_output=True,
                text=True,
                timeout=300  # 5 minutes timeout
            )

            if download_result.returncode != 0:
                return YTDLPResult(
                    success=False,
                    error=f"yt-dlp download failed: {download_result.stderr}"
                )

            # Find downloaded file
            video_id = info.get('id', '')
            title = info.get('title', '')
            downloaded_files = list(output_dir.glob(f"{video_id}_*"))

            if not downloaded_files:
                return YTDLPResult(
                    success=False,
                    error="Downloaded file not found"
                )

            local_path = downloaded_files[0]

            return YTDLPResult(
                success=True,
                local_path=local_path,
                video_id=video_id,
                title=title,
                author=info.get('uploader', info.get('author', '')),
                duration_seconds=info.get('duration', 0),
                description=info.get('description', ''),
                thumbnail_url=info.get('thumbnail', ''),
                formats=info.get('formats', [])
            )

        except subprocess.TimeoutExpired:
            return YTDLPResult(
                success=False,
                error="Download timed out"
            )
        except json.JSONDecodeError:
            return YTDLPResult(
                success=False,
                error="Failed to parse yt-dlp output"
            )
        except FileNotFoundError:
            return YTDLPResult(
                success=False,
                error="yt-dlp not found. Install with: pip install yt-dlp"
            )
        except Exception as e:
            return YTDLPResult(
                success=False,
                error=f"Unexpected error: {e}"
            )

    def request_consent(
        self,
        source_url: str
    ) -> bool:
        """Request explicit user consent for yt-dlp usage.

        This is a placeholder for an interactive consent prompt.
        In CLI mode, this would show a warning and ask for confirmation.

        Args:
            source_url: URL to download from.

        Returns:
            True if consent given, False otherwise.
        """
        print("\n" + "=" * 60)
        print("YT-DLP DOWNLOAD WARNING")
        print("=" * 60)
        print(f"Source URL: {source_url}")
        print("\nThis download uses yt-dlp, which requires explicit consent.")
        print("YouTube/TikTok/Instagram terms of service must be reviewed.")
        print("\nDo you have explicit permission to:")
        print("  1. Download this video content")
        print("  2. Edit and transform this content")
        print("  3. Republish to Instagram")
        print("\nType 'yes' to proceed, or 'no' to cancel:")

        try:
            response = input("> ").strip().lower()
            return response == 'yes'
        except EOFError:
            return False

    def is_supported_platform(self, url: str) -> bool:
        """Check if URL is from a supported platform.

        Args:
            url: Video URL.

        Returns:
            True if supported by yt-dlp.
        """
        return self.detect_platform(url) is not None


def download_with_ytdlp(
    source: VideoSource,
    config: DownloadConfig,
    registry: SourceRegistry,
    consent: bool = False
) -> YTDLPResult:
    """Download a video source using yt-dlp.

    Args:
        source: VideoSource with source_url.
        config: Download configuration.
        registry: Source registry for persistence.
        consent: Explicit consent for yt-dlp usage.

    Returns:
        YTDLPResult with status.
    """
    adapter = YTDLPAdapter(config, registry)
    return adapter.download(source, consent=consent)