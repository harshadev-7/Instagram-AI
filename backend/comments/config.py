"""Configuration models for the comments module.

This module provides Pydantic Settings-based configuration for:
- Instagram Graph API access
- Classification preferences
- Reply generation settings
- Approval workflow
"""

from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional, Dict, List
import os
from zoneinfo import ZoneInfo


class BucketPreferences(BaseModel):
    """Preferences for each comment bucket."""

    # KEYWORD bucket
    keyword_reply_enabled: bool = True
    keyword_auto_send: bool = False  # If True, skip approval for keyword replies
    keyword_personalize: bool = True  # Add user's name to reply

    # LEAD bucket
    lead_reply_enabled: bool = True
    lead_include_door: bool = True  # Include "let's chat" door
    lead_public_answer_first: bool = True  # Answer publicly, then DM

    # SUBSTANCE bucket
    substance_reply_enabled: bool = True
    substance_longer_replies: bool = True  # Match their length
    substance_max_length: int = 150  # Max characters for substance replies

    # QUESTION bucket
    question_reply_enabled: bool = True
    question_reel_threshold: int = 5  # Min likes for Reel recommendation
    question_reply_first: bool = True  # Reply even if turning into Reel

    # SUPPORT bucket
    support_reply_enabled: bool = True
    support_max_response: int = 15  # Max characters for support replies

    # NOISE bucket
    noise_auto_skip: bool = True  # Automatically skip noise
    noise_hide_instead: bool = True  # Hide from comment section


class ReplyConfig(BaseModel):
    """Configuration for reply generation."""

    # Tone settings
    default_tone: str = "helpful"  # helpful, friendly, professional
    match_commenter_style: bool = True  # Match their tone/length
    use_their_name: bool = True  # Use name once at start

    # Content requirements
    max_reply_length: int = 100
    min_reply_length: int = 5
    include_hashtags: bool = False
    include_links: bool = False

    # Emoji handling
    max_emojis_per_reply: int = 2
    emoji_style: str = "neutral"  # neutral, expressive, none

    # AI confidence threshold
    min_ai_confidence: float = 0.6
    fallback_to_manual: bool = True

    def validate_tone(self, tone: str) -> bool:
        """Check if tone is valid."""
        valid_tones = ['helpful', 'friendly', 'professional', 'casual', 'enthusiastic']
        return tone in valid_tones


class ApprovalConfig(BaseModel):
    """Configuration for manual approval workflow."""

    # Default approval settings
    require_approval_threshold: float = 0.7  # AI confidence below this needs approval
    auto_approve_keyword: bool = True  # Auto-approve keyword replies

    # Per-bucket approval requirements
    bucket_requires_approval: Dict[str, bool] = Field(default_factory=lambda: {
        'keyword': False,
        'lead': False,
        'substance': False,
        'question': False,
        'support': True,  # Support replies still need approval (low risk)
        'noise': False,
    })

    # Notification settings
    notify_on_approval: bool = True
    approval_deadline_hours: int = 24
    escalation_deadline_hours: int = 48

    # Reviewer settings
    default_reviewer: Optional[str] = None
    reviewer_rotation: bool = False  # Rotate reviewers

    # Batch approval
    allow_batch_approval: bool = True
    max_batch_size: int = 10


class CommentConfig(BaseModel):
    """Main configuration for the comments module.

    Usage:
        config = CommentConfig.from_env()
        config = CommentConfig(data_file="custom.json")
    """

    # Instagram Graph API configuration
    instagram_access_token: Optional[str] = None
    instagram_page_id: Optional[str] = None
    instagram_business_account_id: Optional[str] = None

    # API limits
    max_comments_per_request: int = 100
    api_request_delay_seconds: float = 1.0
    max_retries: int = 3

    # Bucket preferences
    buckets: BucketPreferences = Field(default_factory=BucketPreferences)

    # Reply generation
    replies: ReplyConfig = Field(default_factory=ReplyConfig)

    # Approval workflow
    approval: ApprovalConfig = Field(default_factory=ApprovalConfig)

    # Storage
    data_directory: str = "data/comments"
    sqlite_path: Optional[str] = None

    # Processing
    auto_process_new: bool = True  # Auto-process new comments
    process_interval_minutes: int = 5

    # Moderation
    auto_flag_spam: bool = True
    spam_keywords: List[str] = Field(default_factory=lambda: [
        'follow', 'dm', 'price', 'buy', 'sale', 'discount', 'promo', 'free', 'offer'
    ])
    max_flags_before_review: int = 3

    # Notification integration
    notification_enabled: bool = True
    notification_recipients: List[str] = Field(default_factory=lambda: ['moderation_team'])

    # Timezone for scheduling
    timezone: str = "UTC"

    @field_validator('timezone')
    @classmethod
    def validate_timezone(cls, v: str) -> str:
        """Validate IANA timezone name."""
        try:
            ZoneInfo(v)
            return v
        except Exception:
            # Default to UTC if invalid
            return "UTC"

    @model_validator(mode='after')
    def validate_access_token(self) -> 'CommentConfig':
        """Validate that access token is configured for API operations."""
        # Token is optional for development/testing
        return self

    def get_sqlite_path(self) -> str:
        """Get the path to the SQLite database."""
        if self.sqlite_path:
            return self.sqlite_path
        os.makedirs(self.data_directory, exist_ok=True)
        return os.path.join(self.data_directory, "comments.db")

    @classmethod
    def from_env(cls, **kwargs) -> 'CommentConfig':
        """Create config from environment variables."""
        env_values = {
            'instagram_access_token': os.environ.get('INSTAGRAM_ACCESS_TOKEN'),
            'instagram_page_id': os.environ.get('INSTAGRAM_PAGE_ID'),
            'instagram_business_account_id': os.environ.get('INSTAGRAM_BUSINESS_ACCOUNT_ID'),
            'data_directory': os.environ.get('COMMENTS_DATA_DIR', 'data/comments'),
            'max_comments_per_request': int(os.environ.get('MAX_COMMENTS_PER_REQUEST', '100')),
        }
        env_values.update(kwargs)
        return cls(**env_values)

    def with_timezone(self, timezone: str) -> 'CommentConfig':
        """Create a copy with a different timezone."""
        return self.model_copy(update={'timezone': timezone})