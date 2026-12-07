"""Reporting service for generating analytics reports."""

from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Callable
from zoneinfo import ZoneInfo
from enum import Enum
import logging
import json
from dataclasses import dataclass, field

from .models import (
    VideoMetrics,
    AccountMetrics,
    ContentType,
    MetricType,
)
from .aggregation_service import (
    AggregationService,
    AggregationWindow,
    AggregatedMetrics,
)
from .analytics_repository import AnalyticsRepository


logger = logging.getLogger(__name__)


class ReportType(str, Enum):
    """Types of analytics reports."""
    ACCOUNT_SUMMARY = "account_summary"
    CONTENT_PERFORMANCE = "content_performance"
    TRENDS = "trends"
    COMPARISON = "comparison"
    INSIGHTS = "insights"


@dataclass
class ReportConfig:
    """Configuration for report generation."""
    report_type: ReportType
    account_id: str
    window: AggregationWindow
    content_type: Optional[ContentType] = None
    compare_account_ids: Optional[List[str]] = None
    format: str = "json"
    include_charts: bool = False
    include_visualizations: bool = False
    include_raw_data: bool = False
    custom_thresholds: Optional[Dict[str, Any]] = None
    timezone: str = "UTC"


@dataclass
class ReportMetadata:
    """Metadata for generated reports."""
    generated_at: datetime
    report_type: ReportType
    account_id: str
    content_type: Optional[ContentType] = None
    window: Optional[AggregationWindow] = None
    account_ids: Optional[List[str]] = None
    compare_account_ids: Optional[List[str]] = None
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    total_metrics: int = 0
    data_points: int = 0


@dataclass
class Report:
    """Generated report with metadata and data."""
    metadata: ReportMetadata
    data: Dict[str, Any]


