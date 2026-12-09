"""Database layer for publishing job tracking.

This module provides SQLite persistence for publishing jobs with proper
migrations and efficient querying for job status tracking.
"""

import sqlite3
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Iterator
from contextlib import contextmanager

from typing import TYPE_CHECKING

from .models import (
    PublishingJob,
    PublishingStatus,
    JobStatus,
    JobResult,
)

if TYPE_CHECKING:
    from backend.compliance.checker import ComplianceChecker
    from backend.compliance.models import ComplianceCheck, ComplianceStatus


class PublishingDatabase:
    """Database for storing publishing job information.

    Provides persistence for publishing jobs with proper schema migrations
    and efficient querying for job status tracking.

    Integrates with compliance checking to ensure content is compliant
    before publishing jobs are created.
    """

    def __init__(
        self,
        db_path: str = "data/publishing.db",
        compliance_checker: Optional["ComplianceChecker"] = None,
    ):
        """Initialize the publishing database.

        Args:
            db_path: Path to SQLite database file.
            compliance_checker: Optional ComplianceChecker instance for
                compliance validation before publishing jobs are added.
        """
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.compliance_checker = compliance_checker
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
                current_version = 1

            if current_version < 2:
                self._apply_migration_v2(conn)
                current_version = 2

            self._ensure_columns(conn)
            conn.commit()

    def _ensure_columns(self, conn: sqlite3.Connection) -> None:
        """Backfill optional columns on pre-existing databases without bumping schema version."""
        columns = {col[1] for col in conn.execute("PRAGMA table_info(publishing_jobs)").fetchall()}
        for col_name, col_type in (
            ("compliance_check_id", "TEXT"),
            ("platform", "TEXT"),
        ):
            if col_name not in columns:
                conn.execute(f"ALTER TABLE publishing_jobs ADD COLUMN {col_name} {col_type}")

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
        """Apply migration v1 - initial publishing_jobs table.

        Args:
            conn: Database connection.
        """
        conn.execute('''
            CREATE TABLE IF NOT EXISTS publishing_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_uuid TEXT UNIQUE NOT NULL,
                source_uuid TEXT NOT NULL,
                target_account TEXT NOT NULL,
                processed_path TEXT NOT NULL,
                caption TEXT,
                hashtags TEXT,
                location_id TEXT,
                thumbnail_url TEXT,
                ig_user_id TEXT,
                creation_id TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                attempt INTEGER NOT NULL DEFAULT 1,
                max_retries INTEGER NOT NULL DEFAULT 3,
                retry_delay_seconds INTEGER NOT NULL DEFAULT 60,
                result TEXT,
                error_code TEXT,
                error_message TEXT,
                error_context TEXT,
                uploaded_media_url TEXT,
                media_permalink TEXT,
                instagram_media_id TEXT,
                upload_response TEXT,
                publish_response TEXT,
                compliance_check_id TEXT,
                platform TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                started_at TIMESTAMP,
                completed_at TIMESTAMP,
                scheduled_publish_time TIMESTAMP
            )
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_uuid
            ON publishing_jobs(job_uuid)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_source
            ON publishing_jobs(source_uuid)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_account
            ON publishing_jobs(target_account)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_status
            ON publishing_jobs(status)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_created
            ON publishing_jobs(created_at)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_jobs_attempts
            ON publishing_jobs(attempt)
        ''')

        conn.execute('''
            INSERT INTO schema_migrations (version, description)
            VALUES (1, 'Initial publishing jobs schema')
        ''')
        conn.commit()

    def _apply_migration_v2(self, conn: sqlite3.Connection) -> None:
        """Apply migration v2 - add platform column.

        Migration v1 already includes platform in CREATE TABLE, so this
        migration only adds the version record for schema tracking.
        The column check ensures idempotency for databases created with
        migration v1 that include platform.

        Args:
            conn: Database connection.
        """
        # Check if migration v2 is already recorded (idempotent)
        existing = conn.execute(
            "SELECT version FROM schema_migrations WHERE version = 2"
        ).fetchone()
        if existing is not None:
            return  # Migration already applied

        # Check if platform column exists (might be in v1 schema already)
        columns = conn.execute("PRAGMA table_info(publishing_jobs)").fetchall()
        has_platform = any(col[1] == 'platform' for col in columns)
        if not has_platform:
            conn.execute('''
                ALTER TABLE publishing_jobs ADD COLUMN platform TEXT
            ''')

        conn.execute('''
            INSERT INTO schema_migrations (version, description)
            VALUES (2, 'Add platform column for compliance checking')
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

    def _row_to_model(self, row: sqlite3.Row) -> PublishingJob:
        """Convert database row to PublishingJob model.

        Args:
            row: Database row.

        Returns:
            PublishingJob instance.
        """
        data = dict(row)

        # Parse JSON fields
        if data.get('hashtags'):
            data['hashtags'] = json.loads(data['hashtags'])
        else:
            data['hashtags'] = []

        if data.get('upload_response'):
            data['upload_response'] = json.loads(data['upload_response'])
        else:
            data['upload_response'] = None

        if data.get('publish_response'):
            data['publish_response'] = json.loads(data['publish_response'])
        else:
            data['publish_response'] = None

        # Parse datetime fields
        for field in ['created_at', 'started_at', 'completed_at', 'scheduled_publish_time']:
            if data.get(field):
                try:
                    data[field] = datetime.fromisoformat(str(data[field]))
                except (ValueError, TypeError):
                    data[field] = None
            else:
                data[field] = None

        # Convert status enums
        if data.get('status'):
            data['status'] = JobStatus(data['status'])
        if data.get('result'):
            data['result'] = JobResult(data['result'])

        # Ensure required fields have defaults
        data['max_retries'] = data.get('max_retries', 3) or 3
        data['retry_delay_seconds'] = data.get('retry_delay_seconds', 60) or 60
        data['attempt'] = data.get('attempt', 1) or 1

        # Remove the id field from kwargs (it's used internally)
        job_id = data.pop('id')

        job = PublishingJob(**data)
        job.id = job_id

        return job

    def _model_to_row(self, job: PublishingJob) -> dict:
        """Convert PublishingJob model to database row dict.

        Args:
            job: PublishingJob instance.

        Returns:
            Dictionary with row data.
        """
        hashtags_json = json.dumps(job.hashtags) if job.hashtags else None

        upload_response_json = json.dumps(job.upload_response) if job.upload_response else None
        publish_response_json = json.dumps(job.publish_response) if job.publish_response else None

        error_data = None
        if job.error:
            error_data = json.dumps(job.error.model_dump(exclude_none=True)) if hasattr(job.error, 'model_dump') else None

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
            'ig_user_id': job.ig_user_id,
            'creation_id': job.creation_id,
            'status': job.status.value if job.status else 'pending',
            'attempt': job.attempt,
            'max_retries': job.max_retries,
            'retry_delay_seconds': job.retry_delay_seconds,
            'result': job.result.value if job.result else None,
            'error_code': job.error.code if job.error else None,
            'error_message': job.error.message if job.error else None,
            'error_context': error_data,
            'uploaded_media_url': job.posted_media_url,
            'media_permalink': job.media_permalink,
            'instagram_media_id': job.instagram_media_id,
            'upload_response': upload_response_json,
            'publish_response': publish_response_json,
            'compliance_check_id': job.compliance_check_id,
            'platform': job.platform,
            'created_at': job.created_at.isoformat() if isinstance(job.created_at, datetime) else job.created_at,
            'started_at': job.started_at.isoformat() if isinstance(job.started_at, datetime) else job.started_at,
            'completed_at': job.completed_at.isoformat() if isinstance(job.completed_at, datetime) else job.completed_at,
            'scheduled_publish_time': (
                job.scheduled_publish_time.isoformat()
                if isinstance(job.scheduled_publish_time, datetime)
                else job.scheduled_publish_time
            ),
        }

    def add(self, job: PublishingJob) -> PublishingJob:
        """Add a new publishing job to the database.

        Args:
            job: PublishingJob instance.

        Returns:
            The added job with id set.

        Raises:
            ValueError: If compliance check fails and job is blocked.
        """
        # Perform compliance check if compliance_checker is configured
        if self.compliance_checker is not None and job.platform:
            from backend.compliance.checker import ComplianceChecker
            from backend.compliance.models import ComplianceStatus

            check = self.compliance_checker.check_source(
                source_uuid=job.source_uuid,
                platform=job.platform
            )

            # Store the compliance check ID
            job.compliance_check_id = check.id

            # Handle different compliance statuses
            if check.status == ComplianceStatus.BLOCKED:
                # BLOCKED status prevents publishing unless override is approved
                if not check.override_approved:
                    raise ValueError(
                        f"Publishing job blocked by compliance check: {check.blocking_reason}"
                    )

            elif check.status == ComplianceStatus.REQUIRE_APPROVAL:
                # REQUIRE_APPROVAL requires explicit approval before execution
                # Create job with PENDING_APPROVAL status - cannot execute until approved
                job.status = JobStatus.PENDING_APPROVAL
                if job.compliance_check_id is None:
                    job.compliance_check_id = check.id

            elif check.status == ComplianceStatus.WARN:
                # WARN: Configurable behavior - by default requires approval
                # If permit_warn_proceeding is False (default), job waits for approval
                # If permit_warn_proceeding is True, job proceeds normally with caution
                if not check.should_permit_warn_proceeding():
                    job.status = JobStatus.PENDING_APPROVAL
                if job.compliance_check_id is None:
                    job.compliance_check_id = check.id

            elif check.status == ComplianceStatus.IDENTITY_UNKNOWN:
                # IDENTITY_UNKNOWN: Source identity/ownership cannot be verified
                # Default behavior: Set to PENDING_APPROVAL unless explicitly configured
                # to allow proceeding via compliance policy (permit_identity_unknown)
                if not check.should_permit_identity_unknown():
                    job.status = JobStatus.PENDING_APPROVAL
                if job.compliance_check_id is None:
                    job.compliance_check_id = check.id

        row = self._model_to_row(job)

        with self._get_connection() as conn:
            conn.execute('''
                INSERT INTO publishing_jobs (
                    job_uuid, source_uuid, target_account, processed_path,
                    caption, hashtags, location_id, thumbnail_url,
                    ig_user_id, creation_id, status, attempt,
                    max_retries, retry_delay_seconds, result,
                    error_code, error_message, error_context,
                    uploaded_media_url, media_permalink, instagram_media_id,
                    upload_response, publish_response, created_at, started_at, completed_at,
                    scheduled_publish_time, compliance_check_id, platform
                ) VALUES (
                    :job_uuid, :source_uuid, :target_account, :processed_path,
                    :caption, :hashtags, :location_id, :thumbnail_url,
                    :ig_user_id, :creation_id, :status, :attempt,
                    :max_retries, :retry_delay_seconds, :result,
                    :error_code, :error_message, :error_context,
                    :uploaded_media_url, :media_permalink, :instagram_media_id,
                    :upload_response, :publish_response, :created_at, :started_at, :completed_at,
                    :scheduled_publish_time, :compliance_check_id, :platform
                )
            ''', row)
            conn.commit()

            # Get the generated id
            generated_id = conn.execute(
                'SELECT id FROM publishing_jobs WHERE job_uuid = ?',
                (job.job_uuid,)
            ).fetchone()[0]
            job.id = generated_id

        return job

    def update(self, job: PublishingJob) -> PublishingJob:
        """Update an existing publishing job.

        Args:
            job: PublishingJob instance with id set.

        Returns:
            The updated job.
        """
        if job.id is None:
            raise ValueError("Cannot update job without id")

        row = self._model_to_row(job)

        with self._get_connection() as conn:
            conn.execute('''
                UPDATE publishing_jobs SET
                    source_uuid = :source_uuid,
                    target_account = :target_account,
                    processed_path = :processed_path,
                    caption = :caption,
                    hashtags = :hashtags,
                    location_id = :location_id,
                    thumbnail_url = :thumbnail_url,
                    ig_user_id = :ig_user_id,
                    creation_id = :creation_id,
                    status = :status,
                    attempt = :attempt,
                    max_retries = :max_retries,
                    retry_delay_seconds = :retry_delay_seconds,
                    result = :result,
                    error_code = :error_code,
                    error_message = :error_message,
                    error_context = :error_context,
                    uploaded_media_url = :uploaded_media_url,
                    media_permalink = :media_permalink,
                    instagram_media_id = :instagram_media_id,
                    upload_response = :upload_response,
                    publish_response = :publish_response,
                    compliance_check_id = :compliance_check_id,
                    platform = :platform,
                    created_at = :created_at,
                    started_at = :started_at,
                    completed_at = :completed_at,
                    scheduled_publish_time = :scheduled_publish_time
                WHERE id = :id
            ''', row)
            conn.commit()

        return job

    def get_by_uuid(self, job_uuid: str) -> Optional[PublishingJob]:
        """Get a publishing job by UUID.

        Args:
            job_uuid: Job UUID.

        Returns:
            PublishingJob or None.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM publishing_jobs WHERE job_uuid = ?', (job_uuid,)
            ).fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def get_by_id(self, job_id: int) -> Optional[PublishingJob]:
        """Get a publishing job by ID.

        Args:
            job_id: Job ID.

        Returns:
            PublishingJob or None.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM publishing_jobs WHERE id = ?', (job_id,)
            ).fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def get_by_source(self, source_uuid: str) -> List[PublishingJob]:
        """Get all jobs for a source video.

        Args:
            source_uuid: Source video UUID.

        Returns:
            List of PublishingJob instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM publishing_jobs WHERE source_uuid = ?',
                (source_uuid,)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_by_target_account(self, account: str) -> List[PublishingJob]:
        """Get all jobs for a target account.

        Args:
            account: Target account handle.

        Returns:
            List of PublishingJob instances.
        """
        normalized = account.lstrip('@').lower()
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM publishing_jobs WHERE target_account = ?',
                (normalized,)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_by_status(self, status: JobStatus) -> List[PublishingJob]:
        """Get all jobs with a specific status.

        Args:
            status: Job status to filter by.

        Returns:
            List of PublishingJob instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM publishing_jobs WHERE status = ?',
                (status.value,)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_pending_jobs(self) -> List[PublishingJob]:
        """Get all pending or in-progress jobs.

        Returns:
            List of PublishingJob instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute('''
                SELECT * FROM publishing_jobs
                WHERE status IN ('pending', 'pending_approval', 'uploading', 'upload_complete', 'processing')
                ORDER BY created_at ASC
            ''').fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_jobs_by_status(
        self,
        statuses: List[JobStatus],
        limit: int = 100,
    ) -> List[PublishingJob]:
        """Get jobs with any of the specified statuses.

        Args:
            statuses: List of statuses to filter by.
            limit: Maximum number of jobs to return.

        Returns:
            List of PublishingJob instances.
        """
        if not statuses:
            return []

        status_values = tuple(s.value for s in statuses)
        placeholders = ', '.join('?' * len(statuses))

        with self._get_connection() as conn:
            query = f'''
                SELECT * FROM publishing_jobs
                WHERE status IN ({placeholders})
                ORDER BY created_at DESC
                LIMIT ?
            '''
            rows = conn.execute(query, status_values + (limit,)).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_recent_jobs(self, limit: int = 50, account: Optional[str] = None) -> List[PublishingJob]:
        """Get recent jobs, optionally filtered by account.

        Args:
            limit: Maximum number of jobs to return.
            account: Optional account handle to filter by.

        Returns:
            List of PublishingJob instances.
        """
        with self._get_connection() as conn:
            if account:
                normalized = account.lstrip('@').lower()
                rows = conn.execute('''
                    SELECT * FROM publishing_jobs
                    WHERE target_account = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                ''', (normalized, limit)).fetchall()
            else:
                rows = conn.execute('''
                    SELECT * FROM publishing_jobs
                    ORDER BY created_at DESC
                    LIMIT ?
                ''', (limit,)).fetchall()
            return [self._row_to_model(row) for row in rows]

    def get_completed_jobs(self, limit: int = 100) -> List[PublishingJob]:
        """Get all completed jobs.

        Args:
            limit: Maximum number of jobs to return.

        Returns:
            List of PublishingJob instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute('''
                SELECT * FROM publishing_jobs
                WHERE status IN ('published', 'failed', 'cancelled')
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
                FROM publishing_jobs
                GROUP BY status
            ''').fetchall()
            return {row['status']: row['count'] for row in result}

    def delete(self, job_uuid: str) -> bool:
        """Delete a publishing job by UUID.

        Args:
            job_uuid: Job UUID.

        Returns:
            True if deleted, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.execute(
                'DELETE FROM publishing_jobs WHERE job_uuid = ?', (job_uuid,)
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
                DELETE FROM publishing_jobs
                WHERE status IN ('published', 'failed', 'cancelled')
            ''')
            conn.commit()
            return cursor.rowcount

    def clear_all(self) -> int:
        """Delete all jobs.

        Returns:
            Number of deleted jobs.
        """
        with self._get_connection() as conn:
            cursor = conn.execute('DELETE FROM publishing_jobs')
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
                'DELETE FROM publishing_jobs WHERE source_uuid = ?', (source_uuid,)
            )
            conn.commit()
            return cursor.rowcount