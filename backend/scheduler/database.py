"""Database layer for scheduler job tracking.

This module provides SQLite persistence for scheduler jobs with proper
migrations and efficient querying for job status tracking.
"""

import sqlite3
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, List, Iterator, Dict, Any
from contextlib import contextmanager

from .models import (
    SchedulerJob,
    SchedulerJobStatus,
    SchedulerJobResult,
)


class SchedulerDatabase:
    """Database for storing scheduler job information.

    Provides persistence for scheduler jobs with proper schema migrations
    and efficient querying for job status tracking.
    """

    def __init__(self, db_path: str = "data/scheduler.db"):
        """Initialize the scheduler database.

        Args:
            db_path: Path to SQLite database file.
        """
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        """Initialize the database schema with migrations."""
        with self._get_connection() as conn:
            # Create migrations table if not exists
            conn.execute('''
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    description TEXT
                )
            ''')

            # Check current migration version
            current_version = self._get_current_version(conn)

            # Apply migrations
            if current_version < 1:
                self._apply_migration_v1(conn)

            if current_version < 2:
                self._apply_migration_v2(conn)

            if current_version < 3:
                self._apply_migration_v3(conn)

            conn.commit()

    def _get_current_version(self, conn: sqlite3.Connection) -> int:
        """Get current migration version.

        Args:
            conn: Database connection.

        Returns:
            Current migration version.
        """
        result = conn.execute(
            "SELECT MAX(version) FROM schema_migrations"
        ).fetchone()
        return result[0] if result and result[0] is not None else 0

    def _apply_migration_v1(self, conn: sqlite3.Connection) -> None:
        """Apply migration v1 - initial scheduler_jobs table.

        Args:
            conn: Database connection.
        """
        conn.execute('''
            CREATE TABLE IF NOT EXISTS scheduler_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_uuid TEXT UNIQUE NOT NULL,
                source_uuid TEXT NOT NULL,
                target_account TEXT NOT NULL,
                processed_path TEXT NOT NULL,
                caption TEXT,
                hashtags TEXT,
                location_id TEXT,
                thumbnail_url TEXT,
                scheduled_time TIMESTAMP NOT NULL,
                actual_start_time TIMESTAMP,
                completed_at TIMESTAMP,
                max_retries INTEGER NOT NULL DEFAULT 3,
                retry_policy TEXT NOT NULL DEFAULT 'exponential',
                base_retry_delay_seconds INTEGER NOT NULL DEFAULT 60,
                max_retry_delay_seconds INTEGER NOT NULL DEFAULT 3600,
                status TEXT NOT NULL DEFAULT 'scheduled',
                attempt INTEGER NOT NULL DEFAULT 1,
                result TEXT,
                error_message TEXT,
                error_code TEXT,
                posted_media_url TEXT,
                media_permalink TEXT,
                instagram_media_id TEXT,
                account_validated INTEGER NOT NULL DEFAULT 0,
                account_validation_error TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_uuid
            ON scheduler_jobs(job_uuid)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_scheduled
            ON scheduler_jobs(scheduled_time)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_account
            ON scheduler_jobs(target_account)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_status
            ON scheduler_jobs(status)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_created
            ON scheduler_jobs(created_at)
        ''')

        conn.execute('''
            INSERT INTO schema_migrations (version, description)
            VALUES (1, 'Initial scheduler jobs schema')
        ''')

    def _apply_migration_v2(self, conn: sqlite3.Connection) -> None:
        """Apply migration v2 - add due_jobs index for efficient polling.

        Args:
            conn: Database connection.
        """
        # Add index for efficient lookup of due jobs
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_due
            ON scheduler_jobs(scheduled_time, status)
            WHERE status = 'scheduled'
        ''')

        conn.execute('''
            INSERT INTO schema_migrations (version, description)
            VALUES (2, 'Add due_jobs index for efficient polling')
        ''')

    def _apply_migration_v3(self, conn: sqlite3.Connection) -> None:
        """Apply migration v3 - add timezone support columns.

        Args:
            conn: Database connection.
        """
        # Add columns for timezone support
        conn.execute('''
            ALTER TABLE scheduler_jobs
            ADD COLUMN scheduling_timezone TEXT DEFAULT NULL
        ''')

        conn.execute('''
            ALTER TABLE scheduler_jobs
            ADD COLUMN original_local_time TIMESTAMP DEFAULT NULL
        ''')

        conn.execute('''
            INSERT INTO schema_migrations (version, description)
            VALUES (3, 'Add timezone support columns for local time round-trip')
        ''')

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        """Get a database connection.

        Yields:
            SQLite connection object.
        """
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _row_to_model(self, row: sqlite3.Row) -> SchedulerJob:
        """Convert database row to SchedulerJob model.

        Args:
            row: Database row.

        Returns:
            SchedulerJob instance.
        """
        data = dict(row)

        # Parse JSON fields
        if data.get('hashtags'):
            data['hashtags'] = json.loads(data['hashtags'])
        else:
            data['hashtags'] = []

        # Parse status enums
        if data.get('status'):
            data['status'] = SchedulerJobStatus(data['status'])
        if data.get('result'):
            data['result'] = SchedulerJobResult(data['result'])
        if data.get('retry_policy'):
            from .models import RetryPolicy
            data['retry_policy'] = RetryPolicy(data['retry_policy'])

        # Parse boolean
        if 'account_validated' in data:
            data['account_validated'] = bool(data['account_validated'])

        # Parse scheduled_time, actual_start_time, completed_at, created_at (UTC-aware)
        for field in ['scheduled_time', 'actual_start_time', 'completed_at', 'created_at']:
            if data.get(field):
                try:
                    parsed = datetime.fromisoformat(str(data[field]))
                    # Ensure timezone-aware (assume UTC if naive)
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    data[field] = parsed
                except (ValueError, TypeError):
                    data[field] = None
            else:
                if field == 'scheduled_time':
                    # scheduled_time is required, set to now if missing (UTC)
                    data[field] = datetime.now(timezone.utc)
                else:
                    data[field] = None

        # Parse original_local_time (should remain naive as it's the original local time)
        if data.get('original_local_time'):
            try:
                parsed = datetime.fromisoformat(str(data['original_local_time']))
                # Keep as naive - this is the original local time before conversion
                if parsed.tzinfo is not None:
                    parsed = parsed.replace(tzinfo=None)
                data['original_local_time'] = parsed
            except (ValueError, TypeError):
                data['original_local_time'] = None
        else:
            data['original_local_time'] = None

        # Remove the id field from kwargs (it's used internally)
        job_id = data.pop('id')

        job = SchedulerJob(**data)
        job.id = job_id

        return job

    def _model_to_row(self, job: SchedulerJob) -> dict:
        """Convert SchedulerJob model to database row dict.

        Args:
            job: SchedulerJob instance.

        Returns:
            Dictionary with row data.
        """
        hashtags_json = json.dumps(job.hashtags) if job.hashtags else None

        def normalize_datetime(dt):
            """Normalize datetime to UTC ISO string for SQLite storage without adapter warnings."""
            if dt is None:
                return None
            if dt.tzinfo is None:
                # Naive datetime - assume UTC
                return dt.replace(tzinfo=timezone.utc).isoformat(sep=' ')
            # Convert to UTC
            return dt.astimezone(timezone.utc).isoformat(sep=' ')

        return {
            'id': job.id,
            'job_uuid': job.job_uuid,
            'source_uuid': job.source_uuid,
            'target_account': job.target_account,
            'processed_path': job.processed_path,
            'caption': job.caption or '',
            'hashtags': hashtags_json,
            'location_id': job.location_id,
            'thumbnail_url': job.thumbnail_url,
            'scheduled_time': normalize_datetime(job.scheduled_time),
            'actual_start_time': normalize_datetime(job.actual_start_time),
            'completed_at': normalize_datetime(job.completed_at),
            'max_retries': job.max_retries,
            'retry_policy': job.retry_policy.value,
            'base_retry_delay_seconds': job.base_retry_delay_seconds,
            'max_retry_delay_seconds': job.max_retry_delay_seconds,
            'status': job.status.value,
            'attempt': job.attempt,
            'result': job.result.value if job.result else None,
            'error_message': job.error_message,
            'error_code': job.error_code,
            'posted_media_url': job.posted_media_url,
            'media_permalink': job.media_permalink,
            'instagram_media_id': job.instagram_media_id,
            'account_validated': 1 if job.account_validated else 0,
            'account_validation_error': job.account_validation_error,
            'scheduling_timezone': job.scheduling_timezone,
            'original_local_time': (
                job.original_local_time.isoformat(sep=' ')
                if isinstance(job.original_local_time, datetime)
                else job.original_local_time
            ),
            'created_at': normalize_datetime(job.created_at),
        }

    def add(self, job: SchedulerJob) -> SchedulerJob:
        """Add a new scheduler job to the database.

        Args:
            job: SchedulerJob instance.

        Returns:
            The added job with id set.
        """
        row = self._model_to_row(job)

        with self._get_connection() as conn:
            conn.execute('''
                INSERT INTO scheduler_jobs (
                    job_uuid, source_uuid, target_account, processed_path,
                    caption, hashtags, location_id, thumbnail_url,
                    scheduled_time, actual_start_time, completed_at,
                    max_retries, retry_policy, base_retry_delay_seconds,
                    max_retry_delay_seconds, status, attempt, result,
                    error_message, error_code, posted_media_url, media_permalink,
                    instagram_media_id, account_validated, account_validation_error,
                    scheduling_timezone, original_local_time, created_at
                ) VALUES (
                    :job_uuid, :source_uuid, :target_account, :processed_path,
                    :caption, :hashtags, :location_id, :thumbnail_url,
                    :scheduled_time, :actual_start_time, :completed_at,
                    :max_retries, :retry_policy, :base_retry_delay_seconds,
                    :max_retry_delay_seconds, :status, :attempt, :result,
                    :error_message, :error_code, :posted_media_url, :media_permalink,
                    :instagram_media_id, :account_validated, :account_validation_error,
                    :scheduling_timezone, :original_local_time, :created_at
                )
            ''', row)
            conn.commit()

            # Get the generated id
            generated_id = conn.execute(
                'SELECT id FROM scheduler_jobs WHERE job_uuid = ?',
                (job.job_uuid,)
            ).fetchone()[0]
            job.id = generated_id

        return job

    def update(self, job: SchedulerJob) -> SchedulerJob:
        """Update an existing scheduler job.

        Args:
            job: SchedulerJob instance with id set.

        Returns:
            The updated job.
        """
        if job.id is None:
            raise ValueError("Cannot update job without id")

        row = self._model_to_row(job)

        with self._get_connection() as conn:
            conn.execute('''
                UPDATE scheduler_jobs SET
                    source_uuid = :source_uuid,
                    target_account = :target_account,
                    processed_path = :processed_path,
                    caption = :caption,
                    hashtags = :hashtags,
                    location_id = :location_id,
                    thumbnail_url = :thumbnail_url,
                    scheduled_time = :scheduled_time,
                    actual_start_time = :actual_start_time,
                    completed_at = :completed_at,
                    max_retries = :max_retries,
                    retry_policy = :retry_policy,
                    base_retry_delay_seconds = :base_retry_delay_seconds,
                    max_retry_delay_seconds = :max_retry_delay_seconds,
                    status = :status,
                    attempt = :attempt,
                    result = :result,
                    error_message = :error_message,
                    error_code = :error_code,
                    posted_media_url = :posted_media_url,
                    media_permalink = :media_permalink,
                    instagram_media_id = :instagram_media_id,
                    account_validated = :account_validated,
                    account_validation_error = :account_validation_error,
                    scheduling_timezone = :scheduling_timezone,
                    original_local_time = :original_local_time,
                    created_at = :created_at
                WHERE id = :id
            ''', row)
            conn.commit()

        return job

    def get_by_uuid(self, job_uuid: str) -> Optional[SchedulerJob]:
        """Get a scheduler job by UUID.

        Args:
            job_uuid: Job UUID.

        Returns:
            SchedulerJob or None.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM scheduler_jobs WHERE job_uuid = ?', (job_uuid,)
            ).fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def get_by_id(self, job_id: int) -> Optional[SchedulerJob]:
        """Get a scheduler job by ID.

        Args:
            job_id: Job ID.

        Returns:
            SchedulerJob or None.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM scheduler_jobs WHERE id = ?', (job_id,)
            ).fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def get_by_source(self, source_uuid: str) -> List[SchedulerJob]:
        """Get all jobs for a source video.

        Args:
            source_uuid: Source video UUID.

        Returns:
            List of SchedulerJob instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM scheduler_jobs WHERE source_uuid = ?',
                (source_uuid,)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_by_target_account(self, account: str) -> List[SchedulerJob]:
        """Get all jobs for a target account.

        Args:
            account: Target account handle.

        Returns:
            List of SchedulerJob instances.
        """
        normalized = account.lstrip('@').lower()
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM scheduler_jobs WHERE target_account = ?',
                (normalized,)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_by_status(self, status: SchedulerJobStatus) -> List[SchedulerJob]:
        """Get all jobs with a specific status.

        Args:
            status: Job status to filter by.

        Returns:
            List of SchedulerJob instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM scheduler_jobs WHERE status = ?',
                (status.value,)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_due_jobs(self, limit: int = 100) -> List[SchedulerJob]:
        """Get jobs that are due for execution.

        Returns jobs where scheduled_time <= now and status == scheduled.

        Args:
            limit: Maximum number of jobs to return.

        Returns:
            List of SchedulerJob instances ordered by scheduled_time.
        """
        now = datetime.now(timezone.utc).isoformat(sep=' ')
        with self._get_connection() as conn:
            rows = conn.execute('''
                SELECT * FROM scheduler_jobs
                WHERE status = 'scheduled'
                AND scheduled_time <= ?
                ORDER BY scheduled_time ASC
                LIMIT ?
            ''', (now, limit)).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_pending_jobs(self) -> List[SchedulerJob]:
        """Get all jobs that are queued or running.

        Returns:
            List of SchedulerJob instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute('''
                SELECT * FROM scheduler_jobs
                WHERE status IN ('queued', 'running')
                ORDER BY created_at ASC
            ''').fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_jobs_by_status(
        self,
        statuses: List[SchedulerJobStatus],
        limit: int = 100,
    ) -> List[SchedulerJob]:
        """Get jobs with any of the specified statuses.

        Args:
            statuses: List of statuses to filter by.
            limit: Maximum number of jobs to return.

        Returns:
            List of SchedulerJob instances.
        """
        if not statuses:
            return []

        status_values = tuple(s.value for s in statuses)
        placeholders = ', '.join('?' * len(statuses))

        with self._get_connection() as conn:
            query = f'''
                SELECT * FROM scheduler_jobs
                WHERE status IN ({placeholders})
                ORDER BY created_at DESC
                LIMIT ?
            '''
            rows = conn.execute(query, status_values + (limit,)).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_recent_jobs(self, limit: int = 50, account: Optional[str] = None) -> List[SchedulerJob]:
        """Get recent jobs, optionally filtered by account.

        Args:
            limit: Maximum number of jobs to return.
            account: Optional account handle to filter by.

        Returns:
            List of SchedulerJob instances, most recent first.
        """
        with self._get_connection() as conn:
            if account:
                normalized = account.lstrip('@').lower()
                rows = conn.execute('''
                    SELECT * FROM scheduler_jobs
                    WHERE target_account = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                ''', (normalized, limit)).fetchall()
            else:
                rows = conn.execute('''
                    SELECT * FROM scheduler_jobs
                    ORDER BY created_at DESC
                    LIMIT ?
                ''', (limit,)).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_completed_jobs(self, limit: int = 100) -> List[SchedulerJob]:
        """Get all completed jobs.

        Args:
            limit: Maximum number of jobs to return.

        Returns:
            List of SchedulerJob instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute('''
                SELECT * FROM scheduler_jobs
                WHERE status IN ('completed', 'failed', 'cancelled')
                ORDER BY completed_at DESC
                LIMIT ?
            ''', (limit,)).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_job_stats(self) -> Dict[str, int]:
        """Get statistics about jobs.

        Returns:
            Dictionary with count by status.
        """
        with self._get_connection() as conn:
            result = conn.execute('''
                SELECT status, COUNT(*) as count
                FROM scheduler_jobs
                GROUP BY status
            ''').fetchall()
            stats = {row['status']: row['count'] for row in result}

            # Ensure all statuses are present
            for status in SchedulerJobStatus:
                if status.value not in stats:
                    stats[status.value] = 0

            return stats

    def get_account_stats(self) -> Dict[str, int]:
        """Get job counts by target account.

        Returns:
            Dictionary with account handle as key and job count as value.
        """
        with self._get_connection() as conn:
            result = conn.execute('''
                SELECT target_account, COUNT(*) as count
                FROM scheduler_jobs
                GROUP BY target_account
                ORDER BY count DESC
            ''').fetchall()
            return {row['target_account']: row['count'] for row in result}

    def delete(self, job_uuid: str) -> bool:
        """Delete a scheduler job by UUID.

        Args:
            job_uuid: Job UUID.

        Returns:
            True if deleted, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.execute(
                'DELETE FROM scheduler_jobs WHERE job_uuid = ?', (job_uuid,)
            )
            conn.commit()
            return cursor.rowcount > 0

    def clear_completed(self) -> int:
        """Delete all completed jobs.

        Returns:
            Number of deleted jobs.
        """
        with self._get_connection() as conn:
            cursor = conn.execute('''
                DELETE FROM scheduler_jobs
                WHERE status IN ('completed', 'failed', 'cancelled')
            ''')
            conn.commit()
            return cursor.rowcount

    def clear_scheduled(self) -> int:
        """Delete all scheduled jobs (not yet run).

        Returns:
            Number of deleted jobs.
        """
        with self._get_connection() as conn:
            cursor = conn.execute('''
                DELETE FROM scheduler_jobs
                WHERE status = 'scheduled'
            ''')
            conn.commit()
            return cursor.rowcount

    def clear_all(self) -> int:
        """Delete all jobs.

        Returns:
            Number of deleted jobs.
        """
        with self._get_connection() as conn:
            cursor = conn.execute('DELETE FROM scheduler_jobs')
            conn.commit()
            return cursor.rowcount

    def delete_by_source(self, source_uuid: str) -> int:
        """Delete all jobs for a source.

        Args:
            source_uuid: Source UUID.

        Returns:
            Number of deleted jobs.
        """
        with self._get_connection() as conn:
            cursor = conn.execute(
                'DELETE FROM scheduler_jobs WHERE source_uuid = ?', (source_uuid,)
            )
            conn.commit()
            return cursor.rowcount

    def delete_by_target_account(self, account: str) -> int:
        """Delete all jobs for a target account.

        Args:
            account: Target account handle.

        Returns:
            Number of deleted jobs.
        """
        normalized = account.lstrip('@').lower()
        with self._get_connection() as conn:
            cursor = conn.execute(
                'DELETE FROM scheduler_jobs WHERE target_account = ?', (normalized,)
            )
            conn.commit()
            return cursor.rowcount

    def get_next_due_job_for_account(self, account: str) -> Optional[SchedulerJob]:
        """Get the next due job for a specific account.

        Args:
            account: Account handle.

        Returns:
            Next due SchedulerJob or None.
        """
        normalized = account.lstrip('@').lower()
        now = datetime.now(timezone.utc).isoformat(sep=' ')
        with self._get_connection() as conn:
            row = conn.execute('''
                SELECT * FROM scheduler_jobs
                WHERE target_account = ?
                AND status = 'scheduled'
                AND scheduled_time <= ?
                ORDER BY scheduled_time ASC
                LIMIT 1
            ''', (normalized, now)).fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def check_existing_job(
        self,
        source_uuid: str,
        target_account: str,
        scheduled_time: Optional[datetime] = None,
    ) -> Optional[SchedulerJob]:
        """Check for existing jobs to prevent duplicates.

        Args:
            source_uuid: Source video UUID.
            target_account: Target account handle.
            scheduled_time: Optional scheduled time for exact match.

        Returns:
            Existing SchedulerJob if found, None otherwise.
        """
        normalized = target_account.lstrip('@').lower()

        with self._get_connection() as conn:
            if scheduled_time:
                sched_str = (
                    scheduled_time.astimezone(timezone.utc).isoformat(sep=' ')
                    if isinstance(scheduled_time, datetime) and scheduled_time.tzinfo is not None
                    else (
                        scheduled_time.replace(tzinfo=timezone.utc).isoformat(sep=' ')
                        if isinstance(scheduled_time, datetime)
                        else scheduled_time
                    )
                )
                row = conn.execute('''
                    SELECT * FROM scheduler_jobs
                    WHERE source_uuid = ?
                    AND target_account = ?
                    AND scheduled_time = ?
                ''', (source_uuid, normalized, sched_str)).fetchone()
            else:
                row = conn.execute('''
                    SELECT * FROM scheduler_jobs
                    WHERE source_uuid = ?
                    AND target_account = ?
                    AND status IN ('scheduled', 'queued', 'running')
                ''', (source_uuid, normalized)).fetchone()

            if row:
                return self._row_to_model(row)
        return None