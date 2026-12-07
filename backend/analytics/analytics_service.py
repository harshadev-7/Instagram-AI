"""Analytics service for collecting and processing metrics."""

from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Callable
from zoneinfo import ZoneInfo
from enum import Enum
import logging
import uuid
import asyncio
from functools import wraps

from .models import (
    VideoMetrics,
    AccountMetrics,
    ContentType,
    MetricType,
    AnalyticsJob,
    AnalyticsJobStatus,
    MetricsNormalizationConfig,
)
from .insights_client import InsightsClient
from .metrics_normalizer import MetricsNormalizer
from .analytics_repository import AnalyticsRepository


logger = logging.getLogger(__name__)


class ErrorClass(str, Enum):
    """Error classifications for analytics operations."""
    AUTH = "AUTH"
    RATE_LIMIT = "RATE_LIMIT"
    TEMPORARY_SERVER = "TEMPORARY_SERVER"
    NETWORK = "NETWORK"
    TIMEOUT = "TIMEOUT"
    INVALID = "INVALID"
    PERMANENT = "PERMANENT"
    UNKNOWN = "UNKNOWN"


class RetryPolicy(str, Enum):
    """Retry policies for analytics operations."""
    EXPONENTIAL = "exponential"
    FIXED = "fixed"
    LINEAR = "linear"
    NONE = "none"


def retry_with_backoff(
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    exponential_base: float = 2.0,
    retry_on: Optional[Callable[[Exception], bool]] = None,
):
    """Decorator for retrying operations with backoff.

    Args:
        max_attempts: Maximum number of retry attempts
        base_delay: Base delay in seconds
        max_delay: Maximum delay in seconds
        exponential_base: Base for exponential backoff calculation
        retry_on: Function to determine if exception should trigger retry

    Returns:
        Decorated function
    """
    import random
    import time

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None

            for attempt in range(max_attempts):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    last_exception = e

                    if retry_on and not retry_on(e):
                        raise

                    if attempt < max_attempts - 1:
                        delay = min(
                            base_delay * (exponential_base ** attempt),
                            max_delay
                        )
                        jitter = random.uniform(0, delay * 0.1)
                        time.sleep(delay + jitter)

            raise last_exception

        return wrapper

    return decorator


