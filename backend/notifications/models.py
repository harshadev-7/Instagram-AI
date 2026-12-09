"""Notification models for Instagram AI platform."""

from datetime import datetime
from enum import Enum
from typing import Optional, Dict, List, Any
from pydantic import BaseModel, ConfigDict, Field
from zoneinfo import ZoneInfo


class NotificationType(str, Enum):
    """Types of notifications."""
    JOB_STATUS = "job_status"
    PUBLISH_SUCCESS = "publish_success"
    PUBLISH_ERROR = "publish_error"
    DOWNLOAD_COMPLETE = "download_complete"
    EDIT_COMPLETE = "edit_complete"
    SCHEDULED_POST = "scheduled_post"
    ANALYTICS_ALERT = "analytics_alert"
    COMPLIANCE_WARNING = "compliance_warning"
    ACCOUNT_LINKED = "account_linked"
    TOKEN_EXPIRED = "token_expired"
    # Phase 4+ Extensions
    VIDEO_EDITING_STARTED = "video_editing_started"
    VIDEO_RENDING_COMPLETED = "video_rending_completed"
    CONTENT_REVIEWED = "content_reviewed"
    COMPLIANCE_APPROVED = "compliance_approved"
    COMMENT_RECEIVED = "comment_received"
    COMMENT_REPLY_SENT = "comment_reply_sent"
    COMMENT_FLAGGED = "comment_flagged"
    APPROVAL_CENTER = "approval_center"


class NotificationPriority(str, Enum):
    """Notification priority levels."""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


class NotificationStatus(str, Enum):
    """Notification delivery status."""
    PENDING = "PENDING"
    SENT = "SENT"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class DeliveryMethod(str, Enum):
    """Notification delivery methods."""
    EMAIL = "email"
    PUSH = "push"
    SLACK = "slack"
    WEBHOOK = "webhook"


class Notification(BaseModel):
    """Core notification model."""
    notification_id: str
    recipient: str  # User ID, email, or channel
    type: NotificationType
    priority: NotificationPriority = NotificationPriority.NORMAL
    title: str
    message: str
    data: Optional[Dict[str, Any]] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(tz=ZoneInfo("UTC")))
    delivered_at: Optional[datetime] = None
    status: NotificationStatus = NotificationStatus.PENDING
    delivery_methods: List[DeliveryMethod] = [DeliveryMethod.EMAIL]
    quiet_hours_start: Optional[str] = None  # HH:MM format
    quiet_hours_end: Optional[str] = None    # HH:MM format
    deduplicated: bool = False

    model_config = ConfigDict(use_enum_values=True)


class NotificationBatch(BaseModel):
    """Batch of notifications for efficient delivery."""
    batch_id: str
    notifications: List[Notification]
    created_at: datetime = Field(default_factory=lambda: datetime.now(tz=ZoneInfo("UTC")))


class EmailNotification(Notification):
    """Email-specific notification fields."""
    email_address: str
    subject: Optional[str] = None
    template_name: Optional[str] = None


class PushNotification(Notification):
    """Push notification specific fields."""
    device_token: Optional[str] = None
    platform: Optional[str] = None
    sound: Optional[str] = None


class SlackNotification(Notification):
    """Slack notification specific fields."""
    channel: Optional[str] = None
    user_mentions: Optional[List[str]] = None
    attachments: Optional[List[Dict[str, Any]]] = None


class WebhookNotification(Notification):
    """Webhook notification specific fields."""
    endpoint_url: str
    headers: Optional[Dict[str, str]] = None


class JobStatusNotification(Notification):
    """Notification for job status changes."""
    job_id: str
    account_id: str
    job_type: str
    status: str


class PublishNotification(Notification):
    """Notification for publish events."""
    content_id: str
    account_id: str
    post_url: Optional[str] = None
    metrics: Optional[Dict[str, Any]] = None


# Phase 4+ Extended Notification Types

class VideoEditingNotification(Notification):
    """Notification for video editing events."""
    content_id: str
    account_id: str
    video_path: str
    style: Optional[str] = None
    duration_seconds: Optional[float] = None


class VideoRendingNotification(Notification):
    """Notification for video rendering completion."""
    content_id: str
    account_id: str
    output_path: str
    file_size_mb: Optional[float] = None
    duration_seconds: Optional[float] = None
    quality_preset: Optional[str] = None


class ContentReviewNotification(Notification):
    """Notification for content compliance review."""
    content_id: str
    account_id: str
    review_status: str  # pending, approved, rejected
    violations: Optional[List[str]] = None
    reviewer: Optional[str] = None


class ComplianceApprovalNotification(Notification):
    """Notification for compliance approval events."""
    content_id: str
    account_id: str
    approval_status: str  # approved, rejected, pending_review
    policy_violations: Optional[List[str]] = None
    requires_user_action: bool = False


class CommentNotification(Notification):
    """Notification for comment-related events."""
    content_id: str
    comment_id: str
    author: str
    comment_text: str
    comment_type: str  # received, reply_sent, flagged


class ApprovalCenterNotification(Notification):
    """Notification for approval center workflow."""
    content_id: str
    account_id: str
    item_type: str  # comment, post, edit, schedule
    action_required: str  # approve, reject, modify
    deadline: Optional[datetime] = None
    approvers: Optional[List[str]] = None