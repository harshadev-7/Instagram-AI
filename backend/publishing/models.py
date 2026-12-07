"""Pydantic models for publishing configuration and job tracking.

This module defines data models for:
- Publishing job tracking in SQLite
- Instagram Graph API responses
- Publishing configuration and results
"""

from enum import Enum
from datetime import datetime
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional, Dict, Any, List
import uuid


class JobStatus(str, Enum):
    """Status of a publishing job."""
    PENDING = "pending"  # Waiting for processing
    PENDING_APPROVAL = "pending_approval"  # Waiting for compliance approval
    UPLOADING = "uploading"  # Media upload in progress
    UPLOAD_COMPLETE = "upload_complete"  # Media uploaded, awaiting publish
    PROCESSING = "processing"  # Instagram processing the media
    PUBLISHED = "published"  # Successfully published
    FAILED = "failed"  # Publishing failed
    CANCELLED = "cancelled"  # Job was cancelled
    RETRYING = "retrying"  # Retrying due to transient error


class JobResult(str, Enum):
    """Result of a publishing job."""
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"


class PublishingStatus(str, Enum):
    """Status categories for publishing jobs."""
    QUEUED = "queued"  # Job is waiting to be processed
    IN_PROGRESS = "in_progress"  # Job is actively being processed
    COMPLETED = "completed"  # Job finished (success or failure)
    ERROR = "error"  # Job encountered an error


class PublishError(BaseModel):
    """Error details from publishing operations."""
    code: str
    message: str
    fb_error_code: Optional[int] = None
    fb_error_message: Optional[str] = None
    error_context: Optional[Dict[str, Any]] = None


