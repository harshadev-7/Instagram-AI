"""Tests for the scheduler client module."""

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
import zoneinfo

from backend.scheduler.models import (
    SchedulerJob,
    SchedulerJobStatus,
    SchedulerJobResult,
    SchedulerResult,
)
from backend.scheduler.scheduler_client import SchedulerClient
from backend.publishing import PublishingClient, PublishingConfig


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
def client(temp_db):
    """Create a SchedulerClient instance with temp database."""
    return SchedulerClient(db_path=temp_db)


@pytest.fixture
def mock_publishing_client():
    """Create a mock publishing client."""
    return MagicMock(spec=PublishingClient)


@pytest.fixture
def future_time():
    """Get a future datetime for testing."""
    return datetime.now(timezone.utc) + timedelta(hours=1)


@pytest.fixture
def past_time():
    """Get a past datetime for testing."""
    return datetime.now(timezone.utc) - timedelta(minutes=5)


class TestSchedulerClientInit:
    """Tests for SchedulerClient initialization."""

    def test_init_default_db_path(self, temp_db):
        """Test initialization with default database path."""
        client = SchedulerClient()
        assert client.db is not None

    def test_init_custom_db_path(self, temp_db):
        """Test initialization with custom database path."""
        client = SchedulerClient(db_path=temp_db)
        assert str(client.db.db_path) == temp_db or client.db.db_path == temp_db

    def test_init_with_publishing_client(self, temp_db, mock_publishing_client):
        """Test initialization with publishing client."""
        client = SchedulerClient(
            db_path=temp_db,
            publishing_client=mock_publishing_client
        )
        assert client.publishing_client == mock_publishing_client

    def test_set_publishing_client(self, client, mock_publishing_client):
        """Test setting publishing client after initialization."""
        client.set_publishing_client(mock_publishing_client)
        assert client.publishing_client == mock_publishing_client


class TestScheduleJob:
    """Tests for schedule_job method."""

    def test_schedule_basic_job(self, client, future_time):
        """Test scheduling a basic job."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        assert job is not None
        assert job.source_uuid == "source-123"
        assert job.target_account == "testaccount"
        assert job.status == SchedulerJobStatus.SCHEDULED

    def test_schedule_job_with_caption(self, client, future_time):
        """Test scheduling a job with caption."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
            caption="Check out this reel!",
        )
        assert job.caption == "Check out this reel!"

    def test_schedule_job_with_hashtags(self, client, future_time):
        """Test scheduling a job with hashtags."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
            hashtags=["#reel", "#instagram", "#viral"],
        )
        assert job.hashtags == ["#reel", "#instagram", "#viral"]

    def test_schedule_job_with_retry_config(self, client, future_time):
        """Test scheduling a job with retry configuration."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
            max_retries=5,
            retry_policy="fixed",
            base_retry_delay_seconds=300,
        )
        assert job.max_retries == 5
        assert job.retry_policy.value == "fixed"
        assert job.base_retry_delay_seconds == 300

    def test_schedule_job_rejects_past_time(self, client, past_time):
        """Test that scheduling a job with past time raises error."""
        with pytest.raises(ValueError) as exc_info:
            client.schedule_job(
                source_uuid="source-123",
                target_account="testaccount",
                processed_path="/path/to/video.mp4",
                scheduled_time=past_time,
            )
        assert "future" in str(exc_info.value).lower()

    def test_schedule_job_normalizes_account_handle(self, client, future_time):
        """Test that account handle is normalized."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="@TestUser",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        assert job.target_account == "testuser"

    def test_schedule_job_with_location_and_thumbnail(self, client, future_time):
        """Test scheduling a job with location and thumbnail."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
            location_id="12345",
            thumbnail_url="https://example.com/thumb.jpg",
        )
        assert job.location_id == "12345"
        assert job.thumbnail_url == "https://example.com/thumb.jpg"

    def test_schedule_job_prevents_duplicates(self, client, future_time):
        """Test that duplicate jobs are prevented."""
        job1 = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        # Same params should return existing job
        job2 = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        assert job1.job_uuid == job2.job_uuid


