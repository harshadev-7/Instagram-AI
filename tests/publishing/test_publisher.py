"""Tests for the Instagram Graph API publisher (video_url flow)."""

import os
import tempfile
from unittest.mock import Mock, patch

import pytest

from backend.publishing.config import PublishingConfig, StorageConfig, StorageType
from backend.publishing.models import (
    APIVersion,
    InstagramGraphAPIError,
    MediaUploadResponse,
    PublishResponse,
    PublishingJob,
)
from backend.publishing.publisher import InstagramGraphPublisher, RetryConfig


class TestRetryConfig:
    """Tests for RetryConfig class in publisher module."""

    def test_default_retry_config(self):
        config = RetryConfig()
        assert config.max_attempts == 3
        assert config.base_delay_seconds == 1.0
        assert config.max_delay_seconds == 60.0
        assert config.exponential_base == 2.0
        assert config.retry_on_status_codes == [429, 500, 502, 503, 504]

    def test_retry_config_is_retryable(self):
        config = RetryConfig()
        assert config.is_retryable(429) is True
        assert config.is_retryable(500) is True
        assert config.is_retryable(200) is False
        assert config.is_retryable(401) is False


class TestInstagramGraphPublisher:
    """Tests for InstagramGraphPublisher class."""

    @pytest.fixture
    def mock_publisher(self, tmp_path):
        config = PublishingConfig(
            api_version=APIVersion.V27_0,
            storage=StorageConfig(
                type=StorageType.LOCAL_NGROK,
                base_url="https://example.ngrok-free.dev/media",
            ),
        )
        pub = InstagramGraphPublisher(
            access_token="test_access_token",
            ig_user_id="test_ig_user_id",
            config=config,
        )
        if pub._storage_adapter is not None:
            pub._storage_adapter.local_dir = tmp_path / "publish"
            pub._storage_adapter.local_dir.mkdir(parents=True, exist_ok=True)
        return pub

    @pytest.fixture
    def temp_video_file(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(b"\x00\x00\x00\x20ftypmp42\x00\x00\x00\x00mp42isom")
            f.write(b"\x00\x00\x01\x00")
            name = f.name
        yield name
        if os.path.exists(name):
            os.unlink(name)

    def test_publisher_initialization(self, mock_publisher):
        assert mock_publisher.access_token == "test_access_token"
        assert mock_publisher.ig_user_id == "test_ig_user_id"
        assert mock_publisher.api_version == APIVersion.V27_0

    def test_get_api_url(self, mock_publisher):
        url = mock_publisher.get_api_url("test_ig_user_id/media")
        assert "https://graph.facebook.com/v27.0" in url
        assert "test_ig_user_id/media" in url

    def test_validate_video_exists(self, mock_publisher):
        test_content = b"fake video content"
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(test_content)
            temp_path = f.name
        try:
            result = mock_publisher.validate_video(temp_path)
            assert result["valid"] is True
            assert result["size_bytes"] == len(test_content)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)

    def test_validate_video_not_exists(self, mock_publisher):
        with pytest.raises(ValueError, match="Video file not found"):
            mock_publisher.validate_video("/nonexistent/video.mp4")

    def test_validate_video_unsupported_format(self, mock_publisher):
        with tempfile.NamedTemporaryFile(suffix=".flv", delete=False) as f:
            f.write(b"fake video")
            temp_path = f.name
        try:
            with pytest.raises(ValueError, match="Unsupported video format"):
                mock_publisher.validate_video(temp_path)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)

    def test_upload_to_storage_local_ngrok(self, mock_publisher, temp_video_file):
        url = mock_publisher.upload_to_storage(temp_video_file, remote_name="reel_test.mp4")
        assert url == "https://example.ngrok-free.dev/media/reel_test.mp4"
        assert (mock_publisher._storage_adapter.local_dir / "reel_test.mp4").exists()

    @patch("httpx.Client.get")
    def test_get_media_container_status_success(self, mock_get, mock_publisher):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            "id": "creation_123",
            "status_code": "FINISHED",
        }
        mock_get.return_value = mock_response

        result = mock_publisher.get_media_container_status("creation_123")
        assert result["id"] == "creation_123"
        assert result["status_code"] == "FINISHED"
        call_kwargs = mock_get.call_args
        assert call_kwargs.kwargs["params"]["fields"] == "id,status,status_code"

    @patch("httpx.Client.get")
    def test_get_media_container_status_api_error(self, mock_get, mock_publisher):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            "error": {"message": "Invalid media ID", "code": 100}
        }
        mock_get.return_value = mock_response

        with pytest.raises(InstagramGraphAPIError):
            mock_publisher.get_media_container_status("invalid_media_id")

    @patch("httpx.Client.get")
    def test_wait_for_processing_accepts_status_code(self, mock_get, mock_publisher):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            "id": "creation_123",
            "status_code": "FINISHED",
        }
        mock_get.return_value = mock_response

        result = mock_publisher.wait_for_processing("creation_123", timeout=5)
        assert result["status_code"] == "FINISHED"

    @patch("httpx.Client.get")
    def test_wait_for_processing_error_falls_back_to_status_text(self, mock_get, mock_publisher):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            "id": "creation_123",
            "status_code": "ERROR",
            "status": "Video codec unsupported",
        }
        mock_get.return_value = mock_response

        with pytest.raises(InstagramGraphAPIError, match="Video codec unsupported"):
            mock_publisher.wait_for_processing("creation_123", timeout=5)

    @patch("httpx.Client.post")
    def test_create_media_container_success(self, mock_post, mock_publisher):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            "id": "creation_123",
            "status": "IN_PROGRESS",
            "media_type": "REELS",
        }
        mock_post.return_value = mock_response

        result = mock_publisher.create_media_container(
            video_url="https://example.ngrok-free.dev/media/test.mp4",
            caption="Test caption",
        )
        assert isinstance(result, MediaUploadResponse)
        assert result.id == "creation_123"
        call_kwargs = mock_post.call_args[1]
        assert call_kwargs["json"]["media_type"] == "REELS"
        assert call_kwargs["json"]["video_url"] == "https://example.ngrok-free.dev/media/test.mp4"
        assert call_kwargs["json"]["caption"] == "Test caption"

    @patch("httpx.Client.post")
    def test_publish_media_sends_creation_id(self, mock_post, mock_publisher):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {"id": "media_456", "state": "PUBLISHED"}
        mock_post.return_value = mock_response

        result = mock_publisher.publish_media("creation_123")
        assert isinstance(result, PublishResponse)
        assert result.id == "media_456"
        call_kwargs = mock_post.call_args[1]
        assert call_kwargs["json"]["creation_id"] == "creation_123"