class PublishingJob(BaseModel):
    """A publishing job for Instagram video upload and publishing.

    This model tracks the complete lifecycle of a publishing operation:
    1. Initial creation with source video
    2. Media upload to Instagram servers
    3. Publishing to the target account
    4. Completion with result or error
    """
    id: Optional[str] = None  # Database ID
    job_uuid: str = Field(default_factory=lambda: str(uuid.uuid4()))

    # Source video information
    source_uuid: str  # References VideoSource.uuid
    target_account: str  # Instagram handle of target account
    processed_path: str  # Path to the processed video file

    # Publishing configuration
    caption: str = ""
    hashtags: List[str] = Field(default_factory=list)
    location_id: Optional[str] = None  # Instagram location ID
    thumbnail_url: Optional[str] = None  # URL for custom thumbnail

    # Instagram Graph API identifiers
    ig_user_id: Optional[str] = None  # Instagram Business/Creator user ID
    creation_id: Optional[str] = None  # Media creation ID from upload

    # Compliance tracking
    compliance_check_id: Optional[str] = None

    # Job status and tracking
    status: JobStatus = JobStatus.PENDING
    attempt: int = 1
    max_retries: int = 3
    retry_delay_seconds: int = 60  # Delay before retry

    # Result tracking
    result: Optional[JobResult] = None
    error: Optional[PublishError] = None

    # Published content details
    posted_media_url: Optional[str] = None  # URL of published content
    media_permalink: Optional[str] = None  # Permalink to the post
    instagram_media_id: Optional[str] = None  # Instagram media ID

    # API response data (stored as JSON)
    upload_response: Optional[Dict[str, Any]] = None
    publish_response: Optional[Dict[str, Any]] = None

    # Timing information
    created_at: datetime = Field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    # Scheduling
    scheduled_publish_time: Optional[datetime] = None

    # Platform for compliance checking
    platform: Optional[str] = None  # Platform enum value

    @field_validator('target_account')
    @classmethod
    def validate_account(cls, v: str) -> str:
        """Normalize and validate target account handle."""
        if not v or not v.strip():
            raise ValueError("target_account cannot be empty")
        return v.lstrip('@').lower()

    @field_validator('processed_path')
    @classmethod
    def validate_path(cls, v: str) -> str:
        """Validate that processed path is not empty."""
        if not v or not v.strip():
            raise ValueError("processed_path cannot be empty")
        return v

    @model_validator(mode='after')
    def validate_upload_complete_before_publish(self) -> 'PublishingJob':
        """Validate state transitions."""
        # Can't have publish_response without upload_response
        if self.publish_response and not self.upload_response:
            raise ValueError("Cannot have publish_response without upload_response")
        return self

    def is_completed(self) -> bool:
        """Check if job is in a completed state."""
        return self.status in (JobStatus.PUBLISHED, JobStatus.FAILED, JobStatus.CANCELLED)

    def is_ready_to_run(self) -> bool:
        """Check if job is in a state that can be executed.

        Returns False for PENDING_APPROVAL jobs that require approval.
        """
        if self.status == JobStatus.CANCELLED:
            return False
        if self.status == JobStatus.PENDING_APPROVAL:
            return False
        return True

    def can_retry(self) -> bool:
        """Check if job can be retried."""
        if self.is_completed():
            return False
        if not self.is_ready_to_run():
            return False
        return self.attempt < self.max_retries

    def mark_uploading(self):
        """Mark job as uploading."""
        self.status = JobStatus.UPLOADING
        if not self.started_at:
            self.started_at = datetime.now()

    def mark_upload_complete(self, creation_id: str, ig_user_id: str):
        """Mark job as having completed media upload."""
        self.status = JobStatus.UPLOAD_COMPLETE
        self.creation_id = creation_id
        self.ig_user_id = ig_user_id

    def mark_processing(self):
        """Mark job as being processed by Instagram."""
        self.status = JobStatus.PROCESSING

    def mark_published(self, media_url: str, permalink: str, instagram_media_id: str):
        """Mark job as successfully published."""
        self.status = JobStatus.PUBLISHED
        self.result = JobResult.SUCCESS
        self.posted_media_url = media_url
        self.media_permalink = permalink
        self.instagram_media_id = instagram_media_id
        self.completed_at = datetime.now()

    def mark_failed(self, error_code: str, error_message: str, fb_code: Optional[int] = None):
        """Mark job as failed with error details."""
        self.status = JobStatus.FAILED
        self.result = JobResult.FAILED
        self.error = PublishError(
            code=error_code,
            message=error_message,
            fb_error_code=fb_code,
            fb_error_message=error_message,
        )
        self.completed_at = datetime.now()

    def prepare_caption(self) -> str:
        """Prepare the caption with hashtags."""
        if not self.caption:
            return ""
        caption = self.caption
        if self.hashtags:
            hashtag_str = " ".join(f"#{h}" if not h.startswith('#') else h for h in self.hashtags)
            caption = f"{caption}\n\n{hashtag_str}"
        return caption


class PublishingConfig(BaseModel):
    """Configuration for a publishing operation.

    This is the user-facing configuration for submitting a video for publishing.
    """
    source_uuid: str  # References VideoSource.uuid
    target_account: str  # Instagram handle of target account
    processed_path: str  # Path to the processed video file

    # Optional publishing parameters
    caption: str = ""
    hashtags: List[str] = Field(default_factory=list)
    location_id: Optional[str] = None
    thumbnail_url: Optional[str] = None

    # Platform for compliance checking
    platform: Optional[str] = None  # Platform enum value

    # Scheduling
    scheduled_publish_time: Optional[datetime] = None

    # Validation
    auto_validate: bool = True

    @field_validator('target_account')
    @classmethod
    def validate_account(cls, v: str) -> str:
        """Normalize and validate target account handle."""
        if not v or not v.strip():
            raise ValueError("target_account cannot be empty")
        return v.lstrip('@').lower()


class MediaUploadResponse(BaseModel):
    """Response from Instagram Graph API media upload endpoint.

    POST /{ig-user-id}/media
    """
    id: str  # The creation_id for this media
    state: Optional[str] = None  # The status of the media (valid, posted, etc.)
    media_type: Optional[str] = None
    media_url: Optional[str] = None
    permalink: Optional[str] = None

    # Raw response data
    raw_data: Dict[str, Any] = Field(default_factory=dict)


