"""Tests for the scheduler database module."""

import pytest
import sqlite3
import tempfile
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.scheduler.models import (
    SchedulerJob,
    SchedulerJobStatus,
    SchedulerJobResult,
    RetryPolicy,
)
from backend.scheduler.database import SchedulerDatabase


@pytest.fixture
def temp_db():
    """Create a temporary database file path for testing."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    yield path
    os.unlink(path)


@pytest.fixture
def db(temp_db):
    """Create a SchedulerDatabase instance with a temp database."""
    database = SchedulerDatabase(temp_db)
    yield database


class TestSchedulerDatabase:
    """Tests for SchedulerDatabase class."""

    def test_database_initialization(self, db):
        """Test that database initializes correctly."""
        assert db.db_path is not None
        assert os.path.exists(db.db_path)

    def test_migrations_applied(self, db):
        """Test that migrations are applied correctly."""
        cursor = db.conn.cursor() if hasattr(db, 'conn') else None
        # Check that the table exists by adding a job
        job = SchedulerJob(
            source_uuid="source-test",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        result = db.add(job)
        assert result.id is not None

    def test_add_job(self, db):
        """Test adding a job to the database."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        result = db.add(job)
        assert result.id is not None
        assert result.job_uuid is not None

    def test_get_by_uuid(self, db):
        """Test retrieving a job by UUID."""
        job = SchedulerJob(
            source_uuid="source-456",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        added = db.add(job)
        retrieved = db.get_by_uuid(added.job_uuid)
        assert retrieved is not None
        assert retrieved.job_uuid == added.job_uuid
        assert retrieved.source_uuid == "source-456"

    def test_get_by_uuid_not_found(self, db):
        """Test retrieving a non-existent job."""
        result = db.get_by_uuid("nonexistent-uuid")
        assert result is None

    def test_get_by_id(self, db):
        """Test retrieving a job by ID."""
        job = SchedulerJob(
            source_uuid="source-789",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        added = db.add(job)
        retrieved = db.get_by_id(added.id)
        assert retrieved is not None
        assert retrieved.id == added.id

    def test_update_job(self, db):
        """Test updating a job."""
        job = SchedulerJob(
            source_uuid="source-789",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        added = db.add(job)
        added.caption = "Updated caption"
        added.status = SchedulerJobStatus.QUEUED
        updated = db.update(added)
        assert updated.status == SchedulerJobStatus.QUEUED

    def test_delete_job(self, db):
        """Test deleting a job."""
        job = SchedulerJob(
            source_uuid="source-del",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        added = db.add(job)
        result = db.delete(added.job_uuid)
        assert result is True
        assert db.get_by_uuid(added.job_uuid) is None

    def test_delete_nonexistent_job(self, db):
        """Test deleting a non-existent job."""
        result = db.delete("nonexistent-uuid")
        assert result is False

    def test_clear_completed_jobs(self, db):
        """Test clearing completed jobs."""
        job1 = SchedulerJob(
            source_uuid="source-del-1",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        job2 = SchedulerJob(
            source_uuid="source-del-2",
            target_account="testaccount",
            processed_path="/path/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        added1 = db.add(job1)
        added1.status = SchedulerJobStatus.COMPLETED
        added1.mark_completed()
        db.update(added1)

        added2 = db.add(job2)
        added2.status = SchedulerJobStatus.SCHEDULED

        deleted = db.clear_completed()
        assert deleted >= 1
        assert db.get_by_uuid(added2.job_uuid) is not None

    def test_get_by_status(self, db):
        """Test retrieving jobs by status."""
        job = SchedulerJob(
            source_uuid="source-status",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.add(job)

        jobs = db.get_by_status(SchedulerJobStatus.SCHEDULED)
        assert len(jobs) >= 1

    def test_get_by_target_account(self, db):
        """Test retrieving jobs by target account."""
        job = SchedulerJob(
            source_uuid="source-acc",
            target_account="targetaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.add(job)

        jobs = db.get_by_target_account("targetaccount")
        assert len(jobs) == 1
        assert jobs[0].target_account == "targetaccount"

    def test_get_by_target_account_normalizes_handle(self, db):
        """Test that account handle is normalized when querying."""
        job = SchedulerJob(
            source_uuid="source-acc-norm",
            target_account="TestAccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.add(job)

        # Query with @ prefix and uppercase should work
        jobs = db.get_by_target_account("@testaccount")
        assert len(jobs) == 1

    def test_get_due_jobs(self, db):
        """Test retrieving jobs that are due for execution."""
        past_time = datetime.now(timezone.utc) - timedelta(minutes=5)
        future_time = datetime.now(timezone.utc) + timedelta(hours=1)

        job_due = SchedulerJob(
            source_uuid="source-due",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=past_time,
        )
        job_late = SchedulerJob(
            source_uuid="source-late",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        db.add(job_due)
        db.add(job_late)

        jobs = db.get_due_jobs(limit=10)
        assert len(jobs) >= 1
        job_uuids = [j.job_uuid for j in jobs]
        assert job_due.job_uuid in job_uuids

    def test_get_recent_jobs(self, db):
        """Test retrieving recent jobs."""
        job1 = SchedulerJob(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video1.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        job2 = SchedulerJob(
            source_uuid="source-2",
            target_account="account2",
            processed_path="/path/video2.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.add(job1)
        db.add(job2)

        jobs = db.get_recent_jobs(limit=10)
        assert len(jobs) >= 2

    def test_get_job_stats(self, db):
        """Test retrieving job statistics."""
        job1 = SchedulerJob(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video1.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        job2 = SchedulerJob(
            source_uuid="source-2",
            target_account="account2",
            processed_path="/path/video2.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.add(job1)
        db.add(job2)

        stats = db.get_job_stats()
        assert "scheduled" in stats or "queued" in stats or "completed" in stats

    def test_get_account_stats(self, db):
        """Test retrieving account statistics."""
        job1 = SchedulerJob(
            source_uuid="source-1",
            target_account="account1",
            processed_path="/path/video1.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        job2 = SchedulerJob(
            source_uuid="source-2",
            target_account="account2",
            processed_path="/path/video2.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.add(job1)
        db.add(job2)

        stats = db.get_account_stats()
        assert "account1" in stats or "account2" in stats

    def test_hashtags_preserved(self, db):
        """Test that hashtags are properly serialized and deserialized."""
        job = SchedulerJob(
            source_uuid="test-source",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
            hashtags=["#test", "#reel", "#instagram"],
        )
        db.add(job)

        retrieved = db.get_by_uuid(job.job_uuid)
        assert retrieved.hashtags == ["#test", "#reel", "#instagram"]


class TestDatabaseConcurrency:
    """Tests for database concurrency handling."""

    def test_concurrent_access(self, db):
        """Test that database handles concurrent access."""
        jobs = []
        for i in range(10):
            job = SchedulerJob(
                source_uuid=f"source-{i}",
                target_account=f"account{i}",
                processed_path=f"/path/video{i}.mp4",
                scheduled_time=datetime.now(timezone.utc) + timedelta(hours=1),
            )
            jobs.append(db.add(job))

        for job in jobs:
            retrieved = db.get_by_uuid(job.job_uuid)
            assert retrieved is not None