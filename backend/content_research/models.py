"""Pydantic models for content research data structures.

This module defines data models for:
- Account research profiles (niche, audience, format preferences)
- Content research sources (discovered videos with metrics)
- Content research jobs (tracking discovery and analysis)
"""

from enum import Enum
from datetime import datetime
from pydantic import BaseModel, HttpUrl, Field, field_validator, model_validator
from typing import Optional, Dict, Any, List
import uuid


class ResearchStatus(str, Enum):
    """Status of a content research job or source."""
    PENDING = "pending"  # Job is waiting to be processed
    QUEUED = "queued"  # Job is queued for processing
    IN_PROGRESS = "in_progress"  # Job is currently being processed
    COMPLETED = "completed"  # Job completed with results
    FAILED = "failed"  # Job failed after all attempts
    CANCELLED = "cancelled"  # Job was cancelled


class ContentCategory(str, Enum):
    """Content categories for Instagram research."""
    TUTORIAL = "tutorial"
    REVIEW = "review"
    BEHIND_SCENES = "behind_the_scenes"
    QUICK_TIPS = "quick_tips"
    PRODUCT_SHOWCASE = "product_showcase"
    USER_GENERATED = "user_generated"
    TREND_RESPONSE = "trend_response"
    FAQ = "faq"
    DEMO = "demo"
    CASE_STUDY = "case_study"
    NEWS = "news"
    OTHER = "other"


class AudienceInterest(BaseModel):
    """Audience interest or demographic data."""
    category: str  # Interest category (e.g., "photography", "technology")
    relevance_score: float = Field(ge=0, le=1)  # 0-1 relevance score
    growth_rate: Optional[float] = None  # Month-over-month growth rate


class EngagementPattern(BaseModel):
    """Expected engagement pattern for an account."""
    peak_hours: List[int] = Field(default_factory=list)  # Hours (0-23) with highest engagement
    day_preference: List[str] = Field(default_factory=list)  # Days of week preferred
    avg_likes: Optional[int] = None
    avg_comments: Optional[int] = None
    avg_views: Optional[int] = None
    engagement_rate: Optional[float] = None


class AccountResearchProfile(BaseModel):
    """Research profile for an Instagram account.

    Contains niche, audience, and format preferences for content discovery.
    """

    account_token_id: str  # Reference to account token
    target_account: str  # Instagram handle (lowercase, no @)

    # Content niche and focus
    content_niche: str  # Primary content niche (e.g., "fitness", "tech")
    content_sub_niches: List[str] = Field(default_factory=list)  # Secondary niches

    # Audience demographics and interests
    target_regions: List[str] = Field(default_factory=list)  # IANA timezone regions or country codes
    language_preferences: List[str] = Field(default_factory=list)  # Language codes (ISO 639-1)

    # Format preferences
    format_preferences: List[str] = Field(default_factory=lambda: ["vertical", "1080x1920"])
    length_preferences: str = "short"  # "short" (<60s), "medium" (60-180s), "long" (>180s)
    style_preferences: List[str] = Field(default_factory=list)

    # Trend sensitivity
    trend_sensitivity: str = "medium"  # "low", "medium", "high"
    trend_awareness_score: float = Field(default=0.5, ge=0, le=1)

    # Rights verification settings
    rights_verification: str = "required"  # "required", "optional", "none"
    preferred_sources: List[str] = Field(default_factory=list)  # Source platforms allowed
    exclude_competitors: bool = True  # Whether to exclude known competitor content

    # Hashtag and caption preferences
    hashtag_strategies: List[str] = Field(default_factory=list)
    caption_style: str = "conversational"  # "conversational", "informative", "storytelling"

    # Research settings
    max_sources_per_session: int = Field(default=10, ge=1, le=100)
    include_trending: bool = True
    include_new_content: bool = True
    min_publication_gap_hours: int = Field(default=48, ge=1)

    # Metadata
    last_updated: datetime = Field(default_factory=datetime.now)
    profile_version: int = 1
    research_history: List[Dict[str, Any]] = Field(default_factory=list)

    @field_validator('target_account')
    @classmethod
    def validate_account(cls, v: str) -> str:
        """Normalize and validate target account handle."""
        if not v or not v.strip():
            raise ValueError('target_account cannot be empty')
        # Strip whitespace, remove @, then lowercase
        return v.strip().lstrip('@').lower()

    @field_validator('content_niche')
    @classmethod
    def validate_niche(cls, v: str) -> str:
        """Validate content niche is not empty."""
        if not v or not v.strip():
            raise ValueError('content_niche cannot be empty')
        return v.strip().lower()

    @field_validator('trend_sensitivity')
    @classmethod
    def validate_sensitivity(cls, v: str) -> str:
        """Validate trend sensitivity value."""
        valid_values = ['low', 'medium', 'high']
        if v not in valid_values:
            raise ValueError(f'trend_sensitivity must be one of {valid_values}')
        return v

    @field_validator('rights_verification')
    @classmethod
    def validate_rights(cls, v: str) -> str:
        """Validate rights verification value."""
        valid_values = ['required', 'optional', 'none']
        if v not in valid_values:
            raise ValueError(f'rights_verification must be one of {valid_values}')
        return v

    def update_interest_scores(self, interests: List[AudienceInterest]) -> None:
        """Update the profile with new audience interest data."""
        self.trend_awareness_score = sum(i.relevance_score * i.growth_rate or 0
                                         for i in interests) / len(interests) if interests else 0.5
        self.last_updated = datetime.now()


