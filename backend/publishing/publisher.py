"""Instagram Graph API publisher implementation.

This module provides the core publishing functionality using the official
Meta Instagram Graph API with proper error handling, rate limiting, and retries.

Uses the video_url flow for Reels publishing:
1. Upload video to storage adapter (ngrok/S3/R2/Azure/GCS) -> public HTTPS URL
2. POST /{ig-user-id}/media with media_type=REELS, video_url, caption
3. Poll container status until FINISHED (handle ERROR, EXPIRED)
4. POST /{ig-user-id}/media_publish with creation_id
"""

import time
import json
import logging
import uuid
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Callable
from pathlib import Path
from dataclasses import dataclass, field
from enum import Enum

import httpx

from .models import (
    PublishingJob,
    PublishingResult,
    JobStatus,
    MediaUploadResponse,
    PublishResponse,
    InstagramGraphAPIError,
    MediaUploadRequest,
    MediaPublishRequest,
    APIVersion,
)

from .config import (
    PublishingConfig,
    StorageConfig,
    StorageType,
    StorageAdapter,
    get_storage_adapter,
    LocalNgrokAdapter,
)

from backend.common import (
    RetryConfig as CommonRetryConfig,
    RateLimitInfo as CommonRateLimitInfo,
    ErrorClassifier,
    ErrorClass,
    get_retry_delay,
)

logger = logging.getLogger(__name__)


class MediaStatus(str, Enum):
    """Media processing status from Instagram Graph API."""
    PENDING = "PENDING"
    FINISHED = "FINISHED"
    ERROR = "ERROR"
    EXPIRED = "EXPIRED"
    INVALID_MEDIA = "INVALID_MEDIA"


class PublishErrorCode(str, Enum):
    """Error codes for publishing failures."""
    UPLOAD_FAILED = "upload_failed"
    PROCESSING_FAILED = "processing_failed"
    PROCESSING_TIMEOUT = "processing_timeout"
    PUBLISH_FAILED = "publish_failed"
    VALIDATION_FAILED = "validation_failed"
    DAILY_LIMIT_EXCEEDED = "daily_limit_exceeded"
    STORAGE_UNAVAILABLE = "storage_unavailable"
    INTERNAL_ERROR = "internal_error"


@dataclass
class RateLimitInfo(CommonRateLimitInfo):
    """Rate limit information for API calls.

    Compatible with Instagram Graph API x-app-usage header.
    """
    remaining: int = 200
    reset_time: Optional[datetime] = None
    limit: int = 200


@dataclass
class RetryConfig(CommonRetryConfig):
    """Configuration for retry behavior."""
    max_attempts: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 60.0
    exponential_base: float = 2.0
    retry_on_status_codes: List[int] = field(default_factory=lambda: [429, 500, 502, 503, 504])

    def __post_init__(self):
        """Sync fields with parent class naming."""
        self.max_delay = self.max_delay_seconds
        self.initial_delay = self.base_delay_seconds
        self.multiplier = self.exponential_base
        self.jitter = 0.5

    def is_retryable(self, status_code: int) -> bool:
        """Check if a status code is retryable based on configured codes."""
        return status_code in self.retry_on_status_codes


