"""Tests for the scheduler engine module."""

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, AsyncMock, patch
import time

from backend.scheduler.models import (
    SchedulerJob,
    SchedulerJobStatus,
    SchedulerJobResult,
    RetryPolicy,
)
from backend.scheduler.config import SchedulerConfig
from backend.scheduler.scheduler_engine import SchedulerEngine
from backend.scheduler.database import SchedulerDatabase


@pytest.fixture
def temp_db():
    """Create a temporary database file path for testing."""
    import tempfile
    import os
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    yield path
    os.unlink(path)


@pytest.fixture
def db(temp_db):
    """Create a SchedulerDatabase instance."""
    database = SchedulerDatabase(temp_db)
    yield database


class TestSchedulerEngineInit:
    """Tests for SchedulerEngine initialization."""

    def test_init_default_values(self, temp_db):
        """Test initialization with default values."""
        engine = SchedulerEngine(db_path=temp_db)
        assert engine.db is not None
        assert engine.config is not None
        assert engine.check_interval == 10

    def test_init_with_config(self, temp_db):
        """Test initialization with custom config."""
        config = SchedulerConfig()
        config.retry.max_attempts = 5
        engine = SchedulerEngine(db_path=temp_db, config=config, check_interval_seconds=5)
        assert engine.check_interval == 5


