"""Tests for analytics insights_client module."""

import pytest
from datetime import datetime, timedelta
import zoneinfo

from backend.analytics.insights_client import InsightsClient, ApiError
from backend.analytics.models import (
    MetricType,
    ContentType,
    AccountMetrics,
    VideoMetrics,
    TimeSeriesData,
    InsightsResponse,
)


pytest.fixture
def client():
    """Create a test client with mock credentials."""
    return InsightsClient(
        access_token="test_token_123",
        account_id="account_123",
        timeout=30,
    )


class TestInsightsClient:
    """Tests for InsightsClient class."""

    def test_client_initialization(self, client):
        """Test client initializes with correct values."""
        assert client.access_token == "test_token_123"
        assert client.account_id == "account_123"
        assert client.timeout == 30
        assert client.BASE_URL == "https://graph.facebook.com/v19.0"

    def test_build_url(self, client):
        """Test URL building with parameters."""
        url = client._build_url("insights", {"metric": "impressions", "period": "day"})
        assert url == "https://graph.facebook.com/v19.0/account_123/insights?metric=impressions&period=day"

    def test_build_url_no_params(self, client):
        """Test URL building without parameters."""
        url = client._build_url("insights")
        assert url == "https://graph.facebook.com/v19.0/account_123/insights"

    def test_filter_sensitive_params(self, client):
        """Test filtering sensitive parameters from logging."""
        params = {
            "access_token": "secret_token",
            "refresh_token": "refresh_secret",
            "client_secret": "client_secret",
            "normal_param": "value",
        }
        filtered = client._filter_sensitive_params(params)
        assert filtered["access_token"] == "***REDACTED***"
        assert filtered["refresh_token"] == "***REDACTED***"
        assert filtered["client_secret"] == "***REDACTED***"
        assert filtered["normal_param"] == "value"

    def test_get_account_metrics_returns_mock(self, client):
        """Test get_account_metrics returns mocked data."""
        metrics = client.get_account_metrics(
            metric_names=["impressions", "reach", "engagement"],
            period="lifetime",
        )

        assert isinstance(metrics, AccountMetrics)
        assert metrics.account_id == "account_123"
        assert metrics.username == "test_user"
        assert metrics.follower_count == 10000
        assert MetricType.IMPRESSIONS in metrics.insights
        assert MetricType.REACH in metrics.insights
        assert MetricType.ENGAGEMENT in metrics.insights

    def test_get_account_metrics_with_time_range(self, client):
        """Test get_account_metrics with since/until parameters."""
        since = datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7)
        until = datetime.now(zoneinfo.ZoneInfo("UTC"))

        metrics = client.get_account_metrics(
            metric_names=["impressions"],
            period="day",
            since=since,
            until=until,
        )

        assert isinstance(metrics, AccountMetrics)
        assert metrics.period_start <= since + timedelta(seconds=1)
        assert metrics.period_end >= until - timedelta(seconds=1)

    def test_get_content_metrics_returns_mock(self, client):
        """Test get_content_metrics returns mocked data."""
        metrics = client.get_content_metrics(
            content_id="media_123",
            metric_names=["impressions", "reach", "like_count"],
        )

        assert isinstance(metrics, list)
        assert len(metrics) == 3
        for m in metrics:
            assert isinstance(m, VideoMetrics)
            assert m.content_id == "media_123"
            assert m.content_type == ContentType.REEL
            assert m.account_id == "account_123"
            assert m.metric_type in [MetricType.IMPRESSIONS, MetricType.REACH, MetricType.LIKE_COUNT]

    def test_get_content_metrics_default_metrics(self, client):
        """Test get_content_metrics uses all metrics when None provided."""
        metrics = client.get_content_metrics(content_id="media_123")

        assert len(metrics) == len(MetricType)

    def test_get_analytics_returns_mock(self, client):
        """Test get_analytics returns mocked InsightsResponse."""
        response = client.get_analytics(
            metric_names=["impressions"],
            period="week",
        )

        assert isinstance(response, InsightsResponse)
        assert isinstance(response.data, list)
        assert response.collected_at.tzinfo is not None

    def test_get_time_series_returns_mock(self, client):
        """Test get_time_series returns mocked time series data."""
        since = datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=3)
        until = datetime.now(zoneinfo.ZoneInfo("UTC"))

        data = client.get_time_series(
            content_id="media_123",
            metric="impressions",
            period="day",
            since=since,
            until=until,
        )

        assert isinstance(data, list)
        assert len(data) == 4  # 3 days + start day
        for point in data:
            assert isinstance(point, TimeSeriesData)
            assert point.metric_type == MetricType.IMPRESSIONS
            assert point.timestamp >= since
            assert point.timestamp <= until + timedelta(seconds=1)

    def test_get_time_series_hourly(self, client):
        """Test get_time_series with hourly period."""
        since = datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(hours=2)
        until = datetime.now(zoneinfo.ZoneInfo("UTC"))

        data = client.get_time_series(
            content_id="media_123",
            metric="reach",
            period="hour",
            since=since,
            until=until,
        )

        assert len(data) == 3  # 3 hours

    def test_get_time_series_weekly(self, client):
        """Test get_time_series with weekly period."""
        since = datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(weeks=2)
        until = datetime.now(zoneinfo.ZoneInfo("UTC"))

        data = client.get_time_series(
            content_id="media_123",
            metric="engagement",
            period="week",
            since=since,
            until=until,
        )

        assert len(data) == 3  # 2 weeks + start week

    def test_get_insights_endpoint(self, client):
        """Test get_insights_endpoint returns mocked response."""
        response = client.get_insights_endpoint("media_123/insights")

        assert isinstance(response, dict)
        assert "data" in response
        assert len(response["data"]) > 0

    def test_mock_account_metrics_structure(self, client):
        """Test mock account metrics has expected structure."""
        metrics = client._mock_account_metrics({})

        assert metrics.account_id == "account_123"
        assert metrics.username == "test_user"
        assert metrics.follower_count > 0
        assert metrics.following_count > 0
        assert metrics.media_count > 0
        assert len(metrics.insights) >= 6  # At least 6 metric types

    def test_mock_content_metrics_values(self, client):
        """Test mock content metrics have reasonable values."""
        metrics = client._mock_content_metrics("media_123", ["impressions", "reach"])

        for m in metrics:
            assert m.value > 0
            assert m.timestamp.tzinfo is not None
            assert m.content_id == "media_123"

    def test_mock_time_series_data_points(self, client):
        """Test mock time series generates correct number of points."""
        since = datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=1)
        until = datetime.now(zoneinfo.ZoneInfo("UTC"))

        data = client._mock_time_series("media_123", "impressions", "day", since, until)

        assert len(data) == 2  # 1 day difference + 1 = 2 points
        for point in data:
            assert point.metric_type == MetricType.IMPRESSIONS
            assert point.value > 0

    def test_get_mock_value_all_types(self, client):
        """Test _get_mock_value returns values for all metric types."""
        for metric_type in MetricType:
            value = client._get_mock_value(metric_type)
            assert value >= 0
            assert isinstance(value, (int, float))

    def test_mock_insights_response_structure(self, client):
        """Test mock insights response has expected structure."""
        response = client._mock_insights_response()

        assert "data" in response
        assert isinstance(response["data"], list)
        assert len(response["data"]) > 0
        assert "name" in response["data"][0]
        assert "period" in response["data"][0]
        assert "values" in response["data"][0]


