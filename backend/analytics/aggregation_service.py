"""Analytics aggregation service for combining metrics across time and content."""

from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Callable
from zoneinfo import ZoneInfo
from enum import Enum
import logging
import statistics
from dataclasses import dataclass, field

from .models import (
    VideoMetrics,
    AccountMetrics,
    ContentType,
    MetricType,
    AccountMetrics,
)
from .analytics_repository import AnalyticsRepository


logger = logging.getLogger(__name__)


class AggregationMethod(str, Enum):
    """Methods for aggregating metrics."""
    SUM = "sum"
    AVG = "avg"
    MEDIAN = "median"
    WEIGHTED_AVG = "weighted_avg"
    MAX = "max"
    MIN = "min"


@dataclass
class AggregationWindow:
    """Time window for aggregation."""
    start: datetime
    end: datetime
    timezone: str = "UTC"

    @classmethod
    def last_n_days(cls, days: int, timezone: str = "UTC") -> "AggregationWindow":
        """Create a window for the last N days."""
        now = datetime.now(tz=ZoneInfo(timezone))
        start = now - timedelta(days=days)
        return cls(start=start, end=now, timezone=timezone)

    @classmethod
    def last_n_weeks(cls, weeks: int, timezone: str = "UTC") -> "AggregationWindow":
        """Create a window for the last N weeks."""
        now = datetime.now(tz=ZoneInfo(timezone))
        start = now - timedelta(weeks=weeks)
        return cls(start=start, end=now, timezone=timezone)

    @classmethod
    def last_n_months(cls, months: int, timezone: str = "UTC") -> "AggregationWindow":
        """Create a window for the last N months."""
        import calendar
        now = datetime.now(tz=ZoneInfo(timezone))
        total_months = now.year * 12 + (now.month - 1) - months
        year, month_zero = divmod(total_months, 12)
        month = month_zero + 1
        day = min(now.day, calendar.monthrange(year, month)[1])
        start = now.replace(year=year, month=month, day=day)
        return cls(start=start, end=now, timezone=timezone)


@dataclass
class AggregationConfig:
    """Configuration for aggregation operations."""
    method: AggregationMethod = AggregationMethod.AVG
    weight_by_engagement: bool = True
    min_data_points: int = 3
    include_raw_data: bool = False
    time_zone: str = "UTC"


@dataclass
class AggregatedMetrics:
    """Aggregated metrics result."""
    content_type: ContentType
    period: AggregationWindow
    metrics: Dict[MetricType, float]
    counts: Dict[MetricType, int]
    confidence: float
    raw_points: Optional[int] = None


