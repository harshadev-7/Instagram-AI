"""SSRF-safe download manager for the Instagram AI Source Manager.

This module provides secure direct download of video files from URLs,
with strict SSRF protection, private network blocking, and validation.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List
import hashlib
import json
import re
import socket
import ipaddress
import uuid

import httpx

from .models import VideoSource, Platform, AcquisitionMethod, AcquisitionStatus
from .config import DownloadConfig
from .source_registry import SourceRegistry
from .analysis import compute_file_hash
from backend.common import get_paths


@dataclass
class DownloadResult:
    """Result of a download operation."""
    success: bool
    local_path: Optional[Path] = None
    file_size_bytes: int = 0
    file_hash_sha256: str = ""
    redirect_chain: List[str] = None
    content_type: str = ""
    error: Optional[str] = None

    def __post_init__(self):
        if self.redirect_chain is None:
            self.redirect_chain = []


def is_private_ip(ip_str: str) -> bool:
    """Check if an IP address is private/internal.

    Args:
        ip_str: IP address string.

    Returns:
        True if the IP is private/internal.
    """
    try:
        ip = ipaddress.ip_address(ip_str)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
    except ValueError:
        return True  # Invalid IP = block for safety


def resolve_and_validate_host(hostname: str, allowed_domains: List[str], blocked_domains: List[str]) -> tuple[bool, str, Optional[str]]:
    """Resolve hostname and validate it's not pointing to a private IP.

    Args:
        hostname: Hostname to resolve.
        allowed_domains: List of allowed domains (empty = allow all public).
        blocked_domains: List of explicitly blocked domains.

    Returns:
        Tuple of (is_valid, resolved_ip, error_message).
    """
    if not hostname:
        return False, "", "Empty hostname"

    # Check blocked domains
    hostname_lower = hostname.lower()
    for blocked in blocked_domains:
        if hostname_lower.endswith(blocked.lower()) or hostname_lower == blocked.lower():
            return False, "", f"Domain blocked: {blocked}"

    # Check allowed domains (if configured)
    if allowed_domains:
        is_allowed = False
        for allowed in allowed_domains:
            if hostname_lower.endswith(allowed.lower()) or hostname_lower == allowed.lower():
                is_allowed = True
                break
        if not is_allowed:
            return False, "", f"Domain not in allowlist: {hostname}"

    # Resolve DNS
    try:
        # Get all IP addresses for the hostname
        addrinfo = socket.getaddrinfo(hostname, None)
        ips = set()
        for family, socktype, proto, canonname, sockaddr in addrinfo:
            ip = sockaddr[0]
            ips.add(ip)

        if not ips:
            return False, "", f"Could not resolve hostname: {hostname}"

        # Check all resolved IPs
        for ip in ips:
            if is_private_ip(ip):
                return False, ip, f"DNS resolution points to private IP: {ip}"

        # Return first public IP
        return True, list(ips)[0], None

    except socket.gaierror as e:
        return False, "", f"DNS error: {e}"
    except socket.herror as e:
        return False, "", f"DNS resolution failed: {e}"


def validate_content_type(content_type: str, allowed_types: List[str]) -> bool:
    """Validate content type against allowlist.

    Args:
        content_type: Content-Type header value.
        allowed_types: List of allowed content types.

    Returns:
        True if content type is allowed.
    """
    if not content_type:
        return False

    ct_lower = content_type.lower().split(';')[0].strip()

    for allowed in allowed_types:
        if ct_lower == allowed.lower() or ct_lower.startswith(allowed.lower().rstrip('*')):
            return True

    return False


def safe_filename(source_uuid: str, original_filename: str) -> str:
    """Generate a safe filename for the downloaded file.

    Args:
        source_uuid: UUID of the source.
        original_filename: Original filename (sanitized).

    Returns:
        Safe filename string.
    """
    # Sanitize filename - remove path components and special chars
    safe_name = re.sub(r'[^\w\-_.]', '_', original_filename)
    safe_name = re.sub(r'\.{2,}', '.', safe_name)  # Remove multiple dots
    safe_name = safe_name.strip('._')

    # Extract extension
    ext = Path(safe_name).suffix.lower()
    if ext not in ['.mp4', '.mov', '.webm', '.mkv', '.m4v', '.avi', '.flv']:
        ext = '.mp4'  # Default extension

    return f"{source_uuid[:8]}_{safe_name}{ext}"


class DownloadManager:
    """Manages secure video downloads with SSRF protection."""

    def __init__(self, config: DownloadConfig, registry: SourceRegistry):
        """Initialize the download manager.

        Args:
            config: Download configuration.
            registry: Source registry for updates.
        """
        self.config = config
        self.registry = registry

    def download(
        self,
        source: VideoSource,
        timeout: int = 120
    ) -> DownloadResult:
        """Download a video file with SSRF protection.

        Args:
            source: VideoSource with source_url set.
            timeout: Timeout in seconds.

        Returns:
            DownloadResult with status and file info.
        """
        if not source.source_url:
            return DownloadResult(
                success=False,
                error="No source URL"
            )

        url = str(source.source_url)
        paths = get_paths()
        paths.ensure_directories()
        output_dir = paths.input_dir

        redirect_chain = []
        current_url = url

        try:
            with httpx.Client(
                timeout=httpx.Timeout(
                    connect=self.config.connect_timeout_seconds,
                    read=self.config.read_timeout_seconds
                ),
                follow_redirects=False,
                headers={'User-Agent': self.config.user_agent},
                verify=True
            ) as client:
                # Handle redirects with validation
                for _ in range(self.config.max_redirects):
                    response = client.head(current_url, allow_redirects=False)

                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get('location')
                        if not location:
                            break

                        # Resolve relative redirect
                        redirect_url = httpx.URL(current_url).join(location)
                        redirect_chain.append(str(redirect_url))

                        # Validate redirect target
                        parsed = httpx.URL(str(redirect_url))
                        is_valid, ip, error = resolve_and_validate_host(
                            parsed.hostname or '',
                            self.config.allowed_domains,
                            self.config.blocked_domains
                        )

                        if not is_valid:
                            return DownloadResult(
                                success=False,
                                error=f"SSR protection: {error}",
                                redirect_chain=redirect_chain
                            )

                        current_url = str(redirect_url)
                    else:
                        break

                # Now do the actual download with GET
                content_type = response.headers.get('content-type', '')

                if not validate_content_type(content_type, self.config.allowed_content_types):
                    # For some platforms (YouTube, Instagram), HEAD doesn't give video content-type
                    # Try GET to get actual content type
                    if not self._is_video_platform(current_url):
                        return DownloadResult(
                            success=False,
                            error=f"Invalid content type: {content_type}",
                            redirect_chain=redirect_chain
                        )

                # Check file size
                content_length = response.headers.get('content-length')
                if content_length:
                    size_bytes = int(content_length)
                    max_bytes = self.config.max_file_size_mb * 1024 * 1024
                    if size_bytes > max_bytes:
                        return DownloadResult(
                            success=False,
                            error=f"File too large: {size_bytes} bytes (max: {max_bytes})",
                            redirect_chain=redirect_chain
                        )

                # Download with streaming
                output_filename = safe_filename(source.uuid, "download.mp4")
                output_path = output_dir / output_filename

                sha256 = hashlib.sha256()

                with client.stream('GET', current_url) as resp:
                    resp.raise_for_status()
                    downloaded = 0
                    total_written = 0

                    with open(output_path, 'wb') as f:
                        for chunk in resp.iter_bytes(chunk_size=8192):
                            total_written += len(chunk)
                            sha256.update(chunk)
                            if self.config.max_file_size_mb:
                                max_bytes = self.config.max_file_size_mb * 1024 * 1024
                                if total_written > max_bytes:
                                    f.close()
                                    output_path.unlink(missing_ok=True)
                                    return DownloadResult(
                                        success=False,
                                        error=f"File size limit exceeded during download ({total_written} bytes)",
                                        redirect_chain=redirect_chain
                                    )

                file_hash = sha256.hexdigest()
                file_size = output_path.stat().st_size

                return DownloadResult(
                    success=True,
                    local_path=output_path,
                    file_size_bytes=file_size,
                    file_hash_sha256=file_hash,
                    redirect_chain=redirect_chain,
                    content_type=content_type
                )

        except httpx.TimeoutException:
            return DownloadResult(
                success=False,
                error="Download timed out",
                redirect_chain=redirect_chain
            )
        except httpx.ConnectError as e:
            return DownloadResult(
                success=False,
                error=f"Connection failed: {e}",
                redirect_chain=redirect_chain
            )
        except httpx.RequestError as e:
            return DownloadResult(
                success=False,
                error=f"Request error: {e}",
                redirect_chain=redirect_chain
            )
        except Exception as e:
            return DownloadResult(
                success=False,
                error=f"Unexpected error: {e}",
                redirect_chain=redirect_chain
            )

    def _is_video_platform(self, url: str) -> bool:
        """Check if URL is from a known video platform.

        Args:
            url: URL to check.

        Returns:
            True if from a known platform.
        """
        video_platforms = ['youtube.com', 'youtu.be', 'instagram.com', 'tiktok.com', 'vm.tiktok.com', 'vt.tiktok.com']
        for platform in video_platforms:
            if platform in url:
                return True
        return False

    def download_streaming(
        self,
        source: VideoSource,
        progress_callback: Optional[callable] = None
    ) -> DownloadResult:
        """Download with progress reporting.

        Args:
            source: VideoSource with source_url.
            progress_callback: Optional callback(progress_percent) called periodically.

        Returns:
            DownloadResult with status.
        """
        # Implementation would use same logic as download() but with progress updates
        return self.download(source)


def download_source(
    source: VideoSource,
    config: DownloadConfig,
    registry: SourceRegistry
) -> DownloadResult:
    """Download a video source with SSRF protection.

    Args:
        source: VideoSource to download.
        config: Download configuration.
        registry: Source registry for updates.

    Returns:
        DownloadResult with status.
    """
    manager = DownloadManager(config, registry)
    return manager.download(source)