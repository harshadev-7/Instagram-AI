"""Tests for content research models."""

import pytest
from datetime import datetime
from pydantic import ValidationError

from backend.content_research.models import (
    AccountResearchProfile,
    ContentResearchSource,
    ContentResearchJob,
    ResearchStatus,
    ContentCategory,
    ContentSourcePlatform,
    SourceMetrics,
    TrendSignal,
)


class TestAccountResearchProfile:
    """Tests for AccountResearchProfile model."""

    def test_create_valid_profile(self):
        """Test creating a valid profile."""
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="@fitness_guru",
            content_niche="fitness"
        )

        assert profile.account_token_id == "token_123"
        assert profile.target_account == "fitness_guru"
        assert profile.content_niche == "fitness"
        assert profile.trend_sensitivity == "medium"

    def test_target_account_normalization(self):
        """Test that target account is normalized correctly."""
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="  @FITNESS_GURU  ",
            content_niche="fitness"
        )

        assert profile.target_account == "fitness_guru"

    def test_trend_sensitivity_validation(self):
        """Test trend sensitivity validation."""
        with pytest.raises(ValidationError):
            AccountResearchProfile(
                account_token_id="token_123",
                target_account="test_account",
                content_niche="fitness",
                trend_sensitivity="invalid"
            )

    def test_update_interest_scores(self):
        """Test updating interest scores."""
        profile = AccountResearchProfile(
            account_token_id="token_123",
            target_account="test_account",
            content_niche="fitness"
        )

        profile.update_interest_scores([
            type('Interest', (), {'relevance_score': 0.8, 'growth_rate': 0.5})(),
            type('Interest', (), {'relevance_score': 0.6, 'growth_rate': 0.3})()
        ])

        assert profile.trend_awareness_score > 0


class TestContentResearchSource:
    """Tests for ContentResearchSource model."""

    def test_create_valid_source(self):
        """Test creating a valid source."""
        source = ContentResearchSource(
            target_account="fitness_guru",
            platform=ContentSourcePlatform.YOUTUBE
        )

        assert source.target_account == "fitness_guru"
        assert source.platform == ContentSourcePlatform.YOUTUBE
        assert source.source_url is None

    def test_source_with_url(self):
        """Test creating a source with URL."""
        source = ContentResearchSource(
            target_account="fitness_guru",
            platform=ContentSourcePlatform.YOUTUBE,
            source_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )

        assert str(source.source_url) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    def test_source_uuid_auto_generation(self):
        """Test that source UUID is auto-generated."""
        source = ContentResearchSource(target_account="test_account")

        assert source.source_uuid is not None
        assert len(source.source_uuid) == 36  # UUID format

    def test_research_score_calculation(self):
        """Test research score calculation."""
        source = ContentResearchSource(
            target_account="test_account",
            platform=ContentSourcePlatform.TIKTOK,
            metrics=SourceMetrics(
                recency_score=0.8,
                engagement_rate=0.15
            ),
            trend_signals=TrendSignal(trend_score=0.7),
            novelty_score=0.5
        )

        score = source.calculate_research_score()
        assert score > 0
        assert source.research_score == score

    def test_priority_order(self):
        """Test priority order calculation."""
        # High priority
        high_source = ContentResearchSource(
            target_account="test_account",
            research_score=0.9
        )
        assert high_source.get_priority_order() == 1

        # Medium-high priority
        medium_high_source = ContentResearchSource(
            target_account="test_account",
            research_score=0.7
        )
        assert medium_high_source.get_priority_order() == 2

        # Low priority
        low_source = ContentResearchSource(
            target_account="test_account",
            research_score=0.2
        )
        assert low_source.get_priority_order() == 4


