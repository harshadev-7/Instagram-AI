"""Tests for analytics reporting_service module."""

import pytest
from datetime import datetime, timedelta
import zoneinfo
import json
import csv
import io

from backend.analytics.reporting_service import (
    ReportingService,
    ReportType,
    ReportConfig,
    ReportMetadata,
)
from backend.analytics.models import (
    MetricType,
    ContentType,
    VideoMetrics,
    AccountMetrics,
    TimeSeriesData,
    AnalyticsJobStatus,
    AnalyticsJob,
)
from backend.analytics.aggregation_service import AggregatedMetrics, AggregationWindow
from backend.analytics.analytics_repository import AnalyticsRepository


class TestReportingService:
    """Tests for ReportingService class."""

    @pytest.fixture
    def mock_repo(self):
        """Create a mock repository."""
        return Mock(spec=AnalyticsRepository)

    @pytest.fixture
    def service(self, mock_repo):
        """Create a test service with mock repository."""
        return ReportingService(repository=mock_repo)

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
    def sample_aggregated_metrics(self, sample_window):
        """Create sample aggregated metrics."""
        return AggregatedMetrics(
            content_type=ContentType.REEL,
            period=sample_window,
            metrics={
                MetricType.IMPRESSIONS: 100000.0,
                MetricType.REACH: 50000.0,
                MetricType.ENGAGEMENT: 10000.0,
            },
            counts={
                MetricType.IMPRESSIONS: 1,
                MetricType.REACH: 1,
                MetricType.ENGAGEMENT: 1,
            },
            confidence=0.95,
        )

    def test_service_initialization(self, mock_repo):
        """Test service initializes correctly."""
        service = ReportingService(repository=mock_repo)
        assert service.repository == mock_repo
        assert service._logger is not None

    def test_service_default_repo(self):
        """Test service creates default repository if not provided."""
        service = ReportingService()
        assert service.repository is not None
        assert isinstance(service.repository, AnalyticsRepository)

    # generate_report Tests

    def test_generate_report_account_summary(self, service, mock_repo, sample_account_metrics, sample_window):
        """Test generating account summary report."""
        mock_repo.get_account_metrics.return_value = sample_account_metrics

        config = ReportConfig(
            report_type=ReportType.ACCOUNT_SUMMARY,
            account_id="account_123",
            window=sample_window,
        )

        report = service.generate_report(config)

        assert report is not None
        assert report.metadata.report_type == ReportType.ACCOUNT_SUMMARY
        assert report.metadata.account_id == "account_123"
        assert "account_overview" in report.data
        assert "top_metrics" in report.data
        assert "engagement_rate" in report.data

    def test_generate_report_content_performance(self, service, mock_repo, sample_aggregated_metrics, sample_window):
        """Test generating content performance report."""
        mock_repo.get_account_metrics.return_value = AccountMetrics(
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
            timezone="UTC",
        )

        config = ReportConfig(
            report_type=ReportType.CONTENT_PERFORMANCE,
            account_id="account_123",
            content_type=ContentType.REEL,
            window=sample_window,
        )

        report = service.generate_report(config)

        assert report is not None
        assert report.metadata.report_type == ReportType.CONTENT_PERFORMANCE
        assert report.metadata.content_type == ContentType.REEL
        assert "content_overview" in report.data

    def test_generate_report_trends(self, service, mock_repo, sample_window):
        """Test generating trends report."""
        # Create multiple account metrics for different periods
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
            AccountMetrics(
                account_id="account_123",
                username="test_user",
                follower_count=11000,
                following_count=550,
                media_count=105,
                profile_views=5500,
                website_clicks=110,
                email_contacts=11,
                phone_contacts=6,
                insights={MetricType.IMPRESSIONS: 120000},
                period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=14),
                period_end=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
                timezone="UTC",
            ),
        ]

        config = ReportConfig(
            report_type=ReportType.TRENDS,
            account_id="account_123",
            window=sample_window,
        )

        report = service.generate_report(config)

        assert report is not None
        assert report.metadata.report_type == ReportType.TRENDS
        assert "trend_analysis" in report.data

    def test_generate_report_comparison(self, service, mock_repo, sample_window):
        """Test generating comparison report."""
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
            AccountMetrics(
                account_id="account_456",
                username="competitor",
                follower_count=15000,
                following_count=600,
                media_count=120,
                profile_views=8000,
                website_clicks=150,
                email_contacts=15,
                phone_contacts=8,
                insights={MetricType.IMPRESSIONS: 150000},
                period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
                period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
                timezone="UTC",
            ),
        ]

        config = ReportConfig(
            report_type=ReportType.COMPARISON,
            account_id="account_123",
            compare_account_ids=["account_456"],
            window=sample_window,
        )

        report = service.generate_report(config)

        assert report is not None
        assert report.metadata.report_type == ReportType.COMPARISON
        assert "comparison" in report.data
        assert "account_456" in report.data["comparison"]

    def test_generate_report_insights(self, service, mock_repo, sample_account_metrics, sample_window):
        """Test generating insights report."""
        mock_repo.get_account_metrics.return_value = sample_account_metrics

        config = ReportConfig(
            report_type=ReportType.INSIGHTS,
            account_id="account_123",
            window=sample_window,
        )

        report = service.generate_report(config)

        assert report is not None
        assert report.metadata.report_type == ReportType.INSIGHTS
        assert "insights" in report.data
        assert "recommendations" in report.data

    def test_generate_report_invalid_type(self, service, sample_window):
        """Test generating report with invalid type raises error."""
        config = ReportConfig(
            report_type="INVALID_TYPE",
            account_id="account_123",
            window=sample_window,
        )

        with pytest.raises(ValueError):
            service.generate_report(config)

    def test_generate_report_no_data(self, service, mock_repo, sample_window):
        """Test generating report when no data available."""
        mock_repo.get_account_metrics.return_value = None

        config = ReportConfig(
            report_type=ReportType.ACCOUNT_SUMMARY,
            account_id="account_123",
            window=sample_window,
        )

        report = service.generate_report(config)

        assert report is not None
        assert report.metadata.report_type == ReportType.ACCOUNT_SUMMARY
        assert "error" in report.data

    # format_report Tests

    def test_format_report_json(self, service, sample_account_metrics, sample_window):
        """Test formatting report as JSON."""
        report = service.generate_report(ReportConfig(
            report_type=ReportType.ACCOUNT_SUMMARY,
            account_id="account_123",
            window=sample_window,
        ))

        formatted = service.format_report(report, "json")

        assert isinstance(formatted, str)
        parsed = json.loads(formatted)
        assert parsed["metadata"]["report_type"] == "account_summary"
        assert "data" in parsed

    def test_format_report_csv(self, service, sample_account_metrics, sample_window):
        """Test formatting report as CSV."""
        report = service.generate_report(ReportConfig(
            report_type=ReportType.ACCOUNT_SUMMARY,
            account_id="account_123",
            window=sample_window,
        ))

        formatted = service.format_report(report, "csv")

        assert isinstance(formatted, str)
        # CSV should have headers and data rows
        lines = formatted.strip().split('\n')
        assert len(lines) >= 1

    def test_format_report_html(self, service, sample_account_metrics, sample_window):
        """Test formatting report as HTML."""
        report = service.generate_report(ReportConfig(
            report_type=ReportType.ACCOUNT_SUMMARY,
            account_id="account_123",
            window=sample_window,
        ))

        formatted = service.format_report(report, "html")

        assert isinstance(formatted, str)
        assert "<html" in formatted.lower() or "<table" in formatted.lower()

    def test_format_report_invalid_format(self, service, sample_account_metrics, sample_window):
        """Test formatting report with invalid format."""
        report = service.generate_report(ReportConfig(
            report_type=ReportType.ACCOUNT_SUMMARY,
            account_id="account_123",
            window=sample_window,
        ))

        with pytest.raises(ValueError):
            service.format_report(report, "invalid")

    # _build_account_summary Tests

    def test_build_account_summary(self, service, sample_account_metrics, sample_window):
        """Test building account summary data."""
        data = service._build_account_summary(sample_account_metrics, sample_window)

        assert "account_overview" in data
        assert "top_metrics" in data
        assert "engagement_rate" in data
        assert data["account_overview"]["username"] == "test_user"
        assert data["account_overview"]["follower_count"] == 10000

    def test_build_account_summary_calculates_engagement_rate(self, service, sample_account_metrics, sample_window):
        """Test engagement rate calculation in account summary."""
        data = service._build_account_summary(sample_account_metrics, sample_window)

        # Engagement rate = (engagement / reach) * 100
        # = (10000 / 50000) * 100 = 20%
        engagement_rate = data["engagement_rate"]
        assert abs(engagement_rate - 20.0) < 0.01

    # _build_content_performance Tests

    def test_build_content_performance(self, service, sample_aggregated_metrics, sample_window):
        """Test building content performance data."""
        data = service._build_content_performance(sample_aggregated_metrics, ContentType.REEL, sample_window)

        assert "content_overview" in data
        assert "metric_breakdown" in data
        assert data["content_overview"]["content_type"] == "reel"
        assert data["content_overview"]["confidence"] == 0.95

    # _build_trends Tests

    def test_build_trends(self, service, sample_window):
        """Test building trends data."""
        current = AccountMetrics(
            account_id="account_123",
            username="test_user",
            follower_count=10000,
            following_count=500,
            media_count=100,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={MetricType.IMPRESSIONS: 100000, MetricType.REACH: 50000},
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
            timezone="UTC",
        )
        previous = AccountMetrics(
            account_id="account_123",
            username="test_user",
            follower_count=9500,
            following_count=480,
            media_count=95,
            profile_views=4500,
            website_clicks=90,
            email_contacts=9,
            phone_contacts=4,
            insights={MetricType.IMPRESSIONS: 80000, MetricType.REACH: 40000},
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=14),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            timezone="UTC",
        )

        data = service._build_trends(current, previous, sample_window)

        assert "trend_analysis" in data
        assert "growth_rates" in data
        assert "period_comparison" in data
        assert MetricType.IMPRESSIONS in data["growth_rates"]

    # _build_comparison Tests

    def test_build_comparison(self, service, sample_window):
        """Test building comparison data."""
        primary = AccountMetrics(
            account_id="account_123",
            username="test_user",
            follower_count=10000,
            following_count=500,
            media_count=100,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={MetricType.IMPRESSIONS: 100000, MetricType.REACH: 50000},
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
            timezone="UTC",
        )
        comparisons = {
            "account_456": AccountMetrics(
                account_id="account_456",
                username="competitor",
                follower_count=15000,
                following_count=600,
                media_count=120,
                profile_views=8000,
                website_clicks=150,
                email_contacts=15,
                phone_contacts=8,
                insights={MetricType.IMPRESSIONS: 150000, MetricType.REACH: 80000},
                period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
                period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
                timezone="UTC",
            ),
        }

        data = service._build_comparison(primary, comparisons, sample_window)

        assert "comparison" in data
        assert "account_456" in data["comparison"]
        assert "differences" in data["comparison"]["account_456"]

    # _build_insights Tests

    def test_build_insights(self, service, sample_account_metrics, sample_window):
        """Test building insights data."""
        data = service._build_insights(sample_account_metrics, sample_window)

        assert "insights" in data
        assert "recommendations" in data
        assert len(data["insights"]) > 0
        assert len(data["recommendations"]) > 0

    # _generate_recommendations Tests

    def test_generate_recommendations_high_engagement(self, service):
        """Test recommendations for high engagement."""
        metrics = AccountMetrics(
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
                MetricType.ENGAGEMENT: 15000,  # High engagement rate
                MetricType.LIKE_COUNT: 5000,
                MetricType.COMMENT_COUNT: 1000,
            },
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
            timezone="UTC",
        )

        recommendations = service._generate_recommendations(metrics)

        assert isinstance(recommendations, list)
        assert len(recommendations) > 0

    def test_generate_recommendations_low_engagement(self, service):
        """Test recommendations for low engagement."""
        metrics = AccountMetrics(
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
                MetricType.ENGAGEMENT: 1000,  # Low engagement rate
                MetricType.LIKE_COUNT: 500,
                MetricType.COMMENT_COUNT: 50,
            },
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
            timezone="UTC",
        )

        recommendations = service._generate_recommendations(metrics)

        assert isinstance(recommendations, list)
        assert len(recommendations) > 0
        # Should recommend improving engagement
        rec_text = " ".join(recommendations).lower()
        assert "engagement" in rec_text or "interaction" in rec_text

    # ReportConfig Tests

    def test_report_config_defaults(self, sample_window):
        """Test ReportConfig default values."""
        config = ReportConfig(
            report_type=ReportType.ACCOUNT_SUMMARY,
            account_id="account_123",
            window=sample_window,
        )

        assert config.report_type == ReportType.ACCOUNT_SUMMARY
        assert config.account_id == "account_123"
        assert config.content_type is None
        assert config.compare_account_ids is None
        assert config.format == "json"
        assert config.include_charts is False

    def test_report_config_custom(self, sample_window):
        """Test ReportConfig custom values."""
        config = ReportConfig(
            report_type=ReportType.CONTENT_PERFORMANCE,
            account_id="account_123",
            content_type=ContentType.REEL,
            compare_account_ids=["account_456"],
            format="csv",
            include_charts=True,
            window=sample_window,
        )

        assert config.report_type == ReportType.CONTENT_PERFORMANCE
        assert config.content_type == ContentType.REEL
        assert config.compare_account_ids == ["account_456"]
        assert config.format == "csv"
        assert config.include_charts is True

    # ReportMetadata Tests

    def test_report_metadata(self, sample_window):
        """Test ReportMetadata creation."""
        metadata = ReportMetadata(
            report_type=ReportType.ACCOUNT_SUMMARY,
            account_id="account_123",
            content_type=ContentType.REEL,
            window=sample_window,
            generated_at=datetime.now(zoneinfo.ZoneInfo("UTC")),
        )

        assert metadata.report_type == ReportType.ACCOUNT_SUMMARY
        assert metadata.account_id == "account_123"
        assert metadata.content_type == ContentType.REEL
        assert metadata.generated_at.tzinfo is not None

    # ReportType Tests

    def test_report_type_enum_values(self):
        """Test ReportType enum has expected values."""
        assert ReportType.ACCOUNT_SUMMARY.value == "account_summary"
        assert ReportType.CONTENT_PERFORMANCE.value == "content_performance"
        assert ReportType.TRENDS.value == "trends"
        assert ReportType.COMPARISON.value == "comparison"
        assert ReportType.INSIGHTS.value == "insights"