class TestMakeRequestRetryLogic:
    """Tests for retry logic in _make_request method."""

    @pytest.fixture
    def publisher(self):
        return InstagramGraphPublisher(
            access_token="test_token",
            ig_user_id="test_user",
            retry_config=RetryConfig(max_attempts=3, base_delay_seconds=0.01, max_delay_seconds=0.05),
        )

    @patch("httpx.Client.get")
    def test_auth_error_no_retry(self, mock_get, publisher):
        mock_response = Mock()
        mock_response.status_code = 401
        mock_response.headers = {}
        mock_response.json.return_value = {
            "error": {"message": "Invalid access token", "code": 190}
        }
        mock_get.return_value = mock_response

        with pytest.raises(InstagramGraphAPIError):
            publisher._make_request("GET", "me")
        assert mock_get.call_count == 1

    @patch("httpx.Client.get")
    def test_rate_limit_error_retries(self, mock_get, publisher):
        mock_429 = Mock()
        mock_429.status_code = 429
        mock_429.headers = {}
        mock_429.json.return_value = {"error": {"message": "Rate limit exceeded", "code": 4}}

        mock_200 = Mock()
        mock_200.status_code = 200
        mock_200.headers = {}
        mock_200.json.return_value = {"id": "success"}

        mock_get.side_effect = [mock_429, mock_200]
        result = publisher._make_request("GET", "me")
        assert result["id"] == "success"
        assert mock_get.call_count == 2

    @patch("httpx.Client.get")
    def test_server_error_retries(self, mock_get, publisher):
        mock_500 = Mock()
        mock_500.status_code = 500
        mock_500.headers = {}
        mock_500.json.return_value = {"error": {"message": "Internal server error"}}

        mock_200 = Mock()
        mock_200.status_code = 200
        mock_200.headers = {}
        mock_200.json.return_value = {"id": "success"}

        mock_get.side_effect = [mock_500, mock_200]
        result = publisher._make_request("GET", "me")
        assert result["id"] == "success"

    @patch("httpx.Client.get")
    def test_max_attempts_reached(self, mock_get, publisher):
        mock_response = Mock()
        mock_response.status_code = 503
        mock_response.headers = {}
        mock_response.json.return_value = {"error": {"message": "Service unavailable"}}
        mock_get.return_value = mock_response

        with pytest.raises(InstagramGraphAPIError):
            publisher._make_request("GET", "me")
        assert mock_get.call_count == 3

    @patch("httpx.Client.get")
    def test_timeout_error_retries(self, mock_get, publisher):
        import httpx

        mock_get.side_effect = [
            httpx.TimeoutException("Request timed out"),
            Mock(status_code=200, headers={}, json=lambda: {"id": "success"}),
        ]
        result = publisher._make_request("GET", "me")
        assert result["id"] == "success"
        assert mock_get.call_count == 2


