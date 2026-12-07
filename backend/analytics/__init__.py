"""Instagram Analytics module.

This module provides analytics collection, aggregation, and reporting
for Instagram content performance tracking.
"""

from .models import (
    VideoMetrics,
    AccountMetrics,
    ContentTypeMetric,
    InsightsResponse,
    MetricsNormalizationConfig,
)
from .analytics_service import AnalyticsService
from .insights_client import InsightsClient
from .metrics_normalizer import MetricsNormalizer
from .analytics_repository import AnalyticsRepository
from .aggregation_service import AggregationService
from .reporting_service import ReportingService

__all__ = [
    # Models
    "VideoMetrics",
    "AccountMetrics",
    "ContentTypeMetric",
    "InsightsResponse",
    "MetricsNormalizationConfig",
    # Services
    "AnalyticsService",
    "InsightsClient",
    "MetricsNormalizer",
    "AnalyticsRepository",
    "AggregationService",
    "ReportingService",
]