class InstagramGraphPublisher:
    """Publisher for Instagram using the Graph API (video_url flow).

    This class handles:
    - Video upload to storage adapter (returns public HTTPS URL)
    - POST /{ig-user-id}/media with media_type=REELS, video_url, caption
    - Poll container status until FINISHED
    - POST /{ig-user-id}/media_publish with creation_id
    - Error handling and retries
    - Rate limit management
    - Daily publish limit enforcement

    Uses the official Instagram Graph API endpoints:
    - POST /{ig-user-id}/media - Create media container (video_url)
    - GET /{creation-id} - Check media status
    - POST /{ig-user-id}/media_publish - Publish media
    """

    # Default polling settings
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
        config: Optional[PublishingConfig] = None,
        retry_config: Optional[RetryConfig] = None,
        timeout: int = 60,
        daily_publish_tracker: Optional[Callable[[str], int]] = None,
    ):
        """Initialize the Instagram Graph API publisher.

        Args:
            access_token: Instagram Graph API access token.
            ig_user_id: Instagram Business/Creator user ID.
            config: PublishingConfig instance (loads from env if None).
            retry_config: Retry configuration for failed requests.
            timeout: HTTP request timeout in seconds.
            daily_publish_tracker: Callable(account_id) -> count published today.
        """
        self.access_token = access_token
        self.ig_user_id = ig_user_id
        self.config = config or PublishingConfig.load_from_env()
        self.retry_config = retry_config or RetryConfig()
        self.timeout = timeout
        self._daily_publish_tracker = daily_publish_tracker
        self._storage_adapter = self.config.get_storage_adapter()

        # Rate limit tracking
        self._rate_limit = RateLimitInfo()

    @property
    def api_base_url(self) -> str:
        """Get the API base URL from config."""
        return self.config.api_base_url

    @property
    def api_version(self) -> APIVersion:
        """Get the API version from config."""
        return self.config.api_version

    def get_api_url(self, endpoint: str) -> str:
        """Build full API URL for an endpoint."""
        return f"{self.api_base_url}/{self.api_version.value}/{endpoint}"

    def _check_daily_limit(self) -> bool:
        """Check if daily publish limit allows another post.

        Returns:
            True if under limit, False if at/exceeded limit.
        """
        if not self._daily_publish_tracker:
            return True

        today_count = self._daily_publish_tracker(self.ig_user_id)
        return today_count < self.config.daily_publish_cap

    def _increment_daily_count(self) -> None:
        """Increment the daily publish count (if tracker supports it)."""
        # The tracker is read-only in this implementation;
        # actual persistence is handled by the caller/database layer.
        pass

    def _make_request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Make an HTTP request to the Graph API with retry logic.

        Args:
            method: HTTP method (GET, POST).
            endpoint: API endpoint.
            params: Query parameters.
            data: Request body data.

        Returns:
            API response as dictionary.

        Raises:
            InstagramGraphAPIError: If the API returns an error.
        """
        url = self.get_api_url(endpoint)

        # Add access token to params
        if params is None:
            params = {}
        params['access_token'] = self.access_token

        headers = {
            'User-Agent': 'Instagram-AI-Publisher/1.0',
            'Accept': 'application/json',
            'Content-Type': 'application/json',
        }

        response = None
        max_delay = self.retry_config.max_delay_seconds

        with httpx.Client(timeout=self.timeout, verify=self.config.validate_ssl) as client:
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
                            json=data or {},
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
                    if attempt < self.retry_config.max_attempts:
                        delay = min(
                            self.retry_config.base_delay_seconds * (self.retry_config.exponential_base ** (attempt - 1)),
                            max_delay
                        )
                        time.sleep(delay)
                        continue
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

        # Check file size
        file_size = path.stat().st_size
        max_size = int(self.config.max_video_size_gb * 1024 * 1024 * 1024)
        if file_size > max_size:
            raise ValueError(f"Video too large: {file_size} bytes. Max: {max_size} bytes")

        return {'valid': True, 'size_bytes': file_size}

    def upload_to_storage(self, video_path: str, remote_name: Optional[str] = None) -> str:
        """Upload video to configured storage adapter and return public HTTPS URL.

        Args:
            video_path: Path to local video file.
            remote_name: Optional custom name for remote file.

        Returns:
            Public HTTPS URL of the uploaded video.

        Raises:
            ValueError: If no storage adapter configured.
            Exception: If upload fails.
        """
        if not self._storage_adapter:
            raise ValueError(
                "No storage adapter configured. Set INSTAGRAM_STORAGE_TYPE and related "
                "environment variables, or configure PublishingConfig.storage."
            )

        path = Path(video_path)
        if not remote_name:
            # Generate unique remote name
            remote_name = f"{uuid.uuid4().hex}_{path.name}"

        logger.info(f"Uploading {path.name} to {self.config.storage.type.value} storage...")
        video_url = self._storage_adapter.upload_file(path, remote_name)
        logger.info(f"Uploaded to: {video_url}")

        return video_url

    def create_media_container(
        self,
        video_url: str,
        caption: Optional[str] = None,
        media_type: str = "REELS",
        thumb_url: Optional[str] = None,
    ) -> MediaUploadResponse:
        """Create a media container using video_url (not file upload).

        Args:
            video_url: Public HTTPS URL of the video.
            caption: Optional caption for the media.
            media_type: Media type (REELS for Reels).
            thumb_url: Optional thumbnail URL.

        Returns:
            MediaUploadResponse with the creation_id.

        Raises:
            InstagramGraphAPIError: If the API request fails.
        """
        data = {
            'media_type': media_type,
            'video_url': video_url,
        }

        if caption:
            data['caption'] = caption.strip()

        if thumb_url:
            data['thumb_url'] = thumb_url

        # Add share_to_feed for Reels
        if media_type == "REELS":
            data['share_to_feed'] = True

        logger.info(f"Creating media container with video_url: {video_url[:100]}...")

        response = self._make_request(
            'POST',
            f'{self.ig_user_id}/media',
            data=data,
        )

        creation_id = response.get('id')
        if not creation_id:
            raise InstagramGraphAPIError(
                "Failed to get creation_id from media creation response",
                error_data=response,
            )

        logger.info(f"Media container created: {creation_id}")

        return MediaUploadResponse(
            id=creation_id,
            state=response.get('status', 'PENDING'),
            media_type=response.get('media_type'),
            raw_data=response,
        )

    def get_media_container_status(self, creation_id: str) -> Dict[str, Any]:
        """Get the status of a media container.

        Args:
            creation_id: The creation_id from create_media_container().

        Returns:
            Media status dictionary with 'status' field.

        Raises:
            InstagramGraphAPIError: If the request fails.
        """
        response = self._make_request(
            'GET',
            creation_id,
            params={
                'fields': 'id,status,status_code',
            },
        )
        return response

    def wait_for_processing(
        self,
        creation_id: str,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Wait for Instagram to finish processing the media container.

        Instagram processes containers asynchronously. This method polls until
        the media is ready to be published (status=FINISHED) or fails.

        Args:
            creation_id: The creation_id from create_media_container().
            timeout: Maximum time to wait in seconds (uses config default if None).

        Returns:
            Final media container status.

        Raises:
            InstagramGraphAPIError: If processing fails or times out.
        """
        start_time = time.time()
        timeout = timeout or self.config.validation_timeout_seconds

        while True:
            status_info = self.get_media_container_status(creation_id)
            status = (status_info.get('status_code') or status_info.get('status') or '').upper()

            logger.debug(f"Media container {creation_id} status: {status}")

            if status == MediaStatus.FINISHED.value:
                logger.info(f"Media container {creation_id} finished processing")
                return status_info

            elif status in (MediaStatus.ERROR.value, MediaStatus.INVALID_MEDIA.value):
                error_message = (
                    status_info.get('error_message')
                    or status_info.get('status')
                    or 'Media processing failed'
                )
                logger.error(f"Media container {creation_id} processing failed: {error_message}")
                raise InstagramGraphAPIError(
                    f"Media processing failed: {error_message}",
                    error_code=PublishErrorCode.PROCESSING_FAILED.value,
                )

            elif status == MediaStatus.EXPIRED.value:
                logger.error(f"Media container {creation_id} expired")
                raise InstagramGraphAPIError(
                    "Media container expired before processing completed",
                    error_code=PublishErrorCode.PROCESSING_FAILED.value,
                )

            if time.time() - start_time > timeout:
                logger.error(f"Media container {creation_id} processing timeout after {timeout}s")
                raise InstagramGraphAPIError(
                    f"Media processing timeout after {timeout} seconds",
                    error_code=PublishErrorCode.PROCESSING_TIMEOUT.value,
                )

            time.sleep(self.config.polling_interval_seconds)

    def publish_media(self, creation_id: str) -> PublishResponse:
        """Publish a media container to Instagram.

        Args:
            creation_id: The creation_id from create_media_container().

        Returns:
            PublishResponse with the media_id and status.

        Raises:
            InstagramGraphAPIError: If the publish fails.
        """
        data = {
            'creation_id': creation_id,
        }

        logger.info(f"Publishing media container: {creation_id}")

        response = self._make_request(
            'POST',
            f'{self.ig_user_id}/media_publish',
            data=data,
        )

        media_id = response.get('id')
        if not media_id:
            raise InstagramGraphAPIError(
                "Failed to get media_id from publish response",
                error_data=response,
            )

        logger.info(f"Media published successfully: {media_id}")

        return PublishResponse(
            id=media_id,
            state=response.get('state', 'PUBLISHED'),
            raw_data=response,
        )

    def get_published_media_info(self, media_id: str) -> Dict[str, Any]:
        """Get the published media information (URL, permalink, etc.).

        Args:
            media_id: The Instagram media ID from publish_media().

        Returns:
            Media info dictionary with media_url, permalink, etc.

        Raises:
            InstagramGraphAPIError: If the request fails.
        """
        response = self._make_request(
            'GET',
            media_id,
            params={
                'fields': 'id,media_type,media_url,permalink,caption,timestamp,media_product_type',
            },
        )
        return response

    def publish_reel(
        self,
        video_path: str,
        caption: Optional[str] = None,
        remote_name: Optional[str] = None,
        thumb_url: Optional[str] = None,
    ) -> PublishResponse:
        """Complete Reel publishing workflow.

        Args:
            video_path: Path to local video file.
            caption: Optional caption for the Reel.
            remote_name: Optional custom name for storage.
            thumb_url: Optional thumbnail URL.

        Returns:
            PublishResponse with published media details.

        Raises:
            InstagramGraphAPIError: If any step fails.
            ValueError: If video validation fails or daily limit exceeded.
        """
        # Check daily limit
        if not self._check_daily_limit():
            raise InstagramGraphAPIError(
                f"Daily publish limit ({self.config.daily_publish_cap}) exceeded",
                error_code=PublishErrorCode.DAILY_LIMIT_EXCEEDED.value,
            )

        # Validate video
        self.validate_video(video_path)

        # Upload to storage
        video_url = self.upload_to_storage(video_path, remote_name)

        # Create media container
        container = self.create_media_container(
            video_url=video_url,
            caption=caption,
            media_type="REELS",
            thumb_url=thumb_url,
        )

        # Wait for processing
        self.wait_for_processing(container.id)

        # Publish
        publish_response = self.publish_media(container.id)

        # Increment daily count
        self._increment_daily_count()

        return publish_response


