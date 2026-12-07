"""High-level publishing client for Instagram publishing workflow.

This module provides the PublishingClient class which offers a simplified
interface for submitting, tracking, and managing publishing jobs.
"""

from datetime import datetime
from typing import Optional, Dict, Any, List
from pathlib import Path

from .models import (
    PublishingJob,
    PublishingConfig,
    PublishingResult,
    JobStatus,
    JobResult,
)
from .database import PublishingDatabase
from .publisher import InstagramGraphPublisher

# Import for type hints (avoid circular import)
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from backend.compliance.checker import ComplianceChecker


class PublishingClient:
    """High-level client for managing Instagram publishing jobs.

    This class provides a user-friendly interface for:
    - Submitting videos for publishing
    - Tracking job status
    - Retrieving job history
    - Cleaning up old jobs

    Example usage:
        client = PublishingClient(publisher, db_path="data/publishing.db")

        # Submit a new job
        config = PublishingConfig(
            source_uuid="video-uuid",
            target_account="myaccount",
            processed_path="/path/to/video.mp4",
            caption="Check out this reel!",
            hashtags=["#reel", "#instagram"],
        )
        job = client.submit_job(config)

        # Process the job
        result = client.process_job(job.job_uuid)
    """

    def __init__(
        self,
        publisher: Optional[InstagramGraphPublisher] = None,
        db_path: str = "data/publishing.db",
        compliance_checker: Optional['ComplianceChecker'] = None,
    ):
        """Initialize the publishing client.

        Args:
            publisher: Optional InstagramGraphPublisher instance.
                       If None, publisher must be set later via set_publisher().
            db_path: Path to SQLite database file for job tracking.
            compliance_checker: Optional ComplianceChecker instance for
                compliance validation before publishing jobs are added.
        """
        self.publisher = publisher
        self.db = PublishingDatabase(db_path, compliance_checker=compliance_checker)

    def set_publisher(self, publisher: InstagramGraphPublisher) -> None:
        """Set or update the publisher instance.

        Args:
            publisher: InstagramGraphPublisher instance.
        """
        self.publisher = publisher

    def submit_job(self, config: PublishingConfig) -> PublishingJob:
        """Submit a video for publishing.

        Creates a new publishing job with the given configuration.

        Args:
            config: PublishingConfig with source_uuid, target_account,
                   processed_path, and optional caption/hashtags.

        Returns:
            PublishingJob instance with job_uuid for tracking.

        Raises:
            ValueError: If config validation fails.
        """
        if not config.target_account:
            raise ValueError("target_account is required")
        if not config.processed_path:
            raise ValueError("processed_path is required")
        if not config.source_uuid:
            raise ValueError("source_uuid is required")

        # Create the job
        job = PublishingJob(
            source_uuid=config.source_uuid,
            target_account=config.target_account,
            processed_path=config.processed_path,
            caption=config.caption or "",
            hashtags=config.hashtags or [],
            location_id=config.location_id,
            thumbnail_url=config.thumbnail_url,
            platform=config.platform,
            max_retries=3,
            retry_delay_seconds=60,
        )

        # Add to database
        job = self.db.add(job)

        return job

    def get_job(self, job_uuid: str) -> Optional[PublishingJob]:
        """Get a publishing job by UUID.

        Args:
            job_uuid: The job's unique identifier.

        Returns:
            PublishingJob instance or None if not found.
        """
        return self.db.get_by_uuid(job_uuid)

    def get_pending_jobs(self) -> List[PublishingJob]:
        """Get all pending or in-progress jobs.

        Returns:
            List of PublishingJob instances with status:
            pending, uploading, upload_complete, or processing.
        """
        return self.db.get_pending_jobs()

    def get_job_stats(self) -> Dict[str, int]:
        """Get statistics about all jobs.

        Returns:
            Dictionary with count by status.
        """
        return self.db.get_job_stats()

    def get_jobs_by_status(self, statuses: List[JobStatus], limit: int = 100) -> List[PublishingJob]:
        """Get jobs with specific statuses.

        Args:
            statuses: List of JobStatus values to filter by.
            limit: Maximum number of jobs to return.

        Returns:
            List of PublishingJob instances.
        """
        return self.db.get_jobs_by_status(statuses, limit=limit)

    def get_completed_jobs(self, limit: int = 100) -> List[PublishingJob]:
        """Get all completed jobs.

        Args:
            limit: Maximum number of jobs to return.

        Returns:
            List of completed PublishingJob instances.
        """
        return self.db.get_completed_jobs(limit=limit)

    def get_recent_jobs(self, limit: int = 50, account: Optional[str] = None) -> List[PublishingJob]:
        """Get recent jobs, optionally filtered by account.

        Args:
            limit: Maximum number of jobs to return.
            account: Optional account handle to filter by.

        Returns:
            List of PublishingJob instances, most recent first.
        """
        return self.db.get_recent_jobs(limit=limit, account=account)

    def get_jobs_by_source(self, source_uuid: str) -> List[PublishingJob]:
        """Get all jobs for a source video.

        Args:
            source_uuid: Source video UUID.

        Returns:
            List of PublishingJob instances for this source.
        """
        return self.db.get_by_source(source_uuid)

    def get_jobs_by_target_account(self, account: str) -> List[PublishingJob]:
        """Get all jobs for a target account.

        Args:
            account: Target account handle.

        Returns:
            List of PublishingJob instances for this account.
        """
        return self.db.get_by_target_account(account)

    def process_job(self, job_uuid: str) -> PublishingResult:
        """Process a publishing job through the complete workflow.

        This performs the actual publishing through the Instagram Graph API:
        1. Upload the video to Instagram servers
        2. Wait for Instagram processing
        3. Publish to the target account

        Args:
            job_uuid: The job's unique identifier.

        Returns:
            PublishingResult with success status and details.

        Raises:
            RuntimeError: If no publisher is configured.
            ValueError: If job is not found or already completed.
        """
        if not self.publisher:
            raise RuntimeError("No publisher configured. Call set_publisher() first.")

        job = self.db.get_by_uuid(job_uuid)
        if not job:
            raise ValueError(f"Job not found: {job_uuid}")

        if job.is_completed():
            return PublishingResult(
                success=False,
                job_uuid=job_uuid,
                error_message=f"Job already completed with status: {job.status}",
                completed_at=job.completed_at,
                job=job,
            )

        # Process through publisher
        from .publisher import PublishingOrchestrator
        orchestrator = PublishingOrchestrator(self.publisher)
        result = orchestrator.process_job(job)

        # Update database with final state
        self.db.update(job)

        return result

    def delete_job(self, job_uuid: str) -> bool:
        """Delete a publishing job.

        Args:
            job_uuid: The job's unique identifier.

        Returns:
            True if deleted, False if not found.
        """
        return self.db.delete(job_uuid)

    def delete_completed_jobs(self) -> int:
        """Delete all completed jobs.

        Returns:
            Number of deleted jobs.
        """
        return self.db.clear_completed()

    def delete_by_source(self, source_uuid: str) -> int:
        """Delete all jobs for a source video.

        Args:
            source_uuid: Source video UUID.

        Returns:
            Number of deleted jobs.
        """
        return self.db.delete_by_source(source_uuid)