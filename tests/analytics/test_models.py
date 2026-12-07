"""Tests for analytics module models."""

import pytest
from datetime import datetime, timedelta
import zoneinfo

from backend.analytics.models import (
    MetricType,
    ContentType,
    TimeRange,
    VideoMetrics,
    AccountMetrics,
    ContentTypeMetric,
    TimeSeriesData,
    InsightsResponse,
    MetricsNormalizationConfig,
    AnalyticsJobStatus,
    AnalyticsJob,
)


class TestMetricType:
    """Tests for MetricType enum."""

    def test_all_metric_type_values(self):
        """Test that all expected metric type values exist."""
        assert MetricType.IMPRESSIONS.value == "impressions"
        assert MetricType.REACH.value == "reach"
        assert MetricType.ENGAGEMENT.value == "engagement"
        assert MetricType.LIKE_COUNT.value == "like_count"
        assert MetricType.COMMENT_COUNT.value == "comment_count"
        assert MetricType.SHARE_COUNT.value == "share_count"
        assert MetricType.SAVES.value == "saves"
        assert MetricType.VIDEO_VIEWS.value == "video_views"
        assert MetricType.PROFILE_VIEWS.value == "profile_views"
        assert MetricType.FOLLOWS.value == "follows"
        assert MetricType.LINK_CLICKS.value == "link_clicks"


class TestContentType:
    """Tests for ContentType enum."""

    def test_all_content_type_values(self):
        """Test that all expected content type values exist."""
        assert ContentType.REEL.value == "reel"
        assert ContentType.POST.value == "post"
        assert ContentType.STORY.value == "story"
        assert ContentType.LIVE.value == "live"
        assert ContentType.IGTV.value == "igtv"
        assert ContentType.CAROUSEL.value == "carousel"


class TestTimeRange:
    """Tests for TimeRange enum."""

    def test_all_time_range_values(self):
        """Test that all expected time range values exist."""
        assert TimeRange.LIFETIME.value == "lifetime"
        assert TimeRange.WEEKLY.value == "week"
        assert TimeRange.DAILY.value == "day"
        assert TimeRange.HOURLY.value == "hour"


class TestVideoMetrics:
    """Tests for VideoMetrics model."""

    def test_create_basic_video_metrics(self):
        """Test creating basic video metrics."""
        metrics = VideoMetrics(
            metric_type=MetricType.IMPRESSIONS,
            value=1000,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
        )
        assert metrics.metric_type == MetricType.IMPRESSIONS
        assert metrics.value == 1000
        assert metrics.content_id == "media_123"
        assert metrics.content_type == ContentType.REEL
        assert metrics.account_id == "account_123"
        assert metrics.normalized_value is not None

    def test_parse_timestamp_from_string(self):
        """Test parsing timestamp from ISO format string."""
        metrics = VideoMetrics(
            metric_type=MetricType.REACH,
            value=500,
            timestamp="2026-12-01T10:00:00Z",
            content_id="media_123",
            content_type=ContentType.POST,
            account_id="account_123",
        )
        assert isinstance(metrics.timestamp, datetime)
        assert metrics.timestamp.hour == 10
        assert metrics.timestamp.tzinfo is not None

    def test_normalize_impressions(self):
        """Test impression normalization caps at 1M."""
        metrics = VideoMetrics(
            metric_type=MetricType.IMPRESSIONS,
            value=2000000,  # 2M impressions
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
        )
        assert metrics.normalized_value == 1000000.0

    def test_normalize_engagement(self):
        """Test engagement normalization calculates rate."""
        metrics = VideoMetrics(
            metric_type=MetricType.ENGAGEMENT,
            value=100,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
        )
        # REEL baseline is 1000, so 100/1000 * 100 = 10%
        assert metrics.normalized_value == 10.0

    def test_normalize_engagement_different_content_types(self):
        """Test engagement normalization with different content types."""
        # REEL: 100/1000 * 100 = 10%
        reel_metrics = VideoMetrics(
            metric_type=MetricType.ENGAGEMENT,
            value=100,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
        )
        assert reel_metrics.normalized_value == 10.0

        # POST: 100/500 * 100 = 20%
        post_metrics = VideoMetrics(
            metric_type=MetricType.ENGAGEMENT,
            value=100,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_124",
            content_type=ContentType.POST,
            account_id="account_123",
        )
        assert post_metrics.normalized_value == 20.0

        # STORY: 100/100 * 100 = 100%
        story_metrics = VideoMetrics(
            metric_type=MetricType.ENGAGEMENT,
            value=100,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_125",
            content_type=ContentType.STORY,
            account_id="account_123",
        )
        assert story_metrics.normalized_value == 100.0

    def test_raw_data_optional(self):
        """Test that raw_data is optional."""
        metrics = VideoMetrics(
            metric_type=MetricType.LIKE_COUNT,
            value=100,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
            raw_data={"source": "instagram_api", "raw": 100},
        )
        assert metrics.raw_data == {"source": "instagram_api", "raw": 100}

    def test_raw_data_default_none(self):
        """Test that raw_data defaults to None."""
        metrics = VideoMetrics(
            metric_type=MetricType.LIKE_COUNT,
            value=100,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
        )
        assert metrics.raw_data is None


