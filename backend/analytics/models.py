"""Analytics models for Instagram content performance tracking."""

from datetime import datetime
from enum import Enum
from typing import Optional, Dict, List, Any
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from zoneinfo import ZoneInfo


class MetricType(str, Enum):
    """Types of metrics collected from Instagram."""
    IMPRESSIONS = "impressions"
    REACH = "reach"
    ENGAGEMENT = "engagement"
    LIKE_COUNT = "like_count"
    COMMENT_COUNT = "comment_count"
    SHARE_COUNT = "share_count"
    SAVES = "saves"
    VIDEO_VIEWS = "video_views"
    PROFILE_VIEWS = "profile_views"
    FOLLOWS = "follows"
    LINK_CLICKS = "link_clicks"


class ContentType(str, Enum):
    """Types of Instagram content."""
    REEL = "reel"
    POST = "post"
    STORY = "story"
    LIVE = "live"
    IGTV = "igtv"
    CAROUSEL = "carousel"


class TimeRange(str, Enum):
    """Time range for metric queries."""
    LIFETIME = "lifetime"
    WEEKLY = "week"
    DAILY = "day"
    HOURLY = "hour"


class VideoMetrics(BaseModel):
    """Metrics for a single video/post."""
    metric_type: MetricType
    value: float | int
    timestamp: datetime
    content_id: str
    content_type: ContentType
    account_id: str
    normalized_value: Optional[float] = None
    raw_data: Optional[Dict[str, Any]] = None

    @field_validator('timestamp', mode='before')
    @classmethod
    def parse_timestamp(cls, v):
        if isinstance(v, str):
            return datetime.fromisoformat(v.replace('Z', '+00:00'))
        return v

    @model_validator(mode='after')
    def normalize_value(self):
        # Only apply default normalization if normalized_value was not explicitly set
        # We check model_fields_set to distinguish between None (not set) and 0.0 (explicitly set)
        if 'normalized_value' not in self.model_fields_set:
            self.normalized_value = self._normalize_metric()
        return self

    def _normalize_metric(self) -> float:
        """Normalize metric value based on content type and historical averages."""
        # Basic normalization - in production this would use historical baselines
        if self.metric_type == MetricType.IMPRESSIONS:
            return min(self.value, 1000000)  # Cap at 1M for normalization
        elif self.metric_type == MetricType.ENGAGEMENT:
            return self.value / max(self._get_max_value(), 1) * 100  # Engagement rate
        return float(self.value)

    def _get_max_value(self) -> float:
        """Get historical max value for normalization baseline."""
        # Return a reasonable baseline estimate
        baselines = {
            ContentType.REEL: 1000,
            ContentType.POST: 500,
            ContentType.STORY: 100,
        }
        return baselines.get(self.content_type, 100)


class AccountMetrics(BaseModel):
    """Aggregate metrics for an Instagram account."""
    account_id: str
    username: str
    follower_count: int
    following_count: int
    media_count: int
    profile_views: int
    website_clicks: int
    email_contacts: int
    phone_contacts: int
    insights: Dict[MetricType, float]
    period_start: datetime
    period_end: datetime
    timezone: str = "UTC"

    @field_validator('period_start', 'period_end', mode='before')
    @classmethod
    def parse_timestamp(cls, v):
        if isinstance(v, str):
            return datetime.fromisoformat(v.replace('Z', '+00:00'))
        return v

    def get_engagement_rate(self) -> float:
        """Calculate engagement rate as percentage."""
        if self.follower_count == 0:
            return 0.0
        total_engagement = sum(self.insights.values())
        return (total_engagement / self.follower_count) * 100

    def get_growth_rate(self) -> float:
        """Calculate follower growth rate over period."""
        # This would be calculated from historical data in production
        return 0.0


class ContentTypeMetric(BaseModel):
    """Metrics aggregated by content type."""
    content_type: ContentType
    impressions: int = 0
    reach: int = 0
    engagement: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    saves: int = 0
    video_views: int = 0
    profile_views: int = 0
    count: int = 0
    engagement_rate: float = 0.0

    @model_validator(mode='after')
    def calculate_engagement_rate(self):
        if self.impressions > 0:
            self.engagement_rate = (self.engagement / self.impressions) * 100
        return self

    model_config = ConfigDict(use_enum_values=True)


class TimeSeriesData(BaseModel):
    """Time series data point for metrics."""
    timestamp: datetime
    metric_type: MetricType
    value: float | int
    confidence: float = 1.0

    @field_validator('timestamp', mode='before')
    @classmethod
    def parse_timestamp(cls, v):
        if isinstance(v, str):
            return datetime.fromisoformat(v.replace('Z', '+00:00'))
        return v


class InsightsResponse(BaseModel):
    """Response from Instagram Insights API."""
    data: List[Dict[str, Any]]
    paging: Optional[Dict[str, Any]] = None
    collected_at: datetime = Field(default_factory=lambda: datetime.now(tz=ZoneInfo("UTC")))

    @field_validator('collected_at', mode='before')
    @classmethod
    def parse_timestamp(cls, v):
        if isinstance(v, str):
            return datetime.fromisoformat(v.replace('Z', '+00:00'))
        return v


class MetricsNormalizationConfig(BaseModel):
    """Configuration for metrics normalization."""
    enable_zscore: bool = True
    enable_minmax: bool = True
    window_size_days: int = 30
    outlier_threshold: float = 3.0
    normalize_missing: bool = False
    fill_method: str = "interpolate"
    timezone: str = "UTC"


class AnalyticsJobStatus(str, Enum):
    """Status for analytics processing jobs."""
    PENDING = "PENDING"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class AnalyticsJob(BaseModel):
    """Job record for analytics processing."""
    job_id: str
    account_id: str
    content_id: Optional[str] = None
    metric_types: List[MetricType]
    status: AnalyticsJobStatus = AnalyticsJobStatus.PENDING
    created_at: datetime = Field(default_factory=lambda: datetime.now(tz=ZoneInfo("UTC")))
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    retry_count: int = 0
    priority: int = 0

    def mark_queued(self):
        """Mark job as queued for processing."""
        self.status = AnalyticsJobStatus.QUEUED
        self.started_at = datetime.now(tz=ZoneInfo("UTC"))

    def mark_completed(self):
        """Mark job as completed."""
        self.status = AnalyticsJobStatus.COMPLETED
        self.completed_at = datetime.now(tz=ZoneInfo("UTC"))

    def mark_failed(self, error_message: str):
        """Mark job as failed with error."""
        self.status = AnalyticsJobStatus.FAILED
        self.completed_at = datetime.now(tz=ZoneInfo("UTC"))
        self.error_message = error_message

    def mark_cancelled(self):
        """Mark job as cancelled."""
        self.status = AnalyticsJobStatus.CANCELLED
        self.completed_at = datetime.now(tz=ZoneInfo("UTC"))