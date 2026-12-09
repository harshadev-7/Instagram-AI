"""Source registry for managing video source records.

This module provides persistence and query capabilities for VideoSource models.
"""

import sqlite3
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Iterator
from contextlib import contextmanager

from .models import VideoSource

# Import for type hints (avoid circular import)
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from backend.compliance.checker import ComplianceChecker
    from backend.compliance.models import ComplianceCheck, ComplianceStatus


class SourceRegistry:
    """Registry for storing and querying video sources in SQLite."""

    def __init__(
        self,
        db_path: str = "data/source_manager.db",
        compliance_checker: Optional['ComplianceChecker'] = None,
    ):
        """Initialize the source registry.

        Args:
            db_path: Path to SQLite database file.
            compliance_checker: Optional ComplianceChecker instance for
                compliance validation before adding sources.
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
            if current_version < 2:
                self._apply_migration_v2(conn)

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
        """Apply migration v1 - initial video_sources schema.

        Creates the video_sources table with compliance_check_id column.
        """
        conn.execute('''
            CREATE TABLE IF NOT EXISTS video_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                uuid TEXT UNIQUE NOT NULL,
                source_url TEXT,
                platform TEXT NOT NULL DEFAULT 'unknown',
                target_account TEXT NOT NULL,
                technical_accessibility TEXT NOT NULL DEFAULT 'unknown',
                accessibility_checked_at TEXT,
                accessibility_details TEXT,
                rights_status TEXT NOT NULL DEFAULT 'unknown',
                download_permission TEXT NOT NULL DEFAULT 'unknown',
                edit_permission TEXT NOT NULL DEFAULT 'unknown',
                publish_permission TEXT NOT NULL DEFAULT 'unknown',
                rights_confirmed_by TEXT,
                rights_confirmed_at TEXT,
                rights_notes TEXT,
                acquisition_method TEXT,
                acquisition_status TEXT NOT NULL DEFAULT 'pending',
                local_path TEXT,
                file_size_bytes INTEGER,
                file_hash_sha256 TEXT,
                acquisition_error TEXT,
                metadata TEXT,
                analysis_report_path TEXT,
                original_filename TEXT,
                downloaded_at TEXT,
                compliance_check_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_video_sources_uuid
            ON video_sources(uuid)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_video_sources_platform
            ON video_sources(platform)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_video_sources_target
            ON video_sources(target_account)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_video_sources_status
            ON video_sources(acquisition_status)
        ''')
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(video_sources)").fetchall()
        }
        if 'compliance_check_id' not in cols:
            conn.execute('ALTER TABLE video_sources ADD COLUMN compliance_check_id TEXT')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_video_sources_compliance
            ON video_sources(compliance_check_id)
        ''')

        conn.execute('''
            INSERT INTO schema_migrations (version, description)
            VALUES (1, 'Initial video_sources schema with compliance check integration')
        ''')

    def _apply_migration_v2(self, conn: sqlite3.Connection) -> None:
        """Apply migration v2 - no-op for forward compatibility.

        This migration is reserved for future schema changes and serves as
        a marker for the current schema version. Databases created with
        migration v1 will skip this migration.
        """
        conn.execute('''
            INSERT INTO schema_migrations (version, description)
            VALUES (2, 'Schema version marker - no changes needed')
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

    def _row_to_model(self, row: sqlite3.Row) -> VideoSource:
        """Convert a database row to a VideoSource model.

        Args:
            row: Database row.

        Returns:
            VideoSource instance.
        """
        data = dict(row)

        # Parse JSON fields - convert None to {} for dict fields
        if data.get('accessibility_details'):
            data['accessibility_details'] = json.loads(data['accessibility_details'])
        else:
            data['accessibility_details'] = {}

        if data.get('metadata'):
            data['metadata'] = json.loads(data['metadata'])
        else:
            data['metadata'] = {}

        # Parse datetime fields
        for field in ['accessibility_checked_at', 'rights_confirmed_at', 'downloaded_at', 'created_at', 'updated_at']:
            if data.get(field):
                data[field] = datetime.fromisoformat(data[field].replace('Z', '+00:00').replace('+00:00', ''))

        # Parse path fields
        for field in ['local_path', 'analysis_report_path']:
            if data.get(field):
                data[field] = Path(data[field])

        return VideoSource(**data)

    def _model_to_row(self, source: VideoSource) -> dict:
        """Convert a VideoSource model to a row dict for database operations.

        Args:
            source: VideoSource instance.

        Returns:
            Dictionary with row data.
        """
        return {
            'id': source.id,
            'uuid': source.uuid,
            'source_url': str(source.source_url) if source.source_url else None,
            'platform': source.platform.value if source.platform else 'unknown',
            'target_account': source.target_account,
            'technical_accessibility': source.technical_accessibility.value if source.technical_accessibility else 'unknown',
            'accessibility_checked_at': source.accessibility_checked_at.isoformat() if source.accessibility_checked_at else None,
            'accessibility_details': json.dumps(source.accessibility_details) if source.accessibility_details else None,
            'rights_status': source.rights_status.value if source.rights_status else 'unknown',
            'download_permission': source.download_permission.value if source.download_permission else 'unknown',
            'edit_permission': source.edit_permission.value if source.edit_permission else 'unknown',
            'publish_permission': source.publish_permission.value if source.publish_permission else 'unknown',
            'rights_confirmed_by': source.rights_confirmed_by,
            'rights_confirmed_at': source.rights_confirmed_at.isoformat() if source.rights_confirmed_at else None,
            'rights_notes': source.rights_notes,
            'acquisition_method': source.acquisition_method.value if source.acquisition_method else None,
            'acquisition_status': source.acquisition_status.value if source.acquisition_status else 'pending',
            'local_path': str(source.local_path) if source.local_path else None,
            'file_size_bytes': source.file_size_bytes,
            'file_hash_sha256': source.file_hash_sha256,
            'acquisition_error': source.acquisition_error,
            'metadata': json.dumps(source.metadata) if source.metadata else None,
            'analysis_report_path': str(source.analysis_report_path) if source.analysis_report_path else None,
            'original_filename': source.original_filename,
            'downloaded_at': source.downloaded_at.isoformat() if source.downloaded_at else None,
            'compliance_check_id': source.compliance_check_id,
            'created_at': source.created_at.isoformat() if source.created_at else None,
            'updated_at': source.updated_at.isoformat() if source.updated_at else None,
        }

    def add(self, source: VideoSource) -> VideoSource:
        """Add a new source to the registry.

        Performs compliance checking if a compliance_checker is configured.
        Raises ValueError if the compliance check blocks the source (unless
        override_approved is True).

        Args:
            source: VideoSource instance.

        Returns:
            The added VideoSource with id set.

        Raises:
            ValueError: If compliance check blocks the source.
        """
        # Perform compliance check if checker is configured and platform is available
        if self.compliance_checker is not None and source.platform:
            from backend.compliance.models import ComplianceStatus
            check = self.compliance_checker.check_source(
                source_uuid=source.uuid,
                platform=source.platform.value,
            )
            source.compliance_check_id = check.id

            if check.status == ComplianceStatus.BLOCKED:
                if not check.override_approved:
                    raise ValueError(
                        f"Source blocked by compliance check: {check.blocking_reason}"
                    )

        row = self._model_to_row(source)

        with self._get_connection() as conn:
            conn.execute('''
                INSERT INTO video_sources (
                    uuid, source_url, platform, target_account,
                    technical_accessibility, accessibility_checked_at,
                    accessibility_details, rights_status, download_permission,
                    edit_permission, publish_permission, rights_confirmed_by,
                    rights_confirmed_at, rights_notes, acquisition_method,
                    acquisition_status, local_path, file_size_bytes,
                    file_hash_sha256, acquisition_error, metadata,
                    analysis_report_path, original_filename, downloaded_at,
                    compliance_check_id, created_at, updated_at
                ) VALUES (
                    :uuid, :source_url, :platform, :target_account,
                    :technical_accessibility, :accessibility_checked_at,
                    :accessibility_details, :rights_status, :download_permission,
                    :edit_permission, :publish_permission, :rights_confirmed_by,
                    :rights_confirmed_at, :rights_notes, :acquisition_method,
                    :acquisition_status, :local_path, :file_size_bytes,
                    :file_hash_sha256, :acquisition_error, :metadata,
                    :analysis_report_path, :original_filename, :downloaded_at,
                    :compliance_check_id, :created_at, :updated_at
                )
            ''', row)
            source.id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
            conn.commit()

        return source

    def update(self, source: VideoSource) -> VideoSource:
        """Update an existing source in the registry.

        Args:
            source: VideoSource instance with id set.

        Returns:
            The updated VideoSource.
        """
        if source.id is None:
            raise ValueError("Cannot update source without id")

        row = self._model_to_row(source)
        row['id'] = source.id

        with self._get_connection() as conn:
            conn.execute('''
                UPDATE video_sources SET
                    source_url = :source_url,
                    platform = :platform,
                    target_account = :target_account,
                    technical_accessibility = :technical_accessibility,
                    accessibility_checked_at = :accessibility_checked_at,
                    accessibility_details = :accessibility_details,
                    rights_status = :rights_status,
                    download_permission = :download_permission,
                    edit_permission = :edit_permission,
                    publish_permission = :publish_permission,
                    rights_confirmed_by = :rights_confirmed_by,
                    rights_confirmed_at = :rights_confirmed_at,
                    rights_notes = :rights_notes,
                    acquisition_method = :acquisition_method,
                    acquisition_status = :acquisition_status,
                    local_path = :local_path,
                    file_size_bytes = :file_size_bytes,
                    file_hash_sha256 = :file_hash_sha256,
                    acquisition_error = :acquisition_error,
                    metadata = :metadata,
                    analysis_report_path = :analysis_report_path,
                    original_filename = :original_filename,
                    downloaded_at = :downloaded_at,
                    compliance_check_id = :compliance_check_id,
                    updated_at = :updated_at
                WHERE id = :id
            ''', row)
            conn.commit()

        return source

    def get_by_uuid(self, uuid: str) -> Optional[VideoSource]:
        """Get a source by UUID.

        Args:
            uuid: Source UUID.

        Returns:
            VideoSource instance or None if not found.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM video_sources WHERE uuid = ?', (uuid,)
            ).fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def get_by_id(self, id: int) -> Optional[VideoSource]:
        """Get a source by ID.

        Args:
            id: Source ID.

        Returns:
            VideoSource instance or None if not found.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM video_sources WHERE id = ?', (id,)
            ).fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def list_by_platform(self, platform: str) -> List[VideoSource]:
        """List sources by platform.

        Args:
            platform: Platform name.

        Returns:
            List of VideoSource instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM video_sources WHERE platform = ?', (platform,)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def list_by_target(self, target_account: str) -> List[VideoSource]:
        """List sources by target account.

        Args:
            target_account: Target Instagram account.

        Returns:
            List of VideoSource instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM video_sources WHERE target_account = ?', (target_account,)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def list_by_status(self, status: str) -> List[VideoSource]:
        """List sources by acquisition status.

        Args:
            status: Acquisition status.

        Returns:
            List of VideoSource instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM video_sources WHERE acquisition_status = ?', (status,)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def list_all(self) -> List[VideoSource]:
        """List all sources.

        Returns:
            List of all VideoSource instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute('SELECT * FROM video_sources').fetchall()
            return [self._row_to_model(row) for row in rows]

    def delete(self, uuid: str) -> bool:
        """Delete a source by UUID.

        Args:
            uuid: Source UUID.

        Returns:
            True if deleted, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.execute(
                'DELETE FROM video_sources WHERE uuid = ?', (uuid,)
            )
            conn.commit()
            return cursor.rowcount > 0

    def clear_all(self) -> int:
        """Delete all sources.

        Returns:
            Number of deleted sources.
        """
        with self._get_connection() as conn:
            cursor = conn.execute('DELETE FROM video_sources')
            conn.commit()
            return cursor.rowcount