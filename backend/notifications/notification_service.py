"""Central notification service for Instagram AI platform."""

import uuid
import logging
import json
import hashlib
from datetime import datetime, time, timedelta
from typing import Optional, Dict, List, Any, Callable, Awaitable, Union
from zoneinfo import ZoneInfo
from enum import Enum

from .models import (
    Notification,
    NotificationType,
    NotificationPriority,
    NotificationStatus,
    DeliveryMethod,
    JobStatusNotification,
    PublishNotification,
    VideoEditingNotification,
    VideoRendingNotification,
    ContentReviewNotification,
    ComplianceApprovalNotification,
    CommentNotification,
    ApprovalCenterNotification,
)
from .config import NotificationConfig
from .notification_storage import NotificationStorage


logger = logging.getLogger(__name__)


class NotificationService:
    """Central service for sending and managing notifications.

    This service provides a unified interface for sending notifications
    across multiple delivery methods (email, push, slack, webhook).
    """

    _instance: Optional['NotificationService'] = None

    def __init__(self, config: Optional[NotificationConfig] = None, db_path: Optional[str] = None):
        """Initialize the notification service.

        Args:
            config: Notification configuration
            db_path: Optional path to SQLite database for persistent storage
        """
        from backend.common.resilience import SafeLogger
        self._logger = SafeLogger(logger)
        self.config = config or NotificationConfig()
        self._handlers: Dict[NotificationType, List[Callable]] = {}
        self._deliveries: Dict[str, NotificationStatus] = {}
        self._delivery_attempts: Dict[str, int] = {}
        self._notification_store: List[Notification] = []
        self._storage = NotificationStorage(db_path) if db_path else None

    @classmethod
    def get_instance(cls, config: Optional[NotificationConfig] = None) -> 'NotificationService':
        """Get singleton instance of notification service."""
        if cls._instance is None:
            cls._instance = cls(config=config)
        elif config is not None:
            cls._instance.config = config
        return cls._instance

    def _is_in_quiet_hours(self, notification: Notification) -> bool:
        """Check if notification should be suppressed due to quiet hours.

        Args:
            notification: Notification to check

        Returns:
            True if in quiet hours and should be suppressed
        """
        if not self.config.quiet_hours.enabled:
            return False

        # Check priority - critical/high can bypass quiet hours if configured
        if (notification.priority in [NotificationPriority.CRITICAL, NotificationPriority.HIGH] and
                self.config.priority_delivery.critical_bypass_quiet_hours):
            return False

        current_time = datetime.now(ZoneInfo(self.config.quiet_hours.timezone)).time()
        quiet_start = time.fromisoformat(self.config.quiet_hours.start)
        quiet_end = time.fromisoformat(self.config.quiet_hours.end)

        if quiet_start < quiet_end:
            # Same day range (e.g., 22:00 - 08:00)
            return quiet_start <= current_time <= quiet_end
        else:
            # Overnight range (e.g., 22:00 - 08:00)
            return current_time >= quiet_start or current_time <= quiet_end

    def _should_deduplicate(self, notification: Notification) -> bool:
        """Check if notification should be deduplicated.

        Args:
            notification: Notification to check

        Returns:
            True if this notification should be suppressed as duplicate
        """
        if not self.config.deduplication.enabled:
            return False

        # Build hash from configured fields
        hasher = hashlib.sha256()
        for field in self.config.deduplication.hash_fields:
            if hasattr(notification, field):
                hasher.update(str(getattr(notification, field)).encode())
        dedupe_hash = hasher.hexdigest()

        # Check recent notifications with same hash
        window_start = datetime.now(ZoneInfo("UTC")) - \
            timedelta(minutes=self.config.deduplication.window_minutes)

        for existing in reversed(self._notification_store[-100:]):  # Check last 100
            if (existing.type == notification.type and
                hasattr(existing, 'notification_id')):
                existing_hasher = hashlib.sha256()
                for field in self.config.deduplication.hash_fields:
                    if hasattr(existing, field):
                        existing_hasher.update(str(getattr(existing, field)).encode())
                if existing_hasher.hexdigest() == dedupe_hash:
                    if (existing.created_at > window_start):
                        return True

        return False

    def _get_priority_delivery_methods(self, priority: NotificationPriority) -> List[DeliveryMethod]:
        """Get delivery methods based on priority.

        Args:
            priority: Notification priority level

        Returns:
            List of delivery methods for this priority
        """
        priority_map = {
            NotificationPriority.CRITICAL: self.config.priority_delivery.critical_delivery_methods,
            NotificationPriority.HIGH: self.config.priority_delivery.high_delivery_methods,
            NotificationPriority.NORMAL: self.config.priority_delivery.normal_delivery_methods,
            NotificationPriority.LOW: self.config.priority_delivery.low_delivery_methods,
        }
        methods = priority_map.get(priority, ["email"])
        return [DeliveryMethod(m.lower()) for m in methods if m.lower() in [dm.value for dm in DeliveryMethod]]

    def send(
        self,
        recipient: str,
        type: NotificationType,
        title: str,
        message: str,
        data: Optional[Dict[str, Any]] = None,
        priority: NotificationPriority = NotificationPriority.NORMAL,
        delivery_methods: Optional[List[DeliveryMethod]] = None,
        quiet_hours_start: Optional[str] = None,
        quiet_hours_end: Optional[str] = None,
        deduplicated: bool = False,
    ) -> Notification:
        """Send a notification to a recipient.

        Args:
            recipient: User ID, email, or channel
            type: Type of notification
            title: Notification title
            message: Notification message
            data: Optional additional data
            priority: Notification priority
            delivery_methods: List of delivery methods to use
            quiet_hours_start: Override quiet hours start (HH:MM)
            quiet_hours_end: Override quiet hours end (HH:MM)

        Returns:
            Created notification object
        """
        # Get delivery methods based on priority if not specified
        if delivery_methods is None:
            delivery_methods = self._get_priority_delivery_methods(priority)

        notification = Notification(
            notification_id=str(uuid.uuid4()),
            recipient=recipient,
            type=type,
            title=title,
            message=message,
            data=data,
            priority=priority,
            delivery_methods=delivery_methods,
            quiet_hours_start=quiet_hours_start or self.config.quiet_hours.start,
            quiet_hours_end=quiet_hours_end or self.config.quiet_hours.end,
            deduplicated=deduplicated,
        )

        # Check quiet hours
        if self._is_in_quiet_hours(notification):
            self._logger.debug(
                "Notification suppressed - quiet hours",
                notification_id=notification.notification_id,
                type=type.value
            )
            notification.status = NotificationStatus.PENDING  # Keep pending, but don't send
            self._notification_store.append(notification)
            return notification

        # Check deduplication
        if self._should_deduplicate(notification):
            self._logger.debug(
                "Notification suppressed - duplicate",
                notification_id=notification.notification_id,
                type=type.value
            )
            notification.deduplicated = True
            notification.status = NotificationStatus.PENDING
            self._notification_store.append(notification)
            return notification

        self._logger.info(
            "Sending notification",
            notification_id=notification.notification_id,
            type=type.value,
            recipient=recipient,
            priority=priority.value
        )

        # Store notification in memory and mark as sent
        notification.status = NotificationStatus.SENT
        notification.delivered_at = datetime.now(ZoneInfo("UTC"))
        self._notification_store.append(notification)
        self._deliveries[notification.notification_id] = NotificationStatus.SENT
        self._delivery_attempts[notification.notification_id] = 0

        # Persist to database if storage is enabled
        if self._storage:
            self._storage.save(notification)
            self._logger.debug(
                "Notification persisted to storage",
                notification_id=notification.notification_id
            )

        # In production, this would dispatch to actual delivery services
        self._logger.debug(
            "Notification queued",
            notification_id=notification.notification_id
        )

        return notification

    def send_job_status(
        self,
        job_id: str,
        account_id: str,
        status: str,
        job_type: str = "analytics",
        recipient: Optional[str] = None,
    ) -> Notification:
        """Send a job status notification.

        Args:
            job_id: Job identifier
            account_id: Account identifier
            status: Job status (PENDING, QUEUED, RUNNING, COMPLETED, FAILED)
            job_type: Type of job
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"account_{account_id}",
            type=NotificationType.JOB_STATUS,
            title=f"Job {status.lower()}: {job_id}",
            message=f"Job {job_type} {job_id} is now {status}",
            data={
                "job_id": job_id,
                "account_id": account_id,
                "job_type": job_type,
                "status": status,
            },
            priority=NotificationPriority.NORMAL,
        )

    def send_publish_success(
        self,
        content_id: str,
        account_id: str,
        post_url: Optional[str] = None,
        metrics: Optional[Dict[str, Any]] = None,
        recipient: Optional[str] = None,
    ) -> Notification:
        """Send a publish success notification.

        Args:
            content_id: Published content identifier
            account_id: Account identifier
            post_url: URL to the published post
            metrics: Initial metrics for the post
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"account_{account_id}",
            type=NotificationType.PUBLISH_SUCCESS,
            title="Content Published Successfully",
            message=f"Your content ({content_id}) has been published",
            data={
                "content_id": content_id,
                "account_id": account_id,
                "post_url": post_url,
                "metrics": metrics,
            },
            priority=NotificationPriority.HIGH,
        )

    def send_publish_error(
        self,
        content_id: str,
        account_id: str,
        error_message: str,
        recipient: Optional[str] = None,
    ) -> Notification:
        """Send a publish error notification.

        Args:
            content_id: Content that failed to publish
            account_id: Account identifier
            error_message: Error message
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"account_{account_id}",
            type=NotificationType.PUBLISH_ERROR,
            title="Publish Failed",
            message=f"Failed to publish {content_id}: {error_message}",
            data={
                "content_id": content_id,
                "account_id": account_id,
                "error_message": error_message,
            },
            priority=NotificationPriority.CRITICAL,
        )

    def send_download_complete(
        self,
        content_id: str,
        account_id: str,
        file_path: str,
        duration_seconds: float,
        recipient: Optional[str] = None,
    ) -> Notification:
        """Send a download complete notification.

        Args:
            content_id: Downloaded content identifier
            account_id: Account identifier
            file_path: Local file path
            duration_seconds: Download duration
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"account_{account_id}",
            type=NotificationType.DOWNLOAD_COMPLETE,
            title="Download Complete",
            message=f"Downloaded {content_id} in {duration_seconds:.1f}s",
            data={
                "content_id": content_id,
                "account_id": account_id,
                "file_path": file_path,
                "duration_seconds": duration_seconds,
            },
            priority=NotificationPriority.LOW,
        )

    def send_edit_complete(
        self,
        content_id: str,
        account_id: str,
        output_path: str,
        style: Optional[str] = None,
        recipient: Optional[str] = None,
    ) -> Notification:
        """Send an edit complete notification.

        Args:
            content_id: Edited content identifier
            account_id: Account identifier
            output_path: Path to edited video
            style: Editing style applied
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"account_{account_id}",
            type=NotificationType.EDIT_COMPLETE,
            title="Video Editing Complete",
            message=f"Video editing complete for {content_id}",
            data={
                "content_id": content_id,
                "account_id": account_id,
                "output_path": output_path,
                "style": style,
            },
            priority=NotificationPriority.NORMAL,
        )

    def send_scheduled_post(
        self,
        content_id: str,
        account_id: str,
        scheduled_time: str,
        recipient: Optional[str] = None,
    ) -> Notification:
        """Send a scheduled post reminder.

        Args:
            content_id: Content to be posted
            account_id: Account identifier
            scheduled_time: When it will be posted
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"account_{account_id}",
            type=NotificationType.SCHEDULED_POST,
            title="Content Scheduled",
            message=f"{content_id} scheduled for {scheduled_time}",
            data={
                "content_id": content_id,
                "account_id": account_id,
                "scheduled_time": scheduled_time,
            },
            priority=NotificationPriority.NORMAL,
        )

    # Phase 4+ Extended Notification Methods

    def send_video_editing_started(
        self,
        content_id: str,
        account_id: str,
        video_path: str,
        style: Optional[str] = None,
        recipient: Optional[str] = None,
    ) -> VideoEditingNotification:
        """Send a video editing started notification.

        Args:
            content_id: Content being edited
            account_id: Account identifier
            video_path: Path to source video
            style: Editing style being applied
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"account_{account_id}",
            type=NotificationType.VIDEO_EDITING_STARTED,
            title="Video Editing Started",
            message=f"Editing started for {content_id}",
            data={
                "content_id": content_id,
                "account_id": account_id,
                "video_path": video_path,
                "style": style,
            },
            priority=NotificationPriority.NORMAL,
        )

    def send_video_rending_completed(
        self,
        content_id: str,
        account_id: str,
        output_path: str,
        file_size_mb: Optional[float] = None,
        duration_seconds: Optional[float] = None,
        quality_preset: Optional[str] = None,
        recipient: Optional[str] = None,
    ) -> VideoRendingNotification:
        """Send a video rending completion notification.

        Args:
            content_id: Content that was rendered
            account_id: Account identifier
            output_path: Path to rendered output
            file_size_mb: Output file size in MB
            duration_seconds: Render duration
            quality_preset: Quality setting used
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"account_{account_id}",
            type=NotificationType.VIDEO_RENDING_COMPLETED,
            title="Video Rendering Complete",
            message=f"Rendering complete for {content_id}",
            data={
                "content_id": content_id,
                "account_id": account_id,
                "output_path": output_path,
                "file_size_mb": file_size_mb,
                "duration_seconds": duration_seconds,
                "quality_preset": quality_preset,
            },
            priority=NotificationPriority.NORMAL,
        )

    def send_content_reviewed(
        self,
        content_id: str,
        account_id: str,
        review_status: str,
        violations: Optional[List[str]] = None,
        recipient: Optional[str] = None,
    ) -> ContentReviewNotification:
        """Send a content review notification.

        Args:
            content_id: Content that was reviewed
            account_id: Account identifier
            review_status: Status (approved, rejected, pending)
            violations: List of policy violations found
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        priority = NotificationPriority.CRITICAL if review_status == "rejected" else NotificationPriority.NORMAL
        return self.send(
            recipient=recipient or f"account_{account_id}",
            type=NotificationType.CONTENT_REVIEWED,
            title=f"Content Review: {review_status.title()}",
            message=f"Content {content_id} has been {review_status}",
            data={
                "content_id": content_id,
                "account_id": account_id,
                "review_status": review_status,
                "violations": violations,
            },
            priority=priority,
        )

    def send_compliance_approved(
        self,
        content_id: str,
        account_id: str,
        approval_status: str,
        policy_violations: Optional[List[str]] = None,
        requires_user_action: bool = False,
        recipient: Optional[str] = None,
    ) -> ComplianceApprovalNotification:
        """Send a compliance approval notification.

        Args:
            content_id: Content compliance status
            account_id: Account identifier
            approval_status: Status (approved, rejected, pending_review)
            policy_violations: List of policy violations
            requires_user_action: Whether user action is required
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        priority = NotificationPriority.CRITICAL if approval_status == "rejected" else NotificationPriority.HIGH
        return self.send(
            recipient=recipient or f"account_{account_id}",
            type=NotificationType.COMPLIANCE_APPROVED,
            title=f"Compliance Status: {approval_status.title()}",
            message=f"Compliance check for {content_id}: {approval_status}",
            data={
                "content_id": content_id,
                "account_id": account_id,
                "approval_status": approval_status,
                "policy_violations": policy_violations,
                "requires_user_action": requires_user_action,
            },
            priority=priority,
        )

    def send_comment_received(
        self,
        content_id: str,
        comment_id: str,
        author: str,
        comment_text: str,
        recipient: Optional[str] = None,
    ) -> CommentNotification:
        """Send a comment received notification.

        Args:
            content_id: Content the comment is on
            comment_id: Comment identifier
            author: Comment author username
            comment_text: The comment text
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"content_{content_id}",
            type=NotificationType.COMMENT_RECEIVED,
            title="New Comment Received",
            message=f"New comment from {author} on {content_id}",
            data={
                "content_id": content_id,
                "comment_id": comment_id,
                "author": author,
                "comment_text": comment_text,
                "comment_type": "received",
            },
            priority=NotificationPriority.NORMAL,
        )

    def send_comment_reply_sent(
        self,
        content_id: str,
        comment_id: str,
        author: str,
        reply_text: str,
        recipient: Optional[str] = None,
    ) -> CommentNotification:
        """Send a comment reply sent notification.

        Args:
            content_id: Content the reply is on
            comment_id: Comment identifier
            author: Comment author username
            reply_text: The reply text sent
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"content_{content_id}",
            type=NotificationType.COMMENT_REPLY_SENT,
            title="Comment Replied",
            message=f"Replied to comment from {author}",
            data={
                "content_id": content_id,
                "comment_id": comment_id,
                "author": author,
                "reply_text": reply_text,
                "comment_type": "reply_sent",
            },
            priority=NotificationPriority.LOW,
        )

    def send_comment_flagged(
        self,
        content_id: str,
        comment_id: str,
        author: str,
        reason: str,
        recipient: Optional[str] = None,
    ) -> CommentNotification:
        """Send a comment flagged notification.

        Args:
            content_id: Content the flagged comment is on
            comment_id: Comment identifier
            author: Comment author username
            reason: Why the comment was flagged
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or "moderation_team",
            type=NotificationType.COMMENT_FLAGGED,
            title="Comment Flagged",
            message=f"Comment flagged from {author}: {reason}",
            data={
                "content_id": content_id,
                "comment_id": comment_id,
                "author": author,
                "reason": reason,
                "comment_type": "flagged",
            },
            priority=NotificationPriority.HIGH,
        )

    def send_approval_center(
        self,
        content_id: str,
        account_id: str,
        item_type: str,
        action_required: str,
        approvers: Optional[List[str]] = None,
        deadline: Optional[datetime] = None,
        recipient: Optional[str] = None,
    ) -> ApprovalCenterNotification:
        """Send an approval center notification.

        Args:
            content_id: Content needing approval
            account_id: Account identifier
            item_type: Type of item (comment, post, edit, schedule)
            action_required: Required action (approve, reject, modify)
            approvers: List of approvers
            deadline: Deadline for action
            recipient: Optional recipient override

        Returns:
            Created notification
        """
        return self.send(
            recipient=recipient or f"approver_{account_id}",
            type=NotificationType.APPROVAL_CENTER,
            title=f"Approval Needed: {item_type.title()}",
            message=f"{action_required.title()} required for {content_id}",
            data={
                "content_id": content_id,
                "account_id": account_id,
                "item_type": item_type,
                "action_required": action_required,
                "deadline": deadline.isoformat() if deadline else None,
                "approvers": approvers,
            },
            priority=NotificationPriority.HIGH,
            deduplicated=True,  # Prefer deduplication for approval notifications
        )

    def retry_delivery(self, notification_id: str) -> bool:
        """Retry delivery for a failed notification.

        Args:
            notification_id: Notification to retry

        Returns:
            True if retry was initiated
        """
        if notification_id not in self._deliveries:
            return False

        if self._deliveries[notification_id] == NotificationStatus.FAILED:
            self._delivery_attempts[notification_id] = \
                self._delivery_attempts.get(notification_id, 0) + 1

            if self._delivery_attempts[notification_id] <= self.config.retry_policy.max_attempts:
                self._deliveries[notification_id] = NotificationStatus.PENDING
                self._logger.info(
                    "Retrying notification delivery",
                    notification_id=notification_id,
                    attempt=self._delivery_attempts[notification_id]
                )
                return True

        return False

    def get_pending_notifications(self) -> List[Notification]:
        """Get all pending notifications.

        Returns:
            List of pending notifications
        """
        return [n for n in self._notification_store if n.status == NotificationStatus.PENDING]

    def get_notifications_by_type(self, notification_type: NotificationType) -> List[Notification]:
        """Get all notifications of a specific type.

        Args:
            notification_type: Type of notification to filter by

        Returns:
            List of matching notifications
        """
        return [n for n in self._notification_store if n.type == notification_type]

    def clear_deliveries(self) -> None:
        """Clear all delivery status records."""
        self._deliveries.clear()
        self._delivery_attempts.clear()

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance (useful for testing)."""
        cls._instance = None