class TestAccountMetrics:
    """Tests for AccountMetrics model."""

    def test_create_account_metrics(self):
        """Test creating account metrics."""
        account = AccountMetrics(
            account_id="account_123",
            username="testuser",
            follower_count=10000,
            following_count=500,
            media_count=200,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={
                MetricType.IMPRESSIONS: 50000.0,
                MetricType.REACH: 30000.0,
                MetricType.ENGAGEMENT: 5000.0,
            },
            period_start=datetime(2026, 11, 1, tzinfo=zoneinfo.ZoneInfo("UTC")),
            period_end=datetime(2026, 11, 30, tzinfo=zoneinfo.ZoneInfo("UTC")),
        )
        assert account.account_id == "account_123"
        assert account.username == "testuser"
        assert account.follower_count == 10000
        assert len(account.insights) == 3

    def test_parse_timestamp_from_string(self):
        """Test parsing timestamp from ISO format string."""
        account = AccountMetrics(
            account_id="account_123",
            username="testuser",
            follower_count=1000,
            following_count=500,
            media_count=50,
            profile_views=1000,
            website_clicks=10,
            email_contacts=1,
            phone_contacts=1,
            insights={},
            period_start="2026-12-01T00:00:00Z",
            period_end="2026-12-31T23:59:59Z",
        )
        assert isinstance(account.period_start, datetime)
        assert isinstance(account.period_end, datetime)
        assert account.period_start.tzinfo is not None

    def test_get_engagement_rate(self):
        """Test engagement rate calculation."""
        account = AccountMetrics(
            account_id="account_123",
            username="testuser",
            follower_count=10000,
            following_count=500,
            media_count=200,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={
                MetricType.IMPRESSIONS: 50000.0,
                MetricType.REACH: 30000.0,
                MetricType.ENGAGEMENT: 5000.0,
            },
            period_start=datetime(2026, 11, 1, tzinfo=zoneinfo.ZoneInfo("UTC")),
            period_end=datetime(2026, 11, 30, tzinfo=zoneinfo.ZoneInfo("UTC")),
        )
        # Total engagement = 50000 + 30000 + 5000 = 85000
        # Engagement rate = (85000 / 10000) * 100 = 850%
        assert account.get_engagement_rate() == 850.0

    def test_get_engagement_rate_zero_followers(self):
        """Test engagement rate with zero followers."""
        account = AccountMetrics(
            account_id="account_123",
            username="testuser",
            follower_count=0,
            following_count=500,
            media_count=200,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={
                MetricType.IMPRESSIONS: 50000.0,
            },
            period_start=datetime(2026, 11, 1, tzinfo=zoneinfo.ZoneInfo("UTC")),
            period_end=datetime(2026, 11, 30, tzinfo=zoneinfo.ZoneInfo("UTC")),
        )
        assert account.get_engagement_rate() == 0.0

    def test_get_growth_rate(self):
        """Test growth rate calculation."""
        account = AccountMetrics(
            account_id="account_123",
            username="testuser",
            follower_count=10000,
            following_count=500,
            media_count=200,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={},
            period_start=datetime(2026, 11, 1, tzinfo=zoneinfo.ZoneInfo("UTC")),
            period_end=datetime(2026, 11, 30, tzinfo=zoneinfo.ZoneInfo("UTC")),
        )
        # Currently returns 0.0 as placeholder
        assert account.get_growth_rate() == 0.0

    def test_timezone_default(self):
        """Test timezone defaults to UTC."""
        account = AccountMetrics(
            account_id="account_123",
            username="testuser",
            follower_count=10000,
            following_count=500,
            media_count=200,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={},
            period_start=datetime(2026, 11, 1, tzinfo=zoneinfo.ZoneInfo("UTC")),
            period_end=datetime(2026, 11, 30, tzinfo=zoneinfo.ZoneInfo("UTC")),
        )
        assert account.timezone == "UTC"