class TestPublishingOrchestrator:
    """Tests for PublishingOrchestrator class."""

    @pytest.fixture
    def publisher(self):
        return InstagramGraphPublisher(
            access_token="test_token",
            ig_user_id="test_user",
        )

    @pytest.fixture
    def orchestrator(self, publisher):
        from backend.publishing.publisher import PublishingOrchestrator
        return PublishingOrchestrator(publisher)

    @pytest.fixture
    def sample_job(self):
        return PublishingJob(
            source_uuid="test-source-uuid",
            target_account="test_account",
            processed_path="/fake/video.mp4",
            caption="Test caption",
            max_retries=3,
        )

    def test_can_retry_when_attempts_remaining(self, orchestrator, sample_job):
        sample_job.attempt = 1
        assert orchestrator.can_retry(sample_job) is True

    def test_cannot_retry_when_maxed_out(self, orchestrator, sample_job):
        sample_job.attempt = sample_job.max_retries
        assert orchestrator.can_retry(sample_job) is False

    def test_cannot_retry_when_completed(self, orchestrator, sample_job):
        sample_job.mark_published(
            media_url="https://example.com/video.mp4",
            permalink="https://instagram.com/p/test",
            instagram_media_id="media_123",
        )
        assert orchestrator.can_retry(sample_job) is False

    @patch.object(InstagramGraphPublisher, "upload_to_storage")
    @patch.object(InstagramGraphPublisher, "create_media_container")
    @patch.object(InstagramGraphPublisher, "wait_for_processing")
    @patch.object(InstagramGraphPublisher, "publish_media")
    @patch.object(InstagramGraphPublisher, "get_published_media_info")
    def test_process_job_success(
        self,
        mock_get_info,
        mock_publish,
        mock_wait,
        mock_create_container,
        mock_upload_storage,
        orchestrator,
        sample_job,
    ):
        mock_upload_storage.return_value = "https://example.com/video.mp4"
        mock_create_container.return_value = MediaUploadResponse(
            id="creation_123",
            state="PENDING",
            raw_data={"id": "creation_123"},
        )
        mock_wait.return_value = {"id": "creation_123", "status_code": "FINISHED"}
        mock_publish.return_value = PublishResponse(
            id="media_456",
            state="PUBLISHED",
            raw_data={"id": "media_456"},
        )
        mock_get_info.return_value = {
            "media_url": "https://example.com/video.mp4",
            "permalink": "https://instagram.com/p/test",
        }

        result = orchestrator.process_job(sample_job)
        assert result.success is True
        assert sample_job.creation_id == "creation_123"
        assert sample_job.instagram_media_id == "media_456"
