"""Instagram AI Publishing Module.

This module provides publishing functionality for Instagram Reels using the
official Meta Instagram Graph API with rights-respecting workflows.

Key components:
- Publishing models: Job tracking and configuration
- Database: SQLite persistence for publishing jobs
- Publisher: API integration with Meta Graph API
- Client: High-level publishing interface

Usage:
    from backend.publishing import PublishingClient, PublishingConfig, PublishingJob

    # Create a publishing client
    client = PublishingClient(publisher, db_path="data/publishing.db")

    # Submit a video for publishing
    config = PublishingConfig(
        source_uuid="video-uuid",
        target_account="target_handle",
        processed_path="/path/to/video.mp4",
        caption="Check out this reel!",
        hashtags=["#reel", "#instagram"],
    )
    job = client.submit_job(config)
"""

from .models import (
    PublishingJob,
    PublishingStatus,
    PublishingResult,
    JobStatus,
    JobResult,
    PublishingConfig,
    MediaUploadResponse,
    PublishResponse,
    InstagramGraphAPIError,
)

from .database import PublishingDatabase

from .publisher import (
    InstagramGraphPublisher,
    MediaUploadRequest,
    MediaPublishRequest,
    APIVersion,
)

from .client import PublishingClient

__all__ = [
    # Models
    "PublishingJob",
    "PublishingStatus",
    "PublishingResult",
    "JobStatus",
    "JobResult",
    "PublishingConfig",
    "MediaUploadResponse",
    "PublishResponse",
    "InstagramGraphAPIError",
    # Database
    "PublishingDatabase",
    # Publisher
    "InstagramGraphPublisher",
    "MediaUploadRequest",
    "MediaPublishRequest",
    "APIVersion",
    # Client
    "PublishingClient",
]

__version__ = "0.1.0"