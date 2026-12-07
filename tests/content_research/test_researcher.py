"""Tests for content researcher module."""

import pytest
import tempfile
import os
from unittest.mock import MagicMock, patch

from backend.content_research.models import (
    AccountResearchProfile,
    ContentResearchSource,
    ContentResearchJob,
    ResearchStatus,
)
from backend.content_research.researcher import ContentResearcher
from backend.content_research.database import ContentResearchDatabase
from backend.content_research.config import ContentResearchConfig


@pytest.fixture
def temp_db():
    """Create a temporary database for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "content_research.db")
        db = ContentResearchDatabase(db_path=db_path)
        yield db


@pytest.fixture
def researcher(temp_db):
    """Create a researcher instance with temp database."""
    config = ContentResearchConfig()
    config.database_path = str(temp_db.db_path)
    return ContentResearcher(database=temp_db, config=config)


class TestContentResearcher:
    """Tests for ContentResearcher class."""

    def test_get_profile(self, researcher):
        """Test getting an account profile."""
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_niche="fitness"
        )

        researcher.database.insert_account_profile(profile)
        retrieved = researcher.get_profile("token_123")

        assert retrieved is not None
        assert retrieved.target_account == "fitness_guru"

    def test_create_profile(self, researcher):
        """Test creating a profile."""
        profile = researcher.create_profile({
            "account_token_id": "token_123",
            "target_account": "fitness_guru",
            "content_niche": "fitness"
        })

        assert profile.account_token_id == "token_123"
        assert profile.content_niche == "fitness"

    def test_update_profile(self, researcher):
        """Test updating a profile."""
        profile = researcher.create_profile({
            "account_token_id": "token_123",
            "target_account": "fitness_guru",
            "content_niche": "fitness"
        })

        result = researcher.update_profile(
            "token_123",
            {"content_niche": "strength-training"}
        )

        assert result is True

        updated = researcher.get_profile("token_123")
        assert updated.content_niche == "strength-training"

    def test_create_research_job(self, researcher):
        """Test creating a research job."""
        job = researcher.create_research_job(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_keywords=["workout", "strength"],
            max_results=5
        )

        assert job.account_token_id == "token_123"
        assert job.target_account == "fitness_guru"
        assert job.max_results == 5
        assert "workout" in job.content_keywords
        assert job.status == ResearchStatus.PENDING

    def test_discover_sources(self, researcher):
        """Test source discovery and scoring."""
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_niche="fitness"
        )

        sources = [
            {
                "platform": "youtube",
                "url": "https://youtube.com/watch?v=1",
                "account_id": "creator1",
                "posted_at": None,
                "id": "vid1",
                "metrics": None,
                "hashtags": ["#fitness", "#workout"],
            },
            {
                "platform": "tiktok",
                "url": "https://tiktok.com/@creator2/video/123",
                "account_id": "creator2",
                "posted_at": None,
                "id": "tiktok123",
                "metrics": None,
                "hashtags": ["#fitfam"],
            }
        ]

        discovered = researcher.discover_sources(profile, sources)

        assert len(discovered) == 2
        assert all(isinstance(s, ContentResearchSource) for s in discovered)
        assert all(s.source_url is not None for s in discovered)

    def test_analyze_sources_no_ai(self, researcher):
        """Test source analysis when AI is not available."""
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_niche="fitness"
        )

        sources = [
            ContentResearchSource(
                target_account="fitness_guru",
                platform="youtube"
            )
        ]

        analyzed = researcher.analyze_sources(sources, profile)

        # Should return sources unchanged
        assert len(analyzed) == 1
        assert researcher.ai_researcher is None

    def test_analyze_sources_with_ai(self, researcher):
        """Test source analysis when AI is available."""
        # Mock AI researcher
        mock_ai = MagicMock()
        mock_ai.analyze_source.return_value = MagicMock(
            success=True,
            content='{"trend_score": 0.8, "hashtag_suggestions": ["#ai", "#test"]}'
        )

        researcher.ai_researcher = mock_ai

        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_niche="fitness"
        )

        sources = [
            ContentResearchSource(
                target_account="fitness_guru",
                platform="youtube"
            )
        ]

        analyzed = researcher.analyze_sources(sources, profile)

        # Verify AI was called
        mock_ai.analyze_source.assert_called_once()

    def test_run_research_job_success(self, researcher):
        """Test successful job execution."""
        # Mock the source callback
        def mock_fetch_youtube():
            return [
                {
                    "platform": "youtube",
                    "url": "https://youtube.com/watch?v=1",
                    "id": "vid1",
                    "account_id": "creator1",
                    "hashtags": ["#fitness"],
                }
            ]

        researcher.register_source_callback("youtube", mock_fetch_youtube)

        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="fitness_guru",
            content_niche="fitness",
            preferred_sources=["youtube"]
        )

        researcher.database.insert_account_profile(profile)

        job = researcher.create_research_job(
            account_token_id="token_123",
            target_account="fitness_guru",
            max_results=5
        )

        result = researcher.run_research_job(job)

        assert result.status == ResearchStatus.COMPLETED
        assert len(result.results) >= 0

    def test_run_research_job_no_profile(self, researcher):
        """Test job execution when no profile exists."""
        job = researcher.create_research_job(
            account_token_id="nonexistent_token",
            target_account="fitness_guru"
        )

        result = researcher.run_research_job(job)

        assert result.status == ResearchStatus.FAILED
        assert result.error_message is not None

    def test_get_pending_jobs(self, researcher):
        """Test retrieving pending jobs."""
        job1 = ContentResearchJob(
            account_token_id="token_123",
            target_account="account1"
        )
        job2 = ContentResearchJob(
            account_token_id="token_123",
            target_account="account2"
        )

        researcher.database.insert_job(job1)
        researcher.database.insert_job(job2)

        pending = researcher.get_pending_jobs()
        assert len(pending) == 2

    def test_get_jobs_for_account(self, researcher):
        """Test retrieving jobs for a specific account."""
        job1 = ContentResearchJob(
            account_token_id="token_123",
            target_account="account1"
        )
        job2 = ContentResearchJob(
            account_token_id="token_456",
            target_account="account2"
        )

        researcher.database.insert_job(job1)
        researcher.database.insert_job(job2)

        jobs = researcher.get_jobs_for_account("token_123")
        assert len(jobs) == 1

    def test_delete_job(self, researcher):
        """Test deleting a job."""
        job = ContentResearchJob(
            account_token_id="token_123",
            target_account="fitness_guru"
        )

        researcher.database.insert_job(job)
        result = researcher.delete_job(job.job_uuid)

        assert result is True

    def test_get_stats(self, researcher):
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

        researcher.database.insert_job(job1)
        researcher.database.insert_job(job2)

        stats = researcher.get_stats()
        assert stats['total'] == 2
        assert stats['completed'] == 1
        assert stats['failed'] == 1

    def test_register_source_callback(self, researcher):
        """Test registering source callbacks."""
        callback = MagicMock()
        researcher.register_source_callback("test_platform", callback)

        assert "test_platform" in researcher._source_callbacks
        assert researcher._source_callbacks["test_platform"] == callback


class TestResearcherIntegration:
    """Integration tests for researcher with database."""

    def test_full_workflow(self, temp_db):
        """Test complete research workflow."""
        config = ContentResearchConfig()
        config.database_path = str(temp_db.db_path)

        researcher = ContentResearcher(database=temp_db, config=config)

        # Create profile
        profile = researcher.create_profile({
            "account_token_id": "token_123",
            "target_account": "fitness_guru",
            "content_niche": "fitness"
        })

        # Create job
        job = researcher.create_research_job(
            account_token_id="token_123",
            target_account="fitness_guru",
            max_results=10
        )

        # Verify profile and job in database
        db_profile = temp_db.get_account_profile("token_123")
        assert db_profile is not None

        db_job = temp_db.get_job(job.job_uuid)
        assert db_job is not None
        assert db_job.status == ResearchStatus.PENDING

    def test_profile_with_sub_niches(self, researcher):
        """Test profile with sub-niches."""
        profile = researcher.create_profile({
            "account_token_id": "token_123",
            "target_account": "fitness_guru",
            "content_niche": "fitness",
            "content_sub_niches": ["strength-training", "nutrition"],
            "target_regions": ["America/New_York", "America/Los_Angeles"],
            "max_sources_per_session": 15
        })

        retrieved = researcher.get_profile("token_123")
        assert len(retrieved.content_sub_niches) == 2
        assert len(retrieved.target_regions) == 2
        assert retrieved.max_sources_per_session == 15