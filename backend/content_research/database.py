"""Database layer for content research.

This module provides database operations for:
- Content research sources (discovered videos with metrics)
- Content research jobs (tracking discovery and analysis)
- Account research profiles (niche and audience preferences)
"""

import sqlite3
import json
from datetime import datetime
from pathlib import Path
from contextlib import contextmanager
from typing import Optional, List, Iterator, Any, Dict
import logging
from pydantic import ValidationError

from .models import (
    AccountResearchProfile,
    ContentResearchSource,
    ContentResearchJob,
    ResearchStatus,
    ContentCategory,
)


logger = logging.getLogger(__name__)


class ContentResearchDatabase:
    """Database for content research operations.

    Provides CRUD operations for content research sources, jobs,
    and account profiles with proper migration support.
    """

    SCHEMA_VERSION = 3  # Current schema version

    def __init__(self, db_path: str = "data/content_research.db"):
        """Initialize the content research database.

        Args:
            db_path: Path to the SQLite database file.
        """
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._migrate_if_needed()

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        """Get a database connection with context manager.

        Yields:
            SQLite connection object.
        """
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        """Initialize the database schema from scratch.

        Args:
            conn: Database connection.
        """
        cursor = conn.cursor()

        # Create schema_migrations table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
        """)

        # Create account_research_profiles table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS account_research_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_token_id TEXT UNIQUE NOT NULL,
                target_account TEXT NOT NULL,
                content_niche TEXT NOT NULL,
                content_sub_niches TEXT,
                target_regions TEXT,
                language_preferences TEXT,
                format_preferences TEXT,
                length_preferences TEXT DEFAULT 'short',
                style_preferences TEXT,
                trend_sensitivity TEXT DEFAULT 'medium',
                trend_awareness_score REAL DEFAULT 0.5,
                rights_verification TEXT DEFAULT 'required',
                preferred_sources TEXT,
                exclude_competitors INTEGER DEFAULT 1,
                hashtag_strategies TEXT,
                caption_style TEXT DEFAULT 'conversational',
                max_sources_per_session INTEGER DEFAULT 10,
                include_trending INTEGER DEFAULT 1,
                include_new_content INTEGER DEFAULT 1,
                min_publication_gap_hours INTEGER DEFAULT 48,
                last_updated TEXT,
                profile_version INTEGER DEFAULT 1,
                research_history TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(target_account)
            )
        """)

        # Create content_research_sources table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS content_research_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_uuid TEXT UNIQUE NOT NULL,
                platform TEXT NOT NULL DEFAULT 'other',
                account_id TEXT,
                source_url TEXT,
                posted_at TEXT,
                original_id TEXT,
                target_account TEXT NOT NULL,
                metrics TEXT,
                trend_signals TEXT,
                added_at TEXT NOT NULL,
                research_score REAL DEFAULT 0,
                relevance_score REAL DEFAULT 0,
                novelty_score REAL DEFAULT 0,
                suggested_hashtags TEXT,
                hashtag_count INTEGER DEFAULT 0,
                suggestion_text TEXT,
                rights_verified INTEGER DEFAULT 0,
                rights_confirmed_by TEXT,
                rights_confirmed_at TEXT,
                requires_permission INTEGER DEFAULT 1,
                notes TEXT,
                created_at TEXT NOT NULL
            )
        """)

        # Create indexes for content_research_sources
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_sources_target_account ON content_research_sources(target_account)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_sources_source_uuid ON content_research_sources(source_uuid)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_sources_platform ON content_research_sources(platform)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_sources_research_score ON content_research_sources(research_score)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_sources_added_at ON content_research_sources(added_at)
        """)

        # Create content_research_jobs table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS content_research_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_uuid TEXT UNIQUE NOT NULL,
                account_token_id TEXT NOT NULL,
                target_account TEXT NOT NULL,
                content_category TEXT,
                content_keywords TEXT,
                search_terms TEXT,
                max_results INTEGER DEFAULT 10,
                status TEXT NOT NULL DEFAULT 'pending',
                progress_percent INTEGER DEFAULT 0,
                results TEXT,
                error_message TEXT,
                attempt INTEGER DEFAULT 1,
                max_retries INTEGER DEFAULT 3,
                retry_delay_seconds INTEGER DEFAULT 60,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                next_retry_at TEXT,
                ai_provider TEXT,
                ai_model TEXT,
                research_profile TEXT
            )
        """)

        # Create indexes for content_research_jobs
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_jobs_uuid ON content_research_jobs(job_uuid)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_jobs_account_token ON content_research_jobs(account_token_id)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_jobs_target_account ON content_research_jobs(target_account)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_jobs_status ON content_research_jobs(status)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON content_research_jobs(created_at)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_jobs_next_retry ON content_research_jobs(next_retry_at)
        """)

        # Record schema version
        cursor.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (1, datetime.now().isoformat())
        )
        conn.commit()

    def _migrate_schema(self, conn: sqlite3.Connection, from_version: int, to_version: int) -> None:
        """Apply incremental schema migrations.

        Args:
            conn: Database connection.
            from_version: Current schema version.
            to_version: Target schema version.
        """
        cursor = conn.cursor()

        for version in range(from_version + 1, to_version + 1):
            if version == 2:
                # Add ai_provider and ai_model columns to jobs if they don't exist
                try:
                    cursor.execute("""
                        ALTER TABLE content_research_jobs ADD COLUMN ai_provider TEXT
                    """)
                except sqlite3.OperationalError as e:
                    if "duplicate column name" not in str(e).lower():
                        raise
                try:
                    cursor.execute("""
                        ALTER TABLE content_research_jobs ADD COLUMN ai_model TEXT
                    """)
                except sqlite3.OperationalError as e:
                    if "duplicate column name" not in str(e).lower():
                        raise
                try:
                    cursor.execute("""
                        ALTER TABLE content_research_jobs ADD COLUMN research_profile TEXT
                    """)
                except sqlite3.OperationalError as e:
                    if "duplicate column name" not in str(e).lower():
                        raise

            elif version == 3:
                # Add indexes for better query performance
                try:
                    cursor.execute("""
                        CREATE INDEX IF NOT EXISTS idx_jobs_account_token
                        ON content_research_jobs(account_token_id)
                    """)
                    cursor.execute("""
                        CREATE INDEX IF NOT EXISTS idx_jobs_status
                        ON content_research_jobs(status)
                    """)
                    cursor.execute("""
                        CREATE INDEX IF NOT EXISTS idx_jobs_created_at
                        ON content_research_jobs(created_at)
                    """)
                except sqlite3.OperationalError:
                    # Indexes may already exist
                    pass

            # Record migration
            cursor.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (version, datetime.now().isoformat())
            )

        conn.commit()

    def _migrate_if_needed(self) -> None:
        """Check and apply migrations if needed."""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Check if migrations table exists
            cursor.execute("""
                SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'
            """)
            if cursor.fetchone() is None:
                # No schema exists, initialize from scratch
                self._init_schema(conn)
                return

            # Get current version
            cursor.execute("SELECT MAX(version) FROM schema_migrations")
            current_version = cursor.fetchone()[0] or 0

            # Get target version
            target_version = self.SCHEMA_VERSION

            if current_version < target_version:
                logger.info(
                    f"Migrating content research database from v{current_version} to v{target_version}"
                )
                self._migrate_schema(conn, current_version, target_version)

    def _model_to_dict(self, model) -> Dict[str, Any]:
        """Convert a Pydantic model to a dictionary for database storage.

        Args:
            model: Pydantic model instance.

        Returns:
            Dictionary representation.
        """
        return model.model_dump(exclude_none=True)

    def _dict_to_model(self, model_class, data: Dict[str, Any]) -> Any:
        """Convert a dictionary to a Pydantic model.

        Args:
            model_class: Target Pydantic model class.
            data: Dictionary data.

        Returns:
            Pydantic model instance.
        """
        return model_class(**data)

    # Account Research Profile Operations

    def insert_account_profile(self, profile: AccountResearchProfile) -> int:
        """Insert a new account research profile.

        Args:
            profile: AccountResearchProfile instance.

        Returns:
            Database ID of the inserted profile.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            data = self._model_to_dict(profile)

            # Serialize JSON fields
            json_fields = [
                'content_sub_niches', 'target_regions', 'language_preferences',
                'format_preferences', 'style_preferences', 'preferred_sources',
                'hashtag_strategies', 'research_history'
            ]

            for field in json_fields:
                if field in data and data[field] is not None:
                    data[field] = json.dumps(data[field])

            data['target_account'] = profile.target_account
            data['last_updated'] = datetime.now().isoformat()
            data['created_at'] = datetime.now().isoformat()

            cursor.execute("""
                INSERT INTO account_research_profiles (
                    account_token_id, target_account, content_niche, content_sub_niches,
                    target_regions, language_preferences, format_preferences,
                    length_preferences, style_preferences, trend_sensitivity,
                    trend_awareness_score, rights_verification, preferred_sources,
                    exclude_competitors, hashtag_strategies, caption_style,
                    max_sources_per_session, include_trending, include_new_content,
                    min_publication_gap_hours, last_updated, profile_version,
                    research_history, created_at
                ) VALUES (
                    :account_token_id, :target_account, :content_niche, :content_sub_niches,
                    :target_regions, :language_preferences, :format_preferences,
                    :length_preferences, :style_preferences, :trend_sensitivity,
                    :trend_awareness_score, :rights_verification, :preferred_sources,
                    :exclude_competitors, :hashtag_strategies, :caption_style,
                    :max_sources_per_session, :include_trending, :include_new_content,
                    :min_publication_gap_hours, :last_updated, :profile_version,
                    :research_history, :created_at
                )
            """, data)

            conn.commit()
            return cursor.lastrowid

    def get_account_profile(self, account_token_id: str) -> Optional[AccountResearchProfile]:
        """Get an account research profile by token ID.

        Args:
            account_token_id: Account token identifier.

        Returns:
            AccountResearchProfile or None if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("""
                SELECT * FROM account_research_profiles
                WHERE account_token_id = ?
            """, (account_token_id,))

            row = cursor.fetchone()
            if row is None:
                return None

            data = dict(row)

            # Deserialize JSON fields
            json_fields = [
                'content_sub_niches', 'target_regions', 'language_preferences',
                'format_preferences', 'style_preferences', 'preferred_sources',
                'hashtag_strategies', 'research_history'
            ]

            for field in json_fields:
                if data.get(field):
                    try:
                        data[field] = json.loads(data[field])
                    except json.JSONDecodeError:
                        data[field] = []

            return self._dict_to_model(AccountResearchProfile, data)

    def update_account_profile(self, account_token_id: str, updates: Dict[str, Any]) -> bool:
        """Update an account research profile.

        Args:
            account_token_id: Account token identifier.
            updates: Dictionary of fields to update.

        Returns:
            True if updated, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Check if exists
            cursor.execute("""
                SELECT id FROM account_research_profiles WHERE account_token_id = ?
            """, (account_token_id,))
            if cursor.fetchone() is None:
                return False

            updates['last_updated'] = datetime.now().isoformat()

            # Serialize JSON fields
            json_fields = [
                'content_sub_niches', 'target_regions', 'language_preferences',
                'format_preferences', 'style_preferences', 'preferred_sources',
                'hashtag_strategies', 'research_history'
            ]

            for field in json_fields:
                if field in updates and updates[field] is not None:
                    updates[field] = json.dumps(updates[field])

            set_clause = ", ".join(f"{k} = :{k}" for k in updates.keys())
            updates['account_token_id'] = account_token_id

            cursor.execute(f"""
                UPDATE account_research_profiles
                SET {set_clause}
                WHERE account_token_id = :account_token_id
            """, updates)

            conn.commit()
            return cursor.rowcount > 0

    def delete_account_profile(self, account_token_id: str) -> bool:
        """Delete an account research profile.

        Args:
            account_token_id: Account token identifier.

        Returns:
            True if deleted, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                DELETE FROM account_research_profiles
                WHERE account_token_id = ?
            """, (account_token_id,))
            conn.commit()
            return cursor.rowcount > 0

    # Content Research Source Operations

    def insert_source(self, source: ContentResearchSource) -> int:
        """Insert a new content research source.

        Args:
            source: ContentResearchSource instance.

        Returns:
            Database ID of the inserted source.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            # Build data dict with all required fields, using None for missing optional fields
            data = {}

            # Required fields
            data['source_uuid'] = source.source_uuid
            data['target_account'] = source.target_account

            # Platform - ensure string value
            if source.platform:
                if hasattr(source.platform, 'value'):
                    data['platform'] = source.platform.value
                else:
                    data['platform'] = str(source.platform)
            else:
                data['platform'] = 'other'

            # Optional fields with proper serialization
            data['account_id'] = source.account_id
            data['source_url'] = str(source.source_url) if source.source_url else None
            data['posted_at'] = source.posted_at.isoformat() if source.posted_at else None
            data['original_id'] = source.original_id

            # Serialize nested model fields (metrics and trend_signals)
            if source.metrics:
                if hasattr(source.metrics, 'model_dump'):
                    data['metrics'] = json.dumps(source.metrics.model_dump(exclude_none=True))
                else:
                    data['metrics'] = json.dumps(source.metrics)
            else:
                data['metrics'] = None

            if source.trend_signals:
                if hasattr(source.trend_signals, 'model_dump'):
                    data['trend_signals'] = json.dumps(source.trend_signals.model_dump(exclude_none=True))
                else:
                    data['trend_signals'] = json.dumps(source.trend_signals)
            else:
                data['trend_signals'] = None

            # Timestamps
            data['added_at'] = datetime.now().isoformat()
            data['created_at'] = datetime.now().isoformat()

            # Scores
            data['research_score'] = source.research_score
            data['relevance_score'] = source.relevance_score
            data['novelty_score'] = source.novelty_score

            # Hashtags
            data['suggested_hashtags'] = json.dumps(source.suggested_hashtags) if source.suggested_hashtags else '[]'
            data['hashtag_count'] = source.hashtag_count
            data['suggestion_text'] = source.suggestion_text

            # Rights
            data['rights_verified'] = int(source.rights_verified)
            data['rights_confirmed_by'] = source.rights_confirmed_by
            data['rights_confirmed_at'] = source.rights_confirmed_at.isoformat() if source.rights_confirmed_at else None
            data['requires_permission'] = int(source.requires_permission)

            # Notes
            data['notes'] = source.notes

            cursor.execute("""
                INSERT INTO content_research_sources (
                    source_uuid, platform, account_id, source_url, posted_at,
                    original_id, target_account, metrics, trend_signals,
                    added_at, research_score, relevance_score, novelty_score,
                    suggested_hashtags, hashtag_count, suggestion_text,
                    rights_verified, rights_confirmed_by, rights_confirmed_at,
                    requires_permission, notes, created_at
                ) VALUES (
                    :source_uuid, :platform, :account_id, :source_url, :posted_at,
                    :original_id, :target_account, :metrics, :trend_signals,
                    :added_at, :research_score, :relevance_score, :novelty_score,
                    :suggested_hashtags, :hashtag_count, :suggestion_text,
                    :rights_verified, :rights_confirmed_by, :rights_confirmed_at,
                    :requires_permission, :notes, :created_at
                )
            """, data)

            conn.commit()
            return cursor.lastrowid

    def get_source(self, source_uuid: str) -> Optional[ContentResearchSource]:
        """Get a content research source by UUID.

        Args:
            source_uuid: Source UUID.

        Returns:
            ContentResearchSource or None if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("""
                SELECT * FROM content_research_sources
                WHERE source_uuid = ?
            """, (source_uuid,))

            row = cursor.fetchone()
            if row is None:
                return None

            data = dict(row)

            # Deserialize enum fields
            if data.get('platform'):
                from .models import ContentSourcePlatform
                try:
                    data['platform'] = ContentSourcePlatform(data['platform'])
                except ValueError:
                    pass

            # Deserialize JSON fields (metrics and trend_signals)
            json_fields = ['metrics', 'trend_signals', 'suggested_hashtags']
            for field in json_fields:
                if data.get(field):
                    try:
                        data[field] = json.loads(data[field])
                    except json.JSONDecodeError:
                        data[field] = None if field != 'suggested_hashtags' else []

            # Convert metrics dict to SourceMetrics model
            if data.get('metrics') and isinstance(data['metrics'], dict):
                from .models import SourceMetrics
                data['metrics'] = SourceMetrics(**data['metrics'])

            # Convert trend_signals dict to TrendSignal model
            if data.get('trend_signals') and isinstance(data['trend_signals'], dict):
                from .models import TrendSignal
                data['trend_signals'] = TrendSignal(**data['trend_signals'])

            return self._dict_to_model(ContentResearchSource, data)

    def get_sources_for_account(
        self,
        target_account: str,
        limit: int = 100,
        min_score: float = 0.0
    ) -> List[ContentResearchSource]:
        """Get content research sources for an account.

        Args:
            target_account: Target Instagram account.
            limit: Maximum number of sources to return.
            min_score: Minimum research score threshold.

        Returns:
            List of ContentResearchSource instances.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("""
                SELECT * FROM content_research_sources
                WHERE target_account = ? AND research_score >= ?
                ORDER BY research_score DESC, added_at DESC
                LIMIT ?
            """, (target_account, min_score, limit))

            rows = cursor.fetchall()
            sources = []
            for row in rows:
                data = dict(row)

                # Deserialize enum fields
                if data.get('platform'):
                    from .models import ContentSourcePlatform
                    try:
                        data['platform'] = ContentSourcePlatform(data['platform'])
                    except ValueError:
                        pass

                # Deserialize JSON fields (metrics and trend_signals)
                json_fields = ['metrics', 'trend_signals', 'suggested_hashtags']
                for field in json_fields:
                    if data.get(field):
                        try:
                            data[field] = json.loads(data[field])
                        except json.JSONDecodeError:
                            data[field] = None if field != 'suggested_hashtags' else []

                # Convert metrics dict to SourceMetrics model
                if data.get('metrics') and isinstance(data['metrics'], dict):
                    from .models import SourceMetrics
                    data['metrics'] = SourceMetrics(**data['metrics'])

                # Convert trend_signals dict to TrendSignal model
                if data.get('trend_signals') and isinstance(data['trend_signals'], dict):
                    from .models import TrendSignal
                    data['trend_signals'] = TrendSignal(**data['trend_signals'])

                sources.append(self._dict_to_model(ContentResearchSource, data))

            return sources

    def update_source(self, source_uuid: str, updates: Dict[str, Any]) -> bool:
        """Update a content research source.

        Args:
            source_uuid: Source UUID.
            updates: Dictionary of fields to update.

        Returns:
            True if updated, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            set_clause = ", ".join(f"{k} = :{k}" for k in updates.keys())
            updates['source_uuid'] = source_uuid

            cursor.execute(f"""
                UPDATE content_research_sources
                SET {set_clause}
                WHERE source_uuid = :source_uuid
            """, updates)

            conn.commit()
            return cursor.rowcount > 0

    def delete_source(self, source_uuid: str) -> bool:
        """Delete a content research source.

        Args:
            source_uuid: Source UUID.

        Returns:
            True if deleted, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                DELETE FROM content_research_sources
                WHERE source_uuid = ?
            """, (source_uuid,))
            conn.commit()
            return cursor.rowcount > 0

    # Content Research Job Operations

    def insert_job(self, job: ContentResearchJob) -> int:
        """Insert a new content research job.

        Args:
            job: ContentResearchJob instance.

        Returns:
            Database ID of the inserted job.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            # Build data dict with all required fields, using None for missing optional fields
            data = {}

            # Required fields
            data['job_uuid'] = job.job_uuid
            data['account_token_id'] = job.account_token_id
            data['target_account'] = job.target_account

            # Optional enum fields with proper serialization
            data['content_category'] = job.content_category.value if job.content_category else None
            data['status'] = job.status.value if job.status else 'pending'

            # JSON fields
            data['content_keywords'] = json.dumps(job.content_keywords) if job.content_keywords else '[]'
            data['search_terms'] = json.dumps(job.search_terms) if job.search_terms else '[]'

            # Integer fields with defaults
            data['max_results'] = job.max_results

            # Status and progress
            data['progress_percent'] = job.progress_percent
            data['results'] = json.dumps([]) if not job.results else json.dumps([
                dict(r) if hasattr(r, 'model_dump') else r for r in job.results
            ])
            data['error_message'] = job.error_message

            # Retry configuration
            data['attempt'] = job.attempt
            data['max_retries'] = job.max_retries
            data['retry_delay_seconds'] = job.retry_delay_seconds

            # Timing fields
            data['created_at'] = datetime.now().isoformat()
            data['started_at'] = job.started_at.isoformat() if job.started_at else None
            data['completed_at'] = job.completed_at.isoformat() if job.completed_at else None
            data['next_retry_at'] = job.next_retry_at.isoformat() if job.next_retry_at else None

            # AI configuration
            data['ai_provider'] = job.ai_provider
            data['ai_model'] = job.ai_model

            # Research profile (nested model - serialize to JSON if present)
            if job.research_profile:
                # Convert nested model to dict, handling enums properly
                profile_dict = job.research_profile.model_dump(exclude_none=True)
                data['research_profile'] = json.dumps(profile_dict)
            else:
                data['research_profile'] = None

            cursor.execute("""
                INSERT INTO content_research_jobs (
                    job_uuid, account_token_id, target_account, content_category,
                    content_keywords, search_terms, max_results, status,
                    progress_percent, results, error_message, attempt,
                    max_retries, retry_delay_seconds, created_at, started_at,
                    completed_at, next_retry_at, ai_provider, ai_model, research_profile
                ) VALUES (
                    :job_uuid, :account_token_id, :target_account, :content_category,
                    :content_keywords, :search_terms, :max_results, :status,
                    :progress_percent, :results, :error_message, :attempt,
                    :max_retries, :retry_delay_seconds, :created_at, :started_at,
                    :completed_at, :next_retry_at, :ai_provider, :ai_model, :research_profile
                )
            """, data)

            conn.commit()
            return cursor.lastrowid

    def get_job(self, job_uuid: str) -> Optional[ContentResearchJob]:
        """Get a content research job by UUID.

        Args:
            job_uuid: Job UUID.

        Returns:
            ContentResearchJob or None if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("""
                SELECT * FROM content_research_jobs
                WHERE job_uuid = ?
            """, (job_uuid,))

            row = cursor.fetchone()
            if row is None:
                return None

            data = dict(row)

            # Deserialize enum fields - model validators will handle conversion from strings
            # Convert content_category from string to enum if needed (for backward compatibility)
            if data.get('content_category') and isinstance(data['content_category'], str):
                try:
                    data['content_category'] = ContentCategory(data['content_category'])
                except ValueError:
                    pass

            # Deserialize JSON fields
            json_fields = ['content_keywords', 'search_terms', 'research_profile', 'results']
            for field in json_fields:
                if data.get(field):
                    try:
                        data[field] = json.loads(data[field])
                    except json.JSONDecodeError:
                        data[field] = [] if field != 'research_profile' else None

            # Deserialize results list into ContentResearchSource objects
            if data.get('results') and isinstance(data['results'], list):
                try:
                    results_data = data['results']
                    if results_data:
                        # Convert dicts to ContentResearchSource objects
                        data['results'] = []
                        for source_dict in results_data:
                            if isinstance(source_dict, dict):
                                # Handle nested metrics and trend_signals
                                if 'metrics' in source_dict and isinstance(source_dict['metrics'], dict):
                                    from .models import SourceMetrics
                                    source_dict['metrics'] = SourceMetrics(**source_dict['metrics'])
                                if 'trend_signals' in source_dict and isinstance(source_dict['trend_signals'], dict):
                                    from .models import TrendSignal
                                    source_dict['trend_signals'] = TrendSignal(**source_dict['trend_signals'])
                                # Convert platform enum if it's stored as string in the source dict
                                if 'platform' in source_dict and isinstance(source_dict['platform'], str):
                                    try:
                                        source_dict['platform'] = ContentSourcePlatform(source_dict['platform'])
                                    except ValueError:
                                        pass
                                data['results'].append(ContentResearchSource(**source_dict))
                except (json.JSONDecodeError, TypeError, ValidationError):
                    data['results'] = []

            return self._dict_to_model(ContentResearchJob, data)

    def get_pending_jobs(self, limit: int = 10) -> List[ContentResearchJob]:
        """Get pending content research jobs.

        Args:
            limit: Maximum number of jobs to return.

        Returns:
            List of ContentResearchJob instances in pending/state.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("""
                SELECT * FROM content_research_jobs
                WHERE status IN ('pending', 'queued')
                ORDER BY created_at ASC
                LIMIT ?
            """, (limit,))

            rows = cursor.fetchall()
            jobs = []
            for row in rows:
                data = dict(row)

                # Deserialize enum fields
                if data.get('content_category') and isinstance(data['content_category'], str):
                    try:
                        data['content_category'] = ContentCategory(data['content_category'])
                    except ValueError:
                        pass

                # Deserialize JSON fields
                json_fields = ['content_keywords', 'search_terms', 'research_profile']
                for field in json_fields:
                    if data.get(field):
                        try:
                            data[field] = json.loads(data[field])
                        except json.JSONDecodeError:
                            data[field] = [] if field not in ['research_profile'] else None

                # Deserialize results list
                if data.get('results'):
                    try:
                        results_data = json.loads(data['results'])
                        if results_data:
                            data['results'] = []
                            for source_dict in results_data:
                                if 'metrics' in source_dict and isinstance(source_dict['metrics'], dict):
                                    from .models import SourceMetrics
                                    source_dict['metrics'] = SourceMetrics(**source_dict['metrics'])
                                if 'trend_signals' in source_dict and isinstance(source_dict['trend_signals'], dict):
                                    from .models import TrendSignal
                                    source_dict['trend_signals'] = TrendSignal(**source_dict['trend_signals'])
                                if 'platform' in source_dict and isinstance(source_dict['platform'], str):
                                    try:
                                        source_dict['platform'] = ContentSourcePlatform(source_dict['platform'])
                                    except ValueError:
                                        pass
                                data['results'].append(ContentResearchSource(**source_dict))
                        else:
                            data['results'] = []
                    except (json.JSONDecodeError, TypeError):
                        data['results'] = []

                jobs.append(self._dict_to_model(ContentResearchJob, data))

            return jobs

    def update_job(self, job_uuid: str, updates: Dict[str, Any]) -> bool:
        """Update a content research job.

        Args:
            job_uuid: Job UUID.
            updates: Dictionary of fields to update.

        Returns:
            True if updated, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            set_clause = ", ".join(f"{k} = :{k}" for k in updates.keys())
            updates['job_uuid'] = job_uuid

            cursor.execute(f"""
                UPDATE content_research_jobs
                SET {set_clause}
                WHERE job_uuid = :job_uuid
            """, updates)

            conn.commit()
            return cursor.rowcount > 0

    def delete_job(self, job_uuid: str) -> bool:
        """Delete a content research job.

        Args:
            job_uuid: Job UUID.

        Returns:
            True if deleted, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                DELETE FROM content_research_jobs
                WHERE job_uuid = ?
            """, (job_uuid,))
            conn.commit()
            return cursor.rowcount > 0

    def get_jobs_by_account(
        self,
        account_token_id: str,
        limit: int = 50,
        include_completed: bool = True
    ) -> List[ContentResearchJob]:
        """Get content research jobs for an account.

        Args:
            account_token_id: Account token identifier.
            limit: Maximum number of jobs to return.
            include_completed: Whether to include completed/failed jobs.

        Returns:
            List of ContentResearchJob instances.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            if include_completed:
                cursor.execute("""
                    SELECT * FROM content_research_jobs
                    WHERE account_token_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                """, (account_token_id, limit))
            else:
                cursor.execute("""
                    SELECT * FROM content_research_jobs
                    WHERE account_token_id = ?
                    AND status NOT IN ('completed', 'failed', 'cancelled')
                    ORDER BY created_at DESC
                    LIMIT ?
                """, (account_token_id, limit))

            rows = cursor.fetchall()
            jobs = []
            for row in rows:
                data = dict(row)

                # Deserialize enum fields - model validators will handle conversion from strings
                # Convert content_category from string to enum if needed (for backward compatibility)
                if data.get('content_category') and isinstance(data['content_category'], str):
                    try:
                        data['content_category'] = ContentCategory(data['content_category'])
                    except ValueError:
                        pass

                # Deserialize JSON fields
                json_fields = ['content_keywords', 'search_terms', 'research_profile']
                for field in json_fields:
                    if data.get(field):
                        try:
                            data[field] = json.loads(data[field])
                        except json.JSONDecodeError:
                            data[field] = [] if field not in ['research_profile'] else None

                # Deserialize results list into ContentResearchSource objects
                if data.get('results'):
                    try:
                        results_data = json.loads(data['results'])
                        if results_data:
                            # Convert dicts to ContentResearchSource objects
                            data['results'] = []
                            for source_dict in results_data:
                                # Handle nested metrics and trend_signals
                                if 'metrics' in source_dict and isinstance(source_dict['metrics'], dict):
                                    from .models import SourceMetrics
                                    source_dict['metrics'] = SourceMetrics(**source_dict['metrics'])
                                if 'trend_signals' in source_dict and isinstance(source_dict['trend_signals'], dict):
                                    from .models import TrendSignal
                                    source_dict['trend_signals'] = TrendSignal(**source_dict['trend_signals'])
                                # Convert platform enum if it's stored as string in the source dict
                                if 'platform' in source_dict and isinstance(source_dict['platform'], str):
                                    try:
                                        source_dict['platform'] = ContentSourcePlatform(source_dict['platform'])
                                    except ValueError:
                                        pass
                                data['results'].append(ContentResearchSource(**source_dict))
                        else:
                            data['results'] = []
                    except (json.JSONDecodeError, TypeError):
                        data['results'] = []

                jobs.append(self._dict_to_model(ContentResearchJob, data))

            return jobs

    def get_job_stats(self) -> Dict[str, int]:
        """Get statistics about content research jobs.

        Returns:
            Dictionary with count by status.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("""
                SELECT status, COUNT(*) as count
                FROM content_research_jobs
                GROUP BY status
            """)

            stats = {'total': 0}
            for row in cursor.fetchall():
                stats[row['status']] = row['count']
                stats['total'] += row['count']

            return stats