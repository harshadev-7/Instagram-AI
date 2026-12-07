"""Tests for publishing module models."""

import pytest
from datetime import datetime

from backend.publishing import (
    PublishingJob,
    PublishingStatus,
    PublishingResult,
    JobStatus,
    JobResult,
    PublishingConfig,
    MediaUploadResponse,
    PublishResponse,
    InstagramGraphAPIError,
    MediaUploadRequest,
    MediaPublishRequest,
    APIVersion,
)


class TestAPIVersion:
    """Tests for APIVersion enum."""

    def test_latest_version_is_v27_0(self):
        """Test that LATEST points to v27.0."""
        assert APIVersion.LATEST == "v27.0"
        assert APIVersion.V27_0 == "v27.0"

    def test_v27_0_is_latest(self):
        """Test that V27_0 is the current recommended version."""
        assert APIVersion.LATEST == APIVersion.V27_0

    def test_deprecated_versions_still_exist(self):
        """Test that deprecated versions are still available for backward compatibility."""
        assert APIVersion.V21_0 == "v21.0"
        assert APIVersion.V20_0 == "v20.0"
        assert APIVersion.V19_0 == "v19.0"


class TestJobStatus:
    """Tests for JobStatus enum."""

    def test_all_status_values(self):
        """Test that all expected status values exist."""
        assert JobStatus.PENDING.value == "pending"
        assert JobStatus.UPLOADING.value == "uploading"
        assert JobStatus.UPLOAD_COMPLETE.value == "upload_complete"
        assert JobStatus.PROCESSING.value == "processing"
        assert JobStatus.PUBLISHED.value == "published"
        assert JobStatus.FAILED.value == "failed"
        assert JobStatus.CANCELLED.value == "cancelled"
        assert JobStatus.RETRYING.value == "retrying"

    def test_completed_status_check(self):
        """Test is_completed method."""
        job = PublishingJob(
            source_uuid="test-source",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
        )
        assert job.is_completed() is False

        job.status = JobStatus.PUBLISHED
        assert job.is_completed() is True

        job.status = JobStatus.FAILED
        assert job.is_completed() is True


class TestPublishingJob:
    """Tests for PublishingJob model."""

    def test_create_basic_job(self):
        """Test creating a basic publishing job."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
        )
        assert job.source_uuid == "source-123"
        assert job.target_account == "testuser"
        assert job.status == JobStatus.PENDING
        assert job.attempt == 1
        assert job.job_uuid is not None

    def test_job_normalizes_account_handle(self):
        """Test that account handle is normalized (lowercase, no @)."""
        job1 = PublishingJob(
            source_uuid="source-123",
            target_account="@TestUser",
            processed_path="/path/to/video.mp4",
        )
        assert job1.target_account == "testuser"

        job2 = PublishingJob(
            source_uuid="source-123",
            target_account="TestUser",
            processed_path="/path/to/video.mp4",
        )
        assert job2.target_account == "testuser"

    def test_mark_uploading(self):
        """Test mark_uploading method."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
        )

        job.mark_uploading()
        assert job.status == JobStatus.UPLOADING
        assert job.started_at is not None

    def test_mark_published(self):
        """Test mark_published method."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
        )

        job.mark_published(
            media_url="https://instagram.com/p/media.mp4",
            permalink="https://instagram.com/p/abc123",
            instagram_media_id="123456789",
        )
        assert job.status == JobStatus.PUBLISHED
        assert job.result == JobResult.SUCCESS
        assert job.posted_media_url == "https://instagram.com/p/media.mp4"
        assert job.media_permalink == "https://instagram.com/p/abc123"
        assert job.instagram_media_id == "123456789"
        assert job.completed_at is not None

    def test_prepare_caption_with_hashtags(self):
        """Test caption preparation with hashtags."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            caption="Check out this reel!",
            hashtags=["reel", "#instagram", "viral"],
        )
        caption = job.prepare_caption()
        assert "Check out this reel!" in caption
        assert "#reel" in caption
        assert "#instagram" in caption
        assert "#viral" in caption

    def test_can_retry(self):
        """Test retry logic."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            attempt=1,
            max_retries=3,
        )
        assert job.can_retry() is True

        job.attempt = 3
        assert job.can_retry() is False

        job.status = JobStatus.FAILED
        assert job.can_retry() is False


class TestPendingApprovalJob:
    """Tests for PENDING_APPROVAL job status behavior."""

    def test_is_ready_to_run_returns_false_for_pending_approval(self):
        """Test that is_ready_to_run returns False for PENDING_APPROVAL jobs."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            status=JobStatus.PENDING_APPROVAL,
        )
        assert job.is_ready_to_run() is False

    def test_is_ready_to_run_returns_false_for_cancelled(self):
        """Test that is_ready_to_run returns False for CANCELLED jobs."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            status=JobStatus.CANCELLED,
        )
        assert job.is_ready_to_run() is False

    def test_is_ready_to_run_returns_true_for_normal_pending(self):
        """Test that is_ready_to_run returns True for normal PENDING jobs."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            status=JobStatus.PENDING,
        )
        assert job.is_ready_to_run() is True

    def test_is_ready_to_run_returns_true_for_uploading(self):
        """Test that is_ready_to_run returns True for UPLOADING jobs."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            status=JobStatus.UPLOADING,
        )
        assert job.is_ready_to_run() is True

    def test_can_retry_returns_false_for_pending_approval(self):
        """Test that can_retry returns False for PENDING_APPROVAL jobs."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            status=JobStatus.PENDING_APPROVAL,
            attempt=1,
            max_retries=3,
        )
        assert job.is_completed() is False
        assert job.is_ready_to_run() is False
        assert job.can_retry() is False

    def test_can_retry_returns_false_after_completion(self):
        """Test that can_retry returns False for completed jobs."""
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            status=JobStatus.PUBLISHED,
        )
        assert job.is_completed() is True
        assert job.can_retry() is False