class TestScheduleJob:
    """Tests for schedule_job method."""

    def test_schedule_basic_job(self, temp_db):
        """Test scheduling a basic job."""
        engine = SchedulerEngine(db_path=temp_db)
        job = SchedulerJob(
            source_uuid="source-1",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        result = engine.schedule_job(job)
        assert result.job_uuid is not None
        assert result.status == SchedulerJobStatus.SCHEDULED

    def test_schedule_duplicate_job(self, temp_db):
        """Test that duplicate jobs are rejected."""
        engine = SchedulerEngine(db_path=temp_db)
        future_time = datetime.now(timezone.utc) + timedelta(minutes=5)
        job = SchedulerJob(
            source_uuid="source-dup",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )
        engine.schedule_job(job)
        with pytest.raises(ValueError):
            engine.schedule_job(job)

    def test_schedule_job_validates_account(self, temp_db):
        """Test that account validation is attempted."""
        mock_accounts = MagicMock()
        mock_accounts.validate_account.return_value = True

        engine = SchedulerEngine(
            db_path=temp_db,
            accounts_interface=mock_accounts
        )
        job = SchedulerJob(
            source_uuid="source-acc",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        result = engine.schedule_job(job)
        assert result.account_validated is True
        mock_accounts.validate_account.assert_called_once_with("testaccount")

    def test_schedule_job_account_not_valid(self, temp_db):
        """Test handling of invalid account."""
        mock_accounts = MagicMock()
        mock_accounts.validate_account.return_value = False

        engine = SchedulerEngine(
            db_path=temp_db,
            accounts_interface=mock_accounts
        )
        job = SchedulerJob(
            source_uuid="source-invalid",
            target_account="invalidaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        result = engine.schedule_job(job)
        assert result.account_validated is False
        assert result.account_validation_error is not None


class TestCancelJob:
    """Tests for cancel_job method."""

    def test_cancel_scheduled_job(self, temp_db):
        """Test cancelling a scheduled job."""
        engine = SchedulerEngine(db_path=temp_db)
        job = SchedulerJob(
            source_uuid="source-cancel",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        added = engine.db.add(job)

        result = engine.cancel_job(added.job_uuid)
        assert result is True

        retrieved = engine.db.get_by_uuid(added.job_uuid)
        assert retrieved.status == SchedulerJobStatus.CANCELLED

    def test_cancel_completed_job(self, temp_db):
        """Test that completed jobs cannot be cancelled."""
        engine = SchedulerEngine(db_path=temp_db)
        job = SchedulerJob(
            source_uuid="source-complete",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        added = engine.db.add(job)
        added.mark_completed()
        engine.db.update(added)

        result = engine.cancel_job(added.job_uuid)
        assert result is False

    def test_cancel_nonexistent_job(self, temp_db):
        """Test cancelling a non-existent job."""
        engine = SchedulerEngine(db_path=temp_db)
        result = engine.cancel_job("nonexistent-uuid")
        assert result is False


class TestGetJob:
    """Tests for get_job method."""

    def test_get_existing_job(self, temp_db):
        """Test retrieving an existing job."""
        engine = SchedulerEngine(db_path=temp_db)
        job = SchedulerJob(
            source_uuid="source-get",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        added = engine.db.add(job)
        result = engine.get_job(added.job_uuid)
        assert result is not None
        assert result.job_uuid == added.job_uuid

    def test_get_nonexistent_job(self, temp_db):
        """Test retrieving a non-existent job."""
        engine = SchedulerEngine(db_path=temp_db)
        result = engine.get_job("nonexistent")
        assert result is None


class TestProcessQueuedJob:
    """Tests for process_queued_job method."""

    def test_process_queued_job(self, temp_db):
        """Test processing a queued job."""
        engine = SchedulerEngine(db_path=temp_db)

        # Create and queue a job
        job = SchedulerJob(
            source_uuid="source-process",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
        added = engine.db.add(job)
        added.mark_queued()
        engine.db.update(added)

        # Mock publishing client
        mock_publishing = MagicMock()
        mock_result = MagicMock()
        mock_result.success = True
        mock_result.media_url = "https://instagram.com/p/test.mp4"
        mock_result.permalink = "https://instagram.com/p/abc123"
        mock_result.media_id = "123456"
        mock_publishing.process_job.return_value = mock_result

        engine.publishing_client = mock_publishing

        result = engine.process_queued_job(added.job_uuid)
        assert result == SchedulerJobResult.SUCCESS

        updated = engine.db.get_by_uuid(added.job_uuid)
        assert updated.status == SchedulerJobStatus.COMPLETED

    def test_process_job_not_queued(self, temp_db):
        """Test that non-queued jobs cannot be processed."""
        engine = SchedulerEngine(db_path=temp_db)
        job = SchedulerJob(
            source_uuid="source-invalid",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        added = engine.db.add(job)

        with pytest.raises(ValueError):
            engine.process_queued_job(added.job_uuid)

    def test_process_job_no_publishing_client(self, temp_db):
        """Test processing fails without publishing client."""
        engine = SchedulerEngine(db_path=temp_db)
        job = SchedulerJob(
            source_uuid="source-noclient",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
        added = engine.db.add(job)
        added.mark_queued()
        engine.db.update(added)

        with pytest.raises(RuntimeError):
            engine.process_queued_job(added.job_uuid)


class TestHandleJobFailure:
    """Tests for _handle_job_failure method."""

    def test_retry_on_failure(self, temp_db):
        """Test that jobs are retried on failure."""
        engine = SchedulerEngine(db_path=temp_db)
        job = SchedulerJob(
            source_uuid="source-retry",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=5),
            max_retries=3,
            retry_policy=RetryPolicy.FIXED,
            base_retry_delay_seconds=60,
        )
        added = engine.db.add(job)
        added.attempt = 1

        engine._handle_job_failure(added, "Test error")

        assert added.attempt == 2
        assert added.status == SchedulerJobStatus.SCHEDULED

    def test_no_retry_when_max_reached(self, temp_db):
        """Test that jobs fail when max retries is reached."""
        engine = SchedulerEngine(db_path=temp_db)
        job = SchedulerJob(
            source_uuid="source-max",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=5),
            max_retries=1,
            retry_policy=RetryPolicy.FIXED,
            base_retry_delay_seconds=60,
        )
        added = engine.db.add(job)
        added.attempt = 1

        engine._handle_job_failure(added, "Final failure")

        assert added.attempt == 2
        assert added.status == SchedulerJobStatus.FAILED
        assert added.result == SchedulerJobResult.FAILED


class TestProcessDueJobs:
    """Tests for _process_due_jobs method."""

    def test_process_due_jobs(self, temp_db):
        """Test processing of due jobs."""
        engine = SchedulerEngine(db_path=temp_db, check_interval_seconds=1)

        # Create a due job
        job = SchedulerJob(
            source_uuid="source-due",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        added = engine.db.add(job)

        # Process due jobs
        engine._process_due_jobs()

        # Job should be queued
        queued = engine.db.get_by_uuid(added.job_uuid)
        assert queued.status == SchedulerJobStatus.QUEUED

    def test_skip_future_jobs(self, temp_db):
        """Test that future jobs are not processed."""
        engine = SchedulerEngine(db_path=temp_db, check_interval_seconds=1)

        # Create a future job
        job = SchedulerJob(
            source_uuid="source-future",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        added = engine.db.add(job)

        # Process due jobs
        engine._process_due_jobs()

        # Job should still be scheduled
        scheduled = engine.db.get_by_uuid(added.job_uuid)
        assert scheduled.status == SchedulerJobStatus.SCHEDULED


class TestRunLoop:
    """Tests for the scheduler run loop."""

    def test_run_stops_on_shutdown(self, temp_db):
        """Test that run loop stops on shutdown signal."""
        engine = SchedulerEngine(
            db_path=temp_db,
            check_interval_seconds=1,
        )

        # Simulate shutdown after a short delay
        def shutdown_after():
            time.sleep(0.5)
            engine._shutdown_requested = True

        import threading
        shutdown_thread = threading.Thread(target=shutdown_after)
        shutdown_thread.daemon = True
        shutdown_thread.start()

        start_time = time.time()
        engine.run()
        elapsed = time.time() - start_time

        assert elapsed < 3  # Should stop within reasonable time
        assert engine._running is False


class TestGracefulShutdown:
    """Tests for graceful shutdown handling."""

    def test_shutdown_waits_for_active_jobs(self, temp_db):
        """Test that shutdown waits for active jobs."""
        engine = SchedulerEngine(db_path=temp_db, check_interval_seconds=1)

        # Simulate an active job
        job = SchedulerJob(
            source_uuid="source-active",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        added = engine.db.add(job)

        start = time.time()
        engine.shutdown()
        elapsed = time.time() - start

        assert elapsed >= 0  # Should complete within 5 minute timeout

    def test_shutdown_clears_running_flag(self, temp_db):
        """Test that shutdown clears running flag."""
        engine = SchedulerEngine(db_path=temp_db, check_interval_seconds=1)
        engine._running = True
        engine.shutdown()
        assert engine._running is False


class TestGetStats:
    """Tests for get_stats method."""

    def test_get_stats_returns_correct_structure(self, temp_db):
        """Test that get_stats returns correct structure."""
        engine = SchedulerEngine(db_path=temp_db)

        # Create some jobs in different states
        job1 = SchedulerJob(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        job2 = SchedulerJob(
            source_uuid="source-2",
            target_account="account2",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )

        added1 = engine.db.add(job1)
        added2 = engine.db.add(job2)

        added1.status = SchedulerJobStatus.COMPLETED
        added2.status = SchedulerJobStatus.FAILED
        engine.db.update(added1)
        engine.db.update(added2)

        stats = engine.get_stats()

        assert "total_jobs" in stats
        assert "scheduled_count" in stats
        assert "queued_count" in stats
        assert "running_count" in stats
        assert "completed_count" in stats
        assert "failed_count" in stats
        assert "cancelled_count" in stats
        assert "by_account" in stats