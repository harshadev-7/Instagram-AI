"""Video source models for the Instagram AI Source Manager.

This module defines Pydantic data models for tracking video sources
with rights-respecting, permission-aware workflows.
"""

from enum import Enum
from datetime import datetime
from pydantic import BaseModel, HttpUrl, Field, validator, field_validator, model_validator
from typing import Optional, Dict, Any, List
from pathlib import Path
import uuid


class Platform(str, Enum):
    YOUTUBE = "youtube"
    INSTAGRAM = "instagram"
    TIKTOK = "tiktok"
    DIRECT = "direct"
    MANUAL = "manual"
    UNKNOWN = "unknown"


class TechnicalAccessibility(str, Enum):
    ACCESSIBLE = "accessible"
    AUTH_REQUIRED = "auth_required"
    NOT_FOUND = "not_found"
    BLOCKED = "blocked"
    ERROR = "error"
    UNKNOWN = "unknown"
    MANUAL = "manual"


class RightsStatus(str, Enum):
    UNKNOWN = "unknown"
    USER_CONFIRMED_OWN = "user_confirmed_own"
    USER_CONFIRMED_LICENSED = "user_confirmed_licensed"
    THIRD_PARTY_PUBLIC = "third_party_public"
    DENIED = "denied"


class DownloadPermission(str, Enum):
    UNKNOWN = "unknown"
    PERMITTED = "permitted"
    NOT_PERMITTED = "not_permitted"
    REQUIRES_MANUAL = "requires_manual"


class EditPermission(str, Enum):
    UNKNOWN = "unknown"
    PERMITTED = "permitted"
    NOT_PERMITTED = "not_permitted"


class PublishPermission(str, Enum):
    UNKNOWN = "unknown"
    PERMITTED = "permitted"
    NOT_PERMITTED = "not_permitted"


class AcquisitionMethod(str, Enum):
    DIRECT_DOWNLOAD = "direct_download"
    YT_DLP_AUTHORIZED = "yt_dlp_authorized"
    MANUAL_UPLOAD = "manual_upload"


class AcquisitionStatus(str, Enum):
    PENDING = "pending"
    AWAITING_RIGHTS_CONFIRMATION = "awaiting_rights_confirmation"
    AWAITING_MANUAL_UPLOAD = "awaiting_manual_upload"
    DOWNLOADING = "downloading"
    VALIDATING = "validating"
    COMPLETED = "completed"
    FAILED = "failed"
    REJECTED = "rejected"


class VideoSource(BaseModel):
    """Video source with rights-respecting workflow tracking."""
    id: Optional[int] = None
    uuid: str = Field(default_factory=lambda: str(uuid.uuid4()))

    source_url: Optional[HttpUrl] = None
    platform: Platform = Platform.UNKNOWN
    target_account: str

    technical_accessibility: TechnicalAccessibility = TechnicalAccessibility.UNKNOWN
    accessibility_checked_at: Optional[datetime] = None
    accessibility_details: Dict[str, Any] = {}

    rights_status: RightsStatus = RightsStatus.UNKNOWN
    download_permission: DownloadPermission = DownloadPermission.UNKNOWN
    edit_permission: EditPermission = EditPermission.UNKNOWN
    publish_permission: PublishPermission = PublishPermission.UNKNOWN
    rights_confirmed_by: Optional[str] = None
    rights_confirmed_at: Optional[datetime] = None
    rights_notes: str = ""

    acquisition_method: Optional[AcquisitionMethod] = None
    acquisition_status: AcquisitionStatus = AcquisitionStatus.PENDING
    local_path: Optional[Path] = None
    file_size_bytes: Optional[int] = None
    file_hash_sha256: Optional[str] = None
    acquisition_error: Optional[str] = None

    metadata: Dict[str, Any] = {}
    analysis_report_path: Optional[Path] = None

    original_filename: Optional[str] = None
    downloaded_at: Optional[datetime] = None

    # Compliance tracking
    compliance_check_id: Optional[str] = None

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

    @field_validator('target_account')
    @classmethod
    def validate_account_not_empty(cls, v):
        if not v or not v.strip():
            raise ValueError('target_account cannot be empty')
        return v.strip().lower()

    @model_validator(mode='after')
    def validate_source_url_for_non_manual(self):
        # Check if acquisition_method is MANUAL_UPLOAD or platform is MANUAL - if so, source_url can be None
        if self.source_url is None:
            if self.acquisition_method != AcquisitionMethod.MANUAL_UPLOAD and self.platform != Platform.MANUAL:
                raise ValueError('source_url required for non-manual acquisition methods')
        return self

    def can_proceed_to_download(self) -> bool:
        """Check if download is permitted."""
        return (
            self.rights_status in (RightsStatus.USER_CONFIRMED_OWN, RightsStatus.USER_CONFIRMED_LICENSED)
            and self.download_permission == DownloadPermission.PERMITTED
        )

    def can_proceed_to_edit(self) -> bool:
        """Check if editing is permitted."""
        return self.edit_permission == EditPermission.PERMITTED

    def can_proceed_to_publish(self) -> bool:
        """Check if publishing is permitted."""
        return self.publish_permission == PublishPermission.PERMITTED

    def requires_manual_upload(self) -> bool:
        """Check if manual upload is required."""
        return self.download_permission == DownloadPermission.REQUIRES_MANUAL