class ContentSourcePlatform(str, Enum):
    """Platforms where content can be sourced from."""
    YOUTUBE = "youtube"
    TIKTOK = "tiktok"
    INSTAGRAM = "instagram"
    REDDIT = "reddit"
    RSS = "rss"
    MANUAL = "manual"
    USER_URL = "user_url"
    OTHER = "other"


class SourceMetrics(BaseModel):
    """Metrics for a content source."""
    view_count: Optional[int] = None
    like_count: Optional[int] = None
    comment_count: Optional[int] = None
    share_count: Optional[int] = None
    engagement_rate: Optional[float] = None
    creator_followers: Optional[int] = None
    creator_engagement_rate: Optional[float] = None
    recency_score: float = Field(default=1.0)  # 0-1, 1 = posted today
    trend_velocity: Optional[float] = None

    @field_validator('recency_score')
    @classmethod
    def clamp_recency_score(cls, v: float) -> float:
        """Clamp recency score to [0, 1] range if values exceed constraints."""
        if v < 0:
            return 0.0
        if v > 1:
            return 1.0
        return v


class TrendSignal(BaseModel):
    """Signal that a piece of content is trending."""
    trending: bool = False
    trend_score: float = Field(default=0, ge=0, le=1)
    trend_velocity: Optional[float] = None
    related_hashtags: List[str] = Field(default_factory=list)
    related_audio: Optional[str] = None
    peak_hour: Optional[int] = None  # Hour (0-23) when engagement peaks
    growth_acceleration: Optional[float] = None


class ContentResearchSource(BaseModel):
    """A discovered content source for research.

    Tracks platform, account, URL, metrics, and trend signals for potential
    content to be incorporated into Instagram posts.
    """

    id: Optional[int] = None
    source_uuid: str = Field(default_factory=lambda: str(uuid.uuid4()))

    # Content identification
    platform: ContentSourcePlatform = ContentSourcePlatform.OTHER
    account_id: Optional[str] = None  # Platform-specific account ID
    source_url: Optional[HttpUrl] = None
    posted_at: Optional[datetime] = None
    original_id: Optional[str] = None  # Platform-specific content ID

    # Target account reference
    target_account: str

    # Metrics and analysis
    metrics: Optional[SourceMetrics] = None
    trend_signals: Optional[TrendSignal] = None

    # Research metadata
    added_at: datetime = Field(default_factory=datetime.now)
    research_score: float = Field(default=0, ge=0, le=1)
    relevance_score: float = Field(default=0, ge=0, le=1)
    novelty_score: float = Field(default=0, ge=0, le=1)

    # Hashtag suggestions
    suggested_hashtags: List[str] = Field(default_factory=list)
    hashtag_count: int = 0

    # Caption/reel suggestions
    suggestion_text: Optional[str] = None

    # Rights and permissions
    rights_verified: bool = False
    rights_confirmed_by: Optional[str] = None
    rights_confirmed_at: Optional[datetime] = None
    requires_permission: bool = True

    # Processing notes
    notes: str = ""

    @field_validator('target_account')
    @classmethod
    def validate_account(cls, v: str) -> str:
        """Normalize and validate target account handle."""
        if not v or not v.strip():
            raise ValueError('target_account cannot be empty')
        # Strip whitespace, remove @, then lowercase
        return v.strip().lstrip('@').lower()

    @field_validator('platform', mode='before')
    @classmethod
    def normalize_platform(cls, v) -> 'ContentSourcePlatform':
        """Convert string platform to enum if needed."""
        if isinstance(v, str):
            try:
                return ContentSourcePlatform(v.lower())
            except ValueError:
                return ContentSourcePlatform.OTHER
        return v

    @model_validator(mode='after')
    def validate_metrics_scores(self) -> 'ContentResearchSource':
        """Validate that metrics and scores are consistent."""
        if self.metrics and self.relevance_score == 0:
            # Calculate relevance from metrics if not explicitly set
            base_score = self.metrics.recency_score
            engagement_boost = 0
            if self.metrics.engagement_rate:
                engagement_boost = min(1.0, self.metrics.engagement_rate)
            self.relevance_score = base_score * (0.7 + 0.3 * engagement_boost)
        return self

    def calculate_research_score(self) -> float:
        """Calculate the overall research score for this source."""
        if not self.metrics:
            return 0.0

        recency = self.metrics.recency_score
        trend = self.trend_signals.trend_score if self.trend_signals and self.trend_signals.trend_score is not None else 0
        novelty = self.novelty_score

        self.research_score = (recency * 0.4 + trend * 0.4 + novelty * 0.2)
        return self.research_score

    def get_priority_order(self) -> int:
        """Get priority order for processing (higher = more urgent)."""
        score = self.research_score
        if score >= 0.8:
            return 1  # High priority
        elif score >= 0.6:
            return 2  # Medium-high priority
        elif score >= 0.4:
            return 3  # Medium priority
        else:
            return 4  # Low priority


