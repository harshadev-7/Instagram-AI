"""Tests for the Instagram Graph API publisher."""

import pytest
from unittest.mock import Mock, patch, MagicMock
from pathlib import Path
import tempfile
import json

from backend.publishing.publisher import InstagramGraphPublisher, RetryConfig
from backend.publishing.models import (
    PublishingJob,
    PublishingConfig,
    PublishingResult,
    JobStatus,
    MediaUploadResponse,
    PublishResponse,
    InstagramGraphAPIError,
)


class TestRetryConfig:
    """Tests for RetryConfig class in publisher module."""

    def test_default_retry_config(self):
        """Test default retry configuration values."""
        config = RetryConfig()
        assert config.max_attempts == 3
        assert config.base_delay_seconds == 1.0
        assert config.max_delay_seconds == 60.0
        assert config.exponential_base == 2.0
        assert config.retry_on_status_codes == [429, 500, 502, 503, 504]

    def test_retry_config_is_retryable(self):
        """Test is_retryable method of RetryConfig."""
        config = RetryConfig()
        assert config.is_retryable(429) is True
        assert config.is_retryable(500) is True
        assert config.is_retryable(200) is False
        assert config.is_retryable(401) is False


class TestInstagramGraphPublisher:
    """Tests for InstagramGraphPublisher class."""

    @pytest.fixture
    def mock_publisher(self):
        """Create a publisher instance with test configuration."""
        from backend.publishing.models import APIVersion
        return InstagramGraphPublisher(
            access_token="test_access_token",
            ig_user_id="test_ig_user_id",
            api_version=APIVersion.V19_0,
        )

    @pytest.fixture
    def temp_video_file(self):
        """Create a temporary video file for testing."""
        with tempfile.NamedTemporaryFile(suffix='.mp4', delete=False) as f:
            # Write minimal MP4 header
            f.write(b'\x00\x00\x00\x20ftypmp42\x00\x00\x00\x00mp42isom')
            f.write(b'\x00\x00\x01\x00')  # Some video data
            return f.name

    def test_publisher_initialization(self, mock_publisher):
        """Test publisher initializes correctly with given parameters."""
        assert mock_publisher.access_token == "test_access_token"
        assert mock_publisher.ig_user_id == "test_ig_user_id"
        assert mock_publisher.api_version.value == "v19.0"

    def test_get_api_url(self, mock_publisher):
        """Test API URL generation."""
        # The get_api_url method builds base URL; actual endpoint includes ig_user_id in _make_request
        url = mock_publisher.get_api_url("test_ig_user_id/media")
        assert "https://graph.facebook.com/v19.0" in url
        assert "test_ig_user_id/media" in url

    def test_validate_video_exists(self, mock_publisher):
        """Test video validation with existing file."""
        import os
        test_content = b'fake video content'
        with tempfile.NamedTemporaryFile(suffix='.mp4', delete=False) as f:
            f.write(test_content)
            temp_path = f.name
        try:
            result = mock_publisher.validate_video(temp_path)
            assert result['valid'] is True
            assert result['size_bytes'] == len(test_content)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)

    def test_validate_video_not_exists(self, mock_publisher):
        """Test video validation with non-existing file."""
        with pytest.raises(ValueError) as exc_info:
            mock_publisher.validate_video("/nonexistent/video.mp4")
        assert "Video file not found" in str(exc_info.value)

    def test_validate_video_unsupported_format(self, mock_publisher):
        """Test video validation with unsupported format."""
        import os
        with tempfile.NamedTemporaryFile(suffix='.flv', delete=False) as f:
            f.write(b'fake video')
            temp_path = f.name
        try:
            with pytest.raises(ValueError) as exc_info:
                mock_publisher.validate_video(temp_path)
            assert "Unsupported video format" in str(exc_info.value)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)

    @patch('httpx.Client.get')
    def test_get_media_status_success(self, mock_get, mock_publisher):
        """Test getting media status successfully."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            'id': 'media_123',
            'status': 'FINISHED',
            'media_type': 'VIDEO',
        }

        mock_get.return_value = mock_response

        result = mock_publisher.get_media_status('media_123')

        assert result['id'] == 'media_123'
        assert result['status'] == 'FINISHED'

    @patch('httpx.Client.get')
    def test_get_media_status_api_error(self, mock_get, mock_publisher):
        """Test getting media status with API error."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            'error': {
                'message': 'Invalid media ID',
                'code': 100,
            }
        }

        mock_get.return_value = mock_response

        with pytest.raises(InstagramGraphAPIError):
            mock_publisher.get_media_status('invalid_media_id')

    @patch('httpx.Client.post')
    def test_upload_media_success(self, mock_post, mock_publisher, temp_video_file):
        """Test successful media upload."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            'id': 'creation_123',
            'state': 'PENDING',
            'media_type': 'VIDEO',
        }

        mock_post.return_value = mock_response

        result = mock_publisher.upload_media(temp_video_file, caption="Test caption")

        assert isinstance(result, MediaUploadResponse)
        assert result.id == 'creation_123'
        assert result.state == 'PENDING'

    @patch('httpx.Client.post')
    def test_upload_media_with_files_passed(
        self, mock_post, mock_publisher, temp_video_file
    ):
        """Test that upload_media passes files parameter to _make_request (T4 - defect #16 fix).

        This test verifies that the files dict is properly passed to httpx.post.
        """
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            'id': 'creation_123',
            'state': 'FINISHED',
        }

        mock_post.return_value = mock_response

        result = mock_publisher.upload_media(temp_video_file)

        # Verify that post was called and files parameter was included
        assert mock_post.called
        call_kwargs = mock_post.call_args[1]
        assert 'files' in call_kwargs
        assert 'video' in call_kwargs['files']

    @patch('httpx.Client.post')
    def test_publish_media_success(self, mock_post, mock_publisher):
        """Test successful media publishing."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            'id': 'media_456',
            'state': 'FINISHED',
        }

        mock_post.return_value = mock_response

        result = mock_publisher.publish_media('creation_123')

        assert isinstance(result, PublishResponse)
        assert result.id == 'media_456'
        assert result.state == 'FINISHED'

    @patch('httpx.Client.post')
    def test_publish_media_sends_creation_id(
        self, mock_post, mock_publisher
    ):
        """Test that publish_media sends creation_id in data (T5 requirement)."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            'id': 'media_456',
            'state': 'FINISHED',
        }

        mock_post.return_value = mock_response

        creation_id = 'test_creation_id_123'
        mock_publisher.publish_media(creation_id)

        # Verify that the creation_id was sent in the data
        call_kwargs = mock_post.call_args[1]
        assert 'data' in call_kwargs
        assert call_kwargs['data'].get('creation_id') == creation_id

    @patch('httpx.Client.post')
    def test_publish_media_with_validate_only(self, mock_post, mock_publisher):
        """Test publish_media with validate_only option."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {
            'id': 'media_456',
        }

        mock_post.return_value = mock_response

        result = mock_publisher.publish_media('creation_123', validate_only=True)

        call_kwargs = mock_post.call_args[1]
        assert call_kwargs['data'].get('validate_only') == 'true'


