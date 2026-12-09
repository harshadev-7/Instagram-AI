"""Instagram Insights API client - mocked for testing."""

from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any
from zoneinfo import ZoneInfo
from enum import Enum
import logging

from .models import (
    AccountMetrics,
    VideoMetrics,
    ContentType,
    MetricType,
    InsightsResponse,
    TimeSeriesData,
)


logger = logging.getLogger(__name__)


class ApiError(Exception):
    """Exception for API errors."""
    pass


class InsightsClient:
    """Client for Instagram Insights API.

    This client is designed to work with both real Instagram Graph API
    and mocked responses for testing. All live API calls require
    proper authentication and authorization.
    """

    BASE_URL = "https://graph.facebook.com/v19.0"

    def __init__(self, access_token: str, account_id: str, timeout: int = 30):
        """Initialize the Insights client.

        Args:
            access_token: Instagram Graph API access token
            account_id: Instagram Business Account ID
            timeout: Request timeout in seconds
        """
        from backend.common.resilience import SafeLogger
        self.access_token = access_token
        self.account_id = account_id
        self.timeout = timeout
        self._logger = SafeLogger(logger)

    def _build_url(self, endpoint: str, params: Optional[Dict[str, Any]] = None) -> str:
        """Build API URL with parameters."""
        base = f"{self.BASE_URL}/{self.account_id}/{endpoint}"
        if params:
            query_string = "&".join(f"{k}={v}" for k, v in params.items())
            return f"{base}?{query_string}"
        return base

    def _filter_sensitive_params(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Filter out sensitive parameters from logging."""
        sensitive = {"access_token", "refresh_token", "client_secret", "password", "secret", "key", "credential"}
        return {
            k: "***REDACTED***" if (k.lower() in sensitive or any(s in k.lower() for s in ("token", "secret", "password"))) else v
            for k, v in params.items()
        }

    def get_account_metrics(
        self,
        metric_names: List[str],
        period: str = "lifetime",
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> AccountMetrics:
        """Retrieve account-level metrics.

        Args:
            metric_names: List of metric names to retrieve
            period: Time period (day, week, month, lifetime)
            since: Start datetime for metrics
            until: End datetime for metrics

        Returns:
            AccountMetrics with aggregated data

        Raises:
            ApiError: If the API request fails
        """
        # For production use, this would make a real API call
        # For testing, this returns mock data
        self._logger.debug(
            "Fetching account metrics",
            account_id=self.account_id, metrics=metric_names
        )

        # Build parameters
        params = {
            "access_token": self.access_token,
            "metric": ",".join(metric_names),
            "period": period,
        }

        if since:
            params["since"] = int(since.timestamp())
        if until:
            params["until"] = int(until.timestamp())

        # Mock response for testing
        return self._mock_account_metrics(params)

    def get_content_metrics(
        self,
        content_id: str,
        metric_names: Optional[List[str]] = None,
        period: str = "lifetime",
    ) -> List[VideoMetrics]:
        """Retrieve metrics for specific content.

        Args:
            content_id: Instagram Media ID
            metric_names: Optional list of specific metrics
            period: Time period for metrics

        Returns:
            List of VideoMetrics for the content
        """
        if metric_names is None:
            metric_names = [m.value for m in MetricType]

        self._logger.debug(
            "Fetching content metrics",
            content_id=content_id, metrics=metric_names
        )

        # Mock response for testing
        return self._mock_content_metrics(content_id, metric_names)

    def get_analytics(
        self,
        account_id: Optional[str] = None,
        metric_names: Optional[List[str]] = None,
        period: str = "lifetime",
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> InsightsResponse:
        """Retrieve analytics data with optional filtering.

        Args:
            account_id: Optional override account ID
            metric_names: Optional specific metrics
            period: Time period
            since: Start datetime
            until: End datetime

        Returns:
            InsightsResponse with raw data
        """
        target_account = account_id or self.account_id

        self._logger.debug(
            "Fetching analytics",
            account_id=target_account, period=period
        )

        # Mock response for testing
        return InsightsResponse(
            data=[],
            collected_at=datetime.now(tz=ZoneInfo("UTC")),
        )

    def get_time_series(
        self,
        content_id: str,
        metric: str,
        period: str = "day",
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        days: Optional[int] = None,
    ) -> List[TimeSeriesData]:
        """Retrieve time series data for a metric.

        Args:
            content_id: Instagram Media ID
            metric: Metric to retrieve time series for
            period: Time period (hour, day, week)
            since: Start datetime
            until: End datetime
            days: Number of days to look back (alternative to since)

        Returns:
            List of TimeSeriesData points
        """
        self._logger.debug(
            "Fetching time series data",
            content_id=content_id, metric=metric
        )

        # Mock response for testing
        return self._mock_time_series(content_id, metric, period, since, until)

    def get_insights_endpoint(self, endpoint: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Generic endpoint for insights retrieval.

        Args:
            endpoint: API endpoint path
            params: Query parameters

        Returns:
            API response as dictionary
        """
        url = self._build_url(endpoint, params)
        self._logger.debug("Fetching from insights endpoint", url=url)

        # Mock response for testing
        return self._mock_insights_response()

    # Mock methods for testing

    def _mock_account_metrics(self, params: Dict[str, Any]) -> AccountMetrics:
        """Generate mock account metrics for testing."""
        return AccountMetrics(
            account_id=self.account_id,
            username="test_user",
            follower_count=10000,
            following_count=500,
            media_count=150,
            profile_views=500,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={
                MetricType.IMPRESSIONS: 50000,
                MetricType.REACH: 25000,
                MetricType.ENGAGEMENT: 2500,
                MetricType.LIKE_COUNT: 1500,
                MetricType.COMMENT_COUNT: 200,
                MetricType.SHARE_COUNT: 100,
                MetricType.SAVES: 150,
            },
            period_start=datetime.now(tz=ZoneInfo("UTC")) - timedelta(days=30),
            period_end=datetime.now(tz=ZoneInfo("UTC")),
        )

    def _mock_content_metrics(
        self, content_id: str, metric_names: List[str]
    ) -> List[VideoMetrics]:
        """Generate mock content metrics for testing."""
        metrics = []
        for metric in metric_names:
            try:
                metric_type = MetricType(metric)
                value = self._get_mock_value(metric_type)

                metrics.append(VideoMetrics(
                    metric_type=metric_type,
                    value=value,
                    timestamp=datetime.now(tz=ZoneInfo("UTC")),
                    content_id=content_id,
                    content_type=ContentType.REEL,
                    account_id=self.account_id,
                ))
            except ValueError:
                continue

        return metrics

    def _mock_time_series(
        self,
        content_id: str,
        metric: str,
        period: str,
        since: Optional[datetime],
        until: Optional[datetime],
    ) -> List[TimeSeriesData]:
        """Generate mock time series data for testing."""
        since = since or datetime.now(tz=ZoneInfo("UTC")) - timedelta(days=7)
        until = until or datetime.now(tz=ZoneInfo("UTC"))

        data = []
        current = since

        while current <= until:
            try:
                metric_type = MetricType(metric)
                value = self._get_mock_value(metric_type)

                data.append(TimeSeriesData(
                    timestamp=current,
                    metric_type=metric_type,
                    value=value,
                ))
            except ValueError:
                pass

            if period == "hour":
                current += timedelta(hours=1)
            elif period == "week":
                current += timedelta(weeks=1)
            else:
                current += timedelta(days=1)

        return data

    def _mock_insights_response(self) -> Dict[str, Any]:
        """Generate mock insights response for testing."""
        return {
            "data": [
                {
                    "name": "impressions",
                    "period": "lifetime",
                    "values": [{"value": 50000, "end_time": "2024-01-01T00:00:00+0000"}],
                    "title": "Impressions",
                    "description": "Number of times this object was seen",
                }
            ]
        }

    def _get_mock_value(self, metric_type: MetricType) -> float:
        """Get a mock value for a metric type."""
        import random

        mock_values = {
            MetricType.IMPRESSIONS: lambda: random.randint(1000, 100000),
            MetricType.REACH: lambda: random.randint(500, 50000),
            MetricType.ENGAGEMENT: lambda: random.randint(50, 5000),
            MetricType.LIKE_COUNT: lambda: random.randint(20, 2000),
            MetricType.COMMENT_COUNT: lambda: random.randint(1, 200),
            MetricType.SHARE_COUNT: lambda: random.randint(1, 100),
            MetricType.SAVES: lambda: random.randint(1, 200),
            MetricType.VIDEO_VIEWS: lambda: random.randint(100, 50000),
            MetricType.PROFILE_VIEWS: lambda: random.randint(10, 500),
            MetricType.FOLLOWS: lambda: random.randint(1, 100),
            MetricType.LINK_CLICKS: lambda: random.randint(1, 200),
        }

        return mock_values.get(metric_type, lambda: 0)()