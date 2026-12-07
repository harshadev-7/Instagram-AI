"""Tests for analytics metrics_normalizer module."""

import pytest
from datetime import datetime, timedelta
import zoneinfo
import statistics

from backend.analytics.metrics_normalizer import MetricsNormalizer, NormalizationMethod
from backend.analytics.models import (
    MetricType,
    ContentType,
    VideoMetrics,
    AccountMetrics,
    TimeSeriesData,
    MetricsNormalizationConfig,
)


class TestMetricsNormalizer:
    """Tests for MetricsNormalizer class."""

    @pytest.fixture
    def normalizer(self):
        """Create a test normalizer with default config."""
        return MetricsNormalizer()

    @pytest.fixture
    def sample_metrics(self):
        """Create sample video metrics for testing."""
        base_time = datetime.now(zoneinfo.ZoneInfo("UTC"))
        return [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000 + i * 1000,
                timestamp=base_time + timedelta(hours=i),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
            for i in range(10)
        ]

    def test_normalizer_initialization(self, normalizer):
        """Test normalizer initializes with correct defaults."""
        assert normalizer.config is not None
        assert normalizer.config.enable_zscore is True
        assert normalizer.config.enable_minmax is True
        assert normalizer.config.window_size_days == 30

    def test_normalize_zscore(self, normalizer, sample_metrics):
        """Test Z-score normalization."""
        normalized = normalizer.normalize(sample_metrics, NormalizationMethod.ZSCORE)

        assert len(normalized) == len(sample_metrics)
        for m in normalized:
            assert m.normalized_value is not None
            assert isinstance(m.normalized_value, float)

    def test_normalize_minmax(self, normalizer, sample_metrics):
        """Test min-max normalization."""
        normalized = normalizer.normalize(sample_metrics, NormalizationMethod.MINMAX)

        assert len(normalized) == len(sample_metrics)
        for m in normalized:
            assert m.normalized_value is not None
            assert 0 <= m.normalized_value <= 1

    def test_normalize_none(self, normalizer, sample_metrics):
        """Test no normalization returns original values."""
        normalized = normalizer.normalize(sample_metrics, NormalizationMethod.NONE)

        assert len(normalized) == len(sample_metrics)
        for orig, norm in zip(sample_metrics, normalized):
            assert norm.normalized_value == float(orig.value)

    def test_normalize_empty_list(self, normalizer):
        """Test normalizing empty list returns empty list."""
        result = normalizer.normalize([], NormalizationMethod.ZSCORE)
        assert result == []

    def test_normalize_account_metrics(self, normalizer):
        """Test normalizing account metrics."""
        account_metrics = AccountMetrics(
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
            },
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
        )

        normalized = normalizer.normalize_account_metrics(account_metrics)

        assert isinstance(normalized, AccountMetrics)
        assert normalized.account_id == account_metrics.account_id
        for metric_type, value in normalized.insights.items():
            assert value >= 0

    def test_normalize_time_series(self, normalizer):
        """Test normalizing time series data."""
        base_time = datetime.now(zoneinfo.ZoneInfo("UTC"))
        time_series = [
            TimeSeriesData(
                timestamp=base_time + timedelta(hours=i),
                metric_type=MetricType.IMPRESSIONS,
                value=10000 + i * 1000,
            )
            for i in range(10)
        ]

        normalized = normalizer.normalize_time_series(time_series, NormalizationMethod.ZSCORE)

        assert len(normalized) == len(time_series)
        for point in normalized:
            assert point.normalized_value is not None

    def test_update_baseline(self, normalizer, sample_metrics):
        """Test updating baseline cache."""
        normalizer.update_baseline("media_123", sample_metrics)

        assert "media_123" in normalizer._baseline_cache
        assert MetricType.IMPRESSIONS in normalizer._baseline_cache["media_123"]
        baseline = normalizer._baseline_cache["media_123"][MetricType.IMPRESSIONS]
        expected = statistics.mean([m.value for m in sample_metrics])
        assert baseline == expected

    def test_zscore_normalize_single_content(self, normalizer):
        """Test Z-score normalization for a single content item."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000 + i * 1000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(hours=i),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
            for i in range(5)
        ]

        normalized = normalizer._zscore_normalize(metrics)

        assert len(normalized) == 5
        values = [m.normalized_value for m in normalized]
        mean = statistics.mean(values)
        std = statistics.stdev(values)
        # Z-scored values should have mean ~0 and std ~1
        assert abs(mean) < 0.01
        assert abs(std - 1.0) < 0.01

    def test_minmax_normalize_single_content(self, normalizer):
        """Test min-max normalization for a single content item."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000 + i * 1000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(hours=i),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
            for i in range(5)
        ]

        normalized = normalizer._minmax_normalize(metrics)

        assert len(normalized) == 5
        values = [m.normalized_value for m in normalized]
        assert min(values) == 0.0
        assert max(values) == 1.0

    def test_minmax_normalize_all_same_values(self, normalizer):
        """Test min-max normalization when all values are identical."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(hours=i),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
            for i in range(5)
        ]

        normalized = normalizer._minmax_normalize(metrics)

        # All values same -> should return 0.5
        for m in normalized:
            assert m.normalized_value == 0.5

    def test_none_normalize(self, normalizer, sample_metrics):
        """Test no normalization returns float values."""
        normalized = normalizer._none_normalize(sample_metrics)

        for orig, norm in zip(sample_metrics, normalized):
            assert norm.normalized_value == float(orig.value)

    def test_normalize_single_value_zscore(self, normalizer):
        """Test normalizing a single value with Z-score."""
        # Add some historical data first
        normalizer._historical_data["media_1"] = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_1",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
        ]
        normalizer._baseline_cache["media_1"] = {MetricType.IMPRESSIONS: 10000}

        value = normalizer._normalize_single_value(20000, MetricType.IMPRESSIONS, NormalizationMethod.ZSCORE)
        assert value == 2.0  # 20000 / 10000

    def test_normalize_single_value_minmax(self, normalizer):
        """Test normalizing a single value with min-max."""
        value = normalizer._normalize_single_value(50000, MetricType.IMPRESSIONS, NormalizationMethod.MINMAX)
        # Max value for impressions is 10,000,000
        expected = 50000 / 10_000_000
        assert abs(value - expected) < 0.0001

    def test_normalize_single_value_minmax_capped_at_1(self, normalizer):
        """Test min-max normalization caps at 1.0."""
        value = normalizer._normalize_single_value(20_000_000, MetricType.IMPRESSIONS, NormalizationMethod.MINMAX)
        assert value == 1.0

    def test_get_global_baseline(self, normalizer, sample_metrics):
        """Test getting global baseline across all content."""
        normalizer._historical_data["media_1"] = sample_metrics
        normalizer._historical_data["media_2"] = sample_metrics

        baseline = normalizer._get_global_baseline(MetricType.IMPRESSIONS)
        expected = statistics.mean([m.value for m in sample_metrics] + [m.value for m in sample_metrics])
        assert baseline == expected

    def test_get_global_baseline_empty(self, normalizer):
        """Test global baseline with no historical data."""
        baseline = normalizer._get_global_baseline(MetricType.IMPRESSIONS)
        assert baseline is None

    def test_get_max_value(self, normalizer):
        """Test getting max values for metric types."""
        assert normalizer._get_max_value(MetricType.IMPRESSIONS) == 10_000_000
        assert normalizer._get_max_value(MetricType.REACH) == 5_000_000
        assert normalizer._get_max_value(MetricType.LIKE_COUNT) == 500_000
        # Unknown metric type should return default
        assert normalizer._get_max_value(MetricType.FOLLOWS) == 50_000

    def test_group_by_content(self, normalizer):
        """Test grouping metrics by content ID."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_1",
                content_type=ContentType.REEL,
                account_id="account_123",
            ),
            VideoMetrics(
                metric_type=MetricType.REACH,
                value=5000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_1",
                content_type=ContentType.REEL,
                account_id="account_123",
            ),
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=20000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_2",
                content_type=ContentType.REEL,
                account_id="account_123",
            ),
        ]

        grouped = normalizer._group_by_content(metrics)

        assert len(grouped) == 2
        assert len(grouped["media_1"]) == 2
        assert len(grouped["media_2"]) == 1

    def test_copy_with_normalized(self, normalizer, sample_metrics):
        """Test creating copy with normalized value."""
        original = sample_metrics[0]
        copied = normalizer._copy_with_normalized(original, 1.5)

        assert copied.content_id == original.content_id
        assert copied.metric_type == original.metric_type
        assert copied.normalized_value == 1.5
        assert copied.value == original.value

    def test_calculate_performance_index(self, normalizer):
        """Test calculating performance index."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_1",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.5,
            ),
            VideoMetrics(
                metric_type=MetricType.REACH,
                value=5000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_1",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.6,
            ),
            VideoMetrics(
                metric_type=MetricType.ENGAGEMENT,
                value=1000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_1",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=0.8,
            ),
        ]

        index = normalizer.calculate_performance_index(metrics)

        assert 0 <= index <= 100
        # With weights: IMPRESSIONS=0.15, REACH=0.15, ENGAGEMENT=0.25
        # Score = 0.5*0.15 + 0.6*0.15 + 0.8*0.25 = 0.075 + 0.09 + 0.2 = 0.365
        # * 100 = 36.5
        assert abs(index - 36.5) < 1.0

    def test_calculate_performance_index_custom_weights(self, normalizer):
        """Test performance index with custom weights."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_1",
                content_type=ContentType.REEL,
                account_id="account_123",
                normalized_value=1.0,
            ),
        ]

        custom_weights = {MetricType.IMPRESSIONS: 1.0}
        index = normalizer.calculate_performance_index(metrics, custom_weights)
        assert index == 100.0

    def test_calculate_performance_index_empty(self, normalizer):
        """Test performance index with empty metrics."""
        index = normalizer.calculate_performance_index([])
        assert index == 0.0

    def test_zscore_with_insufficient_data(self, normalizer):
        """Test Z-score with single data point returns 0."""
        metrics = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_1",
                content_type=ContentType.REEL,
                account_id="account_123",
            ),
        ]

        normalized = normalizer._zscore_normalize(metrics)
        assert normalized[0].normalized_value == 0.0

    def test_normalize_account_metrics_empty_insights(self, normalizer):
        """Test normalizing account metrics with empty insights."""
        account_metrics = AccountMetrics(
            account_id="account_123",
            username="test_user",
            follower_count=10000,
            following_count=500,
            media_count=100,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={},
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
        )

        normalized = normalizer.normalize_account_metrics(account_metrics)
        assert normalized.insights == {}

    def test_normalize_time_series_grouped_by_metric(self, normalizer):
        """Test time series normalization groups by metric type."""
        base_time = datetime.now(zoneinfo.ZoneInfo("UTC"))
        time_series = [
            TimeSeriesData(
                timestamp=base_time + timedelta(hours=i),
                metric_type=MetricType.IMPRESSIONS,
                value=10000 + i * 1000,
            )
            for i in range(5)
        ] + [
            TimeSeriesData(
                timestamp=base_time + timedelta(hours=i),
                metric_type=MetricType.REACH,
                value=5000 + i * 500,
            )
            for i in range(5)
        ]

        normalized = normalizer.normalize_time_series(time_series, NormalizationMethod.ZSCORE)

        # Should have 10 points
        assert len(normalized) == 10
        # First 5 should be IMPRESSIONS
        for i in range(5):
            assert normalized[i].metric_type == MetricType.IMPRESSIONS
        # Last 5 should be REACH
        for i in range(5, 10):
            assert normalized[i].metric_type == MetricType.REACH


