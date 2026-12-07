"""Instagram Graph API publisher implementation.

This module provides the core publishing functionality using the official
Meta Instagram Graph API with proper error handling, rate limiting, and retries.
"""

import time
import json
import logging
import random
from datetime import datetime
from typing import Optional, Dict, Any, List, Callable
from pathlib import Path
from dataclasses import dataclass, field

import httpx

from .models import (
    PublishingJob,
    PublishingConfig,
    PublishingResult,
    JobStatus,
    JobResult,
    MediaUploadResponse,
    PublishResponse,
    PublishError,
    InstagramGraphAPIError,
    MediaUploadRequest,
    MediaPublishRequest,
    APIVersion,
)

from .database import PublishingDatabase
from backend.common import (
    RetryConfig as CommonRetryConfig,
    RateLimitInfo as CommonRateLimitInfo,
    ErrorClassifier,
    ErrorClass,
    is_retryable_status_code,
    extract_rate_limit_headers,
    parse_retry_after,
    get_retry_delay,
    should_retry,
)


logger = logging.getLogger(__name__)


# Re-export RetryConfig and RateLimitInfo for backward compatibility
# The model classes in publisher.py use slightly different field names than common/resilience.py
@dataclass
class RateLimitInfo(CommonRateLimitInfo):
    """Rate limit information for API calls.

    Compatible with Instagram Graph API x-app-usage header.
    Extends CommonRateLimitInfo to support Instagram-specific fields.
    """
    remaining: int = 200
    reset_time: Optional[datetime] = None
    limit: int = 200


@dataclass
class RetryConfig(CommonRetryConfig):
    """Configuration for retry behavior.

    Compatible interface with Instagram Graph API retry requirements.
    Compatible interface with Instagram Graph API retry requirements.
    """
    max_attempts: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 60.0
    exponential_base: float = 2.0
    retry_on_status_codes: List[int] = field(default_factory=lambda: [429, 500, 502, 503, 504])

    def __post_init__(self):
        """Sync fields with parent class naming."""
        # Ensure max_delay and jitter are set for parent class
        self.max_delay = self.max_delay_seconds
        self.initial_delay = self.base_delay_seconds
        self.multiplier = self.exponential_base
        self.jitter = 0.5  # Default jitter

    def is_retryable(self, status_code: int) -> bool:
        """Check if a status code is retryable based on configured codes."""
        return status_code in self.retry_on_status_codes