class TestApiError:
    """Tests for ApiError exception."""

    def test_api_error_is_exception(self):
        """Test ApiError is an Exception subclass."""
        assert issubclass(ApiError, Exception)

    def test_api_error_can_be_raised(self):
        """Test ApiError can be raised and caught."""
        with pytest.raises(ApiError):
            raise ApiError("Test error")

    def test_api_error_message(self):
        """Test ApiError preserves message."""
        error = ApiError("Custom error message")
        assert str(error) == "Custom error message"


class TestInsightsClientTimezoneHandling:
    """Tests for timezone-aware datetime handling in client."""

    def test_get_account_metrics_timestamps_timezone_aware(self, client):
        """Test account metrics timestamps are timezone-aware."""
        metrics = client.get_account_metrics(["impressions"])

        assert metrics.period_start.tzinfo is not None
        assert metrics.period_end.tzinfo is not None

    def test_get_time_series_timestamps_timezone_aware(self, client):
        """Test time series data points have timezone-aware timestamps."""
        since = datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=1)
        until = datetime.now(zoneinfo.ZoneInfo("UTC"))

        data = client.get_time_series("media_123", "impressions", "day", since, until)

        for point in data:
            assert point.timestamp.tzinfo is not None

    def test_mock_time_series_respects_timezone(self, client):
        """Test mock time series uses UTC timezone."""
        since = datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=1)
        until = datetime.now(zoneinfo.ZoneInfo("UTC"))

        data = client._mock_time_series("media_123", "impressions", "day", since, until)

        for point in data:
            assert point.timestamp.tzinfo == zoneinfo.ZoneInfo("UTC")


class TestInsightsClientMockBehavior:
    """Tests to verify mock behavior is consistent."""

    def test_multiple_calls_return_different_values(self, client):
        """Test multiple calls return varying mock values (due to randomness)."""
        values = set()
        for _ in range(10):
            metrics = client.get_content_metrics("media_123", ["impressions"])
            values.add(metrics[0].value)

        # Should have some variation due to random generation
        assert len(values) > 1

    def test_mock_values_in_expected_ranges(self, client):
        """Test mock values fall within expected ranges."""
        metrics = client.get_content_metrics("media_123", ["impressions", "reach", "like_count"])

        for m in metrics:
            if m.metric_type == MetricType.IMPRESSIONS:
                assert 1000 <= m.value <= 100000
            elif m.metric_type == MetricType.REACH:
                assert 500 <= m.value <= 50000
            elif m.metric_type == MetricType.LIKE_COUNT:
                assert 20 <= m.value <= 2000