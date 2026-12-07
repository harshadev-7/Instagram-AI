"""Notification module for Instagram AI platform."""

from .models import (
    Notification,
    NotificationType,
    NotificationPriority,
    NotificationStatus,
    DeliveryMethod,
    EmailNotification,
    PushNotification,
    SlackNotification,
    WebhookNotification,
    NotificationBatch,
    JobStatusNotification,
    PublishNotification,
    VideoEditingNotification,
    VideoRendingNotification,
    ContentReviewNotification,
    ComplianceApprovalNotification,
    CommentNotification,
    ApprovalCenterNotification,
    QuietHoursConfig,
    RetryPolicy,
    DeduplicationConfig,
    PriorityDeliveryConfig,
)
from .config import (
    NotificationConfig,
    EmailConfig,
    PushConfig,
    SlackConfig,
    WebhookConfig,
)
from .notification_service import NotificationService
from .notification_storage import NotificationStorage
from .email_notifier import EmailNotifier
from .push_notifier import PushNotifier
from .slack_notifier import SlackNotifier
from .webhook_notifier import WebhookNotifier

__all__ = [
    # Core enums
    "NotificationType",
    "NotificationPriority",
    "NotificationStatus",
    "DeliveryMethod",
    # Base model
    "Notification",
    # Notification subclasses
    "EmailNotification",
    "PushNotification",
    "SlackNotification",
    "WebhookNotification",
    "NotificationBatch",
    "JobStatusNotification",
    "PublishNotification",
    # Phase 4+ Extended Notification Types
    "VideoEditingNotification",
    "VideoRendingNotification",
    "ContentReviewNotification",
    "ComplianceApprovalNotification",
    "CommentNotification",
    "ApprovalCenterNotification",
    # Config
    "NotificationConfig",
    "EmailConfig",
    "PushConfig",
    "SlackConfig",
    "WebhookConfig",
    "QuietHoursConfig",
    "RetryPolicy",
    "DeduplicationConfig",
    "PriorityDeliveryConfig",
    # Services
    "NotificationService",
    "NotificationStorage",
    "EmailNotifier",
    "PushNotifier",
    "SlackNotifier",
    "WebhookNotifier",
]

__version__ = "1.0.0"