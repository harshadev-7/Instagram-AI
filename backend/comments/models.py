"""Pydantic models for Instagram comment handling.

This module defines data models for:
- Comments ingestion from Instagram Graph API
- AI classification using bucket rules
- Reply generation and approval workflows
- Persistent storage tracking
"""

from enum import Enum
from datetime import datetime
from pydantic import BaseModel, Field, field_validator, model_validator, PrivateAttr
from typing import Optional, Dict, Any, List
import hashlib
import uuid


class CommentStatus(str, Enum):
    """Status of a comment in the processing pipeline."""
    INGESTED = "ingested"  # Received from Instagram API
    CLASSIFIED = "classified"  # Categorized into bucket
    REPLY_DRAFTED = "reply_drafted"  # Reply draft ready for review
    APPROVED = "approved"  # Reply approved for sending
    SENT = "sent"  # Reply successfully sent
    FLAGGED = "flagged"  # Marked for moderation/action
    SKIPPED = "skipped"  # Intentionally not replied to
    ERROR = "error"  # Processing error


class CommentBucket(str, Enum):
    """Bucket classification for comment triage.

    These buckets follow the ig-reply skill classification system.
    """
    KEYWORD = "keyword"  # User commented the keyword we asked for
    LEAD = "lead"  # Someone describing the problem you solve
    SUBSTANCE = "substance"  # Adds data, disagrees, extends
    QUESTION = "question"  # A question many people might have
    SUPPORT = "support"  # "🔥", "great post", a tag
    NOISE = "noise"  # Pitch, spam, bad faith, bait


class ApprovalStatus(str, Enum):
    """Status for approval center workflow."""
    PENDING = "pending"  # Awaiting approval
    APPROVED = "approved"  # Approved for action
    REJECTED = "rejected"  # Rejected, do not send
    ESCALATED = "escalated"  # Needs human review
    DEFERRED = "deferred"  # Snoozed for later review
    EDITED = "edited"  # Reply text edited by approver, pending re-approval


class SentimentType(str, Enum):
    """Sentiment classification of a comment."""
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"
    MIXED = "mixed"


class ToxicityLevel(str, Enum):
    """Toxicity severity of a comment. Toxic comments are never replied to."""
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SpamType(str, Enum):
    """Spam categorization of a comment."""
    NONE = "none"
    PROMOTIONAL = "promotional"
    BAIT = "bait"
    SCAM = "scam"
    DUPLICATE = "duplicate"


class TopicType(str, Enum):
    """Topic categorization of a comment."""
    QUESTION = "question"
    FEEDBACK = "feedback"
    PRAISE = "praise"
    COMPLAINT = "complaint"
    REQUEST = "request"
    SOLICITATION = "solicitation"
    OTHER = "other"


class ReplyStrategy(str, Enum):
    """Reply strategy selected for a comment."""
    DIRECT_ANSWER = "direct_answer"  # Answer the question directly
    ACKNOWLEDGE = "acknowledge"  # Acknowledge substance/feedback
    THANK_ONLY = "thank_only"  # Support/praise: thank, no substance
    ESCALATE_HUMAN = "escalate_human"  # Negative/complaint: human must handle
    DEFLECT = "deflect"  # Deflect solicitation/spam politely
    DO_NOT_REPLY = "do_not_reply"  # Toxic or noise: never reply


def _clamp_confidence(v: Any) -> float:
    """Clamp a confidence value to [0.0, 1.0], returning 0.0 on failure."""
    try:
        val = float(v)
        return max(0.0, min(1.0, val))
    except (ValueError, TypeError):
        return 0.0