class TestGetJob:
    """Tests for job retrieval methods."""

    def test_get_by_uuid(self, client, future_time):
        """Test getting a job by UUID."""
        scheduled = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        retrieved = client.get_job(scheduled.job_uuid)
        assert retrieved is not None
        assert retrieved.job_uuid == scheduled.job_uuid

    def test_get_by_uuid_not_found(self, client):
        """Test getting a non-existent job."""
        result = client.get_job("nonexistent-uuid")
        assert result is None

    def test_get_by_id(self, client, future_time):
        """Test getting a job by database ID."""
        scheduled = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        retrieved = client.get_job_by_id(scheduled.id)
        assert retrieved is not None
        assert retrieved.id == scheduled.id

    def test_get_by_id_not_found(self, client):
        """Test getting a non-existent job by ID."""
        result = client.get_job_by_id(99999)
        assert result is None


class TestGetJobsByFilters:
    """Tests for filtered job retrieval."""

    def test_get_jobs_by_source(self, client, future_time):
        """Test getting jobs by source UUID."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        jobs = client.get_jobs_by_source("source-123")
        assert len(jobs) >= 1
        assert any(j.source_uuid == "source-123" for j in jobs)

    def test_get_jobs_by_target_account(self, client, future_time):
        """Test getting jobs by target account."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        jobs = client.get_jobs_by_target_account("testaccount")
        assert len(jobs) >= 1
        assert all(j.target_account == "testaccount" for j in jobs)

    def test_get_jobs_by_target_account_normalizes_handle(self, client, future_time):
        """Test that account handle is normalized when querying."""
        client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        jobs = client.get_jobs_by_target_account("@testaccount")
        assert len(jobs) >= 1

    def test_get_jobs_by_status(self, client, future_time):
        """Test getting jobs by status."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        jobs = client.get_jobs_by_status([SchedulerJobStatus.SCHEDULED])
        assert len(jobs) >= 1

    def test_get_jobs_by_status_empty_list(self, client, future_time):
        """Test getting jobs with empty status list returns empty."""
        jobs = client.get_jobs_by_status([])
        assert jobs == []

    def test_get_jobs_by_multiple_statuses(self, client, future_time):
        """Test getting jobs by multiple statuses."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        # Create another job and mark it as queued
        job2 = client.schedule_job(
            source_uuid="source-456",
            target_account="testaccount",
            processed_path="/path/to/video2.mp4",
            scheduled_time=future_time + timedelta(hours=1),
        )
        job2.status = SchedulerJobStatus.QUEUED
        client.update_job(job2)

        jobs = client.get_jobs_by_status([SchedulerJobStatus.SCHEDULED, SchedulerJobStatus.QUEUED])
        assert len(jobs) >= 2

    def test_get_due_jobs(self, client, future_time, past_time):
        """Test getting due jobs for execution."""
        # Add a due job directly via database (schedule_job validates future time)
        due_job = SchedulerJob(
            source_uuid="source-due",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=past_time,
            status=SchedulerJobStatus.SCHEDULED,
        )
        due_job = client.db.add(due_job)

        # Add a future job via schedule_job
        future_job = client.schedule_job(
            source_uuid="source-future",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )

        due_jobs = client.get_due_jobs()
        job_uuids = [j.job_uuid for j in due_jobs]
        assert due_job.job_uuid in job_uuids

    def test_get_next_due_job_for_account(self, client, past_time):
        """Test getting next due job for a specific account."""
        # Add job directly via database to bypass schedule_job validation
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=past_time,
            status=SchedulerJobStatus.SCHEDULED,
        )
        job = client.db.add(job)

        next_job = client.get_next_due_job_for_account("testaccount")
        assert next_job is not None
        assert next_job.job_uuid == job.job_uuid

    def test_get_pending_jobs(self, client, future_time):
        """Test getting pending (queued/running) jobs."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        job.status = SchedulerJobStatus.QUEUED
        client.update_job(job)
        pending = client.get_pending_jobs()
        assert len(pending) >= 1

    def test_get_completed_jobs(self, client, future_time):
        """Test getting completed jobs."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        job.mark_completed()
        client.update_job(job)
        completed = client.get_completed_jobs()
        assert len(completed) >= 1


