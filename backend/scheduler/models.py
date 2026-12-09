"""Pydantic models for scheduler job tracking.

This module defines data models for:
- Scheduler job scheduling and tracking
- Retry policies with exponential backoff
- Job states and transitions
- Timezone-aware scheduling
"""

from enum import Enum
from datetime import datetime, timedelta, timezone
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Optional, Dict, Any, List
import uuid
import zoneinfo


class SchedulerJobStatus(str, Enum):
    """Status of a scheduler job."""
    SCHEDULED = "scheduled"  # Job is scheduled for future execution
    QUEUED = "queued"  # Job is ready to be picked up by executor
    RUNNING = "running"  # Job is currently being executed
    COMPLETED = "completed"  # Job completed successfully
    FAILED = "failed"  # Job failed after all retries
    CANCELLED = "cancelled"  # Job was cancelled


class SchedulerJobResult(str, Enum):
    """Result of a scheduler job."""
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"


class RetryPolicy(str, Enum):
    """Retry policy for failed jobs."""
    EXPONENTIAL = "exponential"  # Exponential backoff
    FIXED = "fixed"  # Fixed delay
    LINEAR = "linear"  # Linear increase
    NONE = "none"  # No retries


class SchedulerJob(BaseModel):
    """A scheduler job for scheduled publishing operations.

    This model tracks the complete lifecycle of a scheduled job:
    1. Initial creation with scheduling time
    2. Job pickup from queue
    3. Execution and monitoring
    4. Completion with result or error
    """
    id: Optional[int] = None  # Database ID
    job_uuid: str = Field(default_factory=lambda: str(uuid.uuid4()))

    # Job source information
    source_uuid: str  # References VideoSource.uuid
    target_account: str  # Instagram handle of target account
    processed_path: str  # Path to the processed video file

    # Publishing configuration
    caption: str = ""
    hashtags: List[str] = Field(default_factory=list)
    location_id: Optional[str] = None
    thumbnail_url: Optional[str] = None

    # Scheduling
    scheduled_time: datetime  # When to execute the job
    actual_start_time: Optional[datetime] = None  # When job started executing
    completed_at: Optional[datetime] = None  # When job completed

    # Retry configuration
    max_retries: int = 3
    retry_policy: RetryPolicy = RetryPolicy.EXPONENTIAL
    base_retry_delay_seconds: int = 60  # Base delay for exponential backoff
    max_retry_delay_seconds: int = 3600  # Maximum delay cap (1 hour)

    # Database metadata
    created_at: Optional[datetime] = None  # When job was created in DB

    # Job execution state
    status: SchedulerJobStatus = SchedulerJobStatus.SCHEDULED
    attempt: int = 1
    result: Optional[SchedulerJobResult] = None

    # Error tracking
    error_message: Optional[str] = None
    error_code: Optional[str] = None

    # Published content details
    posted_media_url: Optional[str] = None
    media_permalink: Optional[str] = None
    instagram_media_id: Optional[str] = None

    # Account validation
    account_validated: bool = False  # Whether account was validated before scheduling
    account_validation_error: Optional[str] = None

    # Timezone support
    scheduling_timezone: Optional[str] = None  # IANA timezone name for display purposes
    original_local_time: Optional[datetime] = None  # Original local time before UTC conversion

    @field_validator('target_account')
    @classmethod
    def validate_account(cls, v: str) -> str:
        """Normalize and validate target account handle."""
        if not v or not v.strip():
            raise ValueError("target_account cannot be empty")
        return v.lstrip('@').lower()

    @field_validator('scheduled_time')
    @classmethod
    def validate_scheduled_time(cls, v: datetime) -> datetime:
        """Validate that scheduled time is a valid datetime."""
        # Allow past times for "now" scheduling scenarios
        return v

    @model_validator(mode='after')
    def validate_retries_positive(self) -> 'SchedulerJob':
        """Validate retry values."""
        if self.max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        if self.base_retry_delay_seconds < 0:
            raise ValueError("base_retry_delay_seconds must be non-negative")
        if self.max_retry_delay_seconds < self.base_retry_delay_seconds:
            raise ValueError("max_retry_delay_seconds must be >= base_retry_delay_seconds")
        return self

    def is_completed(self) -> bool:
        """Check if job is in a completed state."""
        return self.status in (SchedulerJobStatus.COMPLETED, SchedulerJobStatus.FAILED, SchedulerJobStatus.CANCELLED)

    def is_ready_to_run(self) -> bool:
        """Check if job is ready to be executed."""
        if self.status != SchedulerJobStatus.SCHEDULED:
            return False
        now = datetime.now()
        scheduled = self.scheduled_time
        # If scheduled_time is timezone-aware, compare with UTC now
        if scheduled.tzinfo is not None:
            now = datetime.now(timezone.utc)
        return now >= scheduled

    def can_retry(self) -> bool:
        """Check if job can be retried."""
        if self.is_completed():
            return False
        return self.attempt <= self.max_retries

    def calculate_next_retry_delay(self) -> int:
        """Calculate the delay before next retry based on policy.

        Returns:
            Number of seconds to wait before next retry.
        """
        if not self.can_retry():
            return 0

        if self.retry_policy == RetryPolicy.NONE:
            return 0

        if self.retry_policy == RetryPolicy.FIXED:
            return self.base_retry_delay_seconds

        if self.retry_policy == RetryPolicy.LINEAR:
            delay = self.base_retry_delay_seconds * self.attempt
            return min(delay, self.max_retry_delay_seconds)

        # Exponential backoff
        delay = self.base_retry_delay_seconds * (2 ** (self.attempt - 1))
        return min(delay, self.max_retry_delay_seconds)

    def get_next_attempt_time(self) -> datetime:
        """Get the time for the next retry attempt.

        Returns:
            datetime when the next attempt should be made.
        """
        delay = self.calculate_next_retry_delay()
        now = datetime.now(timezone.utc)
        return now + timedelta(seconds=delay)

    def mark_queued(self) -> None:
        """Mark job as queued for execution."""
        self.status = SchedulerJobStatus.QUEUED
        self.actual_start_time = datetime.now(timezone.utc)

    def mark_running(self) -> None:
        """Mark job as currently running."""
        self.status = SchedulerJobStatus.RUNNING
        if not self.actual_start_time:
            self.actual_start_time = datetime.now(timezone.utc)

    def mark_completed(self) -> None:
        """Mark job as completed successfully."""
        self.status = SchedulerJobStatus.COMPLETED
        self.result = SchedulerJobResult.SUCCESS
        self.completed_at = datetime.now(timezone.utc)

    def mark_failed(self, error_message: str, error_code: Optional[str] = None) -> None:
        """Mark job as failed with error details."""
        self.status = SchedulerJobStatus.FAILED
        self.result = SchedulerJobResult.FAILED
        self.error_message = error_message
        self.error_code = error_code
        self.completed_at = datetime.now(timezone.utc)

    def mark_cancelled(self, reason: Optional[str] = None) -> None:
        """Mark job as cancelled."""
        self.status = SchedulerJobStatus.CANCELLED
        self.result = SchedulerJobResult.CANCELLED
        self.error_message = reason or "Job was cancelled"
        self.completed_at = datetime.now(timezone.utc)

    def get_local_time(self) -> Optional[datetime]:
        """Get the scheduled time in the original timezone (if specified).

        Returns:
            Local time in the job's timezone, or None if no timezone is set.
        """
        if not self.scheduling_timezone or not self.original_local_time:
            return None
        try:
            tz = zoneinfo.ZoneInfo(self.scheduling_timezone)
            return self.scheduled_time.astimezone(tz)
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            return None

    def validate_timezone(self, tz_name: str) -> bool:
        """Validate an IANA timezone name.

        Args:
            tz_name: IANA timezone name (e.g., 'Asia/Kolkata', 'America/New_York')

        Returns:
            True if valid, False otherwise.
        """
        try:
            zoneinfo.ZoneInfo(tz_name)
            return True
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            return False

    def is_dst_transition_time(self, local_time: datetime, tz_name: str) -> str:
        """Check if a local time is in a DST transition.

        Args:
            local_time: Local datetime (may be ambiguous or nonexistent)
            tz_name: IANA timezone name

        Returns:
            'nonexistent' during spring-forward gap
            'ambiguous' during fall-back overlap
            'valid' for normal times
            'error' if timezone is invalid
        """
        try:
            tz = zoneinfo.ZoneInfo(tz_name)

            # Create timezone-aware datetimes with fold=0 and fold=1
            fold0 = local_time.replace(tzinfo=tz, fold=0)
            fold1 = local_time.replace(tzinfo=tz, fold=1)

            # Get the UTC offsets
            offset0 = fold0.utcoffset()
            offset1 = fold1.utcoffset()

            # If offsets are the same, time is valid (no DST transition issue)
            if offset0 == offset1:
                return 'valid'

            # Different offsets indicate a DST transition boundary
            # We need to distinguish between:
            # - Ambiguous: fall-back - the wall-clock time exists twice (two valid moments)
            # - Nonexistent: spring-forward - the wall-clock time doesn't exist at all

            # Key insight: For ambiguous times, both fold=0 and fold=1 correctly
            # round-trip back to the same wall-clock time.
            # For nonexistent times, neither fold value gives the intended wall-clock time.

            from datetime import timezone as tz_timezone

            # Convert to UTC and back to see what we actually get
            utc0 = fold0.astimezone(tz_timezone.utc)
            utc1 = fold1.astimezone(tz_timezone.utc)

            # Round-trip through UTC to get the actual wall-clock time
            roundtrip0 = utc0.astimezone(tz).replace(tzinfo=None)
            roundtrip1 = utc1.astimezone(tz).replace(tzinfo=None)

            # If both round-trips preserve the original time, it's ambiguous (fall-back)
            if roundtrip0 == local_time and roundtrip1 == local_time:
                return 'ambiguous'

            # Otherwise, the time is nonexistent (spring-forward gap)
            return 'nonexistent'
        except (zoneinfo.ZoneInfoNotFoundError, ValueError, Exception):
            return 'error'

    def prepare_caption(self) -> str:
        """Prepare the caption with hashtags."""
        if not self.caption:
            return ""
        caption = self.caption
        if self.hashtags:
            hashtag_str = " ".join(f"#{h}" if not h.startswith('#') else h for h in self.hashtags)
            caption = f"{caption}\n\n{hashtag_str}"
        return caption