class ReportingService:
    """Service for generating analytics reports.

    Creates various types of reports from analytics data
    with configurable formats and thresholds.
    """

    def __init__(
        self,
        repository: Optional[AnalyticsRepository] = None,
    ):
        """Initialize the reporting service.

        Args:
            repository: Storage repository for data access
        """
        from backend.common.resilience import SafeLogger
        self._logger = SafeLogger(logger)
        self.repository = repository or AnalyticsRepository()

    def generate_report(self, config: ReportConfig) -> Any:
        """Generate a report based on configuration.

        Args:
            config: Report configuration

        Returns:
            Generated report
        """
        if not isinstance(config.report_type, ReportType):
            raise ValueError(f"Invalid report type: {config.report_type}")

        account_metrics = self.repository.get_account_metrics(
            config.account_id,
            period_start=config.window.start,
            period_end=config.window.end,
        )

        if account_metrics is None:
            return self._create_report(config, {"error": "No data available"})

        if config.report_type == ReportType.ACCOUNT_SUMMARY:
            data = self._build_account_summary(account_metrics, config.window)
        elif config.report_type == ReportType.CONTENT_PERFORMANCE:
            data = self._build_content_performance(
                account_metrics, config.content_type, config.window
            )
        elif config.report_type == ReportType.TRENDS:
            data = self._build_trends(None, None, config.window)
        elif config.report_type == ReportType.COMPARISON:
            data = self._build_comparison(
                account_metrics,
                {acc_id: self.repository.get_account_metrics(acc_id)
                 for acc_id in (config.compare_account_ids or [])},
                config.window
            )
        elif config.report_type == ReportType.INSIGHTS:
            data = self._build_insights(account_metrics, config.window)
        else:
            raise ValueError(f"Invalid report type: {config.report_type}")

        return self._create_report(config, data)

    def format_report(self, report: Any, format_type: str = "json") -> str:
        """Format report data to requested output format.

        Args:
            report: Report object with metadata and data
            format_type: Output format (json, csv, html)

        Returns:
            Formatted report string
        """
        if format_type == "json":
            return json.dumps({
                "metadata": {
                    "report_type": report.metadata.report_type.value,
                    "account_id": report.metadata.account_id,
                    "generated_at": report.metadata.generated_at.isoformat() if hasattr(report.metadata, 'generated_at') else datetime.now().isoformat(),
                },
                "data": report.data
            }, indent=2, default=str)
        elif format_type == "csv":
            return self._to_csv(report.data)
        elif format_type == "html":
            return self._to_html(report.data)
        else:
            raise ValueError(f"Invalid format: {format_type}")

    def format_report_raw(self, data: Dict[str, Any], format_type: str = "json") -> str:
        """Format raw report data to requested output format."""
        if format_type == "json":
            return json.dumps(data, indent=2, default=str)
        elif format_type == "csv":
            return self._to_csv(data)
        elif format_type == "html":
            return self._to_html(data)
        else:
            raise ValueError(f"Invalid format: {format_type}")

    def _create_report(self, config: ReportConfig, data: Dict[str, Any]) -> Any:
        """Create a report object."""
        metadata = ReportMetadata(
            generated_at=datetime.now(tz=ZoneInfo("UTC")),
            report_type=config.report_type,
            account_id=config.account_id,
            content_type=config.content_type,
            window=config.window,
            compare_account_ids=config.compare_account_ids,
            period_start=config.window.start if config.window else None,
            period_end=config.window.end if config.window else None,
        )

        metadata.total_metrics = len(data.get("top_metrics", {}))
        metadata.data_points = len(data)

        return Report(metadata=metadata, data=data)

    def _build_account_summary(
        self,
        account_metrics: AccountMetrics,
        window: AggregationWindow,
    ) -> Dict[str, Any]:
        """Build account summary data."""
        insights = self._build_insights(account_metrics, window)
        recommendations = self._generate_recommendations(account_metrics)

        engagement_rate = self._calculate_engagement_rate(account_metrics)

        return {
            "account_overview": {
                "username": account_metrics.username,
                "follower_count": account_metrics.follower_count,
                "following_count": account_metrics.following_count,
                "media_count": account_metrics.media_count,
            },
            "top_metrics": {
                MetricType.IMPRESSIONS.value: account_metrics.insights.get(MetricType.IMPRESSIONS, 0),
            },
            "engagement_rate": engagement_rate,
            "insights": insights,
            "recommendations": recommendations,
        }

    def _calculate_engagement_rate(self, metrics: AccountMetrics) -> float:
        """Calculate engagement rate."""
        if not metrics.insights:
            return 0.0

        engagement = metrics.insights.get(MetricType.ENGAGEMENT, 0)
        reach = metrics.insights.get(MetricType.REACH, metrics.follower_count)

        if reach == 0:
            return 0.0

        return (engagement / reach) * 100

    def _build_content_performance(
        self,
        account_metrics: AccountMetrics,
        content_type: ContentType,
        window: AggregationWindow,
    ) -> Dict[str, Any]:
        """Build content performance data."""
        # Handle AggregatedMetrics which has .metrics and .confidence
        if hasattr(account_metrics, 'metrics'):
            return {
                "content_overview": {
                    "content_type": account_metrics.content_type.value if account_metrics.content_type else "unknown",
                    "confidence": getattr(account_metrics, 'confidence', 0.95),
                },
                "metric_breakdown": {
                    metric.value: value for metric, value in account_metrics.metrics.items()
                },
            }

        return {
            "content_overview": {
                "content_type": content_type.value if content_type else "unknown",
                "confidence": 0.95,
            },
            "metric_breakdown": {
                MetricType.IMPRESSIONS.value: account_metrics.insights.get(MetricType.IMPRESSIONS, 0),
            },
        }

    def _build_trends(
        self,
        current: Optional[AccountMetrics],
        previous: Optional[AccountMetrics],
        window: AggregationWindow,
    ) -> Dict[str, Any]:
        """Build trends data."""
        trend_analysis = {}
        growth_rates = {}
        period_comparison = {}

        if current and current.insights:
            for metric_type, value in current.insights.items():
                trend_analysis[metric_type.value] = {
                    "current_value": value,
                    "trend": "stable",
                }
                growth_rates[metric_type] = 0.0

        if current and previous and previous.insights:
            for metric_type, current_value in current.insights.items():
                if metric_type in previous.insights:
                    prev_value = previous.insights[metric_type]
                    if prev_value > 0:
                        growth = ((current_value - prev_value) / prev_value) * 100
                        growth_rates[metric_type] = growth

        return {
            "trend_analysis": trend_analysis,
            "growth_rates": growth_rates,
            "period_comparison": period_comparison,
        }

    def _build_comparison(
        self,
        primary: AccountMetrics,
        comparisons: Dict[str, AccountMetrics],
        window: AggregationWindow,
    ) -> Dict[str, Any]:
        """Build comparison data."""
        comparison_data = {"comparison": {}}

        primary_insights = primary.insights if primary else {}

        for account_id, acc_metrics in comparisons.items():
            if acc_metrics is None:
                comparison_data["comparison"][account_id] = {"available": False}
                continue

            differences = {}

            for metric_type, primary_value in primary_insights.items():
                comp_value = acc_metrics.insights.get(metric_type, 0)
                if primary_value > 0:
                    diff_pct = ((comp_value - primary_value) / primary_value) * 100
                    differences[metric_type.value] = {
                        "primary": primary_value,
                        "comparison": comp_value,
                        "difference_pct": diff_pct,
                    }

            comparison_data["comparison"][account_id] = {
                "available": True,
                "differences": differences,
                "follower_gap": (acc_metrics.follower_count or 0) - (primary.follower_count or 0),
            }

        return comparison_data

    def _build_insights(
        self,
        account_metrics: AccountMetrics,
        window: AggregationWindow,
    ) -> Dict[str, Any]:
        """Build insights data."""
        insights = []
        recommendations = self._generate_recommendations(account_metrics)

        if account_metrics.insights:
            for metric_type, value in account_metrics.insights.items():
                insights.append({
                    "metric": metric_type.value,
                    "value": value,
                    "normalized_value": value,
                })

        return {
            "insights": insights,
            "recommendations": recommendations,
        }

    def _generate_recommendations(self, metrics: AccountMetrics) -> List[str]:
        """Generate recommendations based on metrics."""
        recommendations = []

        if not metrics.insights:
            return recommendations

        engagement_rate = self._calculate_engagement_rate(metrics)

        if engagement_rate < 3.0:
            recommendations.append("Focus on creating more interactive content to improve engagement")
            recommendations.append("Consider using polls, Q&As, and questions in your reels")

        if engagement_rate > 5.0:
            recommendations.append("Continue your current high-engagement strategy")
            recommendations.append("Consider replicating successful content formats")

        impressions = metrics.insights.get(MetricType.IMPRESSIONS, 0)
        if impressions < 10000:
            recommendations.append("Consider posting more frequently to increase reach")

        return recommendations

    def _to_csv(self, data: Dict[str, Any]) -> str:
        """Convert report to CSV format."""
        lines = []

        def flatten_dict(d: Dict[str, Any], parent_key: str = "") -> List[tuple]:
            """Flatten nested dictionary into list of (key, value) tuples."""
            items = []
            for k, v in d.items():
                new_key = f"{parent_key}.{k}" if parent_key else k
                if isinstance(v, dict):
                    items.extend(flatten_dict(v, new_key))
                else:
                    items.append((new_key, v))
            return items

        if "metrics" in data:
            lines.append("metric,value")
            for metric, value in data["metrics"].items():
                lines.append(f"{metric},{value}")
        elif "insights" in data and isinstance(data["insights"], list):
            lines.append("metric,value")
            for insight in data["insights"]:
                if isinstance(insight, dict):
                    lines.append(f"{insight.get('metric', 'unknown')},{insight.get('value', 0)}")
                else:
                    lines.append(f"{insight},{data['insights'][insight]}")
        else:
            # Flatten any top-level key-value pairs
            lines.append("metric,value")
            items = flatten_dict(data)
            for key, value in items:
                lines.append(f"{key},{value}")

        return "\n".join(lines)

    def _to_html(self, data: Dict[str, Any]) -> str:
        """Convert report to HTML format."""
        html_parts = [
            "<!DOCTYPE html>",
            "<html><head><title>Analytics Report</title></head>",
            "<body>",
            "<h1>Analytics Report</h1>",
        ]

        if "metrics" in data:
            html_parts.append("<h2>Metrics</h2><table border='1'>")
            html_parts.append("<tr><th>Metric</th><th>Value</th></tr>")
            for metric, value in data["metrics"].items():
                html_parts.append(f"<tr><td>{metric}</td><td>{value}</td></tr>")
            html_parts.append("</table>")

        html_parts.append("</body></html>")
        return "\n".join(html_parts)