class TestStatistics:
    """Tests for statistics methods."""

    def test_get_job_stats(self, client, future_time):
        """Test getting job statistics."""
        client.schedule_job(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )
        stats = client.get_job_stats()
        assert isinstance(stats, dict)
        assert "scheduled" in stats or "queued" in stats

    def test_get_account_stats(self, client, future_time):
        """Test getting account statistics."""
        client.schedule_job(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )
        stats = client.get_account_stats()
        assert isinstance(stats, dict)


class TestUpdateJob:
    """Tests for update_job method."""

    def test_update_job_status(self, client, future_time):
        """Test updating job status."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        job.status = SchedulerJobStatus.QUEUED
        updated = client.update_job(job)
        assert updated.status == SchedulerJobStatus.QUEUED

    def test_update_job_caption(self, client, future_time):
        """Test updating job caption."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
            caption="Original caption",
        )
        job.caption = "Updated caption"
        updated = client.update_job(job)
        assert updated.caption == "Updated caption"

    def test_update_job_persists_to_database(self, client, future_time):
        """Test that job updates persist to database."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        job.status = SchedulerJobStatus.QUEUED
        client.update_job(job)

        # Retrieve from database and verify
        retrieved = client.get_job(job.job_uuid)
        assert retrieved.status == SchedulerJobStatus.QUEUED


class TestCancelJob:
    """Tests for cancel_job method."""

    def test_cancel_scheduled_job(self, client, future_time):
        """Test cancelling a scheduled job."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        cancelled = client.cancel_job(job.job_uuid)
        assert cancelled.status == SchedulerJobStatus.CANCELLED
        assert cancelled.result == SchedulerJobResult.CANCELLED

    def test_cancel_nonexistent_job(self, client):
        """Test cancelling a non-existent job."""
        with pytest.raises(ValueError):
            client.cancel_job("nonexistent-uuid")

    def test_cancel_completed_job(self, client, future_time):
        """Test that completed jobs cannot be cancelled."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        job.mark_completed()
        client.update_job(job)

        with pytest.raises(ValueError) as exc_info:
            client.cancel_job(job.job_uuid)
        assert "completed" in str(exc_info.value).lower()

    def test_cancel_with_reason(self, client, future_time):
        """Test cancelling a job with a reason."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        cancelled = client.cancel_job(job.job_uuid, reason="User requested cancellation")
        assert "cancellation" in cancelled.error_message.lower()


class TestExecuteJob:
    """Tests for execute_job method."""

    def test_execute_job_without_publishing_client(self, client, future_time):
        """Test executing job without publishing client raises error."""
        # Add job directly via database to bypass schedule_job validation
        past_time = datetime.now() - timedelta(minutes=5)
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=past_time,
            status=SchedulerJobStatus.SCHEDULED,
        )
        job = client.db.add(job)

        with pytest.raises(RuntimeError):
            client.execute_job(job.job_uuid)

    def test_execute_job_not_ready(self, client, future_time):
        """Test that job not yet ready raises error."""
        client.set_publishing_client(MagicMock(spec=PublishingClient))
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,  # Future time
        )
        with pytest.raises(ValueError):
            client.execute_job(job.job_uuid)

    def test_execute_job_success(self, client, past_time, mock_publishing_client):
        """Test successful job execution."""
        mock_publishing_client.submit_job.return_value = MagicMock(
            job_uuid="publishing-job-123"
        )
        mock_publishing_client.process_job.return_value = MagicMock(
            success=True,
            error_message=None,
            media_url="https://instagram.com/p/media.mp4",
            permalink="https://instagram.com/p/abc123",
            media_id="123456789",
        )
        client.set_publishing_client(mock_publishing_client)

        # Add job directly via database to bypass schedule_job validation
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=past_time,
            status=SchedulerJobStatus.SCHEDULED,
        )
        job = client.db.add(job)

        result = client.execute_job(job.job_uuid)
        assert result.success is True
        assert result.job_status == SchedulerJobStatus.COMPLETED

    def test_execute_job_failure(self, client, past_time, mock_publishing_client):
        """Test failed job execution."""
        mock_publishing_client.submit_job.return_value = MagicMock(
            job_uuid="publishing-job-123"
        )
        mock_publishing_client.process_job.return_value = MagicMock(
            success=False,
            error_message="Publishing failed",
            media_url=None,
            permalink=None,
            media_id=None,
        )
        client.set_publishing_client(mock_publishing_client)

        # Add job directly via database to bypass schedule_job validation
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=past_time,
            status=SchedulerJobStatus.SCHEDULED,
        )
        job = client.db.add(job)

        result = client.execute_job(job.job_uuid)
        assert result.success is False
        assert result.job_status == SchedulerJobStatus.FAILED