class TestNormalizationMethod:
    """Tests for NormalizationMethod enum."""

    def test_enum_values(self):
        """Test enum has expected values."""
        assert NormalizationMethod.ZSCORE.value == "zscore"
        assert NormalizationMethod.MINMAX.value == "minmax"
        assert NormalizationMethod.RANK.value == "rank"
        assert NormalizationMethod.NONE.value == "none"


class TestMetricsNormalizationConfig:
    """Tests for MetricsNormalizationConfig model."""

    def test_default_config(self):
        """Test default configuration values."""
        config = MetricsNormalizationConfig()
        assert config.enable_zscore is True
        assert config.enable_minmax is True
        assert config.window_size_days == 30
        assert config.outlier_threshold == 3.0
        assert config.normalize_missing is False
        assert config.fill_method == "interpolate"
        assert config.timezone == "UTC"

    def test_custom_config(self):
        """Test custom configuration values."""
        config = MetricsNormalizationConfig(
            enable_zscore=False,
            enable_minmax=False,
            window_size_days=60,
            outlier_threshold=2.5,
            normalize_missing=True,
            fill_method="forward",
            timezone="America/New_York",
        )
        assert config.enable_zscore is False
        assert config.enable_minmax is False
        assert config.window_size_days == 60
        assert config.outlier_threshold == 2.5
        assert config.normalize_missing is True
        assert config.fill_method == "forward"
        assert config.timezone == "America/New_York"