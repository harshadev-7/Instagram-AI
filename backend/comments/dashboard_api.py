"""Read-only API for the GUI dashboard.

This module provides the DashboardAPI class that exposes read-only
endpoints for the comment management dashboard GUI.

All methods return data suitable for direct JSON serialization.
"""

from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any
import logging
from dataclasses import asdict

from .storage import CommentStorage, PaginatedResult
from .service import CommentService
from .approval_center import ApprovalCenter, ApprovalCenterStats
from .models import (
    Comment, CommentClassification, CommentBucket,
    ReplyDraft, ApprovalRequest, ApprovalStatus, CommentStatus,
    CommentFilter, SentimentType, ToxicityLevel, SpamType, TopicType, ReplyStrategy
)
from .config import CommentConfig

logger = logging.getLogger(__name__)


class DashboardAPI:
    """Read-only API for the comment management dashboard.

    This class provides methods to fetch data for the GUI dashboard
    without exposing write operations.
    """

    def __init__(
        self,
        storage: Optional[CommentStorage] = None,
        service: Optional[CommentService] = None,
        approval_center: Optional[ApprovalCenter] = None,
        config: Optional[CommentConfig] = None
    ):
        """Initialize the dashboard API.

        Args:
            storage: CommentStorage instance (creates default if None)
            service: CommentService instance (creates default if None)
            approval_center: ApprovalCenter instance (creates default if None)
            config: CommentConfig instance
        """
        self.config = config or CommentConfig()
        self.storage = storage or CommentStorage(self.config)
        self.service = service or CommentService(self.config)
        self.approval_center = approval_center or ApprovalCenter(self.config)

    # =========================================================================
    # Comment Endpoints
    # =========================================================================

    def get_comments(
        self,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        include_users: Optional[List[str]] = None,
        exclude_users: Optional[List[str]] = None,
        buckets: Optional[List[CommentBucket]] = None,
        min_likes: int = 0,
        only_unreplied: bool = False,
        account_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "timestamp",
        sort_order: str = "DESC"
    ) -> Dict[str, Any]:
        """Get comments with pagination and filtering for dashboard.

        Args:
            since: Filter comments after this date
            until: Filter comments before this date
            include_users: Only include comments from these users
            exclude_users: Exclude comments from these users
            buckets: Only include comments in these buckets
            min_likes: Minimum like count
            only_unreplied: Only show comments without replies
            account_id: Filter by account
            page: Page number (1-indexed)
            page_size: Items per page
            sort_by: Sort column
            sort_order: ASC or DESC

        Returns:
            Dict with items (comments as dicts), total, page, page_size, total_pages, has_next, has_prev
        """
        filter_obj = CommentFilter(
            since=since,
            until=until,
            include_users=include_users,
            exclude_users=exclude_users,
            buckets_to_process=buckets,
            min_likes=min_likes,
            only_unreplied=only_unreplied
        )

        result: PaginatedResult = self.storage.get_comments_paginated(
            filter_obj=filter_obj,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_order=sort_order,
            account_id=account_id
        )

        return {
            "items": [self._comment_to_dict(c) for c in result.items],
            "total": result.total,
            "page": result.page,
            "page_size": result.page_size,
            "total_pages": result.total_pages,
            "has_next": result.has_next,
            "has_prev": result.has_prev
        }

    def get_comment(self, comment_id: str) -> Optional[Dict[str, Any]]:
        """Get a single comment by ID with full details."""
        comment = self.storage.get(comment_id)
        if not comment:
            return None

        result = self._comment_to_dict(comment)

        # Add classification if available
        classification = self.storage.get_classification(comment_id)
        if classification:
            result["classification"] = self._classification_to_dict(classification)

        # Add reply draft if available
        from .storage import CommentStorage
        conn = self.storage._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM reply_drafts WHERE comment_id = ?", (comment_id,))
        row = cursor.fetchone()
        if row:
            result["reply_draft"] = self._reply_draft_to_dict(dict(row))

        return result

    def get_comment_classification(self, comment_id: str) -> Optional[Dict[str, Any]]:
        """Get classification details for a comment."""
        classification = self.storage.get_classification(comment_id)
        if not classification:
            return None
        return self._classification_to_dict(classification)

    # =========================================================================
    # Approval Endpoints
    # =========================================================================

    def get_approvals(
        self,
        status: Optional[ApprovalStatus] = None,
        account_id: Optional[str] = None,
        bucket: Optional[str] = None,
        priority: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "requested_at",
        sort_order: str = "DESC"
    ) -> Dict[str, Any]:
        """Get approval requests with pagination and filtering."""
        result: PaginatedResult = self.storage.get_approval_requests_paginated(
            status=status,
            account_id=account_id,
            bucket=bucket,
            priority=priority,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_order=sort_order
        )

        return {
            "items": [self._approval_request_to_dict(r) for r in result.items],
            "total": result.total,
            "page": result.page,
            "page_size": result.page_size,
            "total_pages": result.total_pages,
            "has_next": result.has_next,
            "has_prev": result.has_prev
        }

    def get_approval(self, request_id: str) -> Optional[Dict[str, Any]]:
        """Get a single approval request by ID."""
        request = self.storage.get_approval_request(request_id)
        if not request:
            return None
        return self._approval_request_to_dict(request)

    def get_edited_requests(
        self,
        page: int = 1,
        page_size: int = 20
    ) -> Dict[str, Any]:
        """Get requests that were edited and need re-approval."""
        result = self.approval_center.get_edited_requests(page=page, page_size=page_size)

        return {
            "items": [self._approval_request_to_dict(r) for r in result["items"]],
            "total": result["total"],
            "page": result["page"],
            "page_size": result["page_size"],
            "total_pages": result["total_pages"]
        }

    def get_overdue_approvals(self) -> List[Dict[str, Any]]:
        """Get all overdue approval requests."""
        overdue = self.approval_center.get_overdue_requests()
        return [self._approval_request_to_dict(r) for r in overdue]

    # =========================================================================
    # Reply Endpoints
    # =========================================================================

    def get_replies(
        self,
        status: Optional[str] = None,
        account_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "created_at",
        sort_order: str = "DESC"
    ) -> Dict[str, Any]:
        """Get comment replies with pagination."""
        result: PaginatedResult = self.storage.get_replies_paginated(
            status=status,
            account_id=account_id,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_order=sort_order
        )

        return {
            "items": [self._reply_to_dict(r) for r in result.items],
            "total": result.total,
            "page": result.page,
            "page_size": result.page_size,
            "total_pages": result.total_pages,
            "has_next": result.has_next,
            "has_prev": result.has_prev
        }

    def get_reply(self, reply_id: str) -> Optional[Dict[str, Any]]:
        """Get a single comment reply by ID."""
        from .storage import CommentStorage
        conn = self.storage._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM comment_replies WHERE id = ?", (reply_id,))
        row = cursor.fetchone()
        if not row:
            return None
        return self._reply_to_dict(dict(row))

    def get_approved_replies_ready_to_send(self) -> List[Dict[str, Any]]:
        """Get all approved replies that are ready to send."""
        approved = self.approval_center.get_approved_replies()
        result = []
        for request_id, reply in approved.items():
            item = self._reply_draft_to_dict_object(reply)
            item["approval_request_id"] = request_id
            result.append(item)
        return result

    # =========================================================================
    # Statistics Endpoints
    # =========================================================================

    def get_stats(self) -> Dict[str, Any]:
        """Get comprehensive statistics for dashboard overview."""
        storage_stats = self.storage.get_statistics()
        service_stats = self.service.get_service_stats()
        approval_stats = self.approval_center.get_stats()

        # Convert ApprovalCenterStats to dict
        approval_dict = {
            "total_pending": approval_stats.total_pending,
            "pending_by_priority": approval_stats.pending_by_priority,
            "pending_by_bucket": approval_stats.pending_by_bucket,
            "pending_by_account": approval_stats.pending_by_account,
            "pending_by_status": approval_stats.pending_by_status,
            "total_reviewers": approval_stats.total_reviewers,
            "overdue_count": approval_stats.overdue_count,
            "avg_response_time_hours": approval_stats.avg_response_time_hours,
            "approval_rate": approval_stats.approval_rate,
            "rejected_count": approval_stats.rejected_count,
            "escalated_count": approval_stats.escalated_count
        }

        return {
            "storage": storage_stats,
            "service": service_stats,
            "approval_center": approval_dict,
            "timestamp": datetime.now().isoformat()
        }

    def get_account_stats(self) -> Dict[str, Any]:
        """Get per-account statistics for multi-account dashboard."""
        conn = self.storage._get_connection()
        cursor = conn.cursor()

        # Get all accounts
        cursor.execute("SELECT DISTINCT account_id FROM comments")
        accounts = [row[0] for row in cursor.fetchall()]

        account_stats = {}
        for account_id in accounts:
            # Comments by status for this account
            cursor.execute("""
                SELECT status, COUNT(*) as count
                FROM comments WHERE account_id = ?
                GROUP BY status
            """, (account_id,))
            by_status = {row[0]: row[1] for row in cursor.fetchall()}

            # Comments by bucket
            cursor.execute("""
                SELECT bucket, COUNT(*) as count
                FROM comments WHERE account_id = ? AND bucket IS NOT NULL
                GROUP BY bucket
            """, (account_id,))
            by_bucket = {row[0]: row[1] for row in cursor.fetchall()}

            # Pending approvals
            cursor.execute("""
                SELECT COUNT(*) as count
                FROM approval_requests WHERE account_id = ? AND status = 'pending'
            """, (account_id,))
            pending_approvals = cursor.fetchone()[0]

            # Sent replies
            cursor.execute("""
                SELECT COUNT(*) as count
                FROM comment_replies WHERE account_id = ? AND status = 'sent'
            """, (account_id,))
            sent_replies = cursor.fetchone()[0]

            account_stats[account_id] = {
                "comments_by_status": by_status,
                "comments_by_bucket": by_bucket,
                "pending_approvals": pending_approvals,
                "sent_replies": sent_replies
            }

        return {
            "accounts": account_stats,
            "total_accounts": len(accounts)
        }

    def get_sentiment_stats(
        self,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        account_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Get sentiment distribution statistics."""
        conn = self.storage._get_connection()
        cursor = conn.cursor()

        where_conditions = []
        params = []

        if account_id:
            where_conditions.append("c.account_id = ?")
            params.append(account_id)
        if since:
            where_conditions.append("c.timestamp >= ?")
            params.append(since.isoformat())
        if until:
            where_conditions.append("c.timestamp <= ?")
            params.append(until.isoformat())

        where_clause = "WHERE " + " AND ".join(where_conditions) if where_conditions else ""

        cursor.execute(f"""
            SELECT cc.sentiment, COUNT(*) as count
            FROM comment_classifications cc
            JOIN comments c ON cc.comment_id = c.id
            {where_clause}
            AND cc.sentiment IS NOT NULL
            GROUP BY cc.sentiment
        """, params)

        by_sentiment = {row[0]: row[1] for row in cursor.fetchall()}

        cursor.execute(f"""
            SELECT cc.toxicity, COUNT(*) as count
            FROM comment_classifications cc
            JOIN comments c ON cc.comment_id = c.id
            {where_clause}
            AND cc.toxicity IS NOT NULL
            GROUP BY cc.toxicity
        """, params)

        by_toxicity = {row[0]: row[1] for row in cursor.fetchall()}

        cursor.execute(f"""
            SELECT cc.spam_type, COUNT(*) as count
            FROM comment_classifications cc
            JOIN comments c ON cc.comment_id = c.id
            {where_clause}
            AND cc.spam_type IS NOT NULL
            GROUP BY cc.spam_type
        """, params)

        by_spam = {row[0]: row[1] for row in cursor.fetchall()}

        cursor.execute(f"""
            SELECT cc.topic, COUNT(*) as count
            FROM comment_classifications cc
            JOIN comments c ON cc.comment_id = c.id
            {where_clause}
            AND cc.topic IS NOT NULL
            GROUP BY cc.topic
        """, params)

        by_topic = {row[0]: row[1] for row in cursor.fetchall()}

        cursor.execute(f"""
            SELECT cc.reply_strategy, COUNT(*) as count
            FROM comment_classifications cc
            JOIN comments c ON cc.comment_id = c.id
            {where_clause}
            AND cc.reply_strategy IS NOT NULL
            GROUP BY cc.reply_strategy
        """, params)

        by_strategy = {row[0]: row[1] for row in cursor.fetchall()}

        return {
            "by_sentiment": by_sentiment,
            "by_toxicity": by_toxicity,
            "by_spam_type": by_spam,
            "by_topic": by_topic,
            "by_reply_strategy": by_strategy
        }

    def get_time_series_stats(
        self,
        days: int = 7,
        account_id: Optional[str] = None,
        bucket: Optional[CommentBucket] = None
    ) -> Dict[str, Any]:
        """Get time series statistics for charts."""
        conn = self.storage._get_connection()
        cursor = conn.cursor()

        since = datetime.now() - timedelta(days=days)

        where_conditions = ["timestamp >= ?"]
        params = [since.isoformat()]

        if account_id:
            where_conditions.append("account_id = ?")
            params.append(account_id)
        if bucket:
            where_conditions.append("bucket = ?")
            params.append(bucket.value if hasattr(bucket, 'value') else bucket)

        where_clause = "WHERE " + " AND ".join(where_conditions)

        # Comments per day
        cursor.execute(f"""
            SELECT date(timestamp) as day, COUNT(*) as count
            FROM comments
            {where_clause}
            GROUP BY date(timestamp)
            ORDER BY day
        """, params)

        comments_per_day = {row[0]: row[1] for row in cursor.fetchall()}

        # Approvals per day
        cursor.execute(f"""
            SELECT date(requested_at) as day, COUNT(*) as count
            FROM approval_requests
            {where_clause.replace('timestamp', 'requested_at')}
            GROUP BY date(requested_at)
            ORDER BY day
        """, params)

        approvals_per_day = {row[0]: row[1] for row in cursor.fetchall()}

        # Replies sent per day
        cursor.execute(f"""
            SELECT date(sent_at) as day, COUNT(*) as count
            FROM comment_replies
            {where_clause.replace('timestamp', 'sent_at')}
            AND status = 'sent'
            GROUP BY date(sent_at)
            ORDER BY day
        """, params)

        replies_per_day = {row[0]: row[1] for row in cursor.fetchall()}

        return {
            "period_days": days,
            "comments_per_day": comments_per_day,
            "approvals_per_day": approvals_per_day,
            "replies_sent_per_day": replies_per_day
        }

    def get_top_commenters(
        self,
        limit: int = 10,
        since: Optional[datetime] = None,
        account_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Get top commenters by comment count."""
        conn = self.storage._get_connection()
        cursor = conn.cursor()

        where_conditions = []
        params = []

        if since:
            where_conditions.append("timestamp >= ?")
            params.append(since.isoformat())
        if account_id:
            where_conditions.append("account_id = ?")
            params.append(account_id)

        where_clause = "WHERE " + " AND ".join(where_conditions) if where_conditions else ""

        cursor.execute(f"""
            SELECT author_username, author_id, COUNT(*) as comment_count,
                   SUM(like_count) as total_likes
            FROM comments
            {where_clause}
            GROUP BY author_username, author_id
            ORDER BY comment_count DESC
            LIMIT ?
        """, params + [limit])

        return [
            {
                "username": row[0],
                "user_id": row[1],
                "comment_count": row[2],
                "total_likes": row[3] or 0
            }
            for row in cursor.fetchall()
        ]

    def get_flagged_comments(
        self,
        page: int = 1,
        page_size: int = 20,
        account_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Get flagged comments for moderation review."""
        filter_obj = CommentFilter()
        # We need to query flagged comments specifically
        conn = self.storage._get_connection()
        cursor = conn.cursor()

        where_conditions = ["flagged = 1"]
        params = []

        if account_id:
            where_conditions.append("account_id = ?")
            params.append(account_id)

        where_clause = "WHERE " + " AND ".join(where_conditions)

        cursor.execute(f"SELECT COUNT(*) FROM comments {where_clause}", params)
        total = cursor.fetchone()[0]

        offset = (page - 1) * page_size
        cursor.execute(f"""
            SELECT * FROM comments
            {where_clause}
            ORDER BY received_at DESC
            LIMIT ? OFFSET ?
        """, params + [page_size, offset])

        items = [self._comment_to_dict(self._row_to_comment(dict(row))) for row in cursor.fetchall()]

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size,
            "has_next": page * page_size < total,
            "has_prev": page > 1
        }

    # =========================================================================
    # Helper Methods
    # =========================================================================

    def _comment_to_dict(self, comment: Comment) -> Dict[str, Any]:
        """Convert Comment to dictionary."""
        return {
            "id": comment.id,
            "media_id": comment.media_id,
            "parent_media_permalink": comment.parent_media_permalink,
            "text": comment.text,
            "author_username": comment.author_username,
            "author_id": comment.author_id,
            "timestamp": comment.timestamp.isoformat() if comment.timestamp else None,
            "like_count": comment.like_count,
            "is_reply": comment.is_reply,
            "parent_comment_id": comment.parent_comment_id,
            "status": comment.status.value if hasattr(comment.status, 'value') else comment.status,
            "bucket": comment.bucket.value if comment.bucket and hasattr(comment.bucket, 'value') else comment.bucket,
            "classification_confidence": comment.classification_confidence,
            "classification_notes": comment.classification_notes,
            "reply_draft": comment.reply_draft,
            "reply_draft_id": comment.reply_draft_id,
            "reply_status": comment.reply_status,
            "flagged": comment.flagged,
            "flag_reason": comment.flag_reason,
            "received_at": comment.received_at.isoformat() if comment.received_at else None,
            "processed_at": comment.processed_at.isoformat() if comment.processed_at else None,
            "raw_data": comment.raw_data,
            "created_at": comment.created_at.isoformat() if comment.created_at else None,
            "updated_at": comment.updated_at.isoformat() if comment.updated_at else None,
            "account_id": getattr(comment, 'account_id', 'default')
        }

    def _classification_to_dict(self, classification: CommentClassification) -> Dict[str, Any]:
        """Convert CommentClassification to dictionary."""
        return {
            "comment_id": classification.comment_id,
            "bucket": classification.bucket.value if hasattr(classification.bucket, 'value') else classification.bucket,
            "confidence": classification.confidence,
            "bucket_reason": classification.bucket_reason,
            "supporting_evidence": classification.supporting_evidence,
            "should_create_reel": classification.should_create_reel,
            "reel_formula": classification.reel_formula,
            "classified_at": classification.classified_at.isoformat() if classification.classified_at else None,
            "sentiment": classification.sentiment.value if hasattr(classification.sentiment, 'value') else classification.sentiment,
            "sentiment_confidence": classification.sentiment_confidence,
            "toxicity": classification.toxicity.value if hasattr(classification.toxicity, 'value') else classification.toxicity,
            "toxicity_confidence": classification.toxicity_confidence,
            "spam_type": classification.spam_type.value if hasattr(classification.spam_type, 'value') else classification.spam_type,
            "spam_confidence": classification.spam_confidence,
            "topic": classification.topic.value if hasattr(classification.topic, 'value') else classification.topic,
            "topic_confidence": classification.topic_confidence,
            "reply_strategy": classification.reply_strategy.value if hasattr(classification.reply_strategy, 'value') else classification.reply_strategy,
            "strategy_reason": classification.strategy_reason,
            "ai_fallback_used": classification.ai_fallback_used,
            "ai_provider": classification.ai_provider
        }

    def _reply_draft_to_dict(self, row: Dict) -> Dict[str, Any]:
        """Convert reply draft row to dictionary."""
        return {
            "comment_id": row.get('comment_id'),
            "reply_text": row.get('reply_text'),
            "bucket": row.get('bucket'),
            "tone": row.get('tone', 'helpful'),
            "length_category": row.get('length_category', 'short'),
            "generated_at": row.get('generated_at'),
            "requires_approval": bool(row.get('requires_approval', 0)),
            "ai_confidence": row.get('ai_confidence', 0.7),
            "reviewed": bool(row.get('reviewed', 0)),
            "reviewed_by": row.get('reviewed_by'),
            "reviewed_at": row.get('reviewed_at'),
            "approved": row.get('approved'),
            "status": row.get('status', 'draft')
        }

    def _reply_draft_to_dict_object(self, reply: ReplyDraft) -> Dict[str, Any]:
        """Convert ReplyDraft object to dictionary."""
        return {
            "comment_id": reply.comment_id,
            "reply_text": reply.reply_text,
            "bucket": reply.bucket.value if hasattr(reply.bucket, 'value') else reply.bucket,
            "tone": reply.tone,
            "length_category": reply.length_category,
            "generated_at": reply.generated_at.isoformat() if reply.generated_at else None,
            "requires_approval": reply.requires_approval,
            "ai_confidence": reply.ai_confidence,
            "reviewed": reply.reviewed,
            "reviewed_by": reply.reviewed_by,
            "reviewed_at": reply.reviewed_at.isoformat() if reply.reviewed_at else None,
            "approved": reply.approved
        }

    def _approval_request_to_dict(self, request: ApprovalRequest) -> Dict[str, Any]:
        """Convert ApprovalRequest to dictionary."""
        return {
            "request_id": request.request_id,
            "comment_id": request.comment_id,
            "media_id": request.media_id,
            "comment_text": request.comment_text,
            "author_username": request.author_username,
            "account_id": request.account_id,
            "reply_draft": request.reply_draft,
            "bucket": request.bucket,
            "ai_confidence": request.ai_confidence,
            "priority": request.priority,
            "required_by": request.required_by.isoformat() if request.required_by else None,
            "status": request.status.value if hasattr(request.status, 'value') else request.status,
            "approved_by": request.approved_by,
            "approved_at": request.approved_at.isoformat() if request.approved_at else None,
            "rejected_by": request.rejected_by,
            "rejected_at": request.rejected_at.isoformat() if request.rejected_at else None,
            "rejection_reason": request.rejection_reason,
            "requested_at": request.requested_at.isoformat() if request.requested_at else None,
            "reviewer_assignment": request.get_reviewer_assignment() if hasattr(request, 'get_reviewer_assignment') else getattr(request, '_reviewer_assignment', None),
            "deferred_until": request.deferred_until.isoformat() if request.deferred_until else None,
            "content_hash": request.content_hash
        }

    def _reply_to_dict(self, row: Dict) -> Dict[str, Any]:
        """Convert comment reply row to dictionary."""
        return {
            "id": row.get('id'),
            "comment_id": row.get('comment_id'),
            "media_id": row.get('media_id'),
            "account_id": row.get('account_id', 'default'),
            "reply_text": row.get('reply_text'),
            "strategy": row.get('strategy', 'acknowledge'),
            "tone": row.get('tone', 'helpful'),
            "status": row.get('status', 'drafted'),
            "requires_approval": bool(row.get('requires_approval', 1)),
            "approval_request_id": row.get('approval_request_id'),
            "approved_by": row.get('approved_by'),
            "approved_at": row.get('approved_at'),
            "content_hash": row.get('content_hash'),
            "sent_at": row.get('sent_at'),
            "graph_message_id": row.get('graph_message_id'),
            "error_message": row.get('error_message'),
            "created_at": row.get('created_at'),
            "updated_at": row.get('updated_at')
        }

    def _row_to_comment(self, row: Dict) -> Comment:
        """Convert database row to Comment model."""
        from zoneinfo import ZoneInfo

        timestamp = None
        if row.get('timestamp'):
            try:
                timestamp = datetime.fromisoformat(row['timestamp'])
            except:
                pass

        return Comment(
            id=row.get('id'),
            media_id=row.get('media_id', ''),
            parent_media_permalink=row.get('parent_media_permalink', ''),
            text=row.get('text', ''),
            author_username=row.get('author_username', ''),
            author_id=row.get('author_id', ''),
            timestamp=timestamp or datetime.now(),
            like_count=row.get('like_count', 0),
            is_reply=bool(row.get('is_reply', 0)),
            parent_comment_id=row.get('parent_comment_id'),
            status=CommentStatus(row.get('status', 'ingested')),
            bucket=CommentBucket(row.get('bucket')) if row.get('bucket') else None,
            classification_confidence=row.get('classification_confidence', 0.0),
            classification_notes=row.get('classification_notes', ''),
            reply_draft=row.get('reply_draft'),
            reply_draft_id=row.get('reply_draft_id'),
            reply_status=row.get('reply_status'),
            flagged=bool(row.get('flagged', 0)),
            flag_reason=row.get('flag_reason'),
            received_at=datetime.fromisoformat(row['received_at']) if row.get('received_at') else None,
            processed_at=datetime.fromisoformat(row['processed_at']) if row.get('processed_at') else None,
            raw_data=__import__('json').loads(row['raw_data']) if row.get('raw_data') else {},
            created_at=datetime.fromisoformat(row['created_at']) if row.get('created_at') else None,
            updated_at=datetime.fromisoformat(row['updated_at']) if row.get('updated_at') else None,
            account_id=row.get('account_id', 'default'),
        )