class TestDeleteJobs:
    """Tests for job deletion methods."""

    def test_delete_job(self, client, future_time):
        """Test deleting a job."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        result = client.delete_job(job.job_uuid)
        assert result is True
        assert client.get_job(job.job_uuid) is None

    def test_delete_completed_job(self, client, future_time):
        """Test that completed jobs cannot be deleted."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        job.mark_completed()
        client.update_job(job)

        result = client.delete_job(job.job_uuid)
        assert result is False

    def test_delete_nonexistent_job(self, client):
        """Test deleting a non-existent job."""
        result = client.delete_job("nonexistent-uuid")
        assert result is False

    def test_delete_completed_jobs(self, client, future_time):
        """Test deleting all completed jobs."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        job.mark_completed()
        client.update_job(job)

        deleted = client.delete_completed_jobs()
        assert deleted >= 1

    def test_delete_scheduled_jobs(self, client, future_time):
        """Test deleting all scheduled jobs."""
        client.schedule_job(
            source_uuid="source-1",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )
        client.schedule_job(
            source_uuid="source-2",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )

        deleted = client.delete_scheduled_jobs()
        assert deleted >= 2

    def test_delete_by_source(self, client, future_time):
        """Test deleting jobs by source UUID."""
        client.schedule_job(
            source_uuid="source-to-delete",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )
        client.schedule_job(
            source_uuid="source-to-keep",
            target_account="testaccount",
            processed_path="/path/video2.mp4",
            scheduled_time=future_time,
        )

        deleted = client.delete_by_source("source-to-delete")
        assert deleted == 1
        assert client.get_jobs_by_source("source-to-delete") == []

    def test_delete_by_target_account(self, client, future_time):
        """Test deleting jobs by target account."""
        client.schedule_job(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )
        client.schedule_job(
            source_uuid="source-2",
            target_account="account2",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )

        deleted = client.delete_by_target_account("account1")
        assert deleted == 1

    def test_delete_all_jobs(self, client, future_time):
        """Test deleting all jobs including completed."""
        # Create scheduled job
        client.schedule_job(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )
        # Create a completed job
        job2 = client.schedule_job(
            source_uuid="source-2",
            target_account="account2",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )
        job2.mark_completed()
        client.update_job(job2)

        total_before = len(client.get_all_jobs())
        deleted = client.delete_all_jobs()
        assert deleted == 2
        assert len(client.get_all_jobs()) == 0


class TestGetAllJobs:
    """Tests for get_all_jobs method."""

    def test_get_all_jobs(self, client, future_time):
        """Test getting all jobs without filtering."""
        client.schedule_job(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )
        client.schedule_job(
            source_uuid="source-2",
            target_account="account2",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )

        jobs = client.get_all_jobs()
        assert len(jobs) >= 2

    def test_get_all_jobs_with_account_filter(self, client, future_time):
        """Test getting all jobs for a specific account."""
        client.schedule_job(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )
        client.schedule_job(
            source_uuid="source-2",
            target_account="account2",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )

        jobs = client.get_all_jobs(account="account1")
        assert len(jobs) >= 1
        assert all(j.target_account == "account1" for j in jobs)

    def test_get_all_jobs_with_status_filter(self, client, future_time):
        """Test getting all jobs with status filter."""
        client.schedule_job(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video.mp4",
            scheduled_time=future_time,
        )

        jobs = client.get_all_jobs(status=SchedulerJobStatus.SCHEDULED)
        assert len(jobs) >= 1


class TestRescheduleJob:
    """Tests for reschedule_job method."""

    def test_reschedule_job(self, client, future_time):
        """Test rescheduling a job."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )

        new_time = datetime.now() + timedelta(days=2)
        rescheduled = client.reschedule_job(job.job_uuid, new_time)

        assert rescheduled.scheduled_time == new_time
        assert rescheduled.status == SchedulerJobStatus.SCHEDULED
        assert rescheduled.attempt == 1

    def test_reschedule_nonexistent_job(self, client):
        """Test rescheduling a non-existent job."""
        with pytest.raises(ValueError):
            client.reschedule_job("nonexistent-uuid", datetime.now() + timedelta(days=1))

    def test_reschedule_completed_job(self, client, future_time):
        """Test that completed jobs cannot be rescheduled."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        job.mark_completed()
        client.update_job(job)

        with pytest.raises(ValueError) as exc_info:
            client.reschedule_job(job.job_uuid, datetime.now() + timedelta(days=1))
        assert "completed" in str(exc_info.value).lower()


class TestSchedulerResult:
    """Tests for SchedulerResult creation."""

    def test_success_result(self, client, past_time):
        """Test creating a successful result."""
        # Create job directly via database (schedule_job validates future time)
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=past_time,
        )
        job = client.db.add(job)

        result = SchedulerResult(
            success=True,
            job_uuid=job.job_uuid,
            job_status=SchedulerJobStatus.COMPLETED,
            scheduled_time=job.scheduled_time,
            posted_media_url="https://instagram.com/p/media.mp4",
            media_permalink="https://instagram.com/p/abc123",
            instagram_media_id="123456789",
            job=job,
        )

        assert result.success is True
        assert result.job_status == SchedulerJobStatus.COMPLETED

    def test_failed_result(self, client, past_time):
        """Test creating a failed result."""
        # Create job directly via database (schedule_job validates future time)
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=past_time,
        )
        job = client.db.add(job)

        result = SchedulerResult(
            success=False,
            job_uuid=job.job_uuid,
            job_status=SchedulerJobStatus.FAILED,
            scheduled_time=job.scheduled_time,
            error_message="Publishing failed",
            job=job,
        )

        assert result.success is False
        assert result.job_status == SchedulerJobStatus.FAILED


class TestSchedulerClientIntegration:
    """Integration tests for SchedulerClient with database."""

    def test_full_workflow(self, client, future_time):
        """Test the full job workflow."""
        # Schedule a job
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
            caption="Test caption",
            hashtags=["#test", "#reel"],
        )
        assert job.status == SchedulerJobStatus.SCHEDULED

        # Get the job
        retrieved = client.get_job(job.job_uuid)
        assert retrieved is not None
        assert retrieved.caption == "Test caption"

        # Update the job
        retrieved.caption = "Updated caption"
        updated = client.update_job(retrieved)
        assert updated.caption == "Updated caption"

        # Cancel the job
        cancelled = client.cancel_job(job.job_uuid)
        assert cancelled.status == SchedulerJobStatus.CANCELLED

        # Note: cancelled jobs cannot be deleted via delete_job()
        # use delete_completed_jobs() instead
        deleted_count = client.delete_completed_jobs()
        assert deleted_count >= 1

    def test_multiple_accounts(self, client, future_time):
        """Test handling jobs for multiple accounts."""
        for i in range(3):
            client.schedule_job(
                source_uuid=f"source-{i}",
                target_account=f"account{i}",
                processed_path=f"/path/video{i}.mp4",
                scheduled_time=future_time,
            )

        stats = client.get_account_stats()
        assert len(stats) == 3


class TestTimezoneScheduling:
    """Tests for timezone-aware scheduling in SchedulerClient."""

    def test_schedule_job_with_timezone_asia_kolkata(self, client):
        """Test scheduling job with Asia/Kolkata timezone conversion."""
        # 10:00 AM IST is 4:30 AM UTC (IST is UTC+5:30)
        local_time = datetime(2026, 12, 15, 10, 0, 0)  # 10 AM IST
        expected_utc = local_time.replace(tzinfo=zoneinfo.ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)

        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="Asia/Kolkata",
        )

        # Verify timezone fields are set
        assert job.scheduling_timezone == "Asia/Kolkata"
        assert job.original_local_time == local_time
        assert job.scheduled_time == expected_utc

    def test_schedule_job_with_timezone_america_new_york(self, client):
        """Test scheduling job with America/New_York timezone."""
        local_time = datetime(2026, 12, 15, 15, 0, 0)  # 3 PM EST

        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="America/New_York",
        )

        assert job.scheduling_timezone == "America/New_York"
        assert job.original_local_time == local_time

        # Verify the stored time is UTC
        expected_utc = local_time.replace(tzinfo=zoneinfo.ZoneInfo("America/New_York")).astimezone(timezone.utc)
        assert job.scheduled_time == expected_utc

    def test_schedule_job_without_timezone_stores_utc(self, client, future_time):
        """Test that scheduling without timezone stores time as-is (assumed UTC)."""
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )

        # No timezone should be set
        assert job.scheduling_timezone is None
        assert job.original_local_time is None

    def test_invalid_timezone_rejected(self, client, future_time):
        """Test that invalid timezone names are rejected."""
        with pytest.raises(ValueError) as exc_info:
            client.schedule_job(
                source_uuid="source-123",
                target_account="testaccount",
                processed_path="/path/to/video.mp4",
                scheduled_time=future_time,
                timezone="Invalid/Timezone",
            )
        assert "Invalid timezone" in str(exc_info.value)

    def test_timezone_conversion_round_trip(self, client):
        """Test that local time in timezone is correctly converted to UTC and back."""
        # Schedule for 9:30 AM in Los Angeles (use 2027 to ensure it's in the future)
        from datetime import datetime, timezone, timedelta
        local_time = datetime(2027, 7, 15, 9, 30, 0)  # 9:30 AM

        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="America/Los_Angeles",
        )

        # Retrieve the job
        retrieved = client.get_job(job.job_uuid)

        # Get local time back - returns timezone-aware datetime
        local_time_back = retrieved.get_local_time()

        # Compare time components (hour and minute should match)
        # get_local_time returns timezone-aware, original is naive
        assert local_time_back is not None
        assert local_time_back.hour == local_time.hour
        assert local_time_back.minute == local_time.minute

    def test_utc_conversion_from_different_timezones(self, client):
        """Test UTC conversion works correctly across multiple timezones."""
        # UTC time: 2026-12-15 12:00:00
        utc_time = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)

        # Convert to various timezones and back
        timezones_to_test = [
            ("Asia/Kolkata", timedelta(hours=5, minutes=30)),  # IST
            ("America/New_York", timedelta(hours=-5)),  # EST
            ("Europe/London", timedelta(hours=0)),  # GMT
        ]

        for tz_name, expected_offset in timezones_to_test:
            local_time = utc_time.astimezone(zoneinfo.ZoneInfo(tz_name)).replace(tzinfo=None)

            job = client.schedule_job(
                source_uuid=f"source-{tz_name}",
                target_account="testaccount",
                processed_path=f"/path/to/video-{tz_name}.mp4",
                scheduled_time=local_time,
                timezone=tz_name,
            )

            # Verify round-trip
            local_back = job.get_local_time()
            # Round-trip should match original local time
            assert local_back.hour == local_time.hour
            assert local_back.minute == local_time.minute

    def test_schedule_job_with_past_time_in_future_timezone_rejected(self, client):
        """Test that a local time that converts to the past is rejected."""
        # Time that would be in the past (using a past date)
        local_time = datetime(2020, 1, 1, 10, 0, 0)  # Way in the past

        with pytest.raises(ValueError) as exc_info:
            client.schedule_job(
                source_uuid="source-123",
                target_account="testaccount",
                processed_path="/path/to/video.mp4",
                scheduled_time=local_time,
                timezone="Asia/Kolkata",
            )
        assert "future" in str(exc_info.value).lower()

    def test_get_local_time_with_timezone(self, client):
        """Test that get_local_time returns correct local time after scheduling."""
        local_time = datetime(2026, 12, 15, 14, 0, 0)  # 2 PM

        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="Europe/London",
        )

        # Retrieve local time
        retrieved_local = job.get_local_time()

        # Should match original (within a second due to datetime comparison)
        assert retrieved_local.hour == local_time.hour
        assert retrieved_local.minute == local_time.minute


class TestDSTTransitionScheduling:
    """Tests for DST transition handling in SchedulerClient.schedule_job()."""

    def test_schedule_job_rejects_nonexistent_time_spring_forward(self, client):
        """Test that schedule_job rejects nonexistent times during spring-forward gap."""
        # 2027 DST spring-forward: Mar 14, 2:00 AM -> 3:00 AM in America/New_York
        # 2:30 AM on Mar 14, 2027 does not exist
        nonexistent_time = datetime(2027, 3, 14, 2, 30, 0)

        with pytest.raises(ValueError) as exc_info:
            client.schedule_job(
                source_uuid="source-123",
                target_account="testaccount",
                processed_path="/path/to/video.mp4",
                scheduled_time=nonexistent_time,
                timezone="America/New_York",
            )
        assert "Nonexistent" in str(exc_info.value)
        assert "spring-forward" in str(exc_info.value).lower()

    def test_schedule_job_rejects_ambiguous_time_fall_back(self, client):
        """Test that schedule_job rejects ambiguous times during fall-back overlap."""
        # 2027 DST fall-back: Nov 7, 2:00 AM -> 1:00 AM in America/New_York
        # 1:30 AM on Nov 7, 2027 exists twice (ambiguous)
        ambiguous_time = datetime(2027, 11, 7, 1, 30, 0)

        with pytest.raises(ValueError) as exc_info:
            client.schedule_job(
                source_uuid="source-123",
                target_account="testaccount",
                processed_path="/path/to/video.mp4",
                scheduled_time=ambiguous_time,
                timezone="America/New_York",
            )
        assert "Ambiguous" in str(exc_info.value)

    def test_schedule_job_accepts_valid_dst_time(self, client):
        """Test that schedule_job accepts valid times during DST period."""
        # Summer time in DST (EDT, UTC-4) - use a date in 2027
        local_time = datetime(2027, 7, 15, 14, 0, 0)  # 2:00 PM in EDT

        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="America/New_York",
        )

        # Verify the job was created with correct UTC time
        # 2:00 PM EDT = 18:00 UTC
        expected_utc = local_time.replace(tzinfo=zoneinfo.ZoneInfo("America/New_York")).astimezone(timezone.utc)
        assert job.scheduled_time == expected_utc
        assert job.scheduling_timezone == "America/New_York"

    def test_schedule_job_accepts_valid_standard_time(self, client):
        """Test that schedule_job accepts valid times during standard time."""
        # Standard time (EST, UTC-5) - use a date in winter 2027
        local_time = datetime(2027, 1, 15, 14, 0, 0)  # 2:00 PM in EST

        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="America/New_York",
        )

        # Verify the job was created with correct UTC time
        # 2:00 PM EST = 19:00 UTC
        expected_utc = local_time.replace(tzinfo=zoneinfo.ZoneInfo("America/New_York")).astimezone(timezone.utc)
        assert job.scheduled_time == expected_utc

    def test_schedule_job_utc_round_trip_for_dst_time(self, client):
        """Test UTC round-trip for a time that was in DST."""
        # Schedule a job that was in DST - use 2027
        local_time = datetime(2027, 6, 15, 10, 30, 0)  # 10:30 AM in EDT
        job = client.schedule_job(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="America/New_York",
        )

        # Get local time back - should match original
        retrieved_local = job.get_local_time()
        assert retrieved_local.hour == local_time.hour
        assert retrieved_local.minute == local_time.minute

    def test_schedule_job_europe_london_nonexistent(self, client):
        """Test DST handling for Europe/London timezone."""
        # Europe/London 2027 DST spring-forward: Mar 28, 1:00 AM -> 2:00 AM
        nonexistent_time = datetime(2027, 3, 28, 1, 30, 0)

        with pytest.raises(ValueError) as exc_info:
            client.schedule_job(
                source_uuid="source-123",
                target_account="testaccount",
                processed_path="/path/to/video.mp4",
                scheduled_time=nonexistent_time,
                timezone="Europe/London",
            )
        assert "Nonexistent" in str(exc_info.value)

    def test_schedule_job_europe_london_ambiguous(self, client):
        """Test DST handling for Europe/London timezone fall-back."""
        # Europe/London 2027 DST fall-back: Oct 31, 2:00 AM -> 1:00 AM
        ambiguous_time = datetime(2027, 10, 31, 1, 30, 0)

        with pytest.raises(ValueError) as exc_info:
            client.schedule_job(
                source_uuid="source-123",
                target_account="testaccount",
                processed_path="/path/to/video.mp4",
                scheduled_time=ambiguous_time,
                timezone="Europe/London",
            )
        assert "Ambiguous" in str(exc_info.value)