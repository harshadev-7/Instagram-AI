"""Main comment service orchestrating comment workflow.

This module provides the CommentService class that orchestrates
the complete comment processing pipeline.

Phase 5: Wires NotificationService for all required notification types:
- send_comment_received (on ingestion)
- send_comment_reply_sent (on reply sent)
- send_comment_flagged (on toxicity/spam flag)
- send_approval_center (on approval request)
"""

from datetime import datetime
from typing import Optional, Dict, List, Any, Callable
import logging
import uuid
import asyncio
from concurrent.futures import ThreadPoolExecutor

from .models import (
    Comment, CommentClassification, CommentBucket,
    ReplyDraft, ApprovalRequest, ApprovalStatus, CommentStatus,
    CommentProcessingResult, CommentBatch, CommentFilter,
    SentimentType, ToxicityLevel, SpamType, TopicType, ReplyStrategy,
    CommentReply
)
from .config import CommentConfig
from .ingestion import CommentIngestion
from .classifier import CommentClassifier
from .replier import CommentReplier
from .approval_center import ApprovalCenter
from .storage import CommentStorage

# Import NotificationService for wiring
try:
    from backend.notifications.notification_service import NotificationService
    from backend.notifications.models import (
        NotificationType, NotificationPriority
    )
    NOTIFICATIONS_AVAILABLE = True
except ImportError:
    NOTIFICATIONS_AVAILABLE = False

logger = logging.getLogger(__name__)