class AnalyticsService:
    """Service for collecting and processing Instagram analytics.

    Orchestrates metrics collection, normalization, storage, and reporting.
    """

    def __init__(
        self,
        client: InsightsClient,
        repository: Optional[AnalyticsRepository] = None,
        normalizer: Optional[MetricsNormalizer] = None,
        config: Optional[MetricsNormalizationConfig] = None,
    ):
        """Initialize the analytics service.

        Args:
            client: Insights client for API calls
            repository: Storage repository (creates default if not provided)
            normalizer: Metrics normalizer (creates default if not provided)
            config: Normalization configuration
        """
        from backend.common.resilience import SafeLogger
        self._logger = SafeLogger(logger)
        self.client = client
        self.normalizer = normalizer or MetricsNormalizer(config)
        self.repository = repository or AnalyticsRepository()
        self.config = config or MetricsNormalizationConfig()

    def collect_account_metrics(
        self,
        account_id: str,
        metrics: Optional[List[str]] = None,
        period: str = "lifetime",
    ) -> AccountMetrics:
        """Collect account-level metrics.

        Args:
            account_id: Instagram account ID
            metrics: Optional list of specific metrics
            period: Time period for metrics

        Returns:
            AccountMetrics with collected data
        """
        metric_names = metrics or [m.value for m in MetricType]

        # Fetch from API
        account_metrics = self.client.get_account_metrics(
            metric_names=metric_names,
            period=period,
        )

        # Store in repository
        self.repository.add_account_metrics(account_metrics)

        # Normalize
        normalized = self.normalizer.normalize_account_metrics(account_metrics)

        self._logger.info(
            "Collected account metrics",
            account_id=account_id, metric_count=len(account_metrics.insights)
        )

        return normalized

    def collect_content_metrics(
        self,
        content_id: str,
        metrics: Optional[List[str]] = None,
        normalize: bool = True,
    ) -> List[VideoMetrics]:
        """Collect metrics for specific content.

        Args:
            content_id: Instagram Media ID
            metrics: Optional list of specific metrics
            normalize: Whether to normalize metrics

        Returns:
            List of VideoMetrics for the content
        """
        collected = self.client.get_content_metrics(content_id, metrics)

        # Store raw metrics
        for m in collected:
            self.repository.add_video_metrics(m)

        # Normalize if requested
        if normalize:
            self.normalizer.update_baseline(content_id, collected)
            normalized = self.normalizer.normalize(collected)
        else:
            normalized = collected

        return normalized

    def collect_time_series(
        self,
        content_id: str,
        metric: MetricType,
        period: str = "day",
        days: int = 30,
    ) -> List[VideoMetrics]:
        """Collect time series data for a metric.

        Args:
            content_id: Instagram Media ID
            metric: Metric to collect
            period: Time period for data points
            days: Number of days to collect

        Returns:
            List of time series metrics
        """
        since = datetime.now(tz=ZoneInfo("UTC")) - timedelta(days=days)

        time_series = self.client.get_time_series(
            content_id=content_id,
            metric=metric.value,
            period=period,
            since=since,
            until=datetime.now(tz=ZoneInfo("UTC")),
            days=days,
        )

        # Convert to VideoMetrics for storage
        metrics = [
            VideoMetrics(
                metric_type=metric,
                value=m.value,
                timestamp=m.timestamp,
                content_id=content_id,
                content_type=ContentType.REEL,
                account_id=self.client.account_id,
            )
            for m in time_series
        ]

        # Store and normalize
        for m in metrics:
            self.repository.add_video_metrics(m)

        return self.normalizer.normalize(metrics)

    def create_analytics_job(
        self,
        account_id: str,
        content_id: Optional[str] = None,
        metric_types: Optional[List[MetricType]] = None,
        priority: int = 0,
    ) -> AnalyticsJob:
        """Create an analytics collection job.

        Args:
            account_id: Account to collect metrics for
            content_id: Optional specific content
            metric_types: Optional specific metrics
            priority: Job priority (0-10)

        Returns:
            Created AnalyticsJob
        """
        job = AnalyticsJob(
            job_id=str(uuid.uuid4()),
            account_id=account_id,
            content_id=content_id,
            metric_types=metric_types or list(MetricType),
            priority=priority,
        )

        self.repository.add_job(job)

        return job

    def execute_job(self, job: AnalyticsJob) -> bool:
        """Execute an analytics collection job.

        Args:
            job: Job to execute

        Returns:
            True if successful, False otherwise
        """
        job.mark_queued()
        self.repository.update_job(job)

        try:
            job.mark_completed()
            self.repository.update_job(job)
            return True
        except Exception as e:
            job.mark_failed(str(e))
            self.repository.update_job(job)
            return False

    def get_aggregated_metrics(
        self,
        account_id: str,
        content_type: ContentType,
        start_date: datetime,
        end_date: datetime,
    ) -> Dict[MetricType, float]:
        """Get aggregated metrics for analysis.

        Args:
            account_id: Account ID
            content_type: Content type to filter
            start_date: Start date range
            end_date: End date range

        Returns:
            Dictionary of metric types to aggregated values
        """
        # This would typically query the repository for aggregated data
        # For now, return empty dict as placeholder
        return {}

    def delete_job(self, job_id: str) -> bool:
        """Delete an analytics job.

        Args:
            job_id: Job ID to delete

        Returns:
            True if deleted, False if not found
        """
        return self.repository.delete_job(job_id)

    def get_job(self, job_id: str) -> Optional[AnalyticsJob]:
        """Get an analytics job by ID.

        Args:
            job_id: Job ID

        Returns:
            AnalyticsJob or None if not found
        """
        return self.repository.get_job(job_id)

    def list_jobs(
        self,
        account_id: Optional[str] = None,
        status: Optional[AnalyticsJobStatus] = None,
        limit: int = 100,
    ) -> List[AnalyticsJob]:
        """List analytics jobs with optional filters.

        Args:
            account_id: Optional account ID filter
            status: Optional status filter
            limit: Maximum results

        Returns:
            List of AnalyticsJobs
        """
        return self.repository.query_jobs(
            account_id=account_id,
            status=status,
            limit=limit,
        )