class TestPublishingConfig:
    """Tests for PublishingConfig model."""

    def test_create_config(self):
        """Test creating a publishing configuration."""
        config = PublishingConfig(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            caption="My caption",
            hashtags=["#reel", "#viral"],
        )
        assert config.source_uuid == "source-123"
        assert config.target_account == "testuser"
        assert config.caption == "My caption"
        assert config.hashtags == ["#reel", "#viral"]


class TestMediaUploadResponse:
    """Tests for MediaUploadResponse model."""

    def test_create_upload_response(self):
        """Test creating an upload response."""
        response = MediaUploadResponse(
            id="creation-123",
            state="FINISHED",
            media_type="VIDEO",
        )
        assert response.id == "creation-123"
        assert response.state == "FINISHED"
        assert response.media_type == "VIDEO"


class TestPublishResponse:
    """Tests for PublishResponse model."""

    def test_create_publish_response(self):
        """Test creating a publish response."""
        response = PublishResponse(
            id="media-456",
            state="FINISHED",
        )
        assert response.id == "media-456"
        assert response.state == "FINISHED"


class TestInstagramGraphAPIError:
    """Tests for InstagramGraphAPIError exception."""

    def test_error_message(self):
        """Test error message formatting."""
        error = InstagramGraphAPIError(
            message="API error occurred",
            error_code=100,
            fb_error_message="Invalid parameter",
        )
        assert "100" in str(error)
        assert "Invalid parameter" in str(error)

    def test_from_response(self):
        """Test creating error from API response."""
        response_data = {
            "error": {
                "message": "Error message",
                "code": 190,
            }
        }
        error = InstagramGraphAPIError.from_response(response_data)
        assert error.error_code == 190
        assert error.fb_error_message == "Error message"


class TestMediaUploadRequest:
    """Tests for MediaUploadRequest model."""

    def test_to_api_params(self):
        """Test converting to API parameters."""
        request = MediaUploadRequest(
            video_url="https://example.com/video.mp4",
            caption="My caption",
            media_type="VIDEO",
        )
        params = request.to_api_params()
        assert params["video_url"] == "https://example.com/video.mp4"
        assert params["caption"] == "My caption"
        assert params["media_type"] == "VIDEO"


class TestMediaPublishRequest:
    """Tests for MediaPublishRequest model."""

    def test_to_api_params(self):
        """Test converting to API parameters."""
        request = MediaPublishRequest(creation_id="creation-123")
        params = request.to_api_params()
        assert params["creation_id"] == "creation-123"