class InstagramGraphPublisher:
    """Publisher for Instagram using the Graph API.

    This class handles:
    - Video upload to Instagram servers
    - Publishing uploaded media
    - Error handling and retries
    - Rate limit management

    Uses the official Instagram Graph API endpoints:
    - POST /{ig-user-id}/media - Upload media
    - POST /{ig-user-id}/media_publish - Publish media
    """

    BASE_URL = "https://graph.facebook.com"

    # Media validation timeout (Instagram processes videos asynchronously)
    DEFAULT_VALIDATION_TIMEOUT = 600  # 10 minutes
    POLLING_INTERVAL = 15  # seconds

    # Supported video formats
    SUPPORTED_EXTENSIONS = {'.mp4', '.mov', '.avi', '.mkv', '.webm'}

    # Max video duration for reels (in seconds)
    MAX_REEL_DURATION = 180  # 3 minutes

    def __init__(
        self,
        access_token: str,
        ig_user_id: str,
        api_version: APIVersion = APIVersion.LATEST,
        retry_config: Optional[RetryConfig] = None,
        timeout: int = 60,
        validate_ssl: bool = True,
    ):
        """Initialize the Instagram Graph API publisher.

        Args:
            access_token: Instagram Graph API access token.
            ig_user_id: Instagram Business/Creator user ID.
            api_version: API version to use (string or APIVersion enum).
            retry_config: Retry configuration for failed requests.
            timeout: HTTP request timeout in seconds.
            validate_ssl: Whether to validate SSL certificates.
        """
        self.access_token = access_token
        self.ig_user_id = ig_user_id
        # Convert string to APIVersion enum if needed
        if isinstance(api_version, str):
            self.api_version = APIVersion(api_version)
        else:
            self.api_version = api_version
        self.retry_config = retry_config or RetryConfig()
        self.timeout = timeout
        self.validate_ssl = validate_ssl

        # Rate limit tracking
        self._rate_limit = RateLimitInfo()

    def get_api_url(self, endpoint: str) -> str:
        """Build full API URL for an endpoint."""
        return f"{self.BASE_URL}/{self.api_version.value}/{endpoint}"

    def _make_request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        files: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Make an HTTP request to the Graph API with retry logic.

        Args:
            method: HTTP method (GET, POST).
            endpoint: API endpoint.
            params: Query parameters.
            data: Request body data.
            files: Files to upload.

        Returns:
            API response as dictionary.

        Raises:
            InstagramGraphAPIError: If the API returns an error.
        """
        url = self.get_api_url(self.ig_user_id) + f"/{endpoint}"

        # Add access token to params
        if params is None:
            params = {}
        params['access_token'] = self.access_token

        headers = {
            'User-Agent': 'Instagram-AI-Publisher/1.0',
            'Accept': 'application/json',
        }

        max_delay = self.retry_config.max_delay_seconds
        response = None  # Initialize to fix defect #17 (dir() bug)

        with httpx.Client(timeout=self.timeout, verify=self.validate_ssl) as client:
            for attempt in range(1, self.retry_config.max_attempts + 1):
                try:
                    if method.upper() == 'GET':
                        response = client.get(
                            url,
                            params=params,
                            headers=headers,
                        )
                    else:  # POST
                        response = client.post(
                            url,
                            params=params,
                            data=data or {},
                            files=files,
                            headers=headers,
                        )

                    # Update rate limit info
                    self._update_rate_limit(response.headers)

                    if response.status_code == 200:
                        result = response.json()
                        if 'error' in result:
                            raise InstagramGraphAPIError.from_response(result)
                        return result

                    # Handle retries using ErrorClassifier
                    error_class = ErrorClassifier.classify(response.status_code)

                    if ErrorClassifier.is_retryable(error_class) and response.status_code in self.retry_config.retry_on_status_codes:
                        if attempt < self.retry_config.max_attempts:
                            delay = get_retry_delay(self.retry_config, attempt)
                            time.sleep(delay)
                            continue

                    # Non-retryable error
                    try:
                        error_data = response.json()
                    except Exception:
                        error_data = {'error': {'message': response.text}}

                    raise InstagramGraphAPIError.from_response(error_data, response.status_code)

                except httpx.TimeoutException as e:
                    # Check if error is retryable - timeout is retryable
                    if attempt < self.retry_config.max_attempts:
                        # Use a simple delay for timeouts
                        delay = min(
                            self.retry_config.base_delay_seconds * (self.retry_config.exponential_base ** (attempt - 1)),
                            max_delay
                        )
                        time.sleep(delay)
                        continue
                    # Fixed defect #17: use response variable instead of 'response' in dir()
                    http_status = response.status_code if response is not None else None
                    raise InstagramGraphAPIError(
                        f"Request timeout: {str(e)}",
                        http_status=http_status,
                    )

                except httpx.ConnectError as e:
                    if attempt < self.retry_config.max_attempts:
                        time.sleep(1)
                        continue
                    raise InstagramGraphAPIError(f"Connection error: {str(e)}")

        raise InstagramGraphAPIError("Max retry attempts exceeded")

    def _update_rate_limit(self, headers: Dict[str, str]) -> None:
        """Update rate limit info from response headers.

        Args:
            headers: HTTP response headers.
        """
        # Facebook Graph API rate limit headers
        if 'x-app-usage' in headers:
            try:
                usage = json.loads(headers['x-app-usage'])
                self._rate_limit.remaining = usage.get('remaining', self._rate_limit.remaining)
            except (json.JSONDecodeError, TypeError):
                pass

    def validate_video(self, video_path: str) -> Dict[str, Any]:
        """Validate a video file for publishing.

        Args:
            video_path: Path to the video file.

        Returns:
            Validation result dictionary.

        Raises:
            ValueError: If video is invalid.
        """
        path = Path(video_path)

        if not path.exists():
            raise ValueError(f"Video file not found: {video_path}")

        if path.suffix.lower() not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(f"Unsupported video format: {path.suffix}. Supported: {self.SUPPORTED_EXTENSIONS}")

        # Check file size (Instagram has limits)
        file_size = path.stat().st_size
        max_size = 4 * 1024 * 1024 * 1024  # 4GB
        if file_size > max_size:
            raise ValueError(f"Video too large: {file_size} bytes. Max: {max_size} bytes")

        return {'valid': True, 'size_bytes': file_size}

    def upload_media(
        self,
        video_path: str,
        caption: Optional[str] = None,
        media_type: str = "VIDEO",
    ) -> MediaUploadResponse:
        """Upload video to Instagram and create a media object.

        This uploads the video file and creates a media object ready for publishing.
        The media is not yet visible on the Instagram account.

        Args:
            video_path: Path to the video file.
            caption: Optional caption for the media.
            media_type: Media type (VIDEO, IMAGE).

        Returns:
            MediaUploadResponse with the creation_id.

        Raises:
            InstagramGraphAPIError: If the upload fails.
            ValueError: If video validation fails.
        """
        # Validate video first
        validation = self.validate_video(video_path)
        if not validation['valid']:
            raise ValueError("Video validation failed")

        # Read video file
        with open(video_path, 'rb') as f:
            video_bytes = f.read()

        # Generate a unique filename for upload
        video_filename = Path(video_path).name

        # Prepare the upload request
        files = {
            'video': (video_filename, video_bytes, 'video/mp4'),
        }

        data = {}
        if caption:
            data['caption'] = caption.strip()
        data['media_type'] = media_type

        # Make the upload request
        # Note: Instagram Graph API expects video file via media_url or local file upload
        # For simplicity, we'll use a direct upload approach

        response = self._make_request(
            'POST',
            'media',
            data=data,
            files=files,
        )

        creation_id = response.get('id')
        if not creation_id:
            raise InstagramGraphAPIError(
                "Failed to get creation_id from upload response",
                error_data=response,
            )

        return MediaUploadResponse(
            id=creation_id,
            state=response.get('state'),
            media_type=response.get('media_type'),
            raw_data=response,
        )

    def publish_media(
        self,
        creation_id: str,
        validate_only: bool = False,
    ) -> PublishResponse:
        """Publish a media object to Instagram.

        This makes the uploaded media visible on the Instagram account.

        Args:
            creation_id: The creation_id from upload_media().
            validate_only: If True, only validate without publishing.

        Returns:
            PublishResponse with the media_id and status.

        Raises:
            InstagramGraphAPIError: If the publish fails.
        """
        data = {
            'creation_id': creation_id,
        }
        if validate_only:
            data['validate_only'] = 'true'

        response = self._make_request(
            'POST',
            'media_publish',
            data=data,
        )

        media_id = response.get('id')
        if not media_id:
            raise InstagramGraphAPIError(
                "Failed to get media_id from publish response",
                error_data=response,
            )

        return PublishResponse(
            id=media_id,
            state=response.get('state'),
            raw_data=response,
        )

    def get_media_status(self, media_id: str) -> Dict[str, Any]:
        """Get the status of a media object.

        Args:
            media_id: The Instagram media ID.

        Returns:
            Media status dictionary.

        Raises:
            InstagramGraphAPIError: If the request fails.
        """
        response = self._make_request(
            'GET',
            media_id,
            params={
                'fields': 'id,media_type,media_url,permalink,status,caption,timestamp,media_product_type',
            },
        )

        return response

    def wait_for_publish_status(
        self,
        creation_id: str,
        timeout: int = None,
    ) -> Dict[str, Any]:
        """Wait for Instagram to finish processing the uploaded media.

        Instagram processes uploads asynchronously. This method polls until
        the media is ready to be published.

        Args:
            creation_id: The creation_id from upload.
            timeout: Maximum time to wait in seconds.

        Returns:
            Final media status.

        Raises:
            InstagramGraphAPIError: If processing fails or times out.
        """
        start_time = time.time()
        timeout = timeout or self.DEFAULT_VALIDATION_TIMEOUT

        while True:
            # Get the creation_id status
            response = self._make_request(
                'GET',
                creation_id,
                params={
                    'fields': 'id,status',
                },
            )

            status = response.get('status')

            if status == 'FINISHED':
                return response
            elif status in ('ERROR', 'INVALID_MEDIA'):
                error_code = response.get('status', 'unknown_error')
                error_message = response.get('error_message', 'Media processing failed')
                raise InstagramGraphAPIError(
                    f"Media processing failed: {error_message}",
                    error_code=error_code,
                )

            if time.time() - start_time > timeout:
                raise InstagramGraphAPIError(
                    f"Media processing timeout after {timeout} seconds",
                    error_code='timeout',
                )

            time.sleep(self.POLLING_INTERVAL)

    def complete_publish(
        self,
        creation_id: str,
        timeout: int = None,
    ) -> PublishResponse:
        """Upload, wait for processing, and publish in one operation.

        This is a convenience method that combines upload, wait, and publish.

        Args:
            creation_id: The creation_id from upload.
            timeout: Maximum time to wait for processing.

        Returns:
            PublishResponse with the published media details.
        """
        # Wait for processing
        self.wait_for_publish_status(creation_id, timeout)

        # Publish
        return self.publish_media(creation_id)


class PublishingOrchestrator:
    """Orchestrates the publishing workflow for a job.

    Handles the complete flow from job submission to publication,
    including error handling and retries.
    """

    def __init__(self, publisher: InstagramGraphPublisher):
        """Initialize the orchestrator.

        Args:
            publisher: InstagramGraphPublisher instance.
        """
        self.publisher = publisher
        self._validation_errors: List[str] = []

    def process_job(
        self,
        job: PublishingJob,
        max_wait_time: int = 900,
    ) -> PublishingResult:
        """Process a publishing job through the complete workflow.

        Args:
            job: The publishing job to process.
            max_wait_time: Maximum time to wait for processing.

        Returns:
            PublishingResult with the outcome.
        """
        start_time = datetime.now()
        job.started_at = start_time
        job.attempt += 1

        try:
            # Step 1: Upload media
            job.mark_uploading()

            upload_response = self.publisher.upload_media(
                video_path=job.processed_path,
                caption=job.prepare_caption() if job.caption else None,
            )
            job.creation_id = upload_response.id
            job.upload_response = upload_response.raw_data
            job.ig_user_id = self.publisher.ig_user_id

            # Step 2: Wait for processing
            self.publisher.wait_for_publish_status(
                upload_response.id,
                timeout=max_wait_time,
            )

            job.mark_upload_complete(
                creation_id=upload_response.id,
                ig_user_id=self.publisher.ig_user_id,
            )

            # Step 3: Publish
            publish_response = self.publisher.publish_media(upload_response.id)
            job.mark_processing()

            # Step 4: Get final status and URL
            media_info = self.publisher.get_media_status(publish_response.id)

            job.mark_published(
                media_url=media_info.get('media_url', ''),
                permalink=media_info.get('permalink', ''),
                instagram_media_id=publish_response.id,
            )
            job.publish_response = publish_response.raw_data

            return PublishingResult(
                success=True,
                job_uuid=job.job_uuid,
                media_id=publish_response.id,
                media_url=media_info.get('media_url'),
                permalink=media_info.get('permalink'),
                completed_at=job.completed_at,
                job=job,
            )

        except InstagramGraphAPIError as e:
            job.mark_failed(
                error_code=str(e.error_code or 'api_error'),
                error_message=str(e),
                fb_code=e.error_code,
            )
            return PublishingResult(
                success=False,
                job_uuid=job.job_uuid,
                error_message=str(e),
                completed_at=job.completed_at,
                job=job,
            )

        except Exception as e:
            job.mark_failed(
                error_code='internal_error',
                error_message=str(e),
            )
            return PublishingResult(
                success=False,
                job_uuid=job.job_uuid,
                error_message=str(e),
                completed_at=job.completed_at,
                job=job,
            )

    def can_retry(self, job: PublishingJob) -> bool:
        """Check if a job can be retried."""
        if job.is_completed():
            return False
        return job.attempt < job.max_retries