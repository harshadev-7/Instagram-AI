"""Tests for content research database."""

import pytest
import tempfile
import os
from datetime import datetime
from pathlib import Path

from backend.content_research.models import (
    AccountResearchProfile,
    ContentResearchSource,
    ContentResearchJob,
    ResearchStatus,
    ContentCategory,
)
from backend.content_research.database import ContentResearchDatabase


@pytest.fixture
def temp_db():
    """Create a temporary database for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "content_research.db")
        db = ContentResearchDatabase(db_path=db_path)
        yield db


class TestContentResearchDatabase:
    """Tests for ContentResearchDatabase class."""

    def test_database_initialization(self, temp_db):
        """Test database initializes correctly."""
        assert temp_db.db_path.exists()

    def test_insert_account_profile(self, temp_db):
        """Test inserting an account profile."""
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_niche="fitness"
        )

        profile_id = temp_db.insert_account_profile(profile)
        assert profile_id > 0

    def test_get_account_profile(self, temp_db):
        """Test retrieving an account profile."""
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_niche="fitness"
        )

        temp_db.insert_account_profile(profile)
        retrieved = temp_db.get_account_profile("token_123")

        assert retrieved is not None
        assert retrieved.account_token_id == "token_123"
        assert retrieved.target_account == "fitness_guru"
        assert retrieved.content_niche == "fitness"

    def test_get_nonexistent_account_profile(self, temp_db):
        """Test retrieving a non-existent profile."""
        retrieved = temp_db.get_account_profile("nonexistent")
        assert retrieved is None

    def test_update_account_profile(self, temp_db):
        """Test updating an account profile."""
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_niche="fitness"
        )

        temp_db.insert_account_profile(profile)

        updated = temp_db.update_account_profile(
            "token_123",
            {"content_niche": "strength-training"}
        )

        assert updated is True

        retrieved = temp_db.get_account_profile("token_123")
        assert retrieved.content_niche == "strength-training"

    def test_delete_account_profile(self, temp_db):
        """Test deleting an account profile."""
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_niche="fitness"
        )

        temp_db.insert_account_profile(profile)
        result = temp_db.delete_account_profile("token_123")

        assert result is True
        assert temp_db.get_account_profile("token_123") is None

    def test_insert_source(self, temp_db):
        """Test inserting a content research source."""
        source = ContentResearchSource(
            target_account="fitness_guru",
            platform="youtube"
        )

        source_id = temp_db.insert_source(source)
        assert source_id > 0

    def test_get_source(self, temp_db):
        """Test retrieving a source by UUID."""
        source = ContentResearchSource(
            target_account="fitness_guru",
            platform="youtube"
        )

        temp_db.insert_source(source)
        retrieved = temp_db.get_source(source.source_uuid)

        assert retrieved is not None
        assert retrieved.target_account == source.target_account

    def test_get_sources_for_account(self, temp_db):
        """Test retrieving sources for an account."""
        source1 = ContentResearchSource(
            target_account="fitness_guru",
            platform="youtube"
        )
        source2 = ContentResearchSource(
            target_account="fitness_guru",
            platform="tiktok"
        )
        source3 = ContentResearchSource(
            target_account="other_account",
            platform="youtube"
        )

        temp_db.insert_source(source1)
        temp_db.insert_source(source2)
        temp_db.insert_source(source3)

        sources = temp_db.get_sources_for_account("fitness_guru")
        assert len(sources) == 2

        sources_other = temp_db.get_sources_for_account("other_account")
        assert len(sources_other) == 1

    def test_update_source(self, temp_db):
        """Test updating a source."""
        source = ContentResearchSource(
            target_account="fitness_guru",
            platform="youtube"
        )

        temp_db.insert_source(source)

        updated = temp_db.update_source(
            source.source_uuid,
            {"research_score": 0.85}
        )

        assert updated is True

    def test_delete_source(self, temp_db):
        """Test deleting a source."""
        source = ContentResearchSource(
            target_account="fitness_guru",
            platform="youtube"
        )

        temp_db.insert_source(source)
        result = temp_db.delete_source(source.source_uuid)

        assert result is True
        assert temp_db.get_source(source.source_uuid) is None

    def test_insert_job(self, temp_db):
        """Test inserting a job."""
        job = ContentResearchJob(
            account_token_id="token_123",
            target_account="fitness_guru"
        )

        job_id = temp_db.insert_job(job)
        assert job_id > 0

    def test_get_job(self, temp_db):
        """Test retrieving a job by UUID."""
        job = ContentResearchJob(
            account_token_id="token_123",
            target_account="fitness_guru"
        )

        temp_db.insert_job(job)
        retrieved = temp_db.get_job(job.job_uuid)

        assert retrieved is not None
        assert retrieved.account_token_id == "token_123"

    def test_get_pending_jobs(self, temp_db):
        """Test retrieving pending jobs."""
        job1 = ContentResearchJob(
            account_token_id="token_123",
            target_account="account1"
        )
        job2 = ContentResearchJob(
            account_token_id="token_123",
            target_account="account2"
        )

        temp_db.insert_job(job1)
        temp_db.insert_job(job2)

        pending = temp_db.get_pending_jobs()
        assert len(pending) == 2

    def test_update_job_status(self, temp_db):
        """Test updating job status."""
        job = ContentResearchJob(
            account_token_id="token_123",
            target_account="fitness_guru"
        )

        temp_db.insert_job(job)

        updated = temp_db.update_job(job.job_uuid, {"status": "completed"})
        assert updated is True

        retrieved = temp_db.get_job(job.job_uuid)
        assert retrieved.status == ResearchStatus.COMPLETED

    def test_delete_job(self, temp_db):
        """Test deleting a job."""
        job = ContentResearchJob(
            account_token_id="token_123",
            target_account="fitness_guru"
        )

        temp_db.insert_job(job)
        result = temp_db.delete_job(job.job_uuid)

        assert result is True
        assert temp_db.get_job(job.job_uuid) is None

    def test_get_jobs_by_account(self, temp_db):
        """Test retrieving jobs for an account."""
        job1 = ContentResearchJob(
            account_token_id="token_123",
            target_account="fitness_guru"
        )
        job2 = ContentResearchJob(
            account_token_id="token_456",
            target_account="another_account"
        )

        temp_db.insert_job(job1)
        temp_db.insert_job(job2)

        jobs = temp_db.get_jobs_by_account("token_123")
        assert len(jobs) == 1
        assert jobs[0].target_account == "fitness_guru"

    def test_get_job_stats(self, temp_db):
        """Test getting job statistics."""
        job1 = ContentResearchJob(
            account_token_id="token_123",
            target_account="account1",
            status=ResearchStatus.COMPLETED
        )
        job2 = ContentResearchJob(
            account_token_id="token_123",
            target_account="account2",
            status=ResearchStatus.FAILED
        )

        temp_db.insert_job(job1)
        temp_db.insert_job(job2)

        stats = temp_db.get_job_stats()
        assert stats['total'] == 2
        assert stats['completed'] == 1
        assert stats['failed'] == 1


class TestDatabaseMigrations:
    """Tests for database migration patterns."""

    def test_sequential_migrations(self):
        """Test that migrations are applied sequentially."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "content_research_v2.db")
            db = ContentResearchDatabase(db_path=db_path)

            # Check schema version
            assert db.SCHEMA_VERSION >= 1

    def test_database_reopens_consistently(self, temp_db):
        """Test database can be reopened with same path."""
        db_path = temp_db.db_path

        # Create a profile
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_niche="fitness"
        )
        temp_db.insert_account_profile(profile)

        # Reopen database
        db2 = ContentResearchDatabase(str(db_path))
        retrieved = db2.get_account_profile("token_123")

        assert retrieved is not None
        assert retrieved.target_account == "fitness_guru"