class TestContentTypeMetric:
    """Tests for ContentTypeMetric model."""

    def test_create_content_type_metric(self):
        """Test creating content type metric."""
        metric = ContentTypeMetric(
            content_type=ContentType.REEL,
            impressions=10000,
            reach=8000,
            engagement=1000,
            likes=500,
            comments=100,
            shares=50,
            saves=25,
            video_views=5000,
            profile_views=200,
            count=10,
        )
        assert metric.content_type == ContentType.REEL
        assert metric.impressions == 10000
        assert metric.count == 10

    def test_calculate_engagement_rate(self):
        """Test engagement rate calculation."""
        metric = ContentTypeMetric(
            content_type=ContentType.REEL,
            impressions=10000,
            engagement=500,
        )
        # 500/10000 * 100 = 5%
        assert metric.engagement_rate == 5.0

    def test_calculate_engagement_rate_zero_impressions(self):
        """Test engagement rate with zero impressions."""
        metric = ContentTypeMetric(
            content_type=ContentType.REEL,
            impressions=0,
            engagement=500,
        )
        assert metric.engagement_rate == 0.0

    def test_config_use_enum_values(self):
        """Test that Config uses enum values."""
        metric = ContentTypeMetric(
            content_type=ContentType.REEL,
        )
        # Should serialize content_type as string
        assert metric.model_dump()["content_type"] == "reel"


class TestTimeSeriesData:
    """Tests for TimeSeriesData model."""

    def test_create_time_series_data(self):
        """Test creating time series data."""
        ts = TimeSeriesData(
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            metric_type=MetricType.IMPRESSIONS,
            value=1000,
            confidence=0.95,
        )
        assert ts.metric_type == MetricType.IMPRESSIONS
        assert ts.value == 1000
        assert ts.confidence == 0.95

    def test_parse_timestamp_from_string(self):
        """Test parsing timestamp from ISO format string."""
        ts = TimeSeriesData(
            timestamp="2026-12-01T10:00:00Z",
            metric_type=MetricType.REACH,
            value=500,
        )
        assert isinstance(ts.timestamp, datetime)
        assert ts.timestamp.tzinfo is not None

    def test_confidence_default(self):
        """Test confidence defaults to 1.0."""
        ts = TimeSeriesData(
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            metric_type=MetricType.IMPRESSIONS,
            value=1000,
        )
        assert ts.confidence == 1.0