class PublishResponse(BaseModel):
    """Response from Instagram Graph API publish endpoint.

    POST /{ig-user-id}/media_publish
    """
    id: str  # The Instagram Media ID
    state: Optional[str] = None

    # Raw response data
    raw_data: Dict[str, Any] = Field(default_factory=dict)


class InstagramGraphAPIError(Exception):
    """Exception raised for Instagram Graph API errors."""

    def __init__(
        self,
        message: str,
        error_code: Optional[int] = None,
        fb_error_message: Optional[str] = None,
        http_status: Optional[int] = None,
        error_data: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.error_code = error_code
        self.fb_error_message = fb_error_message or message
        self.http_status = http_status
        self.error_data = error_data or {}

    def __str__(self) -> str:
        if self.error_code:
            return f"Instagram API Error {self.error_code}: {self.fb_error_message}"
        return f"Instagram API Error: {self.fb_error_message}"

    @classmethod
    def from_response(cls, response_data: Dict[str, Any], http_status: Optional[int] = None) -> 'InstagramGraphAPIError':
        """Create an error from an API response."""
        error_data = response_data.get('error', {})
        return cls(
            message=error_data.get('message', 'Unknown error'),
            error_code=error_data.get('code'),
            fb_error_message=error_data.get('message'),
            http_status=http_status,
            error_data=error_data,
        )


class MediaUploadRequest(BaseModel):
    """Request body for media upload to Instagram Graph API."""
    video_url: Optional[str] = None  # For video_url field
    video_file_id: Optional[str] = None  # For uploaded file ID
    caption: Optional[str] = None
    media_type: str = "VIDEO"  # VIDEO, IMAGE, CAROUSEL_CONTAINER
    thumb_offset: Optional[int] = None  # For video thumbnails
    is_carousel_item: Optional[bool] = None

    def to_api_params(self) -> Dict[str, Any]:
        """Convert to API parameters."""
        params = {}
        if self.video_url:
            params['video_url'] = self.video_url
        if self.video_file_id:
            params['video_file_id'] = self.video_file_id
        if self.caption:
            params['caption'] = self.caption
        if self.media_type:
            params['media_type'] = self.media_type
        if self.thumb_offset:
            params['thumb_offset'] = self.thumb_offset
        if self.is_carousel_item:
            params['is_carousel_item'] = 'true'
        return params


class MediaPublishRequest(BaseModel):
    """Request body for publishing media to Instagram Graph API."""
    creation_id: str  # The creation_id from upload

    def to_api_params(self) -> Dict[str, Any]:
        """Convert to API parameters."""
        return {
            'creation_id': self.creation_id,
        }


class PublishingResult(BaseModel):
    """Result of a publishing operation."""
    success: bool
    job_uuid: str
    media_id: Optional[str] = None
    media_url: Optional[str] = None
    permalink: Optional[str] = None
    error_message: Optional[str] = None
    completed_at: Optional[datetime] = None

    # Full job record
    job: Optional[PublishingJob] = None


class APIVersion(str, Enum):
    """Supported Instagram Graph API versions.

    Note: Instagram Graph API versions are updated periodically by Meta.
    v21.0 and earlier are deprecated as of Dec 2026. Use v27.0 which is the
    current stable version. API versions are typically deprecated after 2 years.

    Instagram Graph API with Facebook Login is used for Business/Creator accounts.
    This requires:
    - A Facebook Login-enabled Meta app
    - Instagram Business or Creator account linked to a Facebook Page
    - Proper OAuth scopes for publishing: instagram_basic, pages_manage_posts,
      pages_show_list, instagram_manage_insights, pages_read_engagement
    """
    V27_0 = "v27.0"  # Current stable
    V26_0 = "v26.0"  # Supported
    V25_0 = "v25.0"  # Supported
    V24_0 = "v24.0"  # Supported
    V23_0 = "v23.0"  # Supported (deprecated Jan 2026)
    V22_0 = "v22.0"  # Deprecated (Jan 2025-Jan 2026)
    V21_0 = "v21.0"  # Deprecated as of Dec 2026
    V20_0 = "v20.0"  # Deprecated
    V19_0 = "v19.0"  # Deprecated
    LATEST = "v27.0"