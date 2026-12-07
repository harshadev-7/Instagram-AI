"""Analytics repository with historical storage using SQLite."""

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, List, Any
from zoneinfo import ZoneInfo
from enum import Enum
import logging
import json

from .models import (
    VideoMetrics,
    AccountMetrics,
    ContentType,
    MetricType,
    AnalyticsJob,
    AnalyticsJobStatus,
)


logger = logging.getLogger(__name__)


class MigrationVersion(str, Enum):
    """Database migration versions."""
    V1_INITIAL = "v1"
    V2_INDEXES = "v2"
    V3_JOBS = "v3"


class AnalyticsRepository:
    """Repository for storing and retrieving analytics data.

    Uses SQLite with migration support for historical data storage.
    Implements row-to-model and model-to-row conversion patterns
    consistent with the scheduler module.
    """

    SCHEMA_VERSIONS = {
        MigrationVersion.V1_INITIAL: """
            CREATE TABLE IF NOT EXISTS video_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                metric_type TEXT NOT NULL,
                value REAL NOT NULL,
                normalized_value REAL,
                timestamp TEXT NOT NULL,
                content_id TEXT NOT NULL,
                content_type TEXT NOT NULL,
                account_id TEXT NOT NULL,
                raw_data TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS account_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id TEXT NOT NULL,
                username TEXT NOT NULL,
                follower_count INTEGER NOT NULL,
                following_count INTEGER NOT NULL,
                media_count INTEGER NOT NULL,
                profile_views INTEGER NOT NULL,
                website_clicks INTEGER NOT NULL,
                email_contacts INTEGER NOT NULL,
                phone_contacts INTEGER NOT NULL,
                insights TEXT NOT NULL,
                period_start TEXT NOT NULL,
                period_end TEXT NOT NULL,
                timezone TEXT NOT NULL DEFAULT 'UTC',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
        """,
        MigrationVersion.V2_INDEXES: """
            CREATE INDEX IF NOT EXISTS idx_video_metrics_content_id
                ON video_metrics(content_id);
            CREATE INDEX IF NOT EXISTS idx_video_metrics_account_id
                ON video_metrics(account_id);
            CREATE INDEX IF NOT EXISTS idx_video_metrics_metric_type
                ON video_metrics(metric_type);
            CREATE INDEX IF NOT EXISTS idx_account_metrics_account_id
                ON account_metrics(account_id);
        """,
        MigrationVersion.V3_JOBS: """
            CREATE TABLE IF NOT EXISTS analytics_jobs (
                job_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                content_id TEXT,
                metric_types TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                error_message TEXT,
                retry_count INTEGER NOT NULL DEFAULT 0,
                priority INTEGER NOT NULL DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_analytics_jobs_status
                ON analytics_jobs(status);
            CREATE INDEX IF NOT EXISTS idx_analytics_jobs_account_id
                ON analytics_jobs(account_id);
        """,
    }

    def __init__(self, db_path: Optional[str] = None):
        """Initialize the repository.

        Args:
            db_path: Path to SQLite database file
        """
        from backend.common.resilience import SafeLogger
        self._logger = SafeLogger(logger)

        if db_path:
            self.db_path = db_path
        else:
            # Default path in data directory
            self.data_dir = Path("data")
            self.data_dir.mkdir(exist_ok=True)
            self.db_path = str(self.data_dir / "analytics.db")

        self._ensure_schema()

    def _get_connection(self) -> sqlite3.Connection:
        """Get a database connection with row factory."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        """Ensure database schema is up to date."""
        conn = self._get_connection()
        try:
            # Check if schema_migrations table exists first
            cursor = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
            )
            table_exists = cursor.fetchone() is not None

            # If table doesn't exist, create it and apply all migrations
            if not table_exists:
                conn.executescript(self.SCHEMA_VERSIONS[MigrationVersion.V1_INITIAL])
                self._record_migration(conn, MigrationVersion.V1_INITIAL)
                conn.commit()
            else:
                # Check current migration version and apply pending migrations
                current_version = self._get_migration_version(conn)

                for version in [MigrationVersion.V1_INITIAL, MigrationVersion.V2_INDEXES, MigrationVersion.V3_JOBS]:
                    if not self._is_migrated(conn, version):
                        self._logger.info(f"Applying migration {version.value}")
                        conn.executescript(self.SCHEMA_VERSIONS[version])
                        self._record_migration(conn, version)
                        conn.commit()
        finally:
            conn.close()

    def _get_migration_version(self, conn: sqlite3.Connection) -> Optional[str]:
        """Get the current migration version."""
        cursor = conn.execute(
            "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
        )
        row = cursor.fetchone()
        return row["version"] if row else None

    def _is_migrated(self, conn: sqlite3.Connection, version: MigrationVersion) -> bool:
        """Check if a migration has been applied."""
        cursor = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE version = ?",
            (version.value,)
        )
        return cursor.fetchone() is not None

    def _record_migration(self, conn: sqlite3.Connection, version: MigrationVersion) -> None:
        """Record a migration as applied."""
        conn.execute(
            "INSERT INTO schema_migrations (version) VALUES (?)",
            (version.value,)
        )

    # Video Metrics Methods

    def add_video_metrics(self, metrics: VideoMetrics) -> int:
        """Add video metrics to storage.

        Args:
            metrics: VideoMetrics to store

        Returns:
            Insertion ID
        """
        conn = self._get_connection()
        try:
            row = self._model_to_row(metrics)
            cursor = conn.execute(
                """INSERT INTO video_metrics
                   (metric_type, value, normalized_value, timestamp, content_id,
                    content_type, account_id, raw_data)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                row
            )
            conn.commit()
            return cursor.lastrowid
        finally:
            conn.close()

    def add_video_metrics_batch(self, metrics_list: List[VideoMetrics]) -> List[int]:
        """Add multiple video metrics in a batch.

        Args:
            metrics_list: List of VideoMetrics to store

        Returns:
            List of insertion IDs
        """
        conn = self._get_connection()
        ids = []
        try:
            for metrics in metrics_list:
                row = self._model_to_row(metrics)
                cursor = conn.execute(
                    """INSERT INTO video_metrics
                       (metric_type, value, normalized_value, timestamp, content_id,
                        content_type, account_id, raw_data)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    row
                )
                ids.append(cursor.lastrowid)
            conn.commit()
        finally:
            conn.close()
        return ids

    def get_video_metrics(
        self,
        content_id: str,
        metric_type: Optional[MetricType] = None,
        limit: int = 100,
    ) -> List[VideoMetrics]:
        """Retrieve video metrics from storage.

        Args:
            content_id: Content ID to filter by
            metric_type: Optional metric type filter
            limit: Maximum number of results

        Returns:
            List of VideoMetrics
        """
        conn = self._get_connection()
        try:
            query = """
                SELECT * FROM video_metrics
                WHERE content_id = ?
            """
            params = [content_id]

            if metric_type:
                query += " AND metric_type = ?"
                params.append(metric_type.value)

            query += " ORDER BY timestamp DESC LIMIT ?"
            params.append(limit)

            cursor = conn.execute(query, params)
            rows = cursor.fetchall()

            return [self._row_to_model(row) for row in rows]
        finally:
            conn.close()

    def update_video_metrics(
        self,
        content_id: str,
        metric_type: MetricType,
        normalized_value: float,
    ) -> int:
        """Update normalized value for existing metrics.

        Args:
            content_id: Content ID
            metric_type: Metric type
            normalized_value: New normalized value

        Returns:
            Number of rows updated
        """
        conn = self._get_connection()
        try:
            cursor = conn.execute(
                """UPDATE video_metrics
                   SET normalized_value = ?
                   WHERE content_id = ? AND metric_type = ?""",
                (normalized_value, content_id, metric_type.value)
            )
            conn.commit()
            return cursor.rowcount
        finally:
            conn.close()

    # Account Metrics Methods

    def add_account_metrics(self, metrics: AccountMetrics) -> int:
        """Add account metrics to storage.

        Args:
            metrics: AccountMetrics to store

        Returns:
            Insertion ID
        """
        conn = self._get_connection()
        try:
            cursor = conn.execute(
                """INSERT INTO account_metrics
                   (account_id, username, follower_count, following_count,
                    media_count, profile_views, website_clicks, email_contacts,
                    phone_contacts, insights, period_start, period_end, timezone)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    metrics.account_id,
                    metrics.username,
                    metrics.follower_count,
                    metrics.following_count,
                    metrics.media_count,
                    metrics.profile_views,
                    metrics.website_clicks,
                    metrics.email_contacts,
                    metrics.phone_contacts,
                    json.dumps({k.value: v for k, v in metrics.insights.items()}),
                    metrics.period_start.isoformat(),
                    metrics.period_end.isoformat(),
                    metrics.timezone,
                )
            )
            conn.commit()
            return cursor.lastrowid
        finally:
            conn.close()

    def get_account_metrics(
        self,
        account_id: str,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
    ) -> Optional[AccountMetrics]:
        """Retrieve account metrics from storage.

        Args:
            account_id: Account ID
            period_start: Optional period start filter
            period_end: Optional period end filter

        Returns:
            AccountMetrics or None if not found
        """
        conn = self._get_connection()
        try:
            query = "SELECT * FROM account_metrics WHERE account_id = ?"
            params = [account_id]

            if period_start:
                query += " AND period_start >= ?"
                params.append(period_start.isoformat())
            if period_end:
                query += " AND period_end <= ?"
                params.append(period_end.isoformat())

            query += " ORDER BY period_start DESC LIMIT 1"

            cursor = conn.execute(query, params)
            row = cursor.fetchone()

            return self._row_to_account_model(row) if row else None
        finally:
            conn.close()

    # Analytics Job Methods

    def add_job(self, job: AnalyticsJob) -> None:
        """Add an analytics job.

        Args:
            job: AnalyticsJob to store
        """
        conn = self._get_connection()
        try:
            row = self._job_to_row(job)
            conn.execute(
                """INSERT INTO analytics_jobs
                   (job_id, account_id, content_id, metric_types, status,
                    created_at, started_at, completed_at, error_message,
                    retry_count, priority)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                row
            )
            conn.commit()
        finally:
            conn.close()

    def get_job(self, job_id: str) -> Optional[AnalyticsJob]:
        """Get an analytics job by ID.

        Args:
            job_id: Job ID

        Returns:
            AnalyticsJob or None if not found
        """
        conn = self._get_connection()
        try:
            cursor = conn.execute(
                "SELECT * FROM analytics_jobs WHERE job_id = ?",
                (job_id,)
            )
            row = cursor.fetchone()
            return self._row_to_job(row) if row else None
        finally:
            conn.close()

    def update_job(self, job: AnalyticsJob) -> None:
        """Update an existing job.

        Args:
            job: AnalyticsJob with updated values
        """
        conn = self._get_connection()
        try:
            conn.execute(
                """UPDATE analytics_jobs SET
                   status = ?, started_at = ?, completed_at = ?, error_message = ?,
                   retry_count = ?, priority = ?
                   WHERE job_id = ?""",
                (
                    job.status.value,
                    job.started_at.isoformat() if job.started_at else None,
                    job.completed_at.isoformat() if job.completed_at else None,
                    job.error_message,
                    job.retry_count,
                    job.priority,
                    job.job_id,
                )
            )
            conn.commit()
        finally:
            conn.close()

    def delete_job(self, job_id: str) -> bool:
        """Delete a job.

        Args:
            job_id: Job ID to delete

        Returns:
            True if deleted, False if not found
        """
        conn = self._get_connection()
        try:
            cursor = conn.execute(
                "DELETE FROM analytics_jobs WHERE job_id = ?",
                (job_id,)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def query_jobs(
        self,
        account_id: Optional[str] = None,
        status: Optional[AnalyticsJobStatus] = None,
        limit: int = 100,
    ) -> List[AnalyticsJob]:
        """Query jobs with filters.

        Args:
            account_id: Optional account ID filter
            status: Optional status filter
            limit: Maximum results

        Returns:
            List of AnalyticsJobs
        """
        conn = self._get_connection()
        try:
            query = "SELECT * FROM analytics_jobs WHERE 1=1"
            params = []

            if account_id:
                query += " AND account_id = ?"
                params.append(account_id)
            if status:
                query += " AND status = ?"
                params.append(status.value)

            query += " ORDER BY created_at DESC LIMIT ?"
            params.append(limit)

            cursor = conn.execute(query, params)
            rows = cursor.fetchall()

            return [self._row_to_job(row) for row in rows]
        finally:
            conn.close()

    # Row-to-Model Conversion Methods

    def _row_to_model(self, row: sqlite3.Row) -> VideoMetrics:
        """Convert database row to VideoMetrics model."""
        metric_type = MetricType(row["metric_type"])
        content_type = ContentType(row["content_type"])

        return VideoMetrics(
            metric_type=metric_type,
            value=row["value"],
            normalized_value=row["normalized_value"],
            timestamp=datetime.fromisoformat(row["timestamp"]),
            content_id=row["content_id"],
            content_type=content_type,
            account_id=row["account_id"],
            raw_data=json.loads(row["raw_data"]) if row["raw_data"] else None,
        )

    def _row_to_account_model(self, row: sqlite3.Row) -> AccountMetrics:
        """Convert database row to AccountMetrics model."""
        insights_json = json.loads(row["insights"])
        insights = {MetricType(k): v for k, v in insights_json.items()}

        return AccountMetrics(
            account_id=row["account_id"],
            username=row["username"],
            follower_count=row["follower_count"],
            following_count=row["following_count"],
            media_count=row["media_count"],
            profile_views=row["profile_views"],
            website_clicks=row["website_clicks"],
            email_contacts=row["email_contacts"],
            phone_contacts=row["phone_contacts"],
            insights=insights,
            period_start=datetime.fromisoformat(row["period_start"]),
            period_end=datetime.fromisoformat(row["period_end"]),
            timezone=row["timezone"],
        )

    def _row_to_job(self, row: sqlite3.Row) -> AnalyticsJob:
        """Convert database row to AnalyticsJob model."""
        metric_types = [MetricType(m) for m in json.loads(row["metric_types"])]

        return AnalyticsJob(
            job_id=row["job_id"],
            account_id=row["account_id"],
            content_id=row["content_id"],
            metric_types=metric_types,
            status=AnalyticsJobStatus(row["status"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            started_at=datetime.fromisoformat(row["started_at"]) if row["started_at"] else None,
            completed_at=datetime.fromisoformat(row["completed_at"]) if row["completed_at"] else None,
            error_message=row["error_message"],
            retry_count=row["retry_count"],
            priority=row["priority"],
        )

    # Model-to-Row Conversion Methods

    def _model_to_row(self, metrics: VideoMetrics) -> tuple:
        """Convert VideoMetrics to database row tuple."""
        return (
            metrics.metric_type.value,
            metrics.value,
            metrics.normalized_value,
            metrics.timestamp.isoformat(),
            metrics.content_id,
            metrics.content_type.value,
            metrics.account_id,
            json.dumps(metrics.raw_data) if metrics.raw_data else None,
        )

    def _job_to_row(self, job: AnalyticsJob) -> tuple:
        """Convert AnalyticsJob to database row tuple."""
        return (
            job.job_id,
            job.account_id,
            job.content_id,
            json.dumps([m.value for m in job.metric_types]),
            job.status.value,
            job.created_at.isoformat(),
            job.started_at.isoformat() if job.started_at else None,
            job.completed_at.isoformat() if job.completed_at else None,
            job.error_message,
            job.retry_count,
            job.priority,
        )

    def clear_all_data(self) -> None:
        """Clear all analytics data. For testing only."""
        conn = self._get_connection()
        try:
            conn.execute("DELETE FROM video_metrics")
            conn.execute("DELETE FROM account_metrics")
            conn.execute("DELETE FROM analytics_jobs")
            conn.commit()
        finally:
            conn.close()