class TestInsightsResponse:
    """Tests for InsightsResponse model."""

    def test_create_insights_response(self):
        """Test creating insights response."""
        response = InsightsResponse(
            data=[{"metric": "impressions", "value": 1000}],
            paging={"next": "https://api.instagram.com/next"},
        )
        assert len(response.data) == 1
        assert response.paging["next"] == "https://api.instagram.com/next"

    def test_collected_at_default(self):
        """Test collected_at defaults to now UTC."""
        response = InsightsResponse(data=[])
        assert response.collected_at.tzinfo is not None
        assert response.collected_at.tzinfo == zoneinfo.ZoneInfo("UTC")

    def test_parse_collected_at_from_string(self):
        """Test parsing collected_at from ISO format string."""
        response = InsightsResponse(
            data=[],
            collected_at="2026-12-01T10:00:00Z",
        )
        assert isinstance(response.collected_at, datetime)
        assert response.collected_at.tzinfo is not None

    def test_paging_optional(self):
        """Test paging is optional."""
        response = InsightsResponse(data=[])
        assert response.paging is None


class TestMetricsNormalizationConfig:
    """Tests for MetricsNormalizationConfig model."""

    def test_create_normalization_config(self):
        """Test creating normalization config."""
        config = MetricsNormalizationConfig(
            enable_zscore=True,
            enable_minmax=False,
            window_size_days=60,
            outlier_threshold=2.5,
            normalize_missing=True,
            fill_method="forward_fill",
            timezone="America/New_York",
        )
        assert config.enable_zscore is True
        assert config.enable_minmax is False
        assert config.window_size_days == 60
        assert config.outlier_threshold == 2.5
        assert config.normalize_missing is True
        assert config.fill_method == "forward_fill"
        assert config.timezone == "America/New_York"

    def test_defaults(self):
        """Test default values."""
        config = MetricsNormalizationConfig()
        assert config.enable_zscore is True
        assert config.enable_minmax is True
        assert config.window_size_days == 30
        assert config.outlier_threshold == 3.0
        assert config.normalize_missing is False
        assert config.fill_method == "interpolate"
        assert config.timezone == "UTC"


class TestAnalyticsJobStatus:
    """Tests for AnalyticsJobStatus enum."""

    def test_all_status_values(self):
        """Test that all expected status values exist."""
        assert AnalyticsJobStatus.PENDING.value == "PENDING"
        assert AnalyticsJobStatus.QUEUED.value == "QUEUED"
        assert AnalyticsJobStatus.RUNNING.value == "RUNNING"
        assert AnalyticsJobStatus.COMPLETED.value == "COMPLETED"
        assert AnalyticsJobStatus.FAILED.value == "FAILED"
        assert AnalyticsJobStatus.CANCELLED.value == "CANCELLED"


class TestAnalyticsJob:
    """Tests for AnalyticsJob model."""

    def test_create_analytics_job(self):
        """Test creating analytics job."""
        job = AnalyticsJob(
            job_id="job_123",
            account_id="account_123",
            content_id="media_123",
            metric_types=[MetricType.IMPRESSIONS, MetricType.REACH],
            priority=5,
        )
        assert job.job_id == "job_123"
        assert job.account_id == "account_123"
        assert job.content_id == "media_123"
        assert len(job.metric_types) == 2
        assert job.status == AnalyticsJobStatus.PENDING
        assert job.retry_count == 0
        assert job.priority == 5

    def test_created_at_default(self):
        """Test created_at defaults to now UTC."""
        job = AnalyticsJob(
            job_id="job_123",
            account_id="account_123",
            metric_types=[MetricType.IMPRESSIONS],
        )
        assert job.created_at.tzinfo is not None
        assert job.created_at.tzinfo == zoneinfo.ZoneInfo("UTC")

    def test_mark_queued(self):
        """Test mark_queued method."""
        job = AnalyticsJob(
            job_id="job_123",
            account_id="account_123",
            metric_types=[MetricType.IMPRESSIONS],
        )
        job.mark_queued()
        assert job.status == AnalyticsJobStatus.QUEUED
        assert job.started_at is not None
        assert job.started_at.tzinfo == zoneinfo.ZoneInfo("UTC")

    def test_mark_completed(self):
        """Test mark_completed method."""
        job = AnalyticsJob(
            job_id="job_123",
            account_id="account_123",
            metric_types=[MetricType.IMPRESSIONS],
        )
        job.mark_completed()
        assert job.status == AnalyticsJobStatus.COMPLETED
        assert job.completed_at is not None
        assert job.completed_at.tzinfo == zoneinfo.ZoneInfo("UTC")

    def test_mark_failed(self):
        """Test mark_failed method."""
        job = AnalyticsJob(
            job_id="job_123",
            account_id="account_123",
            metric_types=[MetricType.IMPRESSIONS],
        )
        job.mark_failed("API rate limit exceeded")
        assert job.status == AnalyticsJobStatus.FAILED
        assert job.completed_at is not None
        assert job.error_message == "API rate limit exceeded"

    def test_mark_cancelled(self):
        """Test mark_cancelled method."""
        job = AnalyticsJob(
            job_id="job_123",
            account_id="account_123",
            metric_types=[MetricType.IMPRESSIONS],
        )
        job.mark_cancelled()
        assert job.status == AnalyticsJobStatus.CANCELLED
        assert job.completed_at is not None
        assert job.error_message is None