class Comment(BaseModel):
    """A comment from Instagram Graph API."""
    id: Optional[str] = None
    media_id: str  # Instagram media_id this comment belongs to
    parent_media_permalink: str  # URL to the post
    text: str
    author_username: str
    author_id: str
    timestamp: datetime

    # Multi-account support
    account_id: str = "default"  # Instagram account this comment belongs to

    # Engagement metrics
    like_count: int = 0
    is_reply: bool = False
    parent_comment_id: Optional[str] = None

    # Processing state
    status: CommentStatus = CommentStatus.INGESTED
    bucket: Optional[CommentBucket] = None
    classification_confidence: float = 0.0
    classification_notes: str = ""

    # Reply tracking
    reply_draft: Optional[str] = None
    reply_draft_id: Optional[str] = None
    reply_status: Optional[str] = None  # pending, sent, failed

    # Moderation
    flagged: bool = False
    flag_reason: Optional[str] = None

    # Metadata
    received_at: datetime = Field(default_factory=datetime.now)
    processed_at: Optional[datetime] = None
    raw_data: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

    # Review notes (for approval workflow)
    review_notes: str = ""

    @field_validator('text')
    @classmethod
    def validate_text_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError('comment text cannot be empty')
        return v.strip()

    @field_validator('author_username')
    @classmethod
    def validate_username(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError('author_username cannot be empty')
        return v.strip().lstrip('@')

    @field_validator('media_id')
    @classmethod
    def validate_media_id(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError('media_id cannot be empty')
        return v.strip()

    def to_reel_recommendation(self) -> bool:
        """Check if this question should become a Reel.

        Returns True if:
        - Bucket is QUESTION
        - Has significant engagement (likes)
        """
        if self.bucket != CommentBucket.QUESTION:
            return False
        return self.like_count >= 5  # Threshold for Reel-worthy question


class CommentClassification(BaseModel):
    """Result of classifying a comment into a bucket."""
    comment_id: str
    bucket: CommentBucket
    confidence: float = 0.0

    # Reasoning for bucket assignment
    bucket_reason: str = ""
    supporting_evidence: List[str] = Field(default_factory=list)

    # Multi-dimensional analysis (Phase 5)
    sentiment: SentimentType = SentimentType.NEUTRAL
    sentiment_confidence: float = 0.0
    toxicity: ToxicityLevel = ToxicityLevel.NONE
    toxicity_confidence: float = 0.0
    spam_type: SpamType = SpamType.NONE
    spam_confidence: float = 0.0
    topic: TopicType = TopicType.OTHER
    topic_confidence: float = 0.0
    reply_strategy: ReplyStrategy = ReplyStrategy.ACKNOWLEDGE
    strategy_reason: str = ""

    # AI fallback tracking
    ai_fallback_used: bool = False
    ai_provider: Optional[str] = None

    # Question-specific fields
    should_create_reel: bool = False
    reel_formula: Optional[str] = None  # e.g., "formula_16"

    classified_at: datetime = Field(default_factory=datetime.now)

    @field_validator('confidence', mode='before')
    @classmethod
    def validate_confidence(cls, v: float) -> float:
        return _clamp_confidence(v)

    @field_validator(
        'sentiment_confidence', 'toxicity_confidence',
        'spam_confidence', 'topic_confidence',
        mode='before'
    )
    @classmethod
    def validate_dimension_confidence(cls, v: float) -> float:
        return _clamp_confidence(v)


class ReplyDraft(BaseModel):
    """Draft reply to a comment."""
    comment_id: str
    reply_text: str
    bucket: CommentBucket

    # Tone and style
    tone: str = "helpful"  # helpful, friendly, professional
    length_category: str = "short"  # short, medium, long

    # Metadata
    generated_at: datetime = Field(default_factory=datetime.now)
    requires_approval: bool = False
    ai_confidence: float = Field(default=0.7, ge=0.0, le=1.0)

    # Human review fields
    reviewed: bool = False
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    approved: Optional[bool] = None
    review_notes: str = ""

    model_config = {"validate_assignment": True}

    @field_validator('reply_text')
    @classmethod
    def validate_reply_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError('reply_text cannot be empty')
        return v.strip()


class CommentProcessingResult(BaseModel):
    """Result of processing a batch of comments."""
    total_processed: int
    bucket_counts: Dict[CommentBucket, int] = Field(default_factory=dict)
    reels_recommended: List[str] = Field(default_factory=list)  # Comment IDs for Reel creation

    # Generated replies
    replies_drafted: List[ReplyDraft] = Field(default_factory=list)
    replies_sent: int = 0
    approvals_requested: int = 0

    # Flags
    flags_raised: int = 0

    processing_time_seconds: float = 0.0
    processed_at: datetime = Field(default_factory=datetime.now)

    @model_validator(mode='after')
    def validate_counts_match(self) -> 'CommentProcessingResult':
        if sum(self.bucket_counts.values()) != self.total_processed:
            raise ValueError('bucket_counts sum must equal total_processed')
        return self


class CommentFilter(BaseModel):
    """Filter criteria for comment ingestion."""
    # Time range
    since: Optional[datetime] = None
    until: Optional[datetime] = None

    # Content filters
    exclude_keywords: List[str] = Field(default_factory=list)
    include_keywords: List[str] = Field(default_factory=list)

    # Engagement filters
    min_likes: int = 0
    min_comments: int = 0

    # User filters
    exclude_users: List[str] = Field(default_factory=list)
    include_users: List[str] = Field(default_factory=list)

    # Bucket filters
    buckets_to_process: List[CommentBucket] = Field(default_factory=lambda: [
        CommentBucket.KEYWORD, CommentBucket.LEAD, CommentBucket.SUBSTANCE, CommentBucket.QUESTION
    ])

    # Reply status
    only_unreplied: bool = True

    def should_include_comment(self, comment: Comment) -> bool:
        """Check if a comment matches this filter."""
        if not self.only_unreplied and comment.status == CommentStatus.SENT:
            return False

        if self.exclude_users and comment.author_username in self.exclude_users:
            return False

        if self.include_users and comment.author_username not in self.include_users:
            return False

        if self.min_likes > 0 and comment.like_count < self.min_likes:
            return False

        if self.buckets_to_process and comment.bucket not in self.buckets_to_process:
            if comment.bucket is None:
                return True  # Process unclassified comments

        return True


class CommentReply(BaseModel):
    """A reply to a comment, tracked through its full lifecycle."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    comment_id: str
    media_id: str
    account_id: str = "default"

    reply_text: str
    strategy: ReplyStrategy = ReplyStrategy.ACKNOWLEDGE
    tone: str = "helpful"

    # Lifecycle: DRAFTED -> (approval) -> APPROVED -> SENT | FAILED | HELD
    status: str = "drafted"  # drafted, approved, sent, failed, held
    requires_approval: bool = True

    # Approval linkage
    approval_request_id: Optional[str] = None
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    content_hash: Optional[str] = None  # sha256 binding to exact payload

    # Send tracking (mock send path; never sends for real without approval)
    sent_at: Optional[datetime] = None
    graph_message_id: Optional[str] = None  # mock/stub id from send path
    error_message: Optional[str] = None

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

    model_config = {"validate_assignment": True}

    @field_validator('reply_text')
    @classmethod
    def validate_reply_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError('reply_text cannot be empty')
        return v.strip()


class ApprovalRequest(BaseModel):
    """Request for human approval of a comment reply."""
    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    comment_id: str
    media_id: str
    comment_text: str
    author_username: str

    # Multi-account binding: approval is bound to exact account+content
    account_id: str = "default"

    # Draft reply
    reply_draft: str
    bucket: str
    ai_confidence: float

    # Content binding: sha256 of (account_id, media_id, comment_id, reply_text).
    # Recomputed at approval time; mismatch invalidates the approval.
    content_hash: str = ""

    # Urgency
    priority: str = "normal"  # low, normal, high, urgent
    required_by: Optional[datetime] = None
    deferred_until: Optional[datetime] = None  # set by defer()

    # Reviewer assignment (private attr; set by ApprovalCenter rotation)
    _reviewer_assignment: Optional[str] = PrivateAttr(default=None)

    # Status
    status: ApprovalStatus = ApprovalStatus.PENDING
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    rejected_by: Optional[str] = None
    rejected_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None

    requested_at: datetime = Field(default_factory=datetime.now)

    @field_validator('priority')
    @classmethod
    def validate_priority(cls, v: str) -> str:
        valid_priorities = ['low', 'normal', 'high', 'urgent']
        if v not in valid_priorities:
            raise ValueError(f'priority must be one of {valid_priorities}')
        return v

    def compute_content_hash(self) -> str:
        """Compute sha256 binding of the exact approval payload."""
        payload = "|".join([
            self.account_id,
            self.media_id,
            self.comment_id,
            self.reply_draft,
        ])
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def ensure_content_hash(self) -> str:
        """Populate content_hash if empty; always return the current hash."""
        if not self.content_hash:
            self.content_hash = self.compute_content_hash()
        return self.content_hash

    def verify_content_hash(self) -> bool:
        """Check stored hash matches current payload (re-approval on change)."""
        if not self.content_hash:
            return True  # legacy request without binding — treated as unbound
        return self.content_hash == self.compute_content_hash()

    def get_reviewer_assignment(self) -> Optional[str]:
        """Return the reviewer assigned by the approval center rotation."""
        return self._reviewer_assignment

    def set_reviewer_assignment(self, reviewer: Optional[str]) -> None:
        """Set the reviewer assigned by the approval center rotation."""
        self._reviewer_assignment = reviewer


class CommentBatch(BaseModel):
    """Batch of comments for processing."""
    batch_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    media_id: str
    comments: List[Comment] = Field(default_factory=list)

    # Processing state
    status: str = "pending"  # pending, processing, completed, failed
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None

    # Results
    processing_result: Optional[CommentProcessingResult] = None

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

    @model_validator(mode='after')
    def validate_has_comments(self) -> 'CommentBatch':
        if len(self.comments) == 0:
            raise ValueError('CommentBatch must have at least one comment')
        return self