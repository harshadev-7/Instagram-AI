"""SQLite-based persistent storage for comments.

This module provides the CommentStorage class for persisting
comments, classifications, and approval requests to SQLite.

Phase 5 enhancements:
- Pagination and filtering for GUI dashboard
- Dedup constraints (unique indexes on Graph comment IDs)
- Multi-account support with account_id field
- Enhanced approval requests table with content_hash
- CommentReply model persistence
- Query builders for complex filters
"""

from datetime import datetime
from typing import Optional, Dict, List, Any, Tuple
import logging
import json
import sqlite3
from pathlib import Path
from dataclasses import dataclass

from .models import (
    Comment, CommentClassification, CommentBucket,
    ReplyDraft, ApprovalRequest, ApprovalStatus, CommentStatus,
    CommentBatch, CommentReply, CommentFilter,
    SentimentType, ToxicityLevel, SpamType, TopicType, ReplyStrategy
)
from .config import CommentConfig

logger = logging.getLogger(__name__)


@dataclass
class PaginatedResult:
    """Paginated query result."""
    items: List[Any]
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool
    has_prev: bool


class CommentStorage:
    """SQLite-based persistent storage for comment data.

    This class provides CRUD operations for:
    - Comments
    - Comment classifications
    - Reply drafts
    - Approval requests
    - Comment replies (lifecycle tracking)
    - Comment batches

    Phase 5 features:
    - Pagination with cursor/offset support
    - Complex filtering for dashboard
    - Dedup constraints via unique indexes
    - Multi-account isolation
    """

    def __init__(self, config: Optional[CommentConfig] = None):
        """Initialize the comment storage.

        Args:
            config: Configuration with database path settings
        """
        from zoneinfo import ZoneInfo
        self.config = config or CommentConfig()

        # Get database path
        self.db_path = self.config.get_sqlite_path()

        # Ensure directory exists
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        # Connection cache (must exist before _init_database opens a connection)
        self._conn: Optional[sqlite3.Connection] = None

        # Initialize database
        self._init_database()

    def _get_connection(self) -> sqlite3.Connection:
        """Get database connection."""
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
        return self._conn

    def _init_database(self) -> None:
        """Initialize database schema with all Phase 5 tables and indexes."""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Comments table - enhanced with account_id and Graph comment ID for dedup
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS comments (
                id TEXT PRIMARY KEY,
                graph_comment_id TEXT,  -- Instagram Graph API comment ID for dedup
                media_id TEXT NOT NULL,
                parent_media_permalink TEXT,
                text TEXT NOT NULL,
                author_username TEXT NOT NULL,
                author_id TEXT,
                timestamp TEXT,
                like_count INTEGER DEFAULT 0,
                is_reply INTEGER DEFAULT 0,
                parent_comment_id TEXT,
                status TEXT DEFAULT 'ingested',
                bucket TEXT,
                classification_confidence REAL DEFAULT 0.0,
                classification_notes TEXT,
                reply_draft TEXT,
                reply_draft_id TEXT,
                reply_status TEXT,
                flagged INTEGER DEFAULT 0,
                flag_reason TEXT,
                received_at TEXT,
                processed_at TEXT,
                raw_data TEXT,
                created_at TEXT,
                updated_at TEXT,
                account_id TEXT DEFAULT 'default'  -- Multi-account support
            )
        """)

        # Unique index for dedup: one row per Graph comment ID per account
        cursor.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_comments_graph_dedup
            ON comments(graph_comment_id, account_id)
            WHERE graph_comment_id IS NOT NULL
        """)

        # Comment classifications table - enhanced with Phase 5 dimensions
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS comment_classifications (
                comment_id TEXT PRIMARY KEY,
                bucket TEXT NOT NULL,
                confidence REAL DEFAULT 0.0,
                bucket_reason TEXT,
                supporting_evidence TEXT,
                should_create_reel INTEGER DEFAULT 0,
                reel_formula TEXT,
                classified_at TEXT,
                -- Phase 5 multi-dimensional analysis
                sentiment TEXT,
                sentiment_confidence REAL DEFAULT 0.0,
                toxicity TEXT,
                toxicity_confidence REAL DEFAULT 0.0,
                spam_type TEXT,
                spam_confidence REAL DEFAULT 0.0,
                topic TEXT,
                topic_confidence REAL DEFAULT 0.0,
                reply_strategy TEXT,
                strategy_reason TEXT,
                ai_fallback_used INTEGER DEFAULT 0,
                ai_provider TEXT,
                FOREIGN KEY (comment_id) REFERENCES comments(id)
            )
        """)

        # Reply drafts table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS reply_drafts (
                comment_id TEXT PRIMARY KEY,
                reply_text TEXT NOT NULL,
                bucket TEXT NOT NULL,
                tone TEXT DEFAULT 'helpful',
                length_category TEXT DEFAULT 'short',
                generated_at TEXT,
                requires_approval INTEGER DEFAULT 0,
                ai_confidence REAL DEFAULT 0.7,
                reviewed INTEGER DEFAULT 0,
                reviewed_by TEXT,
                reviewed_at TEXT,
                approved INTEGER,
                status TEXT DEFAULT 'draft',
                FOREIGN KEY (comment_id) REFERENCES comments(id)
            )
        """)

        # Approval requests table - enhanced with content_hash for re-approval binding
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS approval_requests (
                request_id TEXT PRIMARY KEY,
                comment_id TEXT NOT NULL,
                media_id TEXT NOT NULL,
                comment_text TEXT,
                author_username TEXT NOT NULL,
                account_id TEXT DEFAULT 'default',
                reply_draft TEXT NOT NULL,
                bucket TEXT NOT NULL,
                ai_confidence REAL DEFAULT 0.7,
                priority TEXT DEFAULT 'normal',
                required_by TEXT,
                status TEXT DEFAULT 'pending',
                approved_by TEXT,
                approved_at TEXT,
                rejected_by TEXT,
                rejected_at TEXT,
                rejection_reason TEXT,
                requested_at TEXT,
                reviewer_assignment TEXT,
                deferred_until TEXT,
                content_hash TEXT,  -- sha256 of account_id|media_id|comment_id|reply_draft
                FOREIGN KEY (comment_id) REFERENCES comments(id)
            )
        """)

        # Comment replies table - full lifecycle tracking
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS comment_replies (
                id TEXT PRIMARY KEY,
                comment_id TEXT NOT NULL,
                media_id TEXT NOT NULL,
                account_id TEXT DEFAULT 'default',
                reply_text TEXT NOT NULL,
                strategy TEXT DEFAULT 'acknowledge',
                tone TEXT DEFAULT 'helpful',
                status TEXT DEFAULT 'drafted',  -- drafted, approved, sent, failed, held
                requires_approval INTEGER DEFAULT 1,
                approval_request_id TEXT,
                approved_by TEXT,
                approved_at TEXT,
                content_hash TEXT,  -- sha256 binding to exact payload
                sent_at TEXT,
                graph_message_id TEXT,
                error_message TEXT,
                created_at TEXT,
                updated_at TEXT,
                FOREIGN KEY (comment_id) REFERENCES comments(id)
            )
        """)

        # Comment batches table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS comment_batches (
                batch_id TEXT PRIMARY KEY,
                media_id TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                started_at TEXT,
                completed_at TEXT,
                error_message TEXT,
                total_processed INTEGER DEFAULT 0,
                created_at TEXT,
                updated_at TEXT
            )
        """)

        # Create indexes for performance
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_comments_status ON comments(status)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_comments_bucket ON comments(bucket)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_comments_media ON comments(media_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_comments_account ON comments(account_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_comments_author ON comments(author_username)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_comments_timestamp ON comments(timestamp)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_comments_flagged ON comments(flagged)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_approval_status ON approval_requests(status)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_approval_account ON approval_requests(account_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_approval_required_by ON approval_requests(required_by)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_approval_content_hash ON approval_requests(content_hash)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_reply_status ON comment_replies(status)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_reply_account ON comment_replies(account_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_batch_media ON comment_batches(media_id)")

        # Composite indexes for common query patterns
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_comments_media_status
            ON comments(media_id, status)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_approval_status_account
            ON approval_requests(status, account_id)
        """)

        conn.commit()
        logger.info(f"Initialized comment storage at {self.db_path} with Phase 5 schema")

    # =========================================================================
    # Comment CRUD
    # =========================================================================

    def save(self, comment: Comment) -> bool:
        """Save a comment to storage."""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT OR REPLACE INTO comments (
                    id, graph_comment_id, media_id, parent_media_permalink, text, author_username,
                    author_id, timestamp, like_count, is_reply, parent_comment_id,
                    status, bucket, classification_confidence, classification_notes,
                    reply_draft, reply_draft_id, reply_status, flagged, flag_reason,
                    received_at, processed_at, raw_data, created_at, updated_at,
                    account_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                comment.id,
                comment.raw_data.get('graph_comment_id') if comment.raw_data else None,
                comment.media_id,
                comment.parent_media_permalink,
                comment.text,
                comment.author_username,
                comment.author_id,
                comment.timestamp.isoformat() if comment.timestamp else None,
                comment.like_count,
                1 if comment.is_reply else 0,
                comment.parent_comment_id,
                comment.status.value if hasattr(comment.status, 'value') else comment.status,
                comment.bucket.value if comment.bucket else None,
                comment.classification_confidence,
                comment.classification_notes,
                comment.reply_draft,
                comment.reply_draft_id,
                comment.reply_status,
                1 if comment.flagged else 0,
                comment.flag_reason,
                comment.received_at.isoformat() if comment.received_at else None,
                comment.processed_at.isoformat() if comment.processed_at else None,
                json.dumps(comment.raw_data) if comment.raw_data else None,
                comment.created_at.isoformat() if comment.created_at else None,
                comment.updated_at.isoformat() if comment.updated_at else None,
                getattr(comment, 'account_id', 'default'),
            ))

            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error saving comment {comment.id}: {e}")
            conn.rollback()
            return False

    def get(self, comment_id: str) -> Optional[Comment]:
        """Get a comment by ID."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM comments WHERE id = ?", (comment_id,))
        row = cursor.fetchone()

        if not row:
            return None

        return self._row_to_comment(dict(row))

    def get_by_graph_id(self, graph_comment_id: str, account_id: str = "default") -> Optional[Comment]:
        """Get a comment by Instagram Graph API comment ID (for dedup)."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT * FROM comments WHERE graph_comment_id = ? AND account_id = ?",
            (graph_comment_id, account_id)
        )
        row = cursor.fetchone()

        if not row:
            return None

        return self._row_to_comment(dict(row))

    def get_by_status(self, status: CommentStatus) -> List[Comment]:
        """Get comments by status."""
        conn = self._get_connection()
        cursor = conn.cursor()

        status_value = status.value if hasattr(status, 'value') else status
        cursor.execute(
            "SELECT * FROM comments WHERE status = ?",
            (status_value,)
        )

        comments = []
        for row in cursor.fetchall():
            comments.append(self._row_to_comment(dict(row)))

        return comments

    def get_by_type(self, bucket: CommentBucket) -> List[Comment]:
        """Get comments by bucket type."""
        conn = self._get_connection()
        cursor = conn.cursor()

        bucket_value = bucket.value if hasattr(bucket, 'value') else bucket
        cursor.execute(
            "SELECT * FROM comments WHERE bucket = ?",
            (bucket_value,)
        )

        comments = []
        for row in cursor.fetchall():
            comments.append(self._row_to_comment(dict(row)))

        return comments

    def get_by_recipient(self, username: str) -> List[Comment]:
        """Get comments by author username (for reply targeting)."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT * FROM comments WHERE author_username = ?",
            (username,)
        )

        comments = []
        for row in cursor.fetchall():
            comments.append(self._row_to_comment(dict(row)))

        return comments

    def get_unsent_replies(self) -> List[ReplyDraft]:
        """Get all reply drafts that haven't been sent."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT * FROM reply_drafts
            WHERE status = 'draft' OR status IS NULL
        """)

        replies = []
        for row in cursor.fetchall():
            replies.append(self._row_to_reply_draft(dict(row)))

        return replies

    # =========================================================================
    # Pagination and Filtering (Phase 5)
    # =========================================================================

    def get_comments_paginated(
        self,
        filter_obj: Optional[CommentFilter] = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "timestamp",
        sort_order: str = "DESC",
        account_id: Optional[str] = None
    ) -> PaginatedResult:
        """Get comments with pagination and filtering.

        Args:
            filter_obj: Optional CommentFilter for complex filtering
            page: Page number (1-indexed)
            page_size: Items per page
            sort_by: Column to sort by
            sort_order: ASC or DESC
            account_id: Optional account filter

        Returns:
            PaginatedResult with comments and metadata
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        # Build WHERE clause
        where_conditions = []
        params = []

        if account_id:
            where_conditions.append("account_id = ?")
            params.append(account_id)

        if filter_obj:
            if filter_obj.since:
                where_conditions.append("timestamp >= ?")
                params.append(filter_obj.since.isoformat())
            if filter_obj.until:
                where_conditions.append("timestamp <= ?")
                params.append(filter_obj.until.isoformat())
            if filter_obj.exclude_users:
                placeholders = ','.join(['?'] * len(filter_obj.exclude_users))
                where_conditions.append(f"author_username NOT IN ({placeholders})")
                params.extend(filter_obj.exclude_users)
            if filter_obj.include_users:
                placeholders = ','.join(['?'] * len(filter_obj.include_users))
                where_conditions.append(f"author_username IN ({placeholders})")
                params.extend(filter_obj.include_users)
            if filter_obj.min_likes > 0:
                where_conditions.append("like_count >= ?")
                params.append(filter_obj.min_likes)
            if filter_obj.buckets_to_process:
                bucket_vals = [b.value if hasattr(b, 'value') else b for b in filter_obj.buckets_to_process]
                placeholders = ','.join(['?'] * len(bucket_vals))
                where_conditions.append(f"bucket IN ({placeholders})")
                params.extend(bucket_vals)
            if filter_obj.only_unreplied:
                where_conditions.append("status != 'sent'")

        where_clause = "WHERE " + " AND ".join(where_conditions) if where_conditions else ""

        # Validate sort column
        valid_sort_columns = ['timestamp', 'received_at', 'like_count', 'author_username', 'status', 'bucket']
        if sort_by not in valid_sort_columns:
            sort_by = 'timestamp'
        sort_order = 'DESC' if sort_order.upper() == 'DESC' else 'ASC'

        # Count total
        count_query = f"SELECT COUNT(*) FROM comments {where_clause}"
        cursor.execute(count_query, params)
        total = cursor.fetchone()[0]

        # Get page
        offset = (page - 1) * page_size
        query = f"""
            SELECT * FROM comments
            {where_clause}
            ORDER BY {sort_by} {sort_order}
            LIMIT ? OFFSET ?
        """
        cursor.execute(query, params + [page_size, offset])

        items = [self._row_to_comment(dict(row)) for row in cursor.fetchall()]

        return PaginatedResult(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=(total + page_size - 1) // page_size,
            has_next=page * page_size < total,
            has_prev=page > 1
        )

    def get_approval_requests_paginated(
        self,
        status: Optional[ApprovalStatus] = None,
        account_id: Optional[str] = None,
        bucket: Optional[str] = None,
        priority: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "requested_at",
        sort_order: str = "DESC"
    ) -> PaginatedResult:
        """Get approval requests with pagination and filtering."""
        conn = self._get_connection()
        cursor = conn.cursor()

        where_conditions = []
        params = []

        if status:
            where_conditions.append("status = ?")
            params.append(status.value if hasattr(status, 'value') else status)
        if account_id:
            where_conditions.append("account_id = ?")
            params.append(account_id)
        if bucket:
            where_conditions.append("bucket = ?")
            params.append(bucket)
        if priority:
            where_conditions.append("priority = ?")
            params.append(priority)

        where_clause = "WHERE " + " AND ".join(where_conditions) if where_conditions else ""

        valid_sort = ['requested_at', 'required_by', 'priority', 'bucket', 'ai_confidence']
        if sort_by not in valid_sort:
            sort_by = 'requested_at'
        sort_order = 'DESC' if sort_order.upper() == 'DESC' else 'ASC'

        # Count
        cursor.execute(f"SELECT COUNT(*) FROM approval_requests {where_clause}", params)
        total = cursor.fetchone()[0]

        # Page
        offset = (page - 1) * page_size
        query = f"""
            SELECT * FROM approval_requests
            {where_clause}
            ORDER BY {sort_by} {sort_order}
            LIMIT ? OFFSET ?
        """
        cursor.execute(query, params + [page_size, offset])

        items = [self._row_to_approval_request(dict(row)) for row in cursor.fetchall()]

        return PaginatedResult(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=(total + page_size - 1) // page_size,
            has_next=page * page_size < total,
            has_prev=page > 1
        )

    def get_replies_paginated(
        self,
        status: Optional[str] = None,
        account_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "created_at",
        sort_order: str = "DESC"
    ) -> PaginatedResult:
        """Get comment replies with pagination."""
        conn = self._get_connection()
        cursor = conn.cursor()

        where_conditions = []
        params = []

        if status:
            where_conditions.append("status = ?")
            params.append(status)
        if account_id:
            where_conditions.append("account_id = ?")
            params.append(account_id)

        where_clause = "WHERE " + " AND ".join(where_conditions) if where_conditions else ""

        valid_sort = ['created_at', 'sent_at', 'status']
        if sort_by not in valid_sort:
            sort_by = 'created_at'
        sort_order = 'DESC' if sort_order.upper() == 'DESC' else 'ASC'

        cursor.execute(f"SELECT COUNT(*) FROM comment_replies {where_clause}", params)
        total = cursor.fetchone()[0]

        offset = (page - 1) * page_size
        query = f"""
            SELECT * FROM comment_replies
            {where_clause}
            ORDER BY {sort_by} {sort_order}
            LIMIT ? OFFSET ?
        """
        cursor.execute(query, params + [page_size, offset])

        items = [self._row_to_comment_reply(dict(row)) for row in cursor.fetchall()]

        return PaginatedResult(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=(total + page_size - 1) // page_size,
            has_next=page * page_size < total,
            has_prev=page > 1
        )

    # =========================================================================
    # Classification
    # =========================================================================

    def save_classification(self, classification: CommentClassification) -> bool:
        """Save a classification result with all Phase 5 dimensions."""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT OR REPLACE INTO comment_classifications (
                    comment_id, bucket, confidence, bucket_reason,
                    supporting_evidence, should_create_reel, reel_formula, classified_at,
                    sentiment, sentiment_confidence, toxicity, toxicity_confidence,
                    spam_type, spam_confidence, topic, topic_confidence,
                    reply_strategy, strategy_reason, ai_fallback_used, ai_provider
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                classification.comment_id,
                classification.bucket.value if hasattr(classification.bucket, 'value') else classification.bucket,
                classification.confidence,
                classification.bucket_reason,
                json.dumps(classification.supporting_evidence),
                1 if classification.should_create_reel else 0,
                classification.reel_formula,
                classification.classified_at.isoformat() if classification.classified_at else None,
                classification.sentiment.value if hasattr(classification.sentiment, 'value') else classification.sentiment,
                classification.sentiment_confidence,
                classification.toxicity.value if hasattr(classification.toxicity, 'value') else classification.toxicity,
                classification.toxicity_confidence,
                classification.spam_type.value if hasattr(classification.spam_type, 'value') else classification.spam_type,
                classification.spam_confidence,
                classification.topic.value if hasattr(classification.topic, 'value') else classification.topic,
                classification.topic_confidence,
                classification.reply_strategy.value if hasattr(classification.reply_strategy, 'value') else classification.reply_strategy,
                classification.strategy_reason,
                1 if classification.ai_fallback_used else 0,
                classification.ai_provider,
            ))

            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error saving classification: {e}")
            conn.rollback()
            return False

    def get_classification(self, comment_id: str) -> Optional[CommentClassification]:
        """Get classification by comment ID."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM comment_classifications WHERE comment_id = ?", (comment_id,))
        row = cursor.fetchone()

        if not row:
            return None

        return self._row_to_classification(dict(row))

    # =========================================================================
    # Reply Drafts
    # =========================================================================

    def save_reply_draft(self, reply: ReplyDraft) -> bool:
        """Save a reply draft."""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT OR REPLACE INTO reply_drafts (
                    comment_id, reply_text, bucket, tone, length_category,
                    generated_at, requires_approval, ai_confidence,
                    reviewed, reviewed_by, reviewed_at, approved, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                reply.comment_id,
                reply.reply_text,
                reply.bucket.value if hasattr(reply.bucket, 'value') else reply.bucket,
                reply.tone,
                reply.length_category,
                reply.generated_at.isoformat() if reply.generated_at else None,
                1 if reply.requires_approval else 0,
                reply.ai_confidence,
                1 if reply.reviewed else 0,
                reply.reviewed_by,
                reply.reviewed_at.isoformat() if reply.reviewed_at else None,
                1 if reply.approved else 0,
                'draft' if not reply.reviewed else ('approved' if reply.approved else 'rejected'),
            ))

            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error saving reply draft: {e}")
            conn.rollback()
            return False

    # =========================================================================
    # Approval Requests
    # =========================================================================

    def save_approval_request(self, request: ApprovalRequest) -> bool:
        """Save an approval request with content hash."""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            # Ensure content hash is computed
            request.ensure_content_hash()

            cursor.execute("""
                INSERT OR REPLACE INTO approval_requests (
                    request_id, comment_id, media_id, comment_text,
                    author_username, account_id, reply_draft, bucket, ai_confidence,
                    priority, required_by, status, approved_by, approved_at,
                    rejected_by, rejected_at, rejection_reason, requested_at,
                    reviewer_assignment, deferred_until, content_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                request.request_id,
                request.comment_id,
                request.media_id,
                request.comment_text,
                request.author_username,
                request.account_id,
                request.reply_draft,
                request.bucket,
                request.ai_confidence,
                request.priority,
                request.required_by.isoformat() if request.required_by else None,
                request.status.value if hasattr(request.status, 'value') else request.status,
                request.approved_by,
                request.approved_at.isoformat() if request.approved_at else None,
                request.rejected_by,
                request.rejected_at.isoformat() if request.rejected_at else None,
                request.rejection_reason,
                request.requested_at.isoformat() if request.requested_at else None,
                getattr(request, '_reviewer_assignment', None),
                request.deferred_until.isoformat() if request.deferred_until else None,
                request.content_hash,
            ))

            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error saving approval request: {e}")
            conn.rollback()
            return False

    def get_approval_request(self, request_id: str) -> Optional[ApprovalRequest]:
        """Get approval request by ID."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM approval_requests WHERE request_id = ?", (request_id,))
        row = cursor.fetchone()

        if not row:
            return None

        return self._row_to_approval_request(dict(row))

    def _row_to_approval_request(self, row: Dict) -> ApprovalRequest:
        """Convert database row to ApprovalRequest model."""
        request = ApprovalRequest(
            request_id=row.get('request_id', ''),
            comment_id=row.get('comment_id', ''),
            media_id=row.get('media_id', ''),
            comment_text=row.get('comment_text', ''),
            author_username=row.get('author_username', ''),
            account_id=row.get('account_id', 'default'),
            reply_draft=row.get('reply_draft', ''),
            bucket=row.get('bucket', ''),
            ai_confidence=row.get('ai_confidence', 0.7),
            priority=row.get('priority', 'normal'),
            required_by=datetime.fromisoformat(row['required_by']) if row.get('required_by') else None,
            status=ApprovalStatus(row.get('status', 'pending')),
            approved_by=row.get('approved_by'),
            approved_at=datetime.fromisoformat(row['approved_at']) if row.get('approved_at') else None,
            rejected_by=row.get('rejected_by'),
            rejected_at=datetime.fromisoformat(row['rejected_at']) if row.get('rejected_at') else None,
            rejection_reason=row.get('rejection_reason'),
            requested_at=datetime.fromisoformat(row['requested_at']) if row.get('requested_at') else None,
            deferred_until=datetime.fromisoformat(row['deferred_until']) if row.get('deferred_until') else None,
            content_hash=row.get('content_hash', ''),
        )

        # Restore private reviewer assignment
        if row.get('reviewer_assignment'):
            request.set_reviewer_assignment(row['reviewer_assignment'])

        return request

    # =========================================================================
    # Comment Replies (Lifecycle)
    # =========================================================================

    def save_comment_reply(self, reply: CommentReply) -> bool:
        """Save a comment reply with full lifecycle tracking."""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT OR REPLACE INTO comment_replies (
                    id, comment_id, media_id, account_id, reply_text,
                    strategy, tone, status, requires_approval,
                    approval_request_id, approved_by, approved_at,
                    content_hash, sent_at, graph_message_id, error_message,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                reply.id,
                reply.comment_id,
                reply.media_id,
                reply.account_id,
                reply.reply_text,
                reply.strategy.value if hasattr(reply.strategy, 'value') else reply.strategy,
                reply.tone,
                reply.status,
                1 if reply.requires_approval else 0,
                reply.approval_request_id,
                reply.approved_by,
                reply.approved_at.isoformat() if reply.approved_at else None,
                reply.content_hash,
                reply.sent_at.isoformat() if reply.sent_at else None,
                reply.graph_message_id,
                reply.error_message,
                reply.created_at.isoformat() if reply.created_at else None,
                reply.updated_at.isoformat() if reply.updated_at else None,
            ))

            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error saving comment reply: {e}")
            conn.rollback()
            return False

    def get_comment_reply(self, reply_id: str) -> Optional[CommentReply]:
        """Get a comment reply by ID."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM comment_replies WHERE id = ?", (reply_id,))
        row = cursor.fetchone()

        if not row:
            return None

        return self._row_to_comment_reply(dict(row))

    def _row_to_comment_reply(self, row: Dict) -> CommentReply:
        """Convert database row to CommentReply model."""
        return CommentReply(
            id=row.get('id', ''),
            comment_id=row.get('comment_id', ''),
            media_id=row.get('media_id', ''),
            account_id=row.get('account_id', 'default'),
            reply_text=row.get('reply_text', ''),
            strategy=ReplyStrategy(row.get('strategy', 'acknowledge')),
            tone=row.get('tone', 'helpful'),
            status=row.get('status', 'drafted'),
            requires_approval=bool(row.get('requires_approval', 1)),
            approval_request_id=row.get('approval_request_id'),
            approved_by=row.get('approved_by'),
            approved_at=datetime.fromisoformat(row['approved_at']) if row.get('approved_at') else None,
            content_hash=row.get('content_hash'),
            sent_at=datetime.fromisoformat(row['sent_at']) if row.get('sent_at') else None,
            graph_message_id=row.get('graph_message_id'),
            error_message=row.get('error_message'),
            created_at=datetime.fromisoformat(row['created_at']) if row.get('created_at') else None,
            updated_at=datetime.fromisoformat(row['updated_at']) if row.get('updated_at') else None,
        )

    # =========================================================================
    # Status Updates
    # =========================================================================

    def update_status(self, comment_id: str, status: CommentStatus) -> bool:
        """Update comment status."""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute(
                "UPDATE comments SET status = ?, updated_at = ? WHERE id = ?",
                (
                    status.value if hasattr(status, 'value') else status,
                    datetime.now().isoformat(),
                    comment_id
                )
            )
            conn.commit()
            return cursor.rowcount > 0
        except Exception as e:
            logger.error(f"Error updating status: {e}")
            return False

    def delete(self, comment_id: str) -> bool:
        """Delete a comment from storage."""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("DELETE FROM comments WHERE id = ?", (comment_id,))
            cursor.execute("DELETE FROM comment_classifications WHERE comment_id = ?", (comment_id,))
            cursor.execute("DELETE FROM reply_drafts WHERE comment_id = ?", (comment_id,))
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error deleting comment: {e}")
            conn.rollback()
            return False

    def clear_all(self) -> bool:
        """Clear all comment data (for testing)."""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("DELETE FROM comments")
            cursor.execute("DELETE FROM comment_classifications")
            cursor.execute("DELETE FROM reply_drafts")
            cursor.execute("DELETE FROM approval_requests")
            cursor.execute("DELETE FROM comment_replies")
            cursor.execute("DELETE FROM comment_batches")
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error clearing all data: {e}")
            conn.rollback()
            return False

    # =========================================================================
    # Statistics
    # =========================================================================

    def get_statistics(self) -> Dict[str, Any]:
        """Get storage statistics."""
        conn = self._get_connection()
        cursor = conn.cursor()

        stats = {}

        # Comment counts by status
        cursor.execute("""
            SELECT status, COUNT(*) as count
            FROM comments
            GROUP BY status
        """)
        stats['comments_by_status'] = {row[0]: row[1] for row in cursor.fetchall()}

        # Comment counts by bucket
        cursor.execute("""
            SELECT bucket, COUNT(*) as count
            FROM comments
            WHERE bucket IS NOT NULL
            GROUP BY bucket
        """)
        stats['comments_by_bucket'] = {row[0]: row[1] for row in cursor.fetchall()}

        # Comment counts by account
        cursor.execute("""
            SELECT account_id, COUNT(*) as count
            FROM comments
            GROUP BY account_id
        """)
        stats['comments_by_account'] = {row[0]: row[1] for row in cursor.fetchall()}

        # Reply counts
        cursor.execute("SELECT COUNT(*) as total FROM reply_drafts")
        stats['total_reply_drafts'] = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) as total FROM approval_requests WHERE status = 'pending'")
        stats['pending_approval_requests'] = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) as total FROM comment_replies WHERE status = 'sent'")
        stats['sent_replies'] = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) as total FROM comment_replies WHERE status = 'failed'")
        stats['failed_replies'] = cursor.fetchone()[0]

        # Phase 5 classification dimensions stats
        cursor.execute("""
            SELECT sentiment, COUNT(*) as count
            FROM comment_classifications
            WHERE sentiment IS NOT NULL
            GROUP BY sentiment
        """)
        stats['comments_by_sentiment'] = {row[0]: row[1] for row in cursor.fetchall()}

        cursor.execute("""
            SELECT toxicity, COUNT(*) as count
            FROM comment_classifications
            WHERE toxicity IS NOT NULL
            GROUP BY toxicity
        """)
        stats['comments_by_toxicity'] = {row[0]: row[1] for row in cursor.fetchall()}

        return stats

    # =========================================================================
    # Comment Batches
    # =========================================================================

    def save_comment_batch(self, batch: CommentBatch) -> bool:
        """Save a comment batch to storage."""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS comment_batches (
                    batch_id TEXT PRIMARY KEY,
                    media_id TEXT NOT NULL,
                    status TEXT DEFAULT 'pending',
                    started_at TEXT,
                    completed_at TEXT,
                    error_message TEXT,
                    total_processed INTEGER DEFAULT 0,
                    created_at TEXT,
                    updated_at TEXT
                )
            """)

            cursor.execute("""
                INSERT OR REPLACE INTO comment_batches (
                    batch_id, media_id, status, started_at, completed_at,
                    error_message, total_processed, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                batch.batch_id,
                batch.media_id,
                batch.status,
                batch.started_at.isoformat() if batch.started_at else None,
                batch.completed_at.isoformat() if batch.completed_at else None,
                batch.error_message,
                len(batch.comments),
                batch.created_at.isoformat() if batch.created_at else None,
                batch.updated_at.isoformat() if batch.updated_at else None,
            ))

            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error saving comment batch: {e}")
            conn.rollback()
            return False

    # =========================================================================
    # Helper Methods
    # =========================================================================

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
            raw_data=json.loads(row['raw_data']) if row.get('raw_data') else {},
            created_at=datetime.fromisoformat(row['created_at']) if row.get('created_at') else None,
            updated_at=datetime.fromisoformat(row['updated_at']) if row.get('updated_at') else None,
            account_id=row.get('account_id', 'default'),
        )

    def _row_to_reply_draft(self, row: Dict) -> ReplyDraft:
        """Convert database row to ReplyDraft model."""
        generated_at = None
        if row.get('generated_at'):
            generated_at = datetime.fromisoformat(row['generated_at'])

        return ReplyDraft(
            comment_id=row.get('comment_id', ''),
            reply_text=row.get('reply_text', ''),
            bucket=CommentBucket(row.get('bucket')) if row.get('bucket') else CommentBucket.SUPPORT,
            tone=row.get('tone', 'helpful'),
            length_category=row.get('length_category', 'short'),
            generated_at=generated_at,
            requires_approval=bool(row.get('requires_approval', 0)),
            ai_confidence=row.get('ai_confidence', 0.7),
            reviewed=bool(row.get('reviewed', 0)),
            reviewed_by=row.get('reviewed_by'),
            reviewed_at=datetime.fromisoformat(row['reviewed_at']) if row.get('reviewed_at') else None,
            approved=bool(row.get('approved')) if row.get('approved') is not None else None,
        )

    def _row_to_classification(self, row: Dict) -> CommentClassification:
        """Convert database row to CommentClassification model."""
        return CommentClassification(
            comment_id=row.get('comment_id', ''),
            bucket=CommentBucket(row.get('bucket')),
            confidence=row.get('confidence', 0.0),
            bucket_reason=row.get('bucket_reason', ''),
            supporting_evidence=json.loads(row['supporting_evidence']) if row.get('supporting_evidence') else [],
            should_create_reel=bool(row.get('should_create_reel', 0)),
            reel_formula=row.get('reel_formula'),
            classified_at=datetime.fromisoformat(row['classified_at']) if row.get('classified_at') else None,
            sentiment=SentimentType(row.get('sentiment')) if row.get('sentiment') else SentimentType.NEUTRAL,
            sentiment_confidence=row.get('sentiment_confidence', 0.0),
            toxicity=ToxicityLevel(row.get('toxicity')) if row.get('toxicity') else ToxicityLevel.NONE,
            toxicity_confidence=row.get('toxicity_confidence', 0.0),
            spam_type=SpamType(row.get('spam_type')) if row.get('spam_type') else SpamType.NONE,
            spam_confidence=row.get('spam_confidence', 0.0),
            topic=TopicType(row.get('topic')) if row.get('topic') else TopicType.OTHER,
            topic_confidence=row.get('topic_confidence', 0.0),
            reply_strategy=ReplyStrategy(row.get('reply_strategy')) if row.get('reply_strategy') else ReplyStrategy.ACKNOWLEDGE,
            strategy_reason=row.get('strategy_reason', ''),
            ai_fallback_used=bool(row.get('ai_fallback_used', 0)),
            ai_provider=row.get('ai_provider'),
        )

    def close(self) -> None:
        """Close database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None