class AggregationService:
    """Service for aggregating analytics data across time and content.

    Provides methods to combine metrics from multiple data sources
    with configurable aggregation strategies.
    """

    def __init__(self, repository: Optional[AnalyticsRepository] = None):
        """Initialize the aggregation service.

        Args:
            repository: Storage repository for data access
        """
        from backend.common.resilience import SafeLogger
        self._logger = SafeLogger(logger)
        self.repository = repository or AnalyticsRepository()

    def aggregate_account_metrics(
        self,
        account_id: str,
        window: AggregationWindow,
        config: Optional[AggregationConfig] = None,
    ) -> Optional[AggregatedMetrics]:
        """Aggregate metrics for an account over a time window.

        Args:
            account_id: Instagram account ID
            window: Time window for aggregation
            config: Aggregation configuration

        Returns:
            Aggregated metrics or None if no data
        """
        config = config or AggregationConfig()

        # Fetch account metrics history
        account_metrics = self.repository.get_account_metrics(
            account_id=account_id,
            period_start=window.start,
            period_end=window.end,
        )

        if not account_metrics:
            return None

        # Aggregate insights
        aggregated = self._aggregate_insights(
            [account_metrics],
            config,
            ContentType.POST,  # Default
            window,
        )

        return aggregated

    def aggregate_content_metrics(
        self,
        account_id: str,
        content_type: ContentType,
        window: AggregationWindow,
        metric_types: Optional[List[MetricType]] = None,
        config: Optional[AggregationConfig] = None,
    ) -> Optional[AggregatedMetrics]:
        """Aggregate metrics for content of a specific type.

        Args:
            account_id: Instagram account ID
            content_type: Content type to filter
            window: Time window for aggregation
            metric_types: Optional specific metrics to include
            config: Aggregation configuration

        Returns:
            Aggregated metrics or None if no data
        """
        config = config or AggregationConfig()

        # Get raw video metrics from repository
        # Note: This is a simplified implementation
        # In production, would query with proper filters

        # For now, return placeholder
        return AggregatedMetrics(
            content_type=content_type,
            period=window,
            metrics={m: 0.0 for m in (metric_types or list(MetricType))},
            counts={m: 0 for m in (metric_types or list(MetricType))},
            confidence=0.0,
        )

    def aggregate_time_series(
        self,
        metrics: List[VideoMetrics],
        window: AggregationWindow,
        config: Optional[AggregationConfig] = None,
    ) -> AggregatedMetrics:
        """Aggregate time series metrics over a window.

        Args:
            metrics: Time series metrics to aggregate
            window: Time window for aggregation
            config: Aggregation configuration

        Returns:
            Aggregated metrics
        """
        config = config or AggregationConfig()

        if not metrics:
            return AggregatedMetrics(
                content_type=ContentType.REEL,
                period=window,
                metrics={m: 0.0 for m in MetricType},
                counts={m: 0 for m in MetricType},
                confidence=0.0,
            )

        return self._aggregate_metrics(metrics, config)

    def compare_periods(
        self,
        account_id: str,
        comparison: List[tuple],
        config: Optional[AggregationConfig] = None,
    ) -> List[Dict[str, Any]]:
        """Compare metrics across multiple time periods.

        Args:
            account_id: Instagram account ID
            comparison: List of (window, label) tuples to compare
            config: Aggregation configuration

        Returns:
            List of period comparison results
        """
        results = []

        for window, label in comparison:
            metrics = self.aggregate_account_metrics(account_id, window, config)

            if metrics:
                results.append({
                    "label": label,
                    "start": window.start.isoformat(),
                    "end": window.end.isoformat(),
                    "metrics": metrics.metrics,
                    "counts": metrics.counts,
                    "confidence": metrics.confidence,
                })

        return results

    def calculate_growth_rate(
        self,
        current: Dict[MetricType, float],
        previous: Dict[MetricType, float],
        metric_types: Optional[List[MetricType]] = None,
    ) -> Dict[MetricType, float]:
        """Calculate growth rates between two metric sets.

        Args:
            current: Current period metrics
            previous: Previous period metrics
            metric_types: Optional specific metrics to compare

        Returns:
            Dictionary of growth rates (percentage)
        """
        metric_types = metric_types or list(MetricType)
        growth_rates = {}

        for metric in metric_types:
            current_val = current.get(metric, 0)
            previous_val = previous.get(metric, 0)

            if previous_val > 0:
                growth_rates[metric] = ((current_val - previous_val) / previous_val) * 100
            elif current_val > 0:
                growth_rates[metric] = 100.0  # New metric with data
            else:
                growth_rates[metric] = 0.0

        return growth_rates

    def identify_trends(
        self,
        metrics: List[VideoMetrics],
        metric_type: MetricType,
        trend_window: int = 7,
    ) -> Dict[str, Any]:
        """Identify trends in metric data.

        Args:
            metrics: Time series metrics
            metric_type: Metric to analyze
            trend_window: Number of data points for trend calculation

        Returns:
            Trend analysis results
        """
        type_metrics = [m for m in metrics if m.metric_type == metric_type]

        if len(type_metrics) < trend_window:
            return {
                "trend": "insufficient_data",
                "slope": 0.0,
                "confidence": 0.0,
            }

        # Sort by timestamp
        sorted_metrics = sorted(type_metrics, key=lambda m: m.timestamp)

        # Simple linear regression for trend
        n = len(sorted_metrics)
        x_vals = list(range(n))
        y_vals = [float(m.value) for m in sorted_metrics[-trend_window:]]

        x_mean = sum(x_vals[-trend_window:]) / trend_window
        y_mean = sum(y_vals) / len(y_vals)

        if len(y_vals) > 1:
            numerator = sum((x_vals[-trend_window:][i] - x_mean) * (y_vals[i] - y_mean)
                          for i in range(len(y_vals)))
            denominator = sum((x_vals[-trend_window:][i] - x_mean) ** 2
                            for i in range(len(y_vals)))

            if denominator != 0:
                slope = numerator / denominator
            else:
                slope = 0.0
        else:
            slope = 0.0

        # Determine trend direction
        if slope > 0.1:
            trend = "increasing"
        elif slope < -0.1:
            trend = "decreasing"
        else:
            trend = "stable"

        return {
            "trend": trend,
            "slope": slope,
            "confidence": min(len(y_vals) / trend_window, 1.0),
            "sample_size": len(y_vals),
        }

    def _aggregate_insights(
        self,
        account_metrics: List[AccountMetrics],
        config: AggregationConfig,
        content_type: ContentType,
        window: AggregationWindow,
    ) -> AggregatedMetrics:
        """Aggregate insights from multiple account metric records."""
        # Combine all insights
        combined: Dict[MetricType, List[float]] = {m: [] for m in MetricType}

        for am in account_metrics:
            for metric_type, value in am.insights.items():
                combined[metric_type].append(value)

        # Calculate aggregations
        metrics = {}
        counts = {}

        for metric_type, values in combined.items():
            if values:
                if config.method == AggregationMethod.SUM:
                    metrics[metric_type] = sum(values)
                elif config.method == AggregationMethod.AVG:
                    metrics[metric_type] = statistics.mean(values)
                elif config.method == AggregationMethod.MEDIAN:
                    metrics[metric_type] = statistics.median(values)
                elif config.method == AggregationMethod.MAX:
                    metrics[metric_type] = max(values)
                elif config.method == AggregationMethod.MIN:
                    metrics[metric_type] = min(values)
                else:
                    metrics[metric_type] = statistics.mean(values)

                counts[metric_type] = len(values)
            else:
                metrics[metric_type] = 0.0
                counts[metric_type] = 0

        # Calculate confidence based on data density
        avg_count = statistics.mean(counts.values()) if counts else 0
        confidence = min(avg_count / 10, 1.0)  # Normalize to 0-1

        return AggregatedMetrics(
            content_type=content_type,
            period=window,
            metrics=metrics,
            counts=counts,
            confidence=confidence,
        )

    def _aggregate_metrics(
        self,
        metrics: List[VideoMetrics],
        config: AggregationConfig,
    ) -> AggregatedMetrics:
        """Aggregate metrics with configurable method."""
        by_metric_type: Dict[MetricType, List[VideoMetrics]] = {
            m: [] for m in MetricType
        }

        for m in metrics:
            by_metric_type[m.metric_type].append(m)

        aggregated_metrics = {}
        counts = {}

        for metric_type, type_metrics in by_metric_type.items():
            if not type_metrics:
                aggregated_metrics[metric_type] = 0.0
                counts[metric_type] = 0
                continue

            values = [m.normalized_value or float(m.value) for m in type_metrics]

            if config.method == AggregationMethod.SUM:
                aggregated_metrics[metric_type] = sum(values)
            elif config.method == AggregationMethod.AVG:
                aggregated_metrics[metric_type] = statistics.mean(values)
            elif config.method == AggregationMethod.MEDIAN:
                aggregated_metrics[metric_type] = statistics.median(values)
            elif config.method == AggregationMethod.MAX:
                aggregated_metrics[metric_type] = max(values)
            elif config.method == AggregationMethod.MIN:
                aggregated_metrics[metric_type] = min(values)
            elif config.method == AggregationMethod.WEIGHTED_AVG:
                # Weight by engagement if configured
                if config.weight_by_engagement:
                    weights = [m.value for m in type_metrics]
                    total_weight = sum(weights)
                    if total_weight > 0:
                        weighted_sum = sum(v * w for v, w in zip(values, weights))
                        aggregated_metrics[metric_type] = weighted_sum / total_weight
                    else:
                        aggregated_metrics[metric_type] = statistics.mean(values)
                else:
                    aggregated_metrics[metric_type] = statistics.mean(values)
            else:
                aggregated_metrics[metric_type] = statistics.mean(values)

            counts[metric_type] = len(values)

        # Calculate confidence
        total_metrics = len(metrics)
        total_types = len([1 for c in counts.values() if c > 0])
        confidence = min(total_types / len(MetricType), 1.0) if MetricType else 0.0

        return AggregatedMetrics(
            content_type=ContentType.REEL,  # Default
            period=AggregationWindow(
                start=datetime.min,
                end=datetime.max,
            ),
            metrics=aggregated_metrics,
            counts=counts,
            confidence=confidence,
            raw_points=total_metrics if config.include_raw_data else None,
        )

    def get_baseline_comparison(
        self,
        current: Dict[MetricType, float],
        baseline: Dict[MetricType, float],
        threshold: float = 0.05,
    ) -> Dict[MetricType, Dict[str, Any]]:
        """Compare current metrics against baseline.

        Args:
            current: Current metrics
            baseline: Baseline metrics to compare against
            threshold: Significance threshold for differences

        Returns:
            Comparison results with differences and significance
        """
        comparisons = {}

        for metric_type in MetricType:
            current_val = current.get(metric_type, 0)
            baseline_val = baseline.get(metric_type, 0)

            if baseline_val > 0:
                diff_pct = ((current_val - baseline_val) / baseline_val) * 100
            elif current_val > 0:
                diff_pct = 100.0
            else:
                diff_pct = 0.0

            is_significant = abs(diff_pct) > (threshold * 100)

            comparisons[metric_type] = {
                "current": current_val,
                "baseline": baseline_val,
                "difference_pct": diff_pct,
                "is_significant": is_significant,
            }

        return comparisons