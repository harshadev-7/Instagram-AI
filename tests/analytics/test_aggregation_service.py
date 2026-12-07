"""Tests for analytics aggregation_service module."""

import pytest
from datetime import datetime, timedelta
import zoneinfo
import statistics
from unittest.mock import Mock, MagicMock

from backend.analytics.aggregation_service import (
    AggregationService,
    AggregationMethod,
    AggregationWindow,
    AggregationConfig,
    AggregatedMetrics,
)
from backend.analytics.models import (
    VideoMetrics,
    AccountMetrics,
    ContentType,
    MetricType,
)
from backend.analytics.analytics_repository import AnalyticsRepository


class TestAggregationService:
    """Tests for AggregationService class."""

    @pytest.fixture
    def mock_repo(self):
        """Create a mock repository."""
        return Mock(spec=AnalyticsRepository)

    @pytest.fixture
    def service(self, mock_repo):
        """Create a test service with mock repository."""
        return AggregationService(repository=mock_repo)

    @pytest.fixture
    def sample_window(self):
        """Create a sample aggregation window."""
        return AggregationWindow.last_n_days(7)

    @pytest.fixture
    def sample_account_metrics(self):
        """Create sample account metrics."""
        return AccountMetrics(
            account_id="account_123",
            username="test_user",
            follower_count=10000,
            following_count=500,
            media_count=100,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={
                MetricType.IMPRESSIONS: 100000,
                MetricType.REACH: 50000,
                MetricType.ENGAGEMENT: 10000,
                MetricType.LIKE_COUNT: 5000,
                MetricType.COMMENT_COUNT: 500,
                MetricType.SHARE_COUNT: 200,
            },
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
            timezone="UTC",
        )

    @pytest.fixture
    def sample_video_metrics(self):
        """Create sample video metrics for time series."""
        base_time = datetime.now(zoneinfo.ZoneInfo("UTC"))
        return [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000 + i * 1000,
                timestamp=base_time + timedelta(hours=i),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.5 + i * 0.05,
            )
            for i in range(10)
        ]

    def test_service_initialization(self, mock_repo):
        """Test service initializes correctly."""
        service = AggregationService(repository=mock_repo)
        assert service.repository == mock_repo
        assert service._logger is not None

    def test_service_default_repo(self):
        """Test service creates default repository if not provided."""
        service = AggregationService()
        assert service.repository is not None
        assert isinstance(service.repository, AnalyticsRepository)

    # AggregationWindow Tests

    def test_aggregation_window_last_n_days(self):
        """Test AggregationWindow.last_n_days factory."""
        window = AggregationWindow.last_n_days(7, "UTC")

        assert window.timezone == "UTC"
        assert (window.end - window.start).days == 7

    def test_aggregation_window_last_n_weeks(self):
        """Test AggregationWindow.last_n_weeks factory."""
        window = AggregationWindow.last_n_weeks(4, "UTC")

        assert window.timezone == "UTC"
        assert (window.end - window.start).days == 28

    def test_aggregation_window_last_n_months(self):
        """Test AggregationWindow.last_n_months factory."""
        window = AggregationWindow.last_n_months(3, "UTC")

        assert window.timezone == "UTC"
        assert (window.end - window.start).days >= 89  # ~3 months

    # AggregationConfig Tests

    def test_aggregation_config_defaults(self):
        """Test AggregationConfig default values."""
        config = AggregationConfig()

        assert config.method == AggregationMethod.AVG
        assert config.weight_by_engagement is True
        assert config.min_data_points == 3
        assert config.include_raw_data is False
        assert config.time_zone == "UTC"

    def test_aggregation_config_custom(self):
        """Test AggregationConfig custom values."""
        config = AggregationConfig(
            method=AggregationMethod.SUM,
            weight_by_engagement=False,
            min_data_points=5,
            include_raw_data=True,
            time_zone="America/New_York",
        )

        assert config.method == AggregationMethod.SUM
        assert config.weight_by_engagement is False
        assert config.min_data_points == 5
        assert config.include_raw_data is True
        assert config.time_zone == "America/New_York"

    # aggregate_account_metrics Tests

    def test_aggregate_account_metrics_success(self, service, mock_repo, sample_window, sample_account_metrics):
        """Test aggregate_account_metrics with valid data."""
        mock_repo.get_account_metrics.return_value = sample_account_metrics

        result = service.aggregate_account_metrics("account_123", sample_window)

        assert result is not None
        assert isinstance(result, AggregatedMetrics)
        assert result.content_type == ContentType.POST  # Default
        assert result.period == sample_window
        assert MetricType.IMPRESSIONS in result.metrics
        assert MetricType.REACH in result.metrics
        assert result.confidence > 0
        mock_repo.get_account_metrics.assert_called_once_with(
            account_id="account_123",
            period_start=sample_window.start,
            period_end=sample_window.end,
        )

    def test_aggregate_account_metrics_no_data(self, service, mock_repo, sample_window):
        """Test aggregate_account_metrics with no data."""
        mock_repo.get_account_metrics.return_value = None

        result = service.aggregate_account_metrics("account_123", sample_window)

        assert result is None

    def test_aggregate_account_metrics_custom_config(self, service, mock_repo, sample_window, sample_account_metrics):
        """Test aggregate_account_metrics with custom config."""
        mock_repo.get_account_metrics.return_value = sample_account_metrics
        config = AggregationConfig(method=AggregationMethod.SUM)

        result = service.aggregate_account_metrics("account_123", sample_window, config)

        assert result is not None
        # With SUM, values should be the same as single record
        assert result.metrics[MetricType.IMPRESSIONS] == 100000

    # aggregate_content_metrics Tests

    def test_aggregate_content_metrics_placeholder(self, service, sample_window):
        """Test aggregate_content_metrics returns placeholder."""
        result = service.aggregate_content_metrics(
            "account_123",
            ContentType.REEL,
            sample_window,
        )

        assert result is not None
        assert result.content_type == ContentType.REEL
        assert result.confidence == 0.0
        assert all(v == 0.0 for v in result.metrics.values())
        assert all(c == 0 for c in result.counts.values())

    def test_aggregate_content_metrics_with_metric_types(self, service, sample_window):
        """Test aggregate_content_metrics with specific metric types."""
        metric_types = [MetricType.IMPRESSIONS, MetricType.REACH]

        result = service.aggregate_content_metrics(
            "account_123",
            ContentType.REEL,
            sample_window,
            metric_types=metric_types,
        )

        assert result is not None
        assert set(result.metrics.keys()) == set(metric_types)
        assert set(result.counts.keys()) == set(metric_types)

    # aggregate_time_series Tests

    def test_aggregate_time_series_empty(self, service, sample_window):
        """Test aggregate_time_series with empty metrics."""
        result = service.aggregate_time_series([], sample_window)

        assert result is not None
        assert result.confidence == 0.0
        assert all(v == 0.0 for v in result.metrics.values())

    def test_aggregate_time_series_with_data(self, service, sample_video_metrics, sample_window):
        """Test aggregate_time_series with video metrics."""
        result = service.aggregate_time_series(sample_video_metrics, sample_window)

        assert result is not None
        assert MetricType.IMPRESSIONS in result.metrics
        assert result.counts[MetricType.IMPRESSIONS] == 10
        assert result.confidence > 0

    def test_aggregate_time_series_custom_config(self, service, sample_video_metrics, sample_window):
        """Test aggregate_time_series with custom config."""
        config = AggregationConfig(method=AggregationMethod.SUM)

        result = service.aggregate_time_series(sample_video_metrics, sample_window, config)

        assert result is not None
        # SUM should add all values
        expected_sum = sum(m.normalized_value or m.value for m in sample_video_metrics)
        assert result.metrics[MetricType.IMPRESSIONS] == expected_sum

    # compare_periods Tests

    def test_compare_periods_multiple(self, service, mock_repo, sample_account_metrics):
        """Test compare_periods with multiple windows."""
        window1 = AggregationWindow.last_n_days(7)
        window2 = AggregationWindow.last_n_days(14)
        comparison = [(window1, "last_week"), (window2, "last_two_weeks")]

        mock_repo.get_account_metrics.return_value = sample_account_metrics

        results = service.compare_periods("account_123", comparison)

        assert len(results) == 2
        assert results[0]["label"] == "last_week"
        assert results[1]["label"] == "last_two_weeks"
        assert "metrics" in results[0]
        assert "confidence" in results[0]

    def test_compare_periods_partial_data(self, service, mock_repo):
        """Test compare_periods when some periods have no data."""
        window1 = AggregationWindow.last_n_days(7)
        window2 = AggregationWindow.last_n_days(14)
        comparison = [(window1, "last_week"), (window2, "last_two_weeks")]

        # Only return data for first window
        mock_repo.get_account_metrics.side_effect = [
            AccountMetrics(
                account_id="account_123",
                username="test_user",
                follower_count=10000,
                following_count=500,
                media_count=100,
                profile_views=5000,
                website_clicks=100,
                email_contacts=10,
                phone_contacts=5,
                insights={MetricType.IMPRESSIONS: 100000},
                period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
                period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
                timezone="UTC",
            ),
            None,
        ]

        results = service.compare_periods("account_123", comparison)

        assert len(results) == 1
        assert results[0]["label"] == "last_week"

    # calculate_growth_rate Tests

    def test_calculate_growth_rate_positive(self, service):
        """Test calculate_growth_rate with positive growth."""
        current = {MetricType.IMPRESSIONS: 20000, MetricType.REACH: 10000}
        previous = {MetricType.IMPRESSIONS: 10000, MetricType.REACH: 8000}

        growth = service.calculate_growth_rate(current, previous)

        assert growth[MetricType.IMPRESSIONS] == 100.0  # 100% growth
        assert growth[MetricType.REACH] == 25.0  # 25% growth

    def test_calculate_growth_rate_negative(self, service):
        """Test calculate_growth_rate with negative growth."""
        current = {MetricType.IMPRESSIONS: 5000}
        previous = {MetricType.IMPRESSIONS: 10000}

        growth = service.calculate_growth_rate(current, previous)

        assert growth[MetricType.IMPRESSIONS] == -50.0

    def test_calculate_growth_rate_new_metric(self, service):
        """Test calculate_growth_rate for new metric with no previous data."""
        current = {MetricType.IMPRESSIONS: 10000}
        previous = {MetricType.IMPRESSIONS: 0}

        growth = service.calculate_growth_rate(current, previous)

        assert growth[MetricType.IMPRESSIONS] == 100.0

    def test_calculate_growth_rate_no_change(self, service):
        """Test calculate_growth_rate with no change."""
        current = {MetricType.IMPRESSIONS: 10000}
        previous = {MetricType.IMPRESSIONS: 10000}

        growth = service.calculate_growth_rate(current, previous)

        assert growth[MetricType.IMPRESSIONS] == 0.0

    def test_calculate_growth_rate_specific_metrics(self, service):
        """Test calculate_growth_rate with specific metric types."""
        current = {
            MetricType.IMPRESSIONS: 20000,
            MetricType.REACH: 10000,
            MetricType.LIKE_COUNT: 5000,
        }
        previous = {
            MetricType.IMPRESSIONS: 10000,
            MetricType.REACH: 8000,
            MetricType.LIKE_COUNT: 4000,
        }

        growth = service.calculate_growth_rate(current, previous, [MetricType.IMPRESSIONS])

        assert MetricType.IMPRESSIONS in growth
        assert MetricType.REACH not in growth
        assert MetricType.LIKE_COUNT not in growth

    # identify_trends Tests

    def test_identify_trends_insufficient_data(self, service):
        """Test identify_trends with insufficient data points."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            ),
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=11000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(hours=1),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            ),
        ]

        result = service.identify_trends(metrics, MetricType.IMPRESSIONS, trend_window=7)

        assert result["trend"] == "insufficient_data"
        assert result["slope"] == 0.0
        assert result["confidence"] == 0.0

    def test_identify_trends_increasing(self, service):
        """Test identify_trends with increasing trend."""
        base_time = datetime.now(zoneinfo.ZoneInfo("UTC"))
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000 + i * 1000,  # Increasing
                timestamp=base_time + timedelta(hours=i),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
            for i in range(10)
        ]

        result = service.identify_trends(metrics, MetricType.IMPRESSIONS, trend_window=7)

        assert result["trend"] == "increasing"
        assert result["slope"] > 0
        assert result["confidence"] == 1.0
        assert result["sample_size"] == 7

    def test_identify_trends_decreasing(self, service):
        """Test identify_trends with decreasing trend."""
        base_time = datetime.now(zoneinfo.ZoneInfo("UTC"))
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=20000 - i * 1000,  # Decreasing
                timestamp=base_time + timedelta(hours=i),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
            for i in range(10)
        ]

        result = service.identify_trends(metrics, MetricType.IMPRESSIONS, trend_window=7)

        assert result["trend"] == "decreasing"
        assert result["slope"] < 0

    def test_identify_trends_stable(self, service):
        """Test identify_trends with stable values."""
        base_time = datetime.now(zoneinfo.ZoneInfo("UTC"))
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,  # Stable
                timestamp=base_time + timedelta(hours=i),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
            for i in range(10)
        ]

        result = service.identify_trends(metrics, MetricType.IMPRESSIONS, trend_window=7)

        assert result["trend"] == "stable"
        assert result["slope"] == 0.0

    # _aggregate_insights Tests

    def test_aggregate_insights_single_record(self, service, sample_account_metrics, sample_window):
        """Test _aggregate_insights with single account metrics record."""
        result = service._aggregate_insights(
            [sample_account_metrics],
            AggregationConfig(),
            ContentType.REEL,
            sample_window,
        )

        assert result is not None
        assert result.content_type == ContentType.REEL
        assert result.period == sample_window
        assert result.metrics[MetricType.IMPRESSIONS] == 100000
        assert result.counts[MetricType.IMPRESSIONS] == 1
        assert result.confidence > 0

    def test_aggregate_insights_multiple_records(self, service, sample_account_metrics, sample_window):
        """Test _aggregate_insights with multiple records."""
        # Create second record with different values
        second_metrics = AccountMetrics(
            account_id="account_123",
            username="test_user",
            follower_count=11000,
            following_count=550,
            media_count=105,
            profile_views=5500,
            website_clicks=110,
            email_contacts=11,
            phone_contacts=6,
            insights={
                MetricType.IMPRESSIONS: 120000,
                MetricType.REACH: 60000,
                MetricType.ENGAGEMENT: 12000,
            },
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
            timezone="UTC",
        )

        config = AggregationConfig(method=AggregationMethod.AVG)
        result = service._aggregate_insights(
            [sample_account_metrics, second_metrics],
            config,
            ContentType.REEL,
            sample_window,
        )

        assert result is not None
        # Average of 100000 and 120000 = 110000
        assert result.metrics[MetricType.IMPRESSIONS] == 110000
        assert result.counts[MetricType.IMPRESSIONS] == 2

    def test_aggregate_insights_sum_method(self, service, sample_account_metrics, sample_window):
        """Test _aggregate_insights with SUM method."""
        second_metrics = AccountMetrics(
            account_id="account_123",
            username="test_user",
            follower_count=11000,
            following_count=550,
            media_count=105,
            profile_views=5500,
            website_clicks=110,
            email_contacts=11,
            phone_contacts=6,
            insights={
                MetricType.IMPRESSIONS: 120000,
                MetricType.REACH: 60000,
                MetricType.ENGAGEMENT: 12000,
            },
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
            timezone="UTC",
        )

        config = AggregationConfig(method=AggregationMethod.SUM)
        result = service._aggregate_insights(
            [sample_account_metrics, second_metrics],
            config,
            ContentType.REEL,
            sample_window,
        )

        # Sum of 100000 + 120000 = 220000
        assert result.metrics[MetricType.IMPRESSIONS] == 220000

    def test_aggregate_insights_median_method(self, service, sample_account_metrics, sample_window):
        """Test _aggregate_insights with MEDIAN method."""
        second_metrics = AccountMetrics(
            account_id="account_123",
            username="test_user",
            follower_count=11000,
            following_count=550,
            media_count=105,
            profile_views=5500,
            website_clicks=110,
            email_contacts=11,
            phone_contacts=6,
            insights={
                MetricType.IMPRESSIONS: 120000,
                MetricType.REACH: 60000,
                MetricType.ENGAGEMENT: 12000,
            },
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
            timezone="UTC",
        )
        third_metrics = AccountMetrics(
            account_id="account_123",
            username="test_user",
            follower_count=12000,
            following_count=600,
            media_count=110,
            profile_views=6000,
            website_clicks=120,
            email_contacts=12,
            phone_contacts=7,
            insights={
                MetricType.IMPRESSIONS: 110000,
                MetricType.REACH: 55000,
                MetricType.ENGAGEMENT: 11000,
            },
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
            timezone="UTC",
        )

        config = AggregationConfig(method=AggregationMethod.MEDIAN)
        result = service._aggregate_insights(
            [sample_account_metrics, second_metrics, third_metrics],
            config,
            ContentType.REEL,
            sample_window,
        )

        # Median of 100000, 110000, 120000 = 110000
        assert result.metrics[MetricType.IMPRESSIONS] == 110000

    # _aggregate_metrics Tests

    def test_aggregate_metrics_weighted_avg(self, service, sample_window):
        """Test _aggregate_metrics with WEIGHTED_AVG method."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.5,
            ),
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=20000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(hours=1),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.8,
            ),
        ]

        config = AggregationConfig(method=AggregationMethod.WEIGHTED_AVG, weight_by_engagement=True)
        result = service._aggregate_metrics(metrics, config)

        # Weighted avg: (0.5*10000 + 0.8*20000) / (10000+20000) = (5000+16000)/30000 = 0.7
        expected = (0.5 * 10000 + 0.8 * 20000) / 30000
        assert abs(result.metrics[MetricType.IMPRESSIONS] - expected) < 0.001

    def test_aggregate_metrics_weighted_avg_no_weight(self, service, sample_window):
        """Test _aggregate_metrics with WEIGHTED_AVG but weight_by_engagement=False."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.5,
            ),
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=20000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(hours=1),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.8,
            ),
        ]

        config = AggregationConfig(method=AggregationMethod.WEIGHTED_AVG, weight_by_engagement=False)
        result = service._aggregate_metrics(metrics, config)

        # Should fall back to simple average
        expected = (0.5 + 0.8) / 2
        assert result.metrics[MetricType.IMPRESSIONS] == expected

    def test_aggregate_metrics_max_min(self, service, sample_window):
        """Test _aggregate_metrics with MAX and MIN methods."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.5,
            ),
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=20000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(hours=1),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.8,
            ),
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=15000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(hours=2),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.6,
            ),
        ]

        config_max = AggregationConfig(method=AggregationMethod.MAX)
        result_max = service._aggregate_metrics(metrics, config_max)
        assert result_max.metrics[MetricType.IMPRESSIONS] == 0.8

        config_min = AggregationConfig(method=AggregationMethod.MIN)
        result_min = service._aggregate_metrics(metrics, config_min)
        assert result_min.metrics[MetricType.IMPRESSIONS] == 0.5

    # get_baseline_comparison Tests

    def test_get_baseline_comparison_positive_diff(self, service):
        """Test get_baseline_comparison with positive difference."""
        current = {MetricType.IMPRESSIONS: 150000, MetricType.REACH: 80000}
        baseline = {MetricType.IMPRESSIONS: 100000, MetricType.REACH: 60000}

        result = service.get_baseline_comparison(current, baseline, threshold=0.05)

        assert result[MetricType.IMPRESSIONS]["difference_pct"] == 50.0
        assert result[MetricType.IMPRESSIONS]["is_significant"] is True
        assert result[MetricType.REACH]["difference_pct"] == 33.33
        assert result[MetricType.REACH]["is_significant"] is True

    def test_get_baseline_comparison_negative_diff(self, service):
        """Test get_baseline_comparison with negative difference."""
        current = {MetricType.IMPRESSIONS: 50000}
        baseline = {MetricType.IMPRESSIONS: 100000}

        result = service.get_baseline_comparison(current, baseline, threshold=0.05)

        assert result[MetricType.IMPRESSIONS]["difference_pct"] == -50.0
        assert result[MetricType.IMPRESSIONS]["is_significant"] is True

    def test_get_baseline_comparison_insignificant(self, service):
        """Test get_baseline_comparison with insignificant difference."""
        current = {MetricType.IMPRESSIONS: 102000}
        baseline = {MetricType.IMPRESSIONS: 100000}

        result = service.get_baseline_comparison(current, baseline, threshold=0.05)

        assert result[MetricType.IMPRESSIONS]["difference_pct"] == 2.0
        assert result[MetricType.IMPRESSIONS]["is_significant"] is False

    def test_get_baseline_comparison_new_metric(self, service):
        """Test get_baseline_comparison for metric not in baseline."""
        current = {MetricType.IMPRESSIONS: 100000}
        baseline = {}

        result = service.get_baseline_comparison(current, baseline, threshold=0.05)

        assert result[MetricType.IMPRESSIONS]["difference_pct"] == 100.0
        assert result[MetricType.IMPRESSIONS]["is_significant"] is True


class TestAggregationMethod:
    """Tests for AggregationMethod enum."""

    def test_enum_values(self):
        """Test enum has expected values."""
        assert AggregationMethod.SUM.value == "sum"
        assert AggregationMethod.AVG.value == "avg"
        assert AggregationMethod.MEDIAN.value == "median"
        assert AggregationMethod.WEIGHTED_AVG.value == "weighted_avg"
        assert AggregationMethod.MAX.value == "max"
        assert AggregationMethod.MIN.value == "min"