class TestTimezoneHandling:
    """Tests for timezone-aware datetime handling in models."""

    def test_video_metrics_utc_timezone(self):
        """Test VideoMetrics stores timezone-aware datetime."""
        utc_time = datetime(2026, 12, 1, 10, 0, 0, tzinfo=zoneinfo.ZoneInfo("UTC"))
        metrics = VideoMetrics(
            metric_type=MetricType.IMPRESSIONS,
            value=1000,
            timestamp=utc_time,
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
        )
        assert metrics.timestamp.tzinfo == zoneinfo.ZoneInfo("UTC")

    def test_account_metrics_timezone_fields(self):
        """Test AccountMetrics timezone fields."""
        account = AccountMetrics(
            account_id="account_123",
            username="testuser",
            follower_count=10000,
            following_count=500,
            media_count=200,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={},
            period_start=datetime(2026, 11, 1, tzinfo=zoneinfo.ZoneInfo("America/New_York")),
            period_end=datetime(2026, 11, 30, tzinfo=zoneinfo.ZoneInfo("America/New_York")),
            timezone="America/New_York",
        )
        assert account.timezone == "America/New_York"
        assert account.period_start.tzinfo == zoneinfo.ZoneInfo("America/New_York")
        assert account.period_end.tzinfo == zoneinfo.ZoneInfo("America/New_York")

    def test_analytics_job_timezone_aware_timestamps(self):
        """Test AnalyticsJob has timezone-aware timestamps."""
        job = AnalyticsJob(
            job_id="job_123",
            account_id="account_123",
            metric_types=[MetricType.IMPRESSIONS],
        )
        assert job.created_at.tzinfo == zoneinfo.ZoneInfo("UTC")
        assert job.started_at is None

        job.mark_queued()
        assert job.started_at.tzinfo == zoneinfo.ZoneInfo("UTC")

        job.mark_completed()
        assert job.completed_at.tzinfo == zoneinfo.ZoneInfo("UTC")


class TestModelValidation:
    """Tests for model validation behavior."""

    def test_video_metrics_normalized_value_auto_calculated(self):
        """Test that normalized_value is auto-calculated if not provided."""
        metrics = VideoMetrics(
            metric_type=MetricType.IMPRESSIONS,
            value=500,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
        )
        # Should auto-calculate normalized_value
        assert metrics.normalized_value is not None
        assert metrics.normalized_value == 500.0  # Not capped at 1M

    def test_video_metrics_explicit_normalized_value(self):
        """Test that explicit normalized_value is preserved."""
        metrics = VideoMetrics(
            metric_type=MetricType.IMPRESSIONS,
            value=500,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
            normalized_value=123.45,
        )
        assert metrics.normalized_value == 123.45

    def test_content_type_metric_engagement_rate_auto_calculated(self):
        """Test that engagement_rate is auto-calculated."""
        metric = ContentTypeMetric(
            content_type=ContentType.REEL,
            impressions=10000,
            engagement=500,
        )
        assert metric.engagement_rate == 5.0