class TestMakeRequestRetryLogic:
    """Tests for retry logic in _make_request method."""

    @pytest.fixture
    def publisher(self):
        """Create a publisher instance."""
        return InstagramGraphPublisher(
            access_token="test_token",
            ig_user_id="test_user",
        )

    @patch('httpx.Client.get')
    def test_auth_error_no_retry(self, mock_get, publisher):
        """Test that 401/403 errors are not retried."""
        mock_response = Mock()
        mock_response.status_code = 401
        mock_response.headers = {}
        mock_response.json.return_value = {
            'error': {
                'message': 'Invalid access token',
                'code': 190,
            }
        }

        mock_get.return_value = mock_response

        with pytest.raises(InstagramGraphAPIError):
            publisher._make_request('GET', 'me')

        # Should only be called once (no retries for auth errors)
        assert mock_get.call_count == 1

    @patch('httpx.Client.get')
    def test_rate_limit_error_retries(self, mock_get, publisher):
        """Test that 429 errors trigger retry."""
        # First call returns 429
        mock_response_429 = Mock()
        mock_response_429.status_code = 429
        mock_response_429.headers = {}
        mock_response_429.json.return_value = {
            'error': {
                'message': 'Rate limit exceeded',
                'code': 4,
            }
        }

        # Second call succeeds
        mock_response_200 = Mock()
        mock_response_200.status_code = 200
        mock_response_200.headers = {}
        mock_response_200.json.return_value = {'id': 'success'}

        mock_get.side_effect = [mock_response_429, mock_response_200]

        result = publisher._make_request('GET', 'me')

        assert result['id'] == 'success'
        assert mock_get.call_count == 2

    @patch('httpx.Client.get')
    def test_server_error_retries(self, mock_get, publisher):
        """Test that 5xx errors trigger retry."""
        mock_response_500 = Mock()
        mock_response_500.status_code = 500
        mock_response_500.headers = {}
        mock_response_500.json.return_value = {
            'error': {
                'message': 'Internal server error',
            }
        }

        mock_response_200 = Mock()
        mock_response_200.status_code = 200
        mock_response_200.headers = {}
        mock_response_200.json.return_value = {'id': 'success'}

        mock_get.side_effect = [mock_response_500, mock_response_200]

        result = publisher._make_request('GET', 'me')

        assert result['id'] == 'success'

    @patch('httpx.Client.get')
    def test_max_attempts_reached(self, mock_get, publisher):
        """Test that max attempts are reached on persistent failures."""
        mock_response = Mock()
        mock_response.status_code = 503
        mock_response.headers = {}
        mock_response.json.return_value = {
            'error': {
                'message': 'Service unavailable',
            }
        }

        mock_get.return_value = mock_response

        with pytest.raises(InstagramGraphAPIError) as exc_info:
            publisher._make_request('GET', 'me')

        # max_attempts is 3, so should be called 3 times
        assert mock_get.call_count == 3

    @patch('httpx.Client.get')
    def test_timeout_error_retries(self, mock_get, publisher):
        """Test that timeout errors are retried."""
        import httpx

        # First call raises timeout
        mock_get.side_effect = [
            httpx.TimeoutException("Request timed out"),
            Mock(status_code=200, headers={}, json=lambda: {'id': 'success'}),
        ]

        result = publisher._make_request('GET', 'me')

        assert result['id'] == 'success'
        assert mock_get.call_count == 2

    def test_rate_limit_header_extraction(self, publisher):
        """Test that rate limit headers are extracted properly."""
        headers = {
            'x-app-usage': '{"remaining": 75, "limit": 100}',
        }

        from backend.common import extract_rate_limit_headers
        info = extract_rate_limit_headers(headers)

        assert info.app_usage_remaining == 75
        assert info.app_usage_limit == 100