class SchedulerJobConfig(BaseModel):
    """Configuration for a scheduler job submission."""
    source_uuid: str
    target_account: str
    processed_path: str
    scheduled_time: datetime

    # Optional publishing parameters
    caption: str = ""
    hashtags: List[str] = Field(default_factory=list)
    location_id: Optional[str] = None
    thumbnail_url: Optional[str] = None

    # Retry configuration
    max_retries: int = 3
    retry_policy: RetryPolicy = RetryPolicy.EXPONENTIAL
    base_retry_delay_seconds: int = 60
    max_retry_delay_seconds: int = 3600

    # Timezone configuration
    timezone: Optional[str] = None  # IANA timezone name for user-provided local time

    @field_validator('target_account')
    @classmethod
    def validate_account(cls, v: str) -> str:
        """Normalize and validate target account handle."""
        if not v or not v.strip():
            raise ValueError("target_account cannot be empty")
        return v.lstrip('@').lower()

    @field_validator('scheduled_time')
    @classmethod
    def validate_scheduled_time(cls, v: datetime) -> datetime:
        """Validate that scheduled time is in the future or now.

        Accepts both naive and timezone-aware datetimes.
        Naive datetimes are assumed to be UTC.
        """
        if v.tzinfo is None:
            # Naive datetime - compare with naive UTC now
            if v < datetime.now(timezone.utc).replace(tzinfo=None):
                raise ValueError("scheduled_time must be in the future")
        else:
            # Timezone-aware datetime - convert to UTC for comparison
            if v < datetime.now(timezone.utc):
                raise ValueError("scheduled_time must be in the future")
        return v

    @field_validator('timezone')
    @classmethod
    def validate_timezone(cls, v: Optional[str]) -> Optional[str]:
        """Validate IANA timezone name."""
        if v is None:
            return v
        try:
            zoneinfo.ZoneInfo(v)
            return v
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"Invalid timezone: {v}. Use an IANA timezone name like 'Asia/Kolkata' or 'America/New_York'")

    def convert_to_utc(self) -> datetime:
        """Convert the scheduled time from local to UTC if timezone is specified.

        Returns:
            UTC datetime for scheduling.

        Raises:
            ValueError: If timezone conversion fails or time is invalid.
        """
        if not self.timezone:
            # No timezone specified - assume already UTC
            return self.scheduled_time

        tz = zoneinfo.ZoneInfo(self.timezone)

        # Make the local time timezone-aware
        local_time = self.scheduled_time

        # Check for DST transitions using UTC round-trip approach
        try:
            if local_time.tzinfo is None:
                # Naive local time - check for DST transition issues first
                # Use the same UTC round-trip approach as is_dst_transition_time()

                # Create timezone-aware datetimes with fold=0 and fold=1
                fold0 = local_time.replace(tzinfo=tz, fold=0)
                fold1 = local_time.replace(tzinfo=tz, fold=1)

                # Get the UTC offsets
                offset0 = fold0.utcoffset()
                offset1 = fold1.utcoffset()

                if offset0 != offset1:
                    # Different offsets indicate a DST transition boundary
                    # Convert to UTC and back to see what we actually get
                    utc0 = fold0.astimezone(timezone.utc)
                    utc1 = fold1.astimezone(timezone.utc)

                    # Round-trip through UTC to get the actual wall-clock time
                    roundtrip0 = utc0.astimezone(tz).replace(tzinfo=None)
                    roundtrip1 = utc1.astimezone(tz).replace(tzinfo=None)

                    # If both round-trips preserve the original time, it's ambiguous (fall-back)
                    if roundtrip0 == local_time and roundtrip1 == local_time:
                        raise ValueError(
                            f"Ambiguous local time {local_time} during daylight-saving fall-back transition in {self.timezone}. "
                            "Specify time with explicit timezone or use a different minute/hour."
                        )

                    # Otherwise, the time is nonexistent (spring-forward gap)
                    raise ValueError(
                        f"Nonexistent local time {local_time} during daylight-saving spring-forward transition in {self.timezone}. "
                        "This time does not exist in the specified timezone."
                    )

                # Normal time - offsets are the same
                localized = local_time.replace(tzinfo=tz)
                utc_time = localized.astimezone(timezone.utc)
            else:
                # Already timezone-aware - convert to UTC
                utc_time = local_time.astimezone(timezone.utc)

        except zoneinfo.ZoneInfoNotFoundError as e:
            raise ValueError(f"Timezone conversion error: {e}")

        return utc_time


class SchedulerResult(BaseModel):
    """Result of a scheduler operation."""
    success: bool
    job_uuid: str
    job_status: SchedulerJobStatus
    scheduled_time: datetime
    error_message: Optional[str] = None

    # Published content details
    posted_media_url: Optional[str] = None
    media_permalink: Optional[str] = None
    instagram_media_id: Optional[str] = None

    # Full job record
    job: Optional[SchedulerJob] = None


class SchedulerStats(BaseModel):
    """Statistics about scheduled jobs."""
    total_jobs: int
    scheduled_count: int
    queued_count: int
    running_count: int
    completed_count: int
    failed_count: int
    cancelled_count: int
    by_account: Dict[str, int]

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "total_jobs": 100,
                "scheduled_count": 20,
                "queued_count": 5,
                "running_count": 3,
                "completed_count": 65,
                "failed_count": 5,
                "cancelled_count": 2,
                "by_account": {"account1": 30, "account2": 25},
            }
        }
    )