class TestContentResearchJob:
    """Tests for ContentResearchJob model."""

    def test_create_valid_job(self):
        """Test creating a valid job."""
        job = ContentResearchJob(
            account_token_id="token_123",
            target_account="fitness_guru"
        )

        assert job.account_token_id == "token_123"
        assert job.target_account == "fitness_guru"
        assert job.status == ResearchStatus.PENDING

    def test_job_status_transitions(self):
        """Test job status transitions."""
        job = ContentResearchJob(
            account_token_id="token_123",
            target_account="test_account"
        )

        job.mark_queued()
        assert job.status == ResearchStatus.QUEUED
        assert job.progress_percent == 10

        job.mark_in_progress()
        assert job.status == ResearchStatus.IN_PROGRESS
        assert job.progress_percent == 50  # Set to 50 in mark_in_progress

        results = [ContentResearchSource(target_account="test_account")]
        job.mark_completed(results)
        assert job.status == ResearchStatus.COMPLETED
        assert job.progress_percent == 100
        assert len(job.results) == 1

    def test_failed_job(self):
        """Test job failure handling."""
        job = ContentResearchJob(
            account_token_id="token_123",
            target_account="test_account"
        )

        job.mark_failed("Test error")
        assert job.status == ResearchStatus.FAILED
        assert job.error_message == "Test error"

    def test_can_retry(self):
        """Test retry logic."""
        job = ContentResearchJob(
            account_token_id="token_123",
            target_account="test_account",
            attempt=1,
            max_retries=3
        )

        # Failed jobs with attempts remaining should be retryable
        job.mark_failed("Error")
        assert job.can_retry()  # attempt 2 < max_retries 3

        # Increment until we exhaust retries
        for _ in range(2):
            job.increment_attempt()

        assert not job.can_retry()  # attempt 4 > max_retries 3

    def test_content_category_validation(self):
        """Test content category validation."""
        job = ContentResearchJob(
            account_token_id="token_123",
            target_account="test_account",
            content_category=ContentCategory.TUTORIAL
        )

        assert job.content_category == ContentCategory.TUTORIAL


class TestSourceMetrics:
    """Tests for SourceMetrics model."""

    def test_create_with_metrics(self):
        """Test creating metrics."""
        metrics = SourceMetrics(
            view_count=10000,
            like_count=500,
            engagement_rate=0.05
        )

        assert metrics.view_count == 10000
        assert metrics.like_count == 500
        assert metrics.engagement_rate == 0.05
        assert metrics.recency_score == 1.0  # default

    def test_recency_score_validation(self):
        """Test recency score is bounded."""
        # Should clamp to 1.0
        metrics = SourceMetrics(recency_score=1.5)
        assert metrics.recency_score == 1.0

        # Should clamp to 0.0
        metrics = SourceMetrics(recency_score=-0.5)
        assert metrics.recency_score == 0.0


class TestTrendSignal:
    """Tests for TrendSignal model."""

    def test_create_trend_signal(self):
        """Test creating trend signal."""
        signal = TrendSignal(
            trending=True,
            trend_score=0.85,
            related_hashtags=["#fitness", "#workout"]
        )

        assert signal.trending is True
        assert signal.trend_score == 0.85
        assert "#fitness" in signal.related_hashtags

    def test_default_trending_false(self):
        """Test that trending defaults to False."""
        signal = TrendSignal()
        assert signal.trending is False


class TestContentCategoryEnum:
    """Tests for ContentCategory enum."""

    def test_all_categories_exist(self):
        """Test all expected categories exist."""
        expected = [
            "tutorial", "review", "behind_the_scenes", "quick_tips",
            "product_showcase", "user_generated", "trend_response",
            "faq", "demo", "case_study", "news", "other"
        ]

        actual = [c.value for c in ContentCategory]
        assert set(actual) == set(expected)


class TestContentSourcePlatformEnum:
    """Tests for ContentSourcePlatform enum."""

    def test_all_platforms_exist(self):
        """Test all expected platforms exist."""
        expected = [
            "youtube", "tiktok", "instagram", "reddit", "rss",
            "manual", "user_url", "other"
        ]

        actual = [p.value for p in ContentSourcePlatform]
        assert set(actual) == set(expected)