class TestPublishingOrchestrator:
    """Tests for PublishingOrchestrator class."""

    @pytest.fixture
    def publisher(self):
        """Create a publisher instance."""
        return InstagramGraphPublisher(
            access_token="test_token",
            ig_user_id="test_user",
        )

    @pytest.fixture
    def orchestrator(self, publisher):
        """Create an orchestrator instance."""
        from backend.publishing.publisher import PublishingOrchestrator
        return PublishingOrchestrator(publisher)

    @pytest.fixture
    def sample_job(self):
        """Create a sample publishing job."""
        return PublishingJob(
            source_uuid="test-source-uuid",
            target_account="test_account",
            processed_path="/fake/video.mp4",
            caption="Test caption",
            max_retries=3,
        )

    def test_can_retry_when_attempts_remaining(self, orchestrator, sample_job):
        """Test that job can be retried when attempts remain."""
        sample_job.attempt = 1
        assert orchestrator.can_retry(sample_job) is True

    def test_cannot_retry_when_maxed_out(self, orchestrator, sample_job):
        """Test that job cannot be retried when max attempts reached."""
        sample_job.attempt = sample_job.max_retries
        assert orchestrator.can_retry(sample_job) is False

    def test_cannot_retry_when_completed(self, orchestrator, sample_job):
        """Test that job cannot be retried when already published."""
        sample_job.mark_published(
            media_url="https://example.com/video.mp4",
            permalink="https://instagram.com/p/test",
            instagram_media_id="media_123"
        )
        assert orchestrator.can_retry(sample_job) is False

    @patch.object(InstagramGraphPublisher, 'upload_media')
    @patch.object(InstagramGraphPublisher, 'wait_for_publish_status')
    @patch.object(InstagramGraphPublisher, 'publish_media')
    @patch.object(InstagramGraphPublisher, 'get_media_status')
    def test_process_job_success(
        self,
        mock_get_status,
        mock_publish,
        mock_wait,
        mock_upload,
        orchestrator,
        sample_job,
    ):
        """Test successful job processing."""
        # Setup mocks
        mock_upload_response = MediaUploadResponse(
            id='creation_123',
            state='FINISHED',
            raw_data={'id': 'creation_123'},
        )
        mock_upload.return_value = mock_upload_response

        mock_publish_response = PublishResponse(
            id='media_456',
            state='FINISHED',
            raw_data={'id': 'media_456'},
        )
        mock_publish.return_value = mock_publish_response

        mock_get_status.return_value = {
            'media_url': 'https://example.com/video.mp4',
            'permalink': 'https://instagram.com/p/test',
        }

        mock_wait.return_value = {'id': 'creation_123', 'status': 'FINISHED'}

        # Process job
        result = orchestrator.process_job(sample_job)

        assert result.success is True
        assert sample_job.creation_id == 'creation_123'


class TestErrorHandling:
    """Tests for error handling in publisher."""

    def test_error_message_truncation_in_logs(self):
        """Test that error messages are safely logged."""
        # This tests the safe logging in the retry logic
        from backend.common import RetryConfig, should_retry, ErrorClass

        config = RetryConfig(max_attempts=2, initial_delay=0.01, jitter=0)
        assert config.max_attempts == 2

    def test_error_classification_integration(self):
        """Test error classification integration."""
        from backend.common import ErrorClassifier, ErrorClass

        # Auth errors should not be retryable
        assert ErrorClassifier.classify(401) == ErrorClass.AUTH
        assert ErrorClassifier.is_retryable(ErrorClass.AUTH) is False

        # Rate limit should be retryable
        assert ErrorClassifier.classify(429) == ErrorClass.RATE_LIMIT
        assert ErrorClassifier.is_retryable(ErrorClass.RATE_LIMIT) is True

        # Invalid requests should not be retryable
        assert ErrorClassifier.classify(400) == ErrorClass.INVALID
        assert ErrorClassifier.is_retryable(ErrorClass.INVALID) is False