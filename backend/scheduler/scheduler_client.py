"""High-level scheduler client for job scheduling operations.

This module provides the SchedulerClient class which offers a simplified
interface for submitting, tracking, and managing scheduled publishing jobs.
"""

from datetime import datetime, timezone as tz_timezone
from typing import Optional, Dict, Any, List
from pathlib import Path

from .models import (
    SchedulerJob,
    SchedulerJobStatus,
    SchedulerJobResult,
    SchedulerResult,
)
from .database import SchedulerDatabase
from backend.publishing import PublishingClient


class SchedulerClient:
    """High-level client for managing scheduled publishing jobs.

    This class provides a user-friendly interface for:
    - Submitting videos for future publishing
    - Tracking scheduled job status
    - Retrieving job history
    - Cleaning up old jobs
    - Integration with PublishingClient for actual execution

    Example usage:
        client = SchedulerClient(db_path="data/scheduler.db")

        # Schedule a job for future publishing
        job = client.schedule_job(
            source_uuid="video-uuid",
            target_account="myaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime(2026, 12, 15, 10, 0, 0),
            caption="Check out this reel!",
            hashtags=["#reel", "#instagram"],
        )

        # Get pending jobs
        due_jobs = client.get_due_jobs()

        # Execute a job
        result = client.execute_job(job.job_uuid)
    """

    def __init__(
        self,
        db_path: str = "data/scheduler.db",
        publishing_client: Optional[PublishingClient] = None,
    ):
        """Initialize the scheduler client.

        Args:
            db_path: Path to SQLite database file for job tracking.
            publishing_client: Optional PublishingClient instance for
                             executing jobs. If None, jobs must be
                             executed manually via PublishingClient.
        """
        self.db = SchedulerDatabase(db_path)
        self.publishing_client = publishing_client

    def set_publishing_client(self, client: PublishingClient) -> None:
        """Set or update the publishing client.

        Args:
            client: PublishingClient instance for job execution.
        """
        self.publishing_client = client

    def schedule_job(
        self,
        source_uuid: str,
        target_account: str,
        processed_path: str,
        scheduled_time: datetime,
        caption: str = "",
        hashtags: Optional[List[str]] = None,
        location_id: Optional[str] = None,
        thumbnail_url: Optional[str] = None,
        max_retries: int = 3,
        retry_policy: str = "exponential",
        base_retry_delay_seconds: int = 60,
        max_retry_delay_seconds: int = 3600,
        timezone: Optional[str] = None,
    ) -> SchedulerJob:
        """Schedule a video for future publishing.

        Creates a new scheduled job with the given configuration.

        Args:
            source_uuid: Source video UUID.
            target_account: Instagram handle of target account.
            processed_path: Path to the processed video file.
            scheduled_time: When to execute the job in the specified timezone (or UTC if not specified).
            caption: Optional caption for the post.
            hashtags: Optional list of hashtags.
            location_id: Optional Instagram location ID.
            thumbnail_url: Optional thumbnail URL.
            max_retries: Maximum retry attempts on failure.
            retry_policy: Retry policy (exponential, fixed, linear, none).
            base_retry_delay_seconds: Base delay for retries.
            max_retry_delay_seconds: Maximum delay cap for exponential backoff.
            timezone: Optional IANA timezone name (e.g., 'Asia/Kolkata', 'America/New_York').
                      If provided, scheduled_time is interpreted as local time in this timezone
                      and converted to UTC for internal storage.

        Returns:
            SchedulerJob instance with job_uuid for tracking.

        Raises:
            ValueError: If validation fails.
        """
        import zoneinfo

        from .models import RetryPolicy as RetryPolicyEnum

        # Validate timezone if provided
        if timezone:
            try:
                zoneinfo.ZoneInfo(timezone)
            except (zoneinfo.ZoneInfoNotFoundError, ValueError):
                raise ValueError(f"Invalid timezone: {timezone}. Use an IANA timezone name like 'Asia/Kolkata' or 'America/New_York'")

        # Convert local time to UTC if timezone specified
        utc_scheduled_time = scheduled_time
        original_local_time = None
        scheduling_timezone = None

        if timezone:
            tz = zoneinfo.ZoneInfo(timezone)

            if scheduled_time.tzinfo is None:
                # Naive local time - check for DST transition issues first
                # Use the same UTC round-trip approach as is_dst_transition_time()

                # Create timezone-aware datetimes with fold=0 and fold=1
                fold0 = scheduled_time.replace(tzinfo=tz, fold=0)
                fold1 = scheduled_time.replace(tzinfo=tz, fold=1)

                # Get the UTC offsets
                offset0 = fold0.utcoffset()
                offset1 = fold1.utcoffset()

                if offset0 != offset1:
                    # Different offsets indicate a DST transition boundary
                    # Convert to UTC and back to see what we actually get
                    utc0 = fold0.astimezone(tz_timezone.utc)
                    utc1 = fold1.astimezone(tz_timezone.utc)

                    # Round-trip through UTC to get the actual wall-clock time
                    roundtrip0 = utc0.astimezone(tz).replace(tzinfo=None)
                    roundtrip1 = utc1.astimezone(tz).replace(tzinfo=None)

                    # If both round-trips preserve the original time, it's ambiguous (fall-back)
                    if roundtrip0 == scheduled_time and roundtrip1 == scheduled_time:
                        raise ValueError(
                            f"Ambiguous local time {scheduled_time} during daylight-saving fall-back transition in {timezone}. "
                            "Specify time with explicit timezone or use a different minute/hour."
                        )

                    # Otherwise, the time is nonexistent (spring-forward gap)
                    raise ValueError(
                        f"Nonexistent local time {scheduled_time} during daylight-saving spring-forward transition in {timezone}. "
                        "This time does not exist in the specified timezone."
                    )

                # Normal time - offsets are the same
                localized = scheduled_time.replace(tzinfo=tz)
                utc_scheduled_time = localized.astimezone(tz_timezone.utc)
            else:
                # Already timezone-aware - convert to UTC
                utc_scheduled_time = scheduled_time.astimezone(tz_timezone.utc)

            original_local_time = scheduled_time
            scheduling_timezone = timezone

        # Validate UTC scheduled_time is in the future
        # Ensure both are timezone-aware for comparison
        now_utc = datetime.now(tz_timezone.utc)
        if utc_scheduled_time.tzinfo is None:
            # Naive datetime - treat as UTC
            if utc_scheduled_time.replace(tzinfo=tz_timezone.utc) < now_utc:
                raise ValueError("scheduled_time must be in the future")
        else:
            # Timezone-aware - convert to UTC for comparison
            if utc_scheduled_time.astimezone(tz_timezone.utc) < now_utc:
                raise ValueError("scheduled_time must be in the future")

        # Normalize account
        target_account = target_account.lstrip('@').lower()

        # Create the job
        job = SchedulerJob(
            source_uuid=source_uuid,
            target_account=target_account,
            processed_path=processed_path,
            caption=caption or "",
            hashtags=hashtags or [],
            location_id=location_id,
            thumbnail_url=thumbnail_url,
            scheduled_time=utc_scheduled_time,
            max_retries=max_retries,
            retry_policy=RetryPolicyEnum(retry_policy),
            base_retry_delay_seconds=base_retry_delay_seconds,
            max_retry_delay_seconds=max_retry_delay_seconds,
            scheduling_timezone=scheduling_timezone,
            original_local_time=original_local_time,
        )

        # Check for duplicates (using UTC time for deduplication)
        existing = self.db.check_existing_job(
            source_uuid, target_account, utc_scheduled_time
        )
        if existing:
            return existing

        # Add to database
        job = self.db.add(job)

        return job

    def get_job(self, job_uuid: str) -> Optional[SchedulerJob]:
        """Get a scheduled job by UUID.

        Args:
            job_uuid: The job's unique identifier.

        Returns:
            SchedulerJob instance or None if not found.
        """
        return self.db.get_by_uuid(job_uuid)

    def get_job_by_id(self, job_id: int) -> Optional[SchedulerJob]:
        """Get a scheduled job by database ID.

        Args:
            job_id: The job's database ID.

        Returns:
            SchedulerJob instance or None if not found.
        """
        return self.db.get_by_id(job_id)

    def get_jobs_by_source(self, source_uuid: str) -> List[SchedulerJob]:
        """Get all jobs for a source video.

        Args:
            source_uuid: Source video UUID.

        Returns:
            List of SchedulerJob instances for this source.
        """
        return self.db.get_by_source(source_uuid)

    def get_jobs_by_target_account(self, account: str) -> List[SchedulerJob]:
        """Get all jobs for a target account.

        Args:
            account: Target account handle.

        Returns:
            List of SchedulerJob instances for this account.
        """
        normalized = account.lstrip('@').lower()
        return self.db.get_by_target_account(normalized)

    def get_jobs_by_status(self, statuses: List[SchedulerJobStatus]) -> List[SchedulerJob]:
        """Get jobs with specific statuses.

        Args:
            statuses: List of SchedulerJobStatus values to filter by.
            limit: Maximum number of jobs to return.

        Returns:
            List of SchedulerJob instances.
        """
        return self.db.get_jobs_by_status(statuses)

    def get_due_jobs(self, limit: int = 100) -> List[SchedulerJob]:
        """Get jobs that are due for execution.

        Returns jobs where scheduled_time <= now and status == scheduled.

        Args:
            limit: Maximum number of jobs to return.

        Returns:
            List of SchedulerJob instances ordered by scheduled_time.
        """
        return self.db.get_due_jobs(limit=limit)

    def get_next_due_job_for_account(self, account: str) -> Optional[SchedulerJob]:
        """Get the next due job for a specific account.

        Args:
            account: Account handle.

        Returns:
            Next due SchedulerJob or None.
        """
        normalized = account.lstrip('@').lower()
        return self.db.get_next_due_job_for_account(normalized)

    def get_pending_jobs(self) -> List[SchedulerJob]:
        """Get all jobs that are queued or running.

        Returns:
            List of SchedulerJob instances.
        """
        return self.db.get_pending_jobs()

    def get_all_jobs(
        self,
        limit: int = 50,
        account: Optional[str] = None,
        status: Optional[SchedulerJobStatus] = None,
    ) -> List[SchedulerJob]:
        """Get jobs with optional filtering.

        Args:
            limit: Maximum number of jobs to return.
            account: Optional account handle to filter by.
            status: Optional status to filter by.

        Returns:
            List of SchedulerJob instances, most recent first.
        """
        if status:
            return self.db.get_jobs_by_status([status], limit=limit)

        if account:
            return self.db.get_recent_jobs(limit=limit, account=account)

        return self.db.get_recent_jobs(limit=limit)

    def get_job_stats(self) -> Dict[str, int]:
        """Get statistics about all jobs.

        Returns:
            Dictionary with count by status.
        """
        return self.db.get_job_stats()

    def get_account_stats(self) -> Dict[str, int]:
        """Get job counts by target account.

        Returns:
            Dictionary with account handle as key and job count as value.
        """
        return self.db.get_account_stats()

    def get_completed_jobs(self, limit: int = 100) -> List[SchedulerJob]:
        """Get all completed jobs.

        Args:
            limit: Maximum number of jobs to return.

        Returns:
            List of completed SchedulerJob instances.
        """
        return self.db.get_completed_jobs(limit=limit)

    def update_job(self, job: SchedulerJob) -> SchedulerJob:
        """Update an existing scheduler job.

        Args:
            job: SchedulerJob instance with updates.

        Returns:
            Updated SchedulerJob.
        """
        return self.db.update(job)

    def cancel_job(self, job_uuid: str, reason: Optional[str] = None) -> SchedulerJob:
        """Cancel a scheduled or queued job.

        Args:
            job_uuid: The job's unique identifier.
            reason: Optional reason for cancellation.

        Returns:
            Updated SchedulerJob with cancelled status.

        Raises:
            ValueError: If job is not found or already completed.
        """
        job = self.db.get_by_uuid(job_uuid)
        if not job:
            raise ValueError(f"Job not found: {job_uuid}")

        if job.is_completed():
            raise ValueError(f"Cannot cancel completed job: {job.status}")

        job.mark_cancelled(reason or "Job was cancelled")
        self.db.update(job)

        return job

    def execute_job(self, job_uuid: str) -> SchedulerResult:
        """Execute a scheduled job through the PublishingClient.

        This moves the job from SCHEDULED to the publishing workflow.

        Args:
            job_uuid: The job's unique identifier.

        Returns:
            SchedulerResult with execution outcome.

        Raises:
            RuntimeError: If no publishing client is configured.
            ValueError: If job is not found or not ready to run.
        """
        if not self.publishing_client:
            raise RuntimeError(
                "No publishing client configured. "
                "Call set_publishing_client() first."
            )

        job = self.db.get_by_uuid(job_uuid)
        if not job:
            raise ValueError(f"Job not found: {job_uuid}")

        if job.status != SchedulerJobStatus.SCHEDULED:
            raise ValueError(
                f"Job must be in SCHEDULED status to execute, "
                f"current status: {job.status}"
            )

        if not job.is_ready_to_run():
            raise ValueError("Job is not yet ready to run")

        # Mark job as queued
        job.mark_queued()
        self.db.update(job)

        try:
            # Create publishing config from scheduler job
            from backend.publishing import PublishingConfig

            publish_config = PublishingConfig(
                source_uuid=job.source_uuid,
                target_account=job.target_account,
                processed_path=job.processed_path,
                caption=job.prepare_caption(),
                hashtags=job.hashtags,
                location_id=job.location_id,
                thumbnail_url=job.thumbnail_url,
            )

            # Submit to publishing client
            publishing_job = self.publishing_client.submit_job(publish_config)

            # Process the job
            result = self.publishing_client.process_job(publishing_job.job_uuid)

            # Update scheduler job with results
            job.mark_completed() if result.success else job.mark_failed(
                error_message=result.error_message or "Unknown error"
            )
            job.posted_media_url = result.media_url
            job.media_permalink = result.permalink
            job.instagram_media_id = result.media_id
            self.db.update(job)

            return SchedulerResult(
                success=result.success,
                job_uuid=job_uuid,
                job_status=SchedulerJobStatus.COMPLETED if result.success else SchedulerJobStatus.FAILED,
                scheduled_time=job.scheduled_time,
                error_message=result.error_message,
                posted_media_url=result.media_url,
                media_permalink=result.permalink,
                instagram_media_id=result.media_id,
                job=job,
            )

        except Exception as e:
            job.mark_failed(error_message=str(e))
            self.db.update(job)

            return SchedulerResult(
                success=False,
                job_uuid=job_uuid,
                job_status=SchedulerJobStatus.FAILED,
                scheduled_time=job.scheduled_time,
                error_message=str(e),
                job=job,
            )

    def delete_job(self, job_uuid: str) -> bool:
        """Delete a scheduled job.

        Note: Cannot delete completed jobs (completed, failed, cancelled).

        Args:
            job_uuid: The job's unique identifier.

        Returns:
            True if deleted, False if not found.
        """
        job = self.db.get_by_uuid(job_uuid)
        if not job:
            return False

        if job.is_completed():
            return False

        return self.db.delete(job_uuid)

    def delete_completed_jobs(self) -> int:
        """Delete all completed jobs.

        Returns:
            Number of deleted jobs.
        """
        return self.db.clear_completed()

    def delete_scheduled_jobs(self) -> int:
        """Delete all scheduled jobs (not yet run).

        Returns:
            Number of deleted jobs.
        """
        return self.db.clear_scheduled()

    def delete_all_jobs(self) -> int:
        """Delete all jobs (including completed).

        Warning: This is a destructive operation.

        Returns:
            Number of deleted jobs.
        """
        return self.db.clear_all()

    def delete_by_source(self, source_uuid: str) -> int:
        """Delete all jobs for a source video.

        Args:
            source_uuid: Source video UUID.

        Returns:
            Number of deleted jobs.
        """
        return self.db.delete_by_source(source_uuid)

    def delete_by_target_account(self, account: str) -> int:
        """Delete all jobs for a target account.

        Args:
            account: Target account handle.

        Returns:
            Number of deleted jobs.
        """
        normalized = account.lstrip('@').lower()
        return self.db.delete_by_target_account(normalized)

    def reschedule_job(
        self,
        job_uuid: str,
        new_scheduled_time: datetime,
    ) -> SchedulerJob:
        """Reschedule a job to a new time.

        Args:
            job_uuid: The job's unique identifier.
            new_scheduled_time: New scheduled time.

        Returns:
            Updated SchedulerJob.

        Raises:
            ValueError: If job is not found or already completed.
        """
        job = self.db.get_by_uuid(job_uuid)
        if not job:
            raise ValueError(f"Job not found: {job_uuid}")

        if job.is_completed():
            raise ValueError("Cannot reschedule completed job")

        job.scheduled_time = new_scheduled_time
        job.status = SchedulerJobStatus.SCHEDULED
        job.attempt = 1

        self.db.update(job)

        return job