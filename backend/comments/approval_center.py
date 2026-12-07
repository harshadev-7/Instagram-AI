"""Approval center for comment replies.

This module provides the ApprovalCenter class for managing
the human review workflow for comment replies.

Phase 5 enhancements:
- Edit/defer/bulk review operations
- Content hash binding (approval bound to exact account+media+comment+reply)
- Re-approval required on payload change
- Reviewer assignment via getter/setter (PrivateAttr fix)
- Pagination and filtering for GUI dashboard
"""

from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Callable
import logging
import uuid
from dataclasses import dataclass

from .models import (
    Comment, CommentClassification, CommentBucket,
    ReplyDraft, ApprovalRequest, ApprovalStatus, CommentStatus,
    SentimentType, ToxicityLevel
)
from .config import CommentConfig

logger = logging.getLogger(__name__)


@dataclass
class ApprovalCenterStats:
    """Statistics for approval center dashboard."""
    total_pending: int
    pending_by_priority: Dict[str, int]
    pending_by_bucket: Dict[str, int]
    pending_by_account: Dict[str, int]
    pending_by_status: Dict[str, int]
    total_reviewers: int
    overdue_count: int
    avg_response_time_hours: float
    approval_rate: float
    rejected_count: int
    escalated_count: int


class ApprovalCenter:
    """Manages the approval workflow for comment replies.

    This class handles:
    - Creating approval requests with content hash binding
    - Tracking approval status
    - Escalation workflows
    - Deadline management
    - Reviewer assignment with rotation
    - Edit/defer/bulk operations
    - Re-approval on content change
    - Pagination and filtering for GUI
    """

    def __init__(self, config: Optional[CommentConfig] = None):
        """Initialize the approval center.

        Args:
            config: Configuration for approval workflow
        """
        from zoneinfo import ZoneInfo
        self.config = config or CommentConfig()

        # In-memory storage for approval requests
        self._pending_requests: Dict[str, ApprovalRequest] = {}
        self._approved_replies: Dict[str, ReplyDraft] = {}
        self._rejected_requests: Dict[str, ApprovalRequest] = {}
        self._edited_requests: Dict[str, ApprovalRequest] = {}  # Re-approval queue

        # Reviewer management
        self._reviewers: List[str] = []
        self._current_reviewer_idx = 0

        # Timezone for deadline calculations
        self._timezone = ZoneInfo(self.config.timezone)

        # Notification hooks
        self._notification_callbacks: List[Callable] = []

        # Stats tracking
        self._approval_count = 0
        self._rejection_count = 0
        self._escalation_count = 0
        self._response_times: List[float] = []

    def create_request(
        self,
        comment: Comment,
        reply_draft: ReplyDraft,
        priority: str = "normal",
        account_id: str = "default"
    ) -> ApprovalRequest:
        """Create a new approval request for a reply.

        Args:
            comment: Comment being replied to
            reply_draft: Draft reply awaiting approval
            priority: Request priority (low, normal, high, urgent)
            account_id: Instagram account ID for multi-account binding

        Returns:
            Created ApprovalRequest with content hash computed
        """
        request = ApprovalRequest(
            comment_id=comment.id or "",
            media_id=comment.media_id,
            comment_text=comment.text,
            author_username=comment.author_username,
            account_id=account_id,
            reply_draft=reply_draft.reply_text,
            bucket=reply_draft.bucket.value if hasattr(reply_draft.bucket, 'value') else str(reply_draft.bucket),
            ai_confidence=reply_draft.ai_confidence,
            priority=priority
        )

        # Compute and set content hash (binds approval to exact payload)
        request.ensure_content_hash()

        # Set deadline based on config
        if priority == "urgent":
            request.required_by = datetime.now(self._timezone) + timedelta(hours=2)
        elif priority == "high":
            request.required_by = datetime.now(self._timezone) + timedelta(hours=12)
        else:
            request.required_by = datetime.now(self._timezone) + timedelta(
                hours=self.config.approval.approval_deadline_hours
            )

        # Assign reviewer via setter (uses PrivateAttr)
        request.set_reviewer_assignment(self._assign_reviewer())

        # Store request
        self._pending_requests[request.request_id] = request

        logger.info(
            f"Created approval request {request.request_id} for comment {comment.id} "
            f"(hash: {request.content_hash[:16]}...)"
        )

        # Trigger notifications
        self._notify_request_created(request)

        return request

    def _assign_reviewer(self) -> str:
        """Assign a reviewer to a request."""
        if not self._reviewers:
            return self.config.approval.default_reviewer or "admin"

        # Rotate reviewers if enabled
        if self.config.approval.reviewer_rotation:
            self._current_reviewer_idx = (self._current_reviewer_idx + 1) % len(self._reviewers)

        return self._reviewers[self._current_reviewer_idx]

    def approve(
        self,
        request_id: str,
        approver: str,
        notes: str = ""
    ) -> Optional[ReplyDraft]:
        """Approve an approval request.

        Args:
            request_id: ID of the request to approve
            approver: Name of the approver
            notes: Optional notes about the approval

        Returns:
            Approved ReplyDraft if successful, None otherwise
        """
        request = self._pending_requests.get(request_id)
        if not request:
            logger.error(f"Approval request not found: {request_id}")
            return None

        if request.status != ApprovalStatus.PENDING:
            logger.warning(f"Request {request_id} is not pending, status: {request.status}")
            return None

        # Verify content hash hasn't changed (re-approval protection)
        if not request.verify_content_hash():
            logger.warning(
                f"Content hash mismatch for request {request_id} - "
                f"payload changed since creation, requires re-approval"
            )
            # Move to edited queue for re-approval
            request.status = ApprovalStatus.EDITED
            self._edited_requests[request_id] = request
            del self._pending_requests[request_id]
            self._notify_content_changed(request)
            return None

        # Update request status
        request.status = ApprovalStatus.APPROVED
        request.approved_by = approver
        request.approved_at = datetime.now(self._timezone)

        if notes:
            request.review_notes = notes

        # Track response time (normalize naive timestamps to aware for subtraction)
        if request.requested_at:
            requested = request.requested_at
            if requested.tzinfo is None:
                requested = requested.replace(tzinfo=self._timezone)
            elapsed = (request.approved_at - requested).total_seconds() / 3600
            self._response_times.append(elapsed)

        # Create approved reply
        reply_draft = ReplyDraft(
            comment_id=request.comment_id,
            reply_text=request.reply_draft,
            bucket=CommentBucket(request.bucket),
            tone="helpful",
            requires_approval=False,
            ai_confidence=request.ai_confidence,
            reviewed=True,
            reviewed_by=approver,
            reviewed_at=request.approved_at
        )

        # Store approved reply
        self._approved_replies[request.request_id] = reply_draft

        # Remove from pending
        del self._pending_requests[request_id]

        self._approval_count += 1

        logger.info(f"Approved reply for request {request_id} by {approver}")

        self._notify_approval_complete(request, reply_draft)

        return reply_draft

    def reject(
        self,
        request_id: str,
        rejector: str,
        reason: str,
        suggested_alt: Optional[str] = None
    ) -> bool:
        """Reject an approval request.

        Args:
            request_id: ID of the request to reject
            rejector: Name of the rejector
            reason: Rejection reason
            suggested_alt: Optional alternative suggestion

        Returns:
            True if successful
        """
        request = self._pending_requests.get(request_id)
        if not request:
            logger.error(f"Approval request not found: {request_id}")
            return False

        request.status = ApprovalStatus.REJECTED
        request.rejected_by = rejector
        request.rejected_at = datetime.now(self._timezone)
        request.rejection_reason = reason

        if suggested_alt:
            request.review_notes = f"Alternative: {suggested_alt}"

        self._rejection_count += 1

        logger.info(f"Rejected request {request_id}: {reason}")

        # Move to rejected archive
        self._rejected_requests[request_id] = request
        del self._pending_requests[request_id]

        self._notify_rejection(request, reason)

        return True

    def escalate(
        self,
        request_id: str,
        escalator: str,
        reason: str
    ) -> bool:
        """Escalate an approval request.

        Args:
            request_id: ID of the request to escalate
            escalator: Name of the person escalating
            reason: Escalation reason

        Returns:
            True if successful
        """
        request = self._pending_requests.get(request_id)
        if not request:
            return False

        request.status = ApprovalStatus.ESCALATED
        request.review_notes = f"Escalated by {escalator}: {reason}"

        self._escalation_count += 1

        logger.warning(f"Escalated request {request_id}: {reason}")

        self._notify_escalation(request)

        return True

    def defer(
        self,
        request_id: str,
        deferrer: str,
        defer_until: datetime,
        reason: str = ""
    ) -> bool:
        """Defer (snooze) an approval request for later review.

        Args:
            request_id: ID of the request to defer
            deferrer: Name of the person deferring
            defer_until: Datetime to resurface the request
            reason: Optional reason for deferral

        Returns:
            True if successful
        """
        request = self._pending_requests.get(request_id)
        if not request:
            logger.error(f"Approval request not found: {request_id}")
            return False

        request.status = ApprovalStatus.DEFERRED
        request.deferred_until = defer_until
        request.review_notes = f"Deferred by {deferrer}: {reason}"

        logger.info(f"Deferred request {request_id} until {defer_until}")

        self._notify_deferral(request, defer_until)

        return True

    def edit_request(
        self,
        request_id: str,
        editor: str,
        new_reply_text: str,
        notes: str = ""
    ) -> Optional[ApprovalRequest]:
        """Edit a pending approval request's reply text.

        This triggers re-approval since the content hash will change.
        The edited request is moved to the edited queue for re-approval.

        Args:
            request_id: ID of the request to edit
            editor: Name of the person editing
            new_reply_text: New reply text
            notes: Optional edit notes

        Returns:
            Updated ApprovalRequest if successful, None otherwise
        """
        request = self._pending_requests.get(request_id)
        if not request:
            logger.error(f"Approval request not found: {request_id}")
            return None

        if request.status != ApprovalStatus.PENDING:
            logger.warning(f"Request {request_id} is not pending, cannot edit")
            return None

        # Store old content hash for audit
        old_hash = request.content_hash

        # Update reply text
        request.reply_draft = new_reply_text
        request.review_notes = f"Edited by {editor}: {notes}"
        request.updated_at = datetime.now(self._timezone)

        # Recompute content hash (will differ from original)
        request.content_hash = ""  # Clear to force recompute
        request.ensure_content_hash()

        # Move to edited queue (requires re-approval)
        request.status = ApprovalStatus.EDITED
        self._edited_requests[request_id] = request
        del self._pending_requests[request_id]

        logger.info(
            f"Edited request {request_id} by {editor} "
            f"(old hash: {old_hash[:16]}..., new hash: {request.content_hash[:16]}...)"
        )

        self._notify_request_edited(request, old_hash)

        return request

    def bulk_approve(
        self,
        request_ids: List[str],
        approver: str,
        notes: str = ""
    ) -> Dict[str, Any]:
        """Approve multiple requests in bulk.

        Args:
            request_ids: List of request IDs to approve
            approver: Name of the approver
            notes: Optional notes

        Returns:
            Dict with approved_count, failed_count, and failed_ids
        """
        approved_count = 0
        failed_ids = []

        for request_id in request_ids:
            result = self.approve(request_id, approver, notes)
            if result:
                approved_count += 1
            else:
                failed_ids.append(request_id)

        logger.info(f"Bulk approved {approved_count}/{len(request_ids)} requests by {approver}")

        return {
            "approved_count": approved_count,
            "failed_count": len(failed_ids),
            "failed_ids": failed_ids
        }

    def bulk_reject(
        self,
        request_ids: List[str],
        rejector: str,
        reason: str
    ) -> Dict[str, Any]:
        """Reject multiple requests in bulk.

        Args:
            request_ids: List of request IDs to reject
            rejector: Name of the rejector
            reason: Rejection reason

        Returns:
            Dict with rejected_count, failed_count, and failed_ids
        """
        rejected_count = 0
        failed_ids = []

        for request_id in request_ids:
            if self.reject(request_id, rejector, reason):
                rejected_count += 1
            else:
                failed_ids.append(request_id)

        logger.info(f"Bulk rejected {rejected_count}/{len(request_ids)} requests by {rejector}")

        return {
            "rejected_count": rejected_count,
            "failed_count": len(failed_ids),
            "failed_ids": failed_ids
        }

    def bulk_defer(
        self,
        request_ids: List[str],
        deferrer: str,
        defer_until: datetime,
        reason: str = ""
    ) -> Dict[str, Any]:
        """Defer multiple requests in bulk.

        Args:
            request_ids: List of request IDs to defer
            deferrer: Name of the person deferring
            defer_until: Datetime to resurface
            reason: Optional reason

        Returns:
            Dict with deferred_count, failed_count, and failed_ids
        """
        deferred_count = 0
        failed_ids = []

        for request_id in request_ids:
            if self.defer(request_id, deferrer, defer_until, reason):
                deferred_count += 1
            else:
                failed_ids.append(request_id)

        logger.info(f"Bulk deferred {deferred_count}/{len(request_ids)} requests by {deferrer}")

        return {
            "deferred_count": deferred_count,
            "failed_count": len(failed_ids),
            "failed_ids": failed_ids
        }

    def get_pending(
        self,
        filter_by: Optional[str] = None,
        account_id: Optional[str] = None,
        bucket: Optional[CommentBucket] = None,
        priority: Optional[str] = None,
        status: Optional[ApprovalStatus] = None,
        page: int = 1,
        page_size: int = 20
    ) -> Dict[str, Any]:
        """Get pending approval requests with pagination and filtering.

        Args:
            filter_by: Optional text to filter by (comment_text, author_username)
            account_id: Filter by account ID
            bucket: Filter by comment bucket
            priority: Filter by priority
            status: Filter by approval status
            page: Page number (1-indexed)
            page_size: Items per page

        Returns:
            Dict with items list, total count, page info
        """
        pending = list(self._pending_requests.values())

        # Apply filters
        if filter_by:
            filter_lower = filter_by.lower()
            pending = [
                r for r in pending
                if filter_lower in r.comment_text.lower()
                or filter_lower in r.author_username.lower()
            ]

        if account_id:
            pending = [r for r in pending if r.account_id == account_id]

        if bucket:
            bucket_val = bucket.value if hasattr(bucket, 'value') else str(bucket)
            pending = [r for r in pending if r.bucket == bucket_val]

        if priority:
            pending = [r for r in pending if r.priority == priority]

        if status:
            pending = [r for r in pending if r.status == status]

        # Sort by priority and deadline
        priority_order = {'urgent': 0, 'high': 1, 'normal': 2, 'low': 3}
        pending.sort(
            key=lambda r: (
                priority_order.get(r.priority, 2),
                r.required_by or datetime.max
            )
        )

        # Pagination
        total = len(pending)
        start = (page - 1) * page_size
        end = start + page_size
        items = pending[start:end]

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size,
            "has_next": end < total,
            "has_prev": page > 1
        }

    def get_edited_requests(
        self,
        page: int = 1,
        page_size: int = 20
    ) -> Dict[str, Any]:
        """Get requests that were edited and need re-approval.

        Args:
            page: Page number
            page_size: Items per page

        Returns:
            Paginated dict of edited requests
        """
        edited = list(self._edited_requests.values())
        edited.sort(key=lambda r: r.updated_at or datetime.min, reverse=True)

        total = len(edited)
        start = (page - 1) * page_size
        end = start + page_size
        items = edited[start:end]

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size
        }

    def get_by_comment(self, comment_id: str) -> Optional[ApprovalRequest]:
        """Get approval request by comment ID."""
        for request in self._pending_requests.values():
            if request.comment_id == comment_id:
                return request
        for request in self._edited_requests.values():
            if request.comment_id == comment_id:
                return request
        return None

    def get_approved_replies(self) -> Dict[str, ReplyDraft]:
        """Get all approved replies ready to send."""
        return self._approved_replies.copy()

    def mark_sent(self, request_id: str, reply_id: str) -> bool:
        """Mark an approved reply as sent.

        Args:
            request_id: Approval request ID
            reply_id: Reply message ID from Instagram API

        Returns:
            True if successful
        """
        if request_id in self._approved_replies:
            del self._approved_replies[request_id]
            logger.info(f"Marked reply {reply_id} as sent for request {request_id}")
            return True
        return False

    def get_overdue_requests(self) -> List[ApprovalRequest]:
        """Get requests that have exceeded their deadline."""
        now = datetime.now(self._timezone)
        overdue = []

        for request in self._pending_requests.values():
            if request.required_by and request.required_by < now:
                overdue.append(request)

        return overdue

    def check_deadlines(self) -> Dict[str, int]:
        """Check for overdue requests and escalate/auto-reject.

        Returns:
            Dict with escalated_count and auto_rejected_count
        """
        now = datetime.now(self._timezone)
        escalated = 0
        auto_rejected = 0

        overdue = self.get_overdue_requests()

        for request in overdue:
            elapsed = (now - request.required_by).total_seconds() / 3600

            if elapsed < 24:  # Escalate if overdue less than 24h
                self.escalate(
                    request.request_id,
                    "system",
                    f"Request overdue by {elapsed:.1f} hours"
                )
                escalated += 1
            else:
                # Auto-reject after 48 hours (configurable)
                self.reject(
                    request.request_id,
                    "system",
                    f"Auto-rejected due to timeout ({elapsed:.1f} hours overdue)"
                )
                auto_rejected += 1

        logger.info(f"Deadline check: escalated={escalated}, auto_rejected={auto_rejected}")

        return {"escalated": escalated, "auto_rejected": auto_rejected}

    def resurface_deferred(self) -> List[ApprovalRequest]:
        """Resurface deferred requests whose defer time has passed.

        Returns:
            List of requests moved back to pending
        """
        now = datetime.now(self._timezone)
        resurfaced = []

        # Find deferred requests that should be resurfaced
        to_resurface = [
            r for r in self._pending_requests.values()
            if r.status == ApprovalStatus.DEFERRED
            and r.deferred_until
            and r.deferred_until <= now
        ]

        for request in to_resurface:
            request.status = ApprovalStatus.PENDING
            request.deferred_until = None
            resurfaced.append(request)
            logger.info(f"Resurfaced deferred request {request.request_id}")

        return resurfaced

    def set_reviewers(self, reviewers: List[str]) -> None:
        """Set the list of available reviewers."""
        self._reviewers = reviewers
        logger.info(f"Set {len(reviewers)} reviewers")

    def add_reviewer(self, reviewer: str) -> None:
        """Add a reviewer to the pool."""
        if reviewer not in self._reviewers:
            self._reviewers.append(reviewer)

    def remove_reviewer(self, reviewer: str) -> None:
        """Remove a reviewer from the pool."""
        if reviewer in self._reviewers:
            self._reviewers.remove(reviewer)

    def get_reviewer_for_request(self, request_id: str) -> Optional[str]:
        """Get the assigned reviewer for a request.

        Uses the getter method on ApprovalRequest (PrivateAttr fix).
        """
        request = self._pending_requests.get(request_id)
        if not request:
            request = self._edited_requests.get(request_id)
        if request:
            return request.get_reviewer_assignment()
        return None

    # Notification system
    def add_notification_callback(self, callback: Callable) -> None:
        """Add a callback for approval notifications."""
        self._notification_callbacks.append(callback)

    def _notify_request_created(self, request: ApprovalRequest) -> None:
        """Notify about a new approval request."""
        for callback in self._notification_callbacks:
            try:
                callback("request_created", request)
            except Exception as e:
                logger.error(f"Error in notification callback: {e}")

    def _notify_approval_complete(self, request: ApprovalRequest, reply: ReplyDraft) -> None:
        """Notify about approval completion."""
        for callback in self._notification_callbacks:
            try:
                callback("approval_complete", request, reply)
            except Exception as e:
                logger.error(f"Error in notification callback: {e}")

    def _notify_rejection(self, request: ApprovalRequest, reason: str) -> None:
        """Notify about rejection."""
        for callback in self._notification_callbacks:
            try:
                callback("request_rejected", request, reason)
            except Exception as e:
                logger.error(f"Error in notification callback: {e}")

    def _notify_escalation(self, request: ApprovalRequest) -> None:
        """Notify about escalation."""
        for callback in self._notification_callbacks:
            try:
                callback("request_escalated", request)
            except Exception as e:
                logger.error(f"Error in notification callback: {e}")

    def _notify_deferral(self, request: ApprovalRequest, defer_until: datetime) -> None:
        """Notify about deferral."""
        for callback in self._notification_callbacks:
            try:
                callback("request_deferred", request, defer_until)
            except Exception as e:
                logger.error(f"Error in notification callback: {e}")

    def _notify_request_edited(self, request: ApprovalRequest, old_hash: str) -> None:
        """Notify about request edit (triggers re-approval)."""
        for callback in self._notification_callbacks:
            try:
                callback("request_edited", request, old_hash)
            except Exception as e:
                logger.error(f"Error in notification callback: {e}")

    def _notify_content_changed(self, request: ApprovalRequest) -> None:
        """Notify that content hash changed, needs re-approval."""
        for callback in self._notification_callbacks:
            try:
                callback("content_changed_reapproval_needed", request)
            except Exception as e:
                logger.error(f"Error in notification callback: {e}")

    def get_stats(self) -> ApprovalCenterStats:
        """Get comprehensive approval center statistics for dashboard."""
        pending = list(self._pending_requests.values())
        all_requests = pending + list(self._edited_requests.values()) + list(self._rejected_requests.values())

        stats = ApprovalCenterStats(
            total_pending=len(pending),
            pending_by_priority={},
            pending_by_bucket={},
            pending_by_account={},
            pending_by_status={},
            total_reviewers=len(self._reviewers),
            overdue_count=len(self.get_overdue_requests()),
            avg_response_time_hours=(
                sum(self._response_times) / len(self._response_times)
                if self._response_times else 0.0
            ),
            approval_rate=(
                self._approval_count / (self._approval_count + self._rejection_count)
                if (self._approval_count + self._rejection_count) > 0 else 0.0
            ),
            rejected_count=self._rejection_count,
            escalated_count=self._escalation_count
        )

        for request in pending:
            stats.pending_by_priority[request.priority] = \
                stats.pending_by_priority.get(request.priority, 0) + 1
            stats.pending_by_bucket[request.bucket] = \
                stats.pending_by_bucket.get(request.bucket, 0) + 1
            stats.pending_by_account[request.account_id] = \
                stats.pending_by_account.get(request.account_id, 0) + 1
            stats.pending_by_status[request.status.value] = \
                stats.pending_by_status.get(request.status.value, 0) + 1

        for request in self._edited_requests.values():
            stats.pending_by_status[request.status.value] = \
                stats.pending_by_status.get(request.status.value, 0) + 1

        for request in self._rejected_requests.values():
            stats.pending_by_status[request.status.value] = \
                stats.pending_by_status.get(request.status.value, 0) + 1

        return stats

    def clear(self) -> None:
        """Clear all requests (for testing)."""
        self._pending_requests.clear()
        self._approved_replies.clear()
        self._rejected_requests.clear()
        self._edited_requests.clear()
        self._current_reviewer_idx = 0
        self._approval_count = 0
        self._rejection_count = 0
        self._escalation_count = 0
        self._response_times.clear()