class CommentService:
    """Main service orchestrating the comment processing pipeline.

    This service coordinates:
    - Comment ingestion from Instagram
    - AI classification using bucket rules
    - Reply generation with human-like responses
    - Approval workflow management
    - Persistent storage
    """

    _instance: Optional['CommentService'] = None

    def __init__(self, config: Optional[CommentConfig] = None):
        """Initialize the comment service.

        Args:
            config: Configuration for the service
        """
        from zoneinfo import ZoneInfo
        self.config = config or CommentConfig()

        # Timezone
        self._timezone = ZoneInfo(self.config.timezone)

        # Initialize components
        self.ingestion = CommentIngestion(self.config)
        self.classifier = CommentClassifier(self.config)
        self.replier = CommentReplier(self.config)
        self.approval_center = ApprovalCenter(self.config)
        self.storage = CommentStorage(self.config)

        # Initialize NotificationService if available
        self._notification_service: Optional[NotificationService] = None
        if NOTIFICATIONS_AVAILABLE:
            try:
                self._notification_service = NotificationService.get_instance()
                logger.debug("NotificationService wired into CommentService")
            except Exception as e:
                logger.warning(f"Could not initialize NotificationService: {e}")

        # Track keywords to set as property (defined before first use)
        self._track_keywords: Optional[List[str]] = None

        # Set keywords for classification
        if self._track_keywords is not None:
            self.classifier.set_keywords(self._track_keywords)

        # Thread pool for async operations
        self._executor = ThreadPoolExecutor(max_workers=4)

        # Notification hooks
        self._on_reply_approved: List[Callable[[ReplyDraft], None]] = []
        self._on_approval_required: List[Callable[[ApprovalRequest], None]] = []

        # Batch processing state
        self._current_batch: Optional[CommentBatch] = None

    @classmethod
    def get_instance(cls, config: Optional[CommentConfig] = None) -> 'CommentService':
        """Get singleton instance of the service."""
        if cls._instance is None:
            cls._instance = cls(config)
        return cls._instance

    def set_track_keywords(self, keywords: List[str]) -> None:
        """Set keywords to track for keyword bucket classification."""
        self._track_keywords = keywords
        self.classifier.set_keywords(keywords)

    def process_comments(
        self,
        media_ids: List[str],
        filter: Optional[CommentFilter] = None
    ) -> CommentProcessingResult:
        """Process comments for multiple media posts.

        Args:
            media_ids: List of Instagram media IDs to process
            filter: Optional filter for which comments to process

        Returns:
            CommentProcessingResult with processing summary
        """
        start_time = datetime.now()

        # Ingest new comments
        all_comments = self.ingestion.ingest_all_new_comments(media_ids)

        # Flatten comments
        comments = []
        for media_comments in all_comments.values():
            comments.extend(media_comments)

        if not comments:
            return CommentProcessingResult(
                total_processed=0,
                bucket_counts={b: 0 for b in CommentBucket},
                processing_time_seconds=0,
                processed_at=datetime.now()
            )

        # Apply filter if provided
        if filter:
            comments = [c for c in comments if filter.should_include_comment(c)]

        # Classify comments
        result = self.classifier.classify_batch(comments)

        # Send comment_received notifications for all ingested comments
        for comment in comments:
            self._send_comment_received_notification(comment, getattr(comment, 'account_id', 'default'))

        # Generate reply drafts
        reply_drafts = []
        for comment in comments:
            if comment.bucket and self.config.buckets.support_reply_enabled:
                try:
                    classification = CommentClassification(
                        comment_id=comment.id or "",
                        bucket=comment.bucket,
                        confidence=comment.classification_confidence or 0.0
                    )
                    reply = self.replier.generate_reply(comment, classification)

                    if reply:
                        reply_drafts.append(reply)

                        # Check for flagged content (toxicity/spam) and send notifications
                        if (comment.classification and
                            (comment.classification.toxicity in [ToxicityLevel.HIGH, ToxicityLevel.CRITICAL] or
                             comment.classification.spam_type in [SpamType.SCAM, SpamType.PROMOTIONAL, SpamType.BAIT])):
                            reason_parts = []
                            if comment.classification.toxicity in [ToxicityLevel.HIGH, ToxicityLevel.CRITICAL]:
                                reason_parts.append(f"Toxicity: {comment.classification.toxicity.value}")
                            if comment.classification.spam_type in [SpamType.SCAM, SpamType.PROMOTIONAL, SpamType.BAIT]:
                                reason_parts.append(f"Spam: {comment.classification.spam_type.value}")
                            self._send_comment_flagged_notification(comment, "; ".join(reason_parts), getattr(comment, 'account_id', 'default'))

                        # Create approval request if needed
                        if reply.requires_approval:
                            request = self.approval_center.create_request(
                                comment, reply,
                                priority="normal" if comment.like_count < 5 else "high"
                            )
                            result.approvals_requested += 1
                            self._notify_approval_required(request)
                        else:
                            # Auto-approve without request
                            result.replies_drafted.append(reply)

                        # Save to storage
                        self.storage.save(comment)
                        self.storage.save_classification(classification)
                        self.storage.save_reply_draft(reply)

                except Exception as e:
                    logger.error(f"Error processing comment {comment.id}: {e}")

        result.replies_drafted = reply_drafts
        result.processing_time_seconds = (datetime.now() - start_time).total_seconds()
        result.processed_at = datetime.now()

        return result

    def get_pending_approvals(self) -> List[ApprovalRequest]:
        """Get all pending approval requests."""
        return self.approval_center.get_pending()["items"]

    def approve_reply(
        self,
        request_id: str,
        approver: str,
        notes: str = ""
    ) -> Optional[ReplyDraft]:
        """Approve a reply request."""
        reply = self.approval_center.approve(request_id, approver, notes)

        if reply:
            # Notify listeners
            for callback in self._on_reply_approved:
                try:
                    callback(reply)
                except Exception as e:
                    logger.error(f"Error in approval callback: {e}")

            # Send notification
            comment = self.storage.get(reply.comment_id)
            if comment:
                self._send_approval_center_notification(
                    self.approval_center.get_request(request_id), getattr(comment, 'account_id', 'default')
                )

        return reply

    def reject_reply(
        self,
        request_id: str,
        rejector: str,
        reason: str,
        suggested_alt: Optional[str] = None
    ) -> None:
        """Reject a reply request."""
        self.approval_center.reject(request_id, rejector, reason, suggested_alt)

    def send_approved_replies(self) -> Dict[str, int]:
        """Send all approved replies (live Graph API if LiveGraphAPIClient active, else mock)."""
        approved = self.approval_center.get_approved_replies()
        sent_count = 0
        failed_count = 0

        from .ingestion import LiveGraphAPIClient
        is_live = isinstance(self.ingestion._graph_client, LiveGraphAPIClient)

        for request_id, reply in approved.items():
            comment = self.storage.get(reply.comment_id)
            account_id = getattr(comment, 'account_id', 'default') if comment else 'default'

            if is_live:
                try:
                    graph_reply_id = self.ingestion._graph_client.reply_to_comment(
                        comment_id=reply.comment_id,
                        message=reply.reply_text,
                        account_id=account_id,
                    )
                except Exception as e:
                    logger.error(f"Live reply failed for comment {reply.comment_id}: {e}")
                    failed_count += 1
                    continue
            else:
                graph_reply_id = f"reply_{uuid.uuid4()}"

            if self.approval_center.mark_sent(request_id, graph_reply_id):
                sent_count += 1
                logger.info(f"Sent reply for comment {reply.comment_id}")
                if comment:
                    self._send_comment_reply_sent_notification(
                        comment, reply.reply_text, account_id
                    )

        return {"sent": sent_count, "failed": failed_count}

    def get_comment_stats(
        self,
        media_id: Optional[str] = None,
        bucket: Optional[CommentBucket] = None
    ) -> Dict[str, Any]:
        """Get statistics about comments."""
        stats = self.storage.get_statistics()

        if media_id:
            # Filter by media
            media_comments = self.storage.get_by_status(CommentStatus.INGESTED)
            media_comments = [c for c in media_comments if c.media_id == media_id]
            stats['media_specific'] = {
                'total': len(media_comments),
            }

        if bucket:
            bucket_comments = self.storage.get_by_type(bucket)
            stats['bucket_specific'] = {
                bucket.value: len(bucket_comments),
            }

        return stats

    def add_approval_listener(self, callback: Callable[[ApprovalRequest], None]) -> None:
        """Add callback for approval requests."""
        self._on_approval_required.append(callback)

    def add_reply_listener(self, callback: Callable[[ReplyDraft], None]) -> None:
        """Add callback for sent replies."""
        self._on_reply_approved.append(callback)

    def _notify_approval_required(self, request: ApprovalRequest) -> None:
        """Notify listeners of approval requirement."""
        for callback in self._on_approval_required:
            try:
                callback(request)
            except Exception as e:
                logger.error(f"Error in approval notification: {e}")

        # Send notification via NotificationService
        self._send_approval_center_notification(request)

    def _send_comment_received_notification(
        self,
        comment: Comment,
        account_id: str = "default"
    ) -> None:
        """Send notification for a received comment.

        Args:
            comment: The received comment
            account_id: Account identifier
        """
        if not NOTIFICATIONS_AVAILABLE or not self._notification_service:
            return

        try:
            self._notification_service.send_comment_received(
                content_id=comment.media_id,
                comment_id=comment.id or comment.raw_data.get('graph_comment_id', '') if comment.raw_data else '',
                author=comment.author_username,
                comment_text=comment.text,
                recipient=f"account_{account_id}"
            )
            logger.debug(f"Sent comment received notification for {comment.id}")
        except Exception as e:
            logger.warning(f"Failed to send comment received notification: {e}")

    def _send_comment_reply_sent_notification(
        self,
        comment: Comment,
        reply_text: str,
        account_id: str = "default"
    ) -> None:
        """Send notification for a sent reply.

        Args:
            comment: The comment that was replied to
            reply_text: The reply text sent
            account_id: Account identifier
        """
        if not NOTIFICATIONS_AVAILABLE or not self._notification_service:
            return

        try:
            self._notification_service.send_comment_reply_sent(
                content_id=comment.media_id,
                comment_id=comment.id or '',
                author=comment.author_username,
                reply_text=reply_text,
                recipient=f"account_{account_id}"
            )
            logger.debug(f"Sent comment reply sent notification for {comment.id}")
        except Exception as e:
            logger.warning(f"Failed to send comment reply sent notification: {e}")

    def _send_comment_flagged_notification(
        self,
        comment: Comment,
        reason: str,
        account_id: str = "default"
    ) -> None:
        """Send notification for a flagged comment.

        Args:
            comment: The flagged comment
            reason: Why the comment was flagged
            account_id: Account identifier
        """
        if not NOTIFICATIONS_AVAILABLE or not self._notification_service:
            return

        try:
            self._notification_service.send_comment_flagged(
                content_id=comment.media_id,
                comment_id=comment.id or '',
                author=comment.author_username,
                reason=reason,
                recipient="moderation_team"
            )
            logger.debug(f"Sent comment flagged notification for {comment.id}: {reason}")
        except Exception as e:
            logger.warning(f"Failed to send comment flagged notification: {e}")

    def _send_approval_center_notification(
        self,
        request: ApprovalRequest,
        account_id: str = "default"
    ) -> None:
        """Send notification for approval center request.

        Args:
            request: The approval request
            account_id: Account identifier
        """
        if not NOTIFICATIONS_AVAILABLE or not self._notification_service:
            return

        try:
            self._notification_service.send_approval_center(
                content_id=request.media_id,
                account_id=request.account_id,
                item_type="comment_reply",
                action_required="approve",
                approvers=[request.get_reviewer_assignment()] if request.get_reviewer_assignment() else None,
                deadline=request.required_by,
                recipient=f"approver_{request.account_id}"
            )
            logger.debug(f"Sent approval center notification for {request.request_id}")
        except Exception as e:
            logger.warning(f"Failed to send approval center notification: {e}")

    def process_batch(
        self,
        batch: CommentBatch,
        filter: Optional[CommentFilter] = None
    ) -> CommentProcessingResult:
        """Process a batch of comments.

        Args:
            batch: CommentBatch to process
            filter: Optional filter

        Returns:
            Processing result
        """
        batch.status = "processing"
        batch.started_at = datetime.now()
        self._current_batch = batch

        try:
            result = self.process_comments(
                [batch.media_id],
                filter=filter or CommentFilter()
            )

            batch.processing_result = result
            batch.status = "completed"
            batch.completed_at = datetime.now()

            logger.info(f"Completed batch {batch.batch_id}: {result.total_processed} comments")

            return result

        except Exception as e:
            batch.status = "failed"
            batch.error_message = str(e)
            batch.completed_at = datetime.now()

            logger.error(f"Batch {batch.batch_id} failed: {e}")

            raise

    def create_batch(
        self,
        media_id: str,
        comments: List[Comment]
    ) -> CommentBatch:
        """Create a new comment batch for processing."""
        batch = CommentBatch(
            media_id=media_id,
            comments=comments
        )

        self.storage.save_comment_batch(batch)
        return batch

    def get_service_stats(self) -> Dict[str, Any]:
        """Get comprehensive service statistics."""
        return {
            "config": {
                "auto_process": self.config.auto_process_new,
                "timezone": self.config.timezone,
                "process_interval": self.config.process_interval_minutes,
            },
            "components": {
                "ingestion": self.ingestion.get_stats(),
                "classifier": self.classifier.get_stats(),
                "replier": self.replier.get_stats(),
                "approval_center": self.approval_center.get_stats(),
                "storage": self.storage.get_statistics(),
            },
            "pending_approvals": self.approval_center.get_pending()["total"],
            "current_batch": self._current_batch.batch_id if self._current_batch else None,
        }

    def shutdown(self) -> None:
        """Shutdown the service and cleanup resources."""
        logger.info("Shutting down CommentService")

        # Close storage connection
        self.storage.close()

        # Shutdown executor
        self._executor.shutdown(wait=False)

        # Clear callbacks
        self._on_reply_approved.clear()
        self._on_approval_required.clear()