class TestReportFormatting:
    """Tests for specific report formatting logic."""

    @pytest.fixture
    def service(self):
        """Create a test service."""
        return ReportingService()

    def test_json_formatting_preserves_structure(self, service):
        """Test JSON formatting preserves all data structure."""
        report_data = {
            "test_key": "test_value",
            "nested": {"inner": 123},
            "list": [1, 2, 3],
        }

        metadata = ReportMetadata(
            report_type=ReportType.ACCOUNT_SUMMARY,
            account_id="account_123",
            window=AggregationWindow.last_n_days(7),
            generated_at=datetime.now(zoneinfo.ZoneInfo("UTC")),
        )

        # Mock a report object
        class MockReport:
            def __init__(self, metadata, data):
                self.metadata = metadata
                self.data = data

        report = MockReport(metadata, report_data)
        formatted = service.format_report(report, "json")

        parsed = json.loads(formatted)
        assert parsed["data"]["test_key"] == "test_value"
        assert parsed["data"]["nested"]["inner"] == 123
        assert parsed["data"]["list"] == [1, 2, 3]

    def test_csv_formatting_flattens_dict(self, service):
        """Test CSV formatting flattens nested dict."""
        report_data = {
            "metric1": 100,
            "metric2": 200,
            "nested": {"inner": 300},
        }

        metadata = ReportMetadata(
            report_type=ReportType.ACCOUNT_SUMMARY,
            account_id="account_123",
            window=AggregationWindow.last_n_days(7),
            generated_at=datetime.now(zoneinfo.ZoneInfo("UTC")),
        )

        class MockReport:
            def __init__(self, metadata, data):
                self.metadata = metadata
                self.data = data

        report = MockReport(metadata, report_data)
        formatted = service.format_report(report, "csv")

        # CSV should contain the flattened data
        assert "metric1" in formatted
        assert "metric2" in formatted


# Need to import Mock
from unittest.mock import Mock