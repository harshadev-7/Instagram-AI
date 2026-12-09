"""Manual upload handler for the Instagram AI Source Manager.

This module provides the first-class manual upload acquisition method,
allowing users to provide video files directly without downloading from a URL.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List
import hashlib
import json

from .models import VideoSource, Platform, AcquisitionMethod, AcquisitionStatus, TechnicalAccessibility
from .source_registry import SourceRegistry
from .config import DownloadConfig
from .analysis import compute_file_hash
from backend.common import get_paths


@dataclass
class ManualUploadResult:
    """Result of a manual upload operation."""
    success: bool
    source_uuid: str
    local_path: Optional[Path] = None
    file_size_bytes: int = 0
    file_hash_sha256: str = ""
    filename: str = ""
    error: Optional[str] = None


class ManualUploadHandler:
    """Handles manual video file uploads."""

    ALLOWED_EXTENSIONS = ['.mp4', '.mov', '.webm', '.mkv', '.m4v', '.avi', '.flv']

    def __init__(self, config: DownloadConfig, registry: SourceRegistry):
        """Initialize the manual upload handler.

        Args:
            config: Download configuration.
            registry: Source registry for persistence.
        """
        self.config = config
        self.registry = registry

    def upload(
        self,
        file_path: Path,
        target_account: str,
        filename: Optional[str] = None,
        platform: Optional[Platform] = None,
        metadata: Optional[Dict[str, Any]] = None,
        rights_status: Optional[str] = None
    ) -> ManualUploadResult:
        """Upload a video file manually.

        This is a first-class acquisition method that allows users to
        provide video files directly without needing a source URL.

        Args:
            file_path: Path to the video file.
            target_account: Target Instagram account.
            filename: Optional custom filename (defaults to file stem).
            platform: Optional platform override.
            metadata: Optional pre-existing metadata.
            rights_status: Optional rights status.

        Returns:
            ManualUploadResult with status and source info.
        """
        # Validate file exists
        if not file_path.exists():
            return ManualUploadResult(
                success=False,
                source_uuid="",
                error=f"File not found: {file_path}"
            )

        # Validate extension
        if file_path.suffix.lower() not in self.ALLOWED_EXTENSIONS:
            return ManualUploadResult(
                success=False,
                source_uuid="",
                error=f"Invalid file extension: {file_path.suffix}"
            )

        # Check file size
        file_size = file_path.stat().st_size
        max_bytes = self.config.max_file_size_mb * 1024 * 1024
        if file_size > max_bytes:
            return ManualUploadResult(
                success=False,
                source_uuid="",
                error=f"File too large: {file_size} bytes (max: {max_bytes})"
            )

        # Compute file hash
        try:
            file_hash = compute_file_hash(file_path)
        except Exception as e:
            return ManualUploadResult(
                success=False,
                source_uuid="",
                error=f"Failed to compute file hash: {e}"
            )

        # Generate UUID
        source_uuid = f"manual_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{file_path.stem}"

        # Copy file to input directory
        paths = get_paths()
        paths.ensure_directories()
        output_dir = paths.input_dir
        output_filename = f"{source_uuid[:8]}_{file_path.name}"
        output_path = output_dir / output_filename

        try:
            import shutil
            shutil.copy2(file_path, output_path)
        except Exception as e:
            return ManualUploadResult(
                success=False,
                source_uuid=source_uuid,
                error=f"Failed to copy file: {e}"
            )

        # Create VideoSource
        source = VideoSource(
            uuid=source_uuid,
            source_url=None,  # Manual upload has no URL
            local_path=output_path,
            platform=platform or Platform.MANUAL,
            target_account=target_account,
            acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
            acquisition_status=AcquisitionStatus.AWAITING_RIGHTS_CONFIRMATION,
            file_hash_sha256=file_hash,
            original_filename=file_path.name,
            technical_accessibility=TechnicalAccessibility.MANUAL,
            metadata=metadata or {
                'uploaded_at': datetime.now().isoformat(),
                'original_path': str(file_path),
            }
        )

        # Apply rights status if provided
        if rights_status:
            from .models import RightsStatus
            from enum import Enum

            rights_map = {
                'own': RightsStatus.USER_CONFIRMED_OWN,
                'licensed': RightsStatus.USER_CONFIRMED_LICENSED,
                'third_party': RightsStatus.THIRD_PARTY_PUBLIC,
                'denied': RightsStatus.DENIED,
            }
            if rights_status.lower() in rights_map:
                source.rights_status = rights_map[rights_status.lower()]
                source.rights_confirmed_by = "manual"
                source.rights_confirmed_at = datetime.now()

                if source.rights_status == RightsStatus.DENIED:
                    source.acquisition_status = AcquisitionStatus.REJECTED
                else:
                    source.acquisition_status = AcquisitionStatus.VALIDATING

        # Save to registry
        self.registry.add(source)

        return ManualUploadResult(
            success=True,
            source_uuid=source_uuid,
            local_path=output_path,
            file_size_bytes=file_size,
            file_hash_sha256=file_hash,
            filename=output_filename
        )

    def prepare_for_download(
        self,
        source_uuid: str
    ) -> Optional[ManualUploadResult]:
        """Prepare an already-uploaded source for download completion.

        This is used when a manual source has been validated and is ready
        for the download step (which is a no-op for manual uploads).

        Args:
            source_uuid: UUID of the source.

        Returns:
            ManualUploadResult indicating success.
        """
        source = self.registry.get_by_uuid(source_uuid)
        if source is None:
            return ManualUploadResult(
                success=False,
                source_uuid=source_uuid,
                error="Source not found"
            )

        if source.acquisition_status != AcquisitionStatus.VALIDATING:
            return ManualUploadResult(
                success=False,
                source_uuid=source_uuid,
                error=f"Source not in validating state: {source.acquisition_status.value}"
            )

        # Mark as completed
        source.acquisition_status = AcquisitionStatus.COMPLETED
        source.downloaded_at = datetime.now()
        source.acquisition_method = AcquisitionMethod.MANUAL_UPLOAD

        self.registry.update(source)

        return ManualUploadResult(
            success=True,
            source_uuid=source_uuid,
            local_path=source.local_path,
            file_size_bytes=source.local_path.stat().st_size if source.local_path else 0,
            file_hash_sha256=source.file_hash_sha256 or ""
        )


def upload_video(
    file_path: Path,
    target_account: str,
    config: DownloadConfig,
    registry: SourceRegistry,
    filename: Optional[str] = None
) -> ManualUploadResult:
    """Upload a video file manually.

    Args:
        file_path: Path to the video file.
        target_account: Target Instagram account.
        config: Download configuration.
        registry: Source registry for persistence.
        filename: Optional custom filename.

    Returns:
        ManualUploadResult with status.
    """
    handler = ManualUploadHandler(config, registry)
    return handler.upload(file_path, target_account, filename)