class ContentResearchJob(BaseModel):
    """A job to research content opportunities for an account.

    Tracks the progress of discovering and analyzing content ideas
    from permitted sources.
    """

    id: Optional[int] = None
    job_uuid: str = Field(default_factory=lambda: str(uuid.uuid4()))
    account_token_id: str

    # Target account information
    target_account: str
    research_profile: Optional[AccountResearchProfile] = None

    # Content specifications
    content_category: Optional[ContentCategory] = None
    content_keywords: List[str] = Field(default_factory=list)
    search_terms: List[str] = Field(default_factory=list)
    max_results: int = 10

    # Job status and tracking
    status: ResearchStatus = ResearchStatus.PENDING
    progress_percent: int = Field(default=0, ge=0, le=100)
    results: List[ContentResearchSource] = Field(default_factory=list)
    error_message: Optional[str] = None
    attempt: int = 1
    max_retries: int = 3
    retry_delay_seconds: int = 60

    # Timing
    created_at: datetime = Field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    next_retry_at: Optional[datetime] = None

    # AI research configuration
    ai_provider: Optional[str] = None
    ai_model: Optional[str] = None

    @field_validator('target_account')
    @classmethod
    def validate_account(cls, v: str) -> str:
        """Normalize and validate target account handle."""
        if not v or not v.strip():
            raise ValueError('target_account cannot be empty')
        # Strip whitespace, remove @, then lowercase
        return v.strip().lstrip('@').lower()

    @field_validator('status', mode='before')
    @classmethod
    def normalize_status(cls, v) -> 'ResearchStatus':
        """Convert string status to enum if needed."""
        if isinstance(v, str):
            try:
                return ResearchStatus(v.lower())
            except ValueError:
                pass
        return v

    @field_validator('content_category', mode='before')
    @classmethod
    def normalize_category(cls, v) -> Optional['ContentCategory']:
        """Convert string category to enum if needed."""
        if isinstance(v, str):
            try:
                return ContentCategory(v.lower())
            except ValueError:
                pass
        return v

    def mark_queued(self) -> None:
        """Mark job as queued for processing."""
        self.status = ResearchStatus.QUEUED
        self.started_at = datetime.now()
        self.progress_percent = 10

    def mark_in_progress(self) -> None:
        """Mark job as currently in progress."""
        self.status = ResearchStatus.IN_PROGRESS
        if not self.started_at:
            self.started_at = datetime.now()
        self.progress_percent = 50

    def mark_completed(self, results: Optional[List[ContentResearchSource]] = None) -> None:
        """Mark job as completed with results."""
        self.status = ResearchStatus.COMPLETED
        self.completed_at = datetime.now()
        self.progress_percent = 100
        if results is not None:
            self.results = results

    def mark_failed(self, error_message: str) -> None:
        """Mark job as failed with error details."""
        self.status = ResearchStatus.FAILED
        self.completed_at = datetime.now()
        self.error_message = error_message
        self.progress_percent = 0
        self.attempt += 1

    def can_retry(self) -> bool:
        """Check if job can be retried."""
        if self.status != ResearchStatus.FAILED:
            return False
        return self.attempt < self.max_retries

    def increment_attempt(self) -> None:
        """Increment the attempt counter."""
        self.attempt += 1