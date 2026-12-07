"""Metrics normalization layer for Instagram analytics."""

from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Callable
from zoneinfo import ZoneInfo
from enum import Enum
import logging
import statistics
import math

from .models import (
    VideoMetrics,
    AccountMetrics,
    ContentType,
    MetricType,
    MetricsNormalizationConfig,
    TimeSeriesData,
)


logger = logging.getLogger(__name__)


class NormalizationMethod(str, Enum):
    """Methods for normalizing metrics."""
    ZSCORE = "zscore"
    MINMAX = "minmax"
    RANK = "rank"
    NONE = "none"


class MetricsNormalizer:
    """Normalizes metrics using various statistical methods.

    This class provides normalization of Instagram metrics to ensure
    comparability across different time periods and content types.
    """

    def __init__(self, config: Optional[MetricsNormalizationConfig] = None):
        """Initialize the normalizer with configuration.

        Args:
            config: Normalization configuration, uses defaults if not provided
        """
        from backend.common.resilience import SafeLogger
        self.config = config or MetricsNormalizationConfig()
        self._logger = SafeLogger(logger)
        self._baseline_cache: Dict[str, Dict[MetricType, float]] = {}
        self._historical_data: Dict[str, List[VideoMetrics]] = {}

    def normalize(
        self,
        metrics: List[VideoMetrics],
        method: NormalizationMethod = NormalizationMethod.ZSCORE,
    ) -> List[VideoMetrics]:
        """Normalize a list of metrics.

        Args:
            metrics: List of metrics to normalize
            method: Normalization method to use

        Returns:
            List of metrics with normalized values
        """
        if not metrics:
            return []

        if self.config.enable_minmax and method == NormalizationMethod.MINMAX:
            return self._minmax_normalize(metrics)
        elif self.config.enable_zscore and method == NormalizationMethod.ZSCORE:
            return self._zscore_normalize(metrics)
        else:
            return self._none_normalize(metrics)

    def normalize_account_metrics(
        self,
        metrics: AccountMetrics,
        method: NormalizationMethod = NormalizationMethod.ZSCORE,
    ) -> AccountMetrics:
        """Normalize account-level metrics.

        Args:
            metrics: Account metrics to normalize
            method: Normalization method

        Returns:
            Account metrics with normalized insights
        """
        if not metrics.insights:
            return metrics

        normalized_insights = {}
        for metric_type, value in metrics.insights.items():
            normalized_insights[metric_type] = self._normalize_single_value(
                value, metric_type, method
            )

        return metrics.model_copy(update={"insights": normalized_insights})

    def normalize_time_series(
        self,
        data: List[TimeSeriesData],
        method: NormalizationMethod = NormalizationMethod.ZSCORE,
    ) -> List[TimeSeriesData]:
        """Normalize time series data.

        Args:
            data: Time series data to normalize
            method: Normalization method

        Returns:
            Normalized time series data
        """
        if not data:
            return []

        # Group by metric type
        by_metric: Dict[MetricType, List[TimeSeriesData]] = {}
        for point in data:
            if point.metric_type not in by_metric:
                by_metric[point.metric_type] = []
            by_metric[point.metric_type].append(point)

        # Normalize each metric type separately
        normalized = []
        for metric_type, points in by_metric.items():
            values = [p.value for p in points]
            normalized_values = self._normalize_values(values, method)

            for i, point in enumerate(points):
                new_point = point.model_copy(update={
                    "value": normalized_values[i],
                    "normalized_value": normalized_values[i]
                })
                normalized.append(new_point)

        return normalized

    def _normalize_values(self, values: List[float], method: 'NormalizationMethod') -> List[float]:
        """Normalize a list of numeric values.

        Args:
            values: List of numeric values to normalize
            method: Normalization method to use

        Returns:
            List of normalized values
        """
        if not values:
            return []

        if method == NormalizationMethod.ZSCORE:
            if len(values) < 2:
                return [float(v) for v in values]
            mean = statistics.mean(values)
            std = statistics.stdev(values)
            if std > 0:
                return [(v - mean) / std for v in values]
            return [0.0 for _ in values]

        elif method == NormalizationMethod.MINMAX:
            min_val = min(values)
            max_val = max(values)
            range_val = max_val - min_val
            if range_val > 0:
                return [(v - min_val) / range_val for v in values]
            return [0.5 for _ in values]

        elif method == NormalizationMethod.RANK:
            # Rank normalization: normalize to percentile ranks
            sorted_indices = sorted(range(len(values)), key=lambda i: values[i])
            ranks = [0] * len(values)
            for rank, idx in enumerate(sorted_indices):
                ranks[idx] = rank + 1  # 1-based rank
            # Normalize ranks to [0, 1]
            return [(r - 1) / (len(values) - 1) if len(values) > 1 else 0.5 for r in ranks]

        else:  # NONE
            return [float(v) for v in values]

    def _zscore_normalize(self, metrics: List[VideoMetrics]) -> List[VideoMetrics]:
        """Apply Z-score normalization to metrics.

        Z-score = (x - mean) / standard_deviation

        Values are standardized to have mean=0 and std=1.
        With insufficient data, returns 0.0 as neutral value.
        """
        if not metrics:
            return []

        normalized = []
        by_content = self._group_by_content(metrics)

        for content_id, content_metrics in by_content.items():
            for metric_type in MetricType:
                values = [
                    m.value for m in content_metrics
                    if m.metric_type == metric_type
                ]

                if not values:
                    # No data for this metric type, skip
                    continue

                if len(values) >= 2:
                    mean = statistics.mean(values)
                    std = statistics.stdev(values)

                    for m in content_metrics:
                        if m.metric_type == metric_type:
                            if std > 0:
                                normalized_value = (m.value - mean) / std
                            else:
                                normalized_value = 0.0
                            normalized.append(self._copy_with_normalized(m, normalized_value))
                else:
                    # Insufficient data for Z-score - return 0.0 as neutral
                    for m in content_metrics:
                        if m.metric_type == metric_type:
                            normalized.append(self._copy_with_normalized(m, 0.0))

        return normalized

    def _minmax_normalize(self, metrics: List[VideoMetrics]) -> List[VideoMetrics]:
        """Apply min-max normalization to metrics.

        normalized = (x - min) / (max - min)

        Values are scaled to [0, 1] range.
        """
        if not metrics:
            return []

        normalized = []

        by_content = self._group_by_content(metrics)

        for content_id, content_metrics in by_content.items():
            for metric_type in MetricType:
                values = [
                    m.value for m in content_metrics
                    if m.metric_type == metric_type
                ]

                if values:
                    min_val = min(values)
                    max_val = max(values)
                    range_val = max_val - min_val

                    for m in content_metrics:
                        if m.metric_type == metric_type:
                            if range_val > 0:
                                norm_val = (m.value - min_val) / range_val
                            else:
                                norm_val = 0.5  # All values same
                            normalized.append(self._copy_with_normalized(m, norm_val))

        return normalized

    def _none_normalize(self, metrics: List[VideoMetrics]) -> List[VideoMetrics]:
        """Return metrics unchanged."""
        return [self._copy_with_normalized(m, float(m.value)) for m in metrics]

    def update_baseline(
        self,
        content_id: str,
        metrics: List[VideoMetrics],
    ) -> None:
        """Update the baseline for normalizing future metrics.

        Args:
            content_id: Content identifier
            metrics: Metrics to use for baseline
        """
        if content_id not in self._baseline_cache:
            self._baseline_cache[content_id] = {}

        by_metric: Dict[MetricType, List[float]] = {}
        for m in metrics:
            if m.metric_type not in by_metric:
                by_metric[m.metric_type] = []
            by_metric[m.metric_type].append(m.value)

        for metric_type, values in by_metric.items():
            if values:
                self._baseline_cache[content_id][metric_type] = statistics.mean(values)

        self._historical_data[content_id] = metrics
        self._logger.debug(
            "Updated normalization baseline",
            content_id=content_id, metric_count=len(by_metric)
        )

    def _normalize_single_value(
        self,
        value: float,
        metric_type: MetricType,
        method: NormalizationMethod = NormalizationMethod.ZSCORE,
    ) -> float:
        """Normalize a single metric value.

        Args:
            value: Raw metric value
            metric_type: Type of metric
            method: Normalization method

        Returns:
            Normalized value
        """
        # Get baseline for this metric type
        global_baseline = self._get_global_baseline(metric_type)

        if method == NormalizationMethod.ZSCORE:
            if global_baseline and global_baseline != 0:
                return value / global_baseline
            return value

        elif method == NormalizationMethod.MINMAX:
            # Use configured max value for this metric
            max_val = self._get_max_value(metric_type)
            if max_val > 0:
                return min(value / max_val, 1.0)
            return value

        return value

    def _get_global_baseline(self, metric_type: MetricType) -> Optional[float]:
        """Get global baseline for a metric type across all content."""
        all_values: List[float] = []

        for content_metrics in self._historical_data.values():
            for m in content_metrics:
                if m.metric_type == metric_type:
                    all_values.append(m.value)

        if all_values:
            return statistics.mean(all_values)
        return None

    def _get_max_value(self, metric_type: MetricType) -> float:
        """Get maximum sensible value for a metric type."""
        max_values = {
            MetricType.IMPRESSIONS: 10_000_000,
            MetricType.REACH: 5_000_000,
            MetricType.ENGAGEMENT: 1_000_000,
            MetricType.LIKE_COUNT: 500_000,
            MetricType.COMMENT_COUNT: 100_000,
            MetricType.SHARE_COUNT: 50_000,
            MetricType.SAVES: 100_000,
            MetricType.VIDEO_VIEWS: 5_000_000,
            MetricType.PROFILE_VIEWS: 100_000,
            MetricType.FOLLOWS: 50_000,
            MetricType.LINK_CLICKS: 50_000,
        }
        return max_values.get(metric_type, 1_000_000)

    def _group_by_content(self, metrics: List[VideoMetrics]) -> Dict[str, List[VideoMetrics]]:
        """Group metrics by content ID."""
        by_content: Dict[str, List[VideoMetrics]] = {}
        for m in metrics:
            if m.content_id not in by_content:
                by_content[m.content_id] = []
            by_content[m.content_id].append(m)
        return by_content

    def _copy_with_normalized(
        self,
        metric: VideoMetrics,
        normalized_value: float,
    ) -> VideoMetrics:
        """Create a copy of metric with normalized value.

        Uses regular constructor with explicit normalized_value to preserve the value.
        The VideoMetrics validator checks model_fields_set to avoid overriding
        values that were explicitly provided.
        """
        return VideoMetrics(
            metric_type=metric.metric_type,
            value=metric.value,
            timestamp=metric.timestamp,
            content_id=metric.content_id,
            content_type=metric.content_type,
            account_id=metric.account_id,
            normalized_value=normalized_value,
            raw_data=metric.raw_data,
        )

    def calculate_performance_index(
        self,
        metrics: List[VideoMetrics],
        weights: Optional[Dict[MetricType, float]] = None,
    ) -> float:
        """Calculate a performance index from normalized metrics.

        Args:
            metrics: List of metrics
            weights: Optional weights for each metric type

        Returns:
            Performance index score (0-100)
        """
        if not metrics:
            return 0.0

        default_weights = {
            MetricType.IMPRESSIONS: 0.15,
            MetricType.REACH: 0.15,
            MetricType.ENGAGEMENT: 0.25,
            MetricType.LIKE_COUNT: 0.15,
            MetricType.COMMENT_COUNT: 0.10,
            MetricType.SHARE_COUNT: 0.05,
            MetricType.SAVES: 0.05,
            MetricType.VIDEO_VIEWS: 0.10,
        }

        weights = weights or default_weights
        total_weight = sum(weights.values())

        if total_weight == 0:
            return 0.0

        score = 0.0
        by_metric_type: Dict[MetricType, List[VideoMetrics]] = {}

        for m in metrics:
            if m.metric_type not in by_metric_type:
                by_metric_type[m.metric_type] = []
            by_metric_type[m.metric_type].append(m)

        for metric_type, weight in weights.items():
            if metric_type in by_metric_type:
                avg_normalized = statistics.mean(
                    m.normalized_value or 0 for m in by_metric_type[metric_type]
                )
                score += avg_normalized * weight

        # Scale to 0-100
        return min(max(score * 100, 0), 100)