class PublishingOrchestrator:
    """Orchestrates the publishing workflow for a job.

    Handles the complete flow from job submission to publication,
    including error handling, retries, and daily limit enforcement.
    """

    def __init__(
        self,
        publisher: InstagramGraphPublisher,
        daily_publish_tracker: Optional[Callable[[str], int]] = None,
    ):
        """Initialize the orchestrator.

        Args:
            publisher: InstagramGraphPublisher instance.
            daily_publish_tracker: Callable(account_id) -> count published today.
        """
        self.publisher = publisher
        self._daily_publish_tracker = daily_publish_tracker

    def process_job(
        self,
        job: PublishingJob,
        max_wait_time: int = 900,
    ) -> PublishingResult:
        """Process a publishing job through the complete workflow.

        Args:
            job: The publishing job to process.
            max_wait_time: Maximum time to wait for processing (seconds).

        Returns:
            PublishingResult with the outcome.
        """
        start_time = datetime.now()
        job.started_at = start_time
        job.attempt += 1

        try:
            # Check daily limit before starting
            if self._daily_publish_tracker:
                today_count = self._daily_publish_tracker(self.publisher.ig_user_id)
                if today_count >= self.publisher.config.daily_publish_cap:
                    job.mark_failed(
                        error_code=PublishErrorCode.DAILY_LIMIT_EXCEEDED.value,
                        error_message=f"Daily publish limit ({self.publisher.config.daily_publish_cap}) exceeded",
                    )
                    return PublishingResult(
                        success=False,
                        job_uuid=job.job_uuid,
                        error_message=f"Daily publish limit ({self.publisher.config.daily_publish_cap}) exceeded",
                        completed_at=job.completed_at,
                        job=job,
                    )

            # Step 1: Upload to storage and create media container
            job.mark_uploading()

            video_url = self.publisher.upload_to_storage(job.processed_path)
            container = self.publisher.create_media_container(
                video_url=video_url,
                caption=job.prepare_caption() if job.caption else None,
                media_type="REELS",
            )
            job.creation_id = container.id
            job.upload_response = container.raw_data
            job.ig_user_id = self.publisher.ig_user_id

            # Step 2: Wait for processing
            self.publisher.wait_for_processing(
                container.id,
                timeout=max_wait_time,
            )

            job.mark_upload_complete(
                creation_id=container.id,
                ig_user_id=self.publisher.ig_user_id,
            )

            # Step 3: Publish
            publish_response = self.publisher.publish_media(container.id)
            job.mark_processing()

            # Step 4: Get final status and URL
            media_info = self.publisher.get_published_media_info(publish_response.id)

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