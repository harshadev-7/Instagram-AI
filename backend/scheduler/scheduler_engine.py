"""Scheduler engine for job execution and management.

This module provides the core scheduling functionality including:
- Job scheduling and execution
- Account validation and isolation
- Retry policies with exponential backoff
- Graceful shutdown handling
"""

import signal
import time
from datetime import datetime
from typing import Optional, Dict, Any, List, Callable, TYPE_CHECKING
from contextlib import contextmanager

from .models import (
    SchedulerJob,
    SchedulerJobStatus,
    SchedulerJobResult,
    RetryPolicy,
)
from .database import SchedulerDatabase
from .logging_config import setup_logging, get_logger
from .config import SchedulerConfig

if TYPE_CHECKING:
    from backend.source_manager.accounts_interface import AccountsInterface
    from backend.publishing.client import PublishingClient


class SchedulerEngine:
    """Engine for scheduling and executing publishing jobs.

    Provides multi-account isolation, proper database integration,
    retry policies, cancellation, and graceful shutdown support.
    """

    def __init__(
        self,
        db_path: str = "data/scheduler.db",
        accounts_interface: Optional["AccountsInterface"] = None,
        publishing_client: Optional["PublishingClient"] = None,
        config: Optional[SchedulerConfig] = None,
        check_interval_seconds: int = 10,
    ):
        """Initialize the scheduler engine.

        Args:
            db_path: Path to SQLite database.
            accounts_interface: Interface for account validation (for multi-account isolation).
            publishing_client: PublishingClient instance for job submission.
            config: Scheduler configuration.
            check_interval_seconds: How often to check for due jobs.
        """
        from backend.scheduler.config import SchedulerQueueConfig
        config = config or SchedulerConfig()

        self.db = SchedulerDatabase(db_path)
        self.accounts_interface = accounts_interface
        self.publishing_client = publishing_client
        self.config = config

        # Queue configuration
        self.check_interval = check_interval_seconds
        self.max_batch_size = config.queue.max_batch_size
        self.max_concurrent_per_account = config.queue.max_concurrent_per_account

        # Logging
        self.logger = setup_logging(config.logging)

        # Shutdown handling
        self._running = False
        self._shutdown_requested = False
        self._original_sigint = None
        self._original_sigterm = None

        # Track in-flight jobs for cancellation
        self._active_jobs: Dict[str, SchedulerJob] = {}

    @contextmanager
    def _graceful_shutdown(self):
        """Context manager for graceful shutdown handling."""
        # Set up signal handlers
        self._setup_signal_handlers()
        try:
            yield
        finally:
            self._restore_signal_handlers()

    def _setup_signal_handlers(self):
        """Set up signal handlers for graceful shutdown."""
        self._original_sigint = signal.signal(signal.SIGINT, self._handle_shutdown_signal)
        self._original_sigterm = signal.signal(signal.SIGTERM, self._handle_shutdown_signal)

    def _restore_signal_handlers(self):
        """Restore original signal handlers."""
        if self._original_sigint:
            signal.signal(signal.SIGINT, self._original_sigint)
        if self._original_sigterm:
            signal.signal(signal.SIGTERM, self._original_sigterm)

    def _handle_shutdown_signal(self, signum, frame):
        """Handle shutdown signals gracefully."""
        self.logger.info(
            f"Received signal {signum}, initiating graceful shutdown",
            extra={'event': 'shutdown_signal'}
        )
        self._shutdown_requested = True

    def schedule_job(self, job: SchedulerJob) -> SchedulerJob:
        """Schedule a job for future execution.

        Validates the account and stores the job in the database.

        Args:
            job: SchedulerJob to schedule.

        Returns:
            The scheduled job with id set.

        Raises:
            ValueError: If account validation fails or job already exists.
        """
        # Check for duplicate jobs (idempotent protection)
        existing = self.db.check_existing_job(
            job.source_uuid,
            job.target_account,
            job.scheduled_time
        )
        if existing:
            raise ValueError(
                f"Job already exists for source {job.source_uuid}, "
                f"account {job.target_account} at {job.scheduled_time}"
            )

        # Validate account if interface is available
        if self.accounts_interface:
            if not self.accounts_interface.validate_account(job.target_account):
                account_error = f"Account {job.target_account} is not valid or active"
                job.account_validated = False
                job.account_validation_error = account_error
                self.logger.warning(
                    account_error,
                    extra={'job_uuid': job.job_uuid, 'event': 'account_validation_failed'}
                )
            else:
                job.account_validated = True

                # Check for conflicts with running jobs on same account
                pending = self.db.get_by_target_account(job.target_account)
                running = [j for j in pending if j.status == SchedulerJobStatus.RUNNING]
                if running:
                    raise ValueError(
                        f"Account {job.target_account} has {len(running)} active jobs"
                    )

        # Add to database
        job = self.db.add(job)

        self.logger.info(
            f"Job scheduled for {job.scheduled_time}",
            extra={
                'job_uuid': job.job_uuid,
                'account': job.target_account,
                'source_uuid': job.source_uuid,
                'event': 'job_scheduled'
            }
        )

        return job

    def cancel_job(self, job_uuid: str) -> bool:
        """Cancel a scheduled or running job.

        Args:
            job_uuid: UUID of the job to cancel.

        Returns:
            True if job was cancelled, False if not found.
        """
        job = self.db.get_by_uuid(job_uuid)
        if not job:
            return False

        # Check if job is already completed
        if job.is_completed():
            self.logger.warning(
                f"Cannot cancel completed job {job_uuid}",
                extra={'job_uuid': job_uuid, 'event': 'cancel_completed_job'}
            )
            return False

        # Check if job is currently running
        if job.status == SchedulerJobStatus.RUNNING:
            self.logger.warning(
                f"Job {job_uuid} is currently running, cannot cancel",
                extra={'job_uuid': job_uuid, 'event': 'cancel_running_job'}
            )
            return False

        # Mark as cancelled
        job.mark_cancelled("Cancelled by scheduler")

        # Update database
        self.db.update(job)

        self.logger.info(
            f"Job cancelled",
            extra={'job_uuid': job_uuid, 'event': 'job_cancelled'}
        )

        return True

    def get_job(self, job_uuid: str) -> Optional[SchedulerJob]:
        """Get a job by UUID.

        Args:
            job_uuid: Job UUID.

        Returns:
            SchedulerJob or None.
        """
        return self.db.get_by_uuid(job_uuid)

    def get_jobs_by_status(
        self,
        statuses: List[SchedulerJobStatus],
        limit: int = 100,
    ) -> List[SchedulerJob]:
        """Get jobs with specific statuses.

        Args:
            statuses: List of statuses to filter by.
            limit: Maximum number of jobs to return.

        Returns:
            List of SchedulerJob instances.
        """
        return self.db.get_jobs_by_status(statuses, limit=limit)

    def get_due_jobs(self, limit: int = 100) -> List[SchedulerJob]:
        """Get jobs that are due for execution.

        Args:
            limit: Maximum number of jobs to return.

        Returns:
            List of SchedulerJob instances ordered by scheduled_time.
        """
        return self.db.get_due_jobs(limit=limit)

    def run(self) -> None:
        """Run the scheduler main loop.

        This blocks until shutdown is requested.
        """
        self._running = True
        self.logger.info(
            "Scheduler started",
            extra={'event': 'scheduler_started', 'check_interval': self.check_interval}
        )

        with self._graceful_shutdown():
            while self._running and not self._shutdown_requested:
                try:
                    self._process_due_jobs()
                except Exception as e:
                    self.logger.error(
                        f"Error processing due jobs: {e}",
                        extra={'event': 'processing_error'}
                    )

                if not self._shutdown_requested:
                    time.sleep(self.check_interval)

        self._running = False
        self.logger.info(
            "Scheduler stopped",
            extra={'event': 'scheduler_stopped'}
        )

    def _process_due_jobs(self) -> None:
        """Process all jobs that are due for execution."""
        due_jobs = self.get_due_jobs(limit=self.max_batch_size)

        if not due_jobs:
            return

        # Group jobs by account for isolation
        jobs_by_account: Dict[str, List[SchedulerJob]] = {}
        for job in due_jobs:
            # Skip jobs for accounts that are not validated
            if self.accounts_interface:
                if not self.accounts_interface.validate_account(job.target_account):
                    self.logger.warning(
                        f"Skipping job due to invalid account: {job.target_account}",
                        extra={
                            'job_uuid': job.job_uuid,
                            'account': job.target_account,
                            'event': 'skip_invalid_account'
                        }
                    )
                    continue

            account = job.target_account
            if account not in jobs_by_account:
                jobs_by_account[account] = []
            jobs_by_account[account].append(job)

        # Process jobs per account (respecting concurrency limits)
        for account, jobs in jobs_by_account.items():
            # Check concurrency limit
            active_count = len([
                j for j in self.db.get_by_target_account(account)
                if j.status == SchedulerJobStatus.RUNNING
            ])

            if active_count >= self.max_concurrent_per_account:
                self.logger.debug(
                    f"Skipping {len(jobs)} jobs for account {account} - max concurrent reached",
                    extra={'account': account, 'event': 'concurrency_limit_skipped'}
                )
                continue

            # Queue jobs for this account
            for job in jobs:
                self._queue_job(job)

    def _queue_job(self, job: SchedulerJob) -> None:
        """Queue a job for execution.

        Args:
            job: Job to queue.
        """
        # Mark as queued
        job.status = SchedulerJobStatus.QUEUED
        job.actual_start_time = datetime.now()
        job.attempt = 1

        # Check max retries from config
        if job.max_retries == 0:
            job.max_retries = self.config.retry.max_attempts

        self.db.update(job)

        self.logger.info(
            f"Job queued for execution",
            extra={
                'job_uuid': job.job_uuid,
                'account': job.target_account,
                'event': 'job_queued'
            }
        )

    def process_queued_job(self, job_uuid: str) -> SchedulerJobResult:
        """Process a queued job.

        Args:
            job_uuid: UUID of the job to process.

        Returns:
            SchedulerJobResult indicating success or failure.
        """
        job = self.db.get_by_uuid(job_uuid)
        if not job:
            raise ValueError(f"Job not found: {job_uuid}")

        if job.status != SchedulerJobStatus.QUEUED:
            raise ValueError(f"Job not in queued state: {job.status}")

        if not self.publishing_client:
            raise RuntimeError("Publishing client not configured")

        # Mark as running
        job.mark_running()
        self.db.update(job)

        # Track active job
        self._active_jobs[job_uuid] = job

        try:
            # Submit to publishing client
            from backend.publishing.models import PublishingConfig, PublishingResult

            pub_config = PublishingConfig(
                source_uuid=job.source_uuid,
                target_account=job.target_account,
                processed_path=job.processed_path,
                caption=job.caption,
                hashtags=job.hashtags,
                location_id=job.location_id,
                thumbnail_url=job.thumbnail_url,
            )

            # Process the job
            result: PublishingResult = self.publishing_client.process_job(job_uuid)

            if result.success:
                job.mark_completed()
                job.posted_media_url = result.media_url
                job.media_permalink = result.permalink
                job.instagram_media_id = result.media_id
            else:
                self._handle_job_failure(job, result.error_message)

            self.db.update(job)

            return SchedulerJobResult.SUCCESS if result.success else SchedulerJobResult.FAILED

        except Exception as e:
            self.logger.error(
                f"Error processing job: {e}",
                extra={
                    'job_uuid': job_uuid,
                    'event': 'job_error',
                    'error': str(e)
                }
            )
            self._handle_job_failure(job, str(e))
            self.db.update(job)
            return SchedulerJobResult.FAILED

        finally:
            if job_uuid in self._active_jobs:
                del self._active_jobs[job_uuid]

    def _handle_job_failure(self, job: SchedulerJob, error_message: str) -> None:
        """Handle a failed job with retry logic.

        Args:
            job: The failed job.
            error_message: Error message from the failure.
        """
        job.attempt += 1

        if job.can_retry():
            # Calculate next attempt time
            delay = job.calculate_next_retry_delay()
            retry_time = datetime.now() + __import__('datetime').timedelta(seconds=delay)

            # Update status
            job.status = SchedulerJobStatus.SCHEDULED
            job.scheduled_time = retry_time
            job.error_message = error_message

            self.logger.info(
                f"Job will retry in {delay} seconds",
                extra={
                    'job_uuid': job.job_uuid,
                    'attempt': job.attempt,
                    'max_retries': job.max_retries,
                    'retry_delay': delay,
                    'event': 'job_retry_scheduled'
                }
            )
        else:
            # No more retries, mark as failed
            job.mark_failed(error_message)
            self.logger.error(
                f"Job failed after all retries",
                extra={
                    'job_uuid': job.job_uuid,
                    'attempt': job.attempt,
                    'error_message': error_message,
                    'event': 'job_failed_final'
                }
            )

    def process_single_job(self, job_uuid: str) -> SchedulerJobResult:
        """Process a single job by UUID.

        This is used when processing jobs in non-loop contexts.

        Args:
            job_uuid: UUID of the job to process.

        Returns:
            SchedulerJobResult.
        """
        job = self.db.get_by_uuid(job_uuid)
        if not job:
            raise ValueError(f"Job not found: {job_uuid}")

        # Check job state
        if job.status == SchedulerJobStatus.RUNNING:
            if job_uuid in self._active_jobs:
                raise RuntimeError("Job is already being processed")

        if job.is_completed():
            raise ValueError(f"Job already completed: {job.status}")

        # Check if due
        if job.scheduled_time > datetime.now():
            if job.status == SchedulerJobStatus.SCHEDULED:
                raise ValueError(f"Job not yet due: {job.scheduled_time}")

        return self.process_queued_job(job_uuid)

    def get_stats(self) -> Dict[str, Any]:
        """Get scheduler statistics.

        Returns:
            Dictionary with scheduler statistics.
        """
        stats = self.db.get_job_stats()
        account_stats = self.db.get_account_stats()

        return {
            'total_jobs': sum(stats.values()),
            'scheduled_count': stats.get('scheduled', 0),
            'queued_count': stats.get('queued', 0),
            'running_count': stats.get('running', 0),
            'completed_count': stats.get('completed', 0),
            'failed_count': stats.get('failed', 0),
            'cancelled_count': stats.get('cancelled', 0),
            'by_account': account_stats,
        }

    def shutdown(self) -> None:
        """Initiate graceful shutdown.

        Waits for active jobs to complete.
        """
        self.logger.info(
            "Shutdown requested, waiting for active jobs",
            extra={'event': 'shutdown_initiated', 'active_jobs': len(self._active_jobs)}
        )

        # Wait for active jobs (with timeout)
        timeout = 300  # 5 minutes
        start = time.time()

        while self._active_jobs and (time.time() - start) < timeout:
            time.sleep(1)

        self._running = False
        self.logger.info(
            "Scheduler shutdown complete",
            extra={'event': 'shutdown_complete'}
        )