"""SQLite database layer for AI Orchestrator.

Provides persistent storage for workflow jobs, checkpoints, and state management.
"""

import sqlite3
import json
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple
from contextlib import contextmanager
import threading

from .models import (
    OrchestratorJob,
    WorkflowState,
    ResearchResult,
    EditPlan,
    EditResult,
    PublishResult,
    ApprovalGate,
    ApprovalGateType,
    ApprovalDecision,
    CheckpointData,
    RecoveryAction,
    OrchestratorConfig,
)
from .config import get_config, ensure_data_dir


logger = logging.getLogger(__name__)

# Database schema version
SCHEMA_VERSION = 1

# Thread-local storage for connections
_thread_local = threading.local()


def get_db_path(config: Optional[OrchestratorConfig] = None) -> Path:
    """Get the database file path."""
    if config is None:
        config = get_config()
    return Path(config.database_path)


@contextmanager
def get_connection(config: Optional[OrchestratorConfig] = None):
    """Get a database connection with automatic commit/rollback."""
    db_path = get_db_path(config)
    ensure_data_dir()

    # Use thread-local connection for connection pooling
    if not hasattr(_thread_local, 'connection') or _thread_local.connection is None:
        # Note: detect_types is intentionally NOT set. Timestamps are stored as
        # ISO-8601 strings and parsed manually with datetime.fromisoformat(), which
        # handles both 'T' and space separators. Enabling detect_types would invoke
        # Python's built-in timestamp converter, which (as of 3.12+) is deprecated
        # and only accepts space-separated values.
        _thread_local.connection = sqlite3.connect(
            str(db_path),
            check_same_thread=False,
        )
        _thread_local.connection.row_factory = sqlite3.Row
        # Enable foreign keys
        _thread_local.connection.execute("PRAGMA foreign_keys = ON")
        # Enable WAL mode for better concurrency
        _thread_local.connection.execute("PRAGMA journal_mode = WAL")

    conn = _thread_local.connection
    try:
        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise
    finally:
        pass  # Keep connection open for reuse


def close_connection():
    """Close the thread-local connection."""
    if hasattr(_thread_local, 'connection') and _thread_local.connection:
        _thread_local.connection.close()
        _thread_local.connection = None


def initialize_database(config: Optional[OrchestratorConfig] = None) -> None:
    """Initialize the database schema."""
    with get_connection(config) as conn:
        cursor = conn.cursor()

        # Create schema version table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS schema_version (
                version INTEGER PRIMARY KEY,
                applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Check current schema version
        cursor.execute("SELECT version FROM schema_version ORDER BY version DESC LIMIT 1")
        row = cursor.fetchone()
        current_version = row[0] if row else 0

        if current_version >= SCHEMA_VERSION:
            return  # Already up to date

        # Apply migrations
        if current_version < 1:
            _create_tables_v1(cursor)
            cursor.execute("INSERT INTO schema_version (version) VALUES (1)")

        conn.commit()
        logger.info(f"Database initialized to schema version {SCHEMA_VERSION}")


def _create_tables_v1(cursor: sqlite3.Cursor) -> None:
    """Create version 1 tables."""

    # Main jobs table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS orchestrator_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_uuid TEXT UNIQUE NOT NULL,
            account_token_id TEXT NOT NULL,
            target_account TEXT NOT NULL,
            content_keywords TEXT,  -- JSON array
            content_category TEXT,

            state TEXT NOT NULL,
            previous_state TEXT,

            research_result TEXT,  -- JSON
            edit_plan TEXT,        -- JSON
            edit_result TEXT,      -- JSON
            publish_result TEXT,   -- JSON

            approval_gates TEXT,   -- JSON array
            current_gate_index INTEGER DEFAULT 0,

            scheduled_time TIMESTAMP,
            started_at TIMESTAMP,
            completed_at TIMESTAMP,

            max_retries INTEGER DEFAULT 3,
            retry_count INTEGER DEFAULT 0,
            last_retry_at TIMESTAMP,

            error_message TEXT,
            error_code TEXT,
            error_state TEXT,

            recovery_action TEXT,

            ai_provider_config TEXT,  -- JSON
            ai_model_overrides TEXT,  -- JSON

            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            metadata TEXT  -- JSON
        )
    """)

    # Checkpoints table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS job_checkpoints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id INTEGER NOT NULL,
            workflow_id TEXT NOT NULL,
            state TEXT NOT NULL,
            step_name TEXT NOT NULL,
            data TEXT,  -- JSON
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (job_id) REFERENCES orchestrator_jobs (id) ON DELETE CASCADE
        )
    """)

    # Indexes for common queries
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_jobs_uuid ON orchestrator_jobs (job_uuid)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_jobs_state ON orchestrator_jobs (state)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_jobs_account ON orchestrator_jobs (account_token_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_jobs_target_account ON orchestrator_jobs (target_account)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_jobs_scheduled ON orchestrator_jobs (scheduled_time)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_checkpoints_job ON job_checkpoints (job_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_checkpoints_workflow ON job_checkpoints (workflow_id)")


# Job CRUD operations

def create_job(job: OrchestratorJob, config: Optional[OrchestratorConfig] = None) -> OrchestratorJob:
    """Create a new orchestrator job."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        now = datetime.now(timezone.utc)
        if job.created_at is None:
            job.created_at = now
        if job.updated_at is None:
            job.updated_at = now

        cursor.execute("""
            INSERT INTO orchestrator_jobs (
                job_uuid, account_token_id, target_account, content_keywords, content_category,
                state, previous_state,
                research_result, edit_plan, edit_result, publish_result,
                approval_gates, current_gate_index,
                scheduled_time, started_at, completed_at,
                max_retries, retry_count, last_retry_at,
                error_message, error_code, error_state,
                recovery_action,
                ai_provider_config, ai_model_overrides,
                created_at, updated_at, metadata
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            job.job_uuid,
            job.account_token_id,
            job.target_account,
            json.dumps(job.content_keywords),
            job.content_category,
            job.state.value,
            job.previous_state.value if job.previous_state else None,
            json.dumps(job.research_result.model_dump()) if job.research_result else None,
            json.dumps(job.edit_plan.model_dump()) if job.edit_plan else None,
            json.dumps(job.edit_result.model_dump()) if job.edit_result else None,
            json.dumps(job.publish_result.model_dump()) if job.publish_result else None,
            json.dumps([gate.model_dump(mode='json') for gate in job.approval_gates]),
            job.current_gate_index,
            job.scheduled_time.isoformat() if job.scheduled_time else None,
            job.started_at.isoformat() if job.started_at else None,
            job.completed_at.isoformat() if job.completed_at else None,
            job.max_retries,
            job.retry_count,
            job.last_retry_at.isoformat() if job.last_retry_at else None,
            job.error_message,
            job.error_code,
            job.error_state.value if job.error_state else None,
            job.recovery_action.value if job.recovery_action else None,
            json.dumps(job.ai_provider_config.model_dump()) if job.ai_provider_config else None,
            json.dumps({k.value: v for k, v in job.ai_model_overrides.items()}),
            job.created_at.isoformat() if job.created_at else None,
            job.updated_at.isoformat() if job.updated_at else None,
            json.dumps(job.metadata),
        ))

        job.id = cursor.lastrowid

        # Save initial checkpoints
        for checkpoint in job.checkpoints:
            _save_checkpoint(cursor, job.id, checkpoint)

        return job


def get_job(job_uuid: str, config: Optional[OrchestratorConfig] = None) -> Optional[OrchestratorJob]:
    """Get a job by UUID."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM orchestrator_jobs WHERE job_uuid = ?", (job_uuid,))
        row = cursor.fetchone()
        if not row:
            return None
        return _row_to_job(cursor, row)


def get_job_by_id(job_id: int, config: Optional[OrchestratorConfig] = None) -> Optional[OrchestratorJob]:
    """Get a job by database ID."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM orchestrator_jobs WHERE id = ?", (job_id,))
        row = cursor.fetchone()
        if not row:
            return None
        return _row_to_job(cursor, row)


def update_job(job: OrchestratorJob, config: Optional[OrchestratorConfig] = None) -> bool:
    """Update an existing job.

    Note: ``updated_at`` is only stamped when the caller has not already set it.
    This preserves backdated timestamps (e.g. for stale-job recovery).
    """
    with get_connection(config) as conn:
        cursor = conn.cursor()
        if job.updated_at is None:
            job.updated_at = datetime.now(timezone.utc)

        cursor.execute("""
            UPDATE orchestrator_jobs SET
                account_token_id = ?,
                target_account = ?,
                content_keywords = ?,
                content_category = ?,
                state = ?,
                previous_state = ?,
                research_result = ?,
                edit_plan = ?,
                edit_result = ?,
                publish_result = ?,
                approval_gates = ?,
                current_gate_index = ?,
                scheduled_time = ?,
                started_at = ?,
                completed_at = ?,
                max_retries = ?,
                retry_count = ?,
                last_retry_at = ?,
                error_message = ?,
                error_code = ?,
                error_state = ?,
                recovery_action = ?,
                ai_provider_config = ?,
                ai_model_overrides = ?,
                updated_at = ?,
                metadata = ?
            WHERE id = ?
        """, (
            job.account_token_id,
            job.target_account,
            json.dumps(job.content_keywords),
            job.content_category,
            job.state.value,
            job.previous_state.value if job.previous_state else None,
            json.dumps(job.research_result.model_dump()) if job.research_result else None,
            json.dumps(job.edit_plan.model_dump()) if job.edit_plan else None,
            json.dumps(job.edit_result.model_dump()) if job.edit_result else None,
            json.dumps(job.publish_result.model_dump()) if job.publish_result else None,
            json.dumps([gate.model_dump(mode='json') for gate in job.approval_gates]),
            job.current_gate_index,
            job.scheduled_time.isoformat() if job.scheduled_time else None,
            job.started_at.isoformat() if job.started_at else None,
            job.completed_at.isoformat() if job.completed_at else None,
            job.max_retries,
            job.retry_count,
            job.last_retry_at.isoformat() if job.last_retry_at else None,
            job.error_message,
            job.error_code,
            job.error_state.value if job.error_state else None,
            job.recovery_action.value if job.recovery_action else None,
            json.dumps(job.ai_provider_config.model_dump()) if job.ai_provider_config else None,
            json.dumps({k.value: v for k, v in job.ai_model_overrides.items()}),
            job.updated_at.isoformat(),
            json.dumps(job.metadata),
            job.id,
        ))

        # Capture rowcount immediately — the checkpoint DELETE below resets it
        updated_rows = cursor.rowcount

        # Update checkpoints - delete old and re-insert
        cursor.execute("DELETE FROM job_checkpoints WHERE job_id = ?", (job.id,))
        for checkpoint in job.checkpoints:
            _save_checkpoint(cursor, job.id, checkpoint)

        return updated_rows > 0


def delete_job(job_uuid: str, config: Optional[OrchestratorConfig] = None) -> bool:
    """Delete a job."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM orchestrator_jobs WHERE job_uuid = ?", (job_uuid,))
        return cursor.rowcount > 0


def list_jobs(
    state: Optional[WorkflowState] = None,
    account_token_id: Optional[str] = None,
    target_account: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    config: Optional[OrchestratorConfig] = None,
) -> List[OrchestratorJob]:
    """List jobs with optional filters."""
    with get_connection(config) as conn:
        cursor = conn.cursor()

        query = "SELECT * FROM orchestrator_jobs WHERE 1=1"
        params = []

        if state:
            query += " AND state = ?"
            params.append(state.value)
        if account_token_id:
            query += " AND account_token_id = ?"
            params.append(account_token_id)
        if target_account:
            query += " AND target_account = ?"
            params.append(target_account)

        query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor.execute(query, params)
        rows = cursor.fetchall()
        return [_row_to_job(cursor, row) for row in rows]


def get_jobs_by_state(
    states: List[WorkflowState],
    config: Optional[OrchestratorConfig] = None,
) -> List[OrchestratorJob]:
    """Get jobs in specific states."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        placeholders = ",".join("?" * len(states))
        cursor.execute(
            f"SELECT * FROM orchestrator_jobs WHERE state IN ({placeholders}) ORDER BY created_at",
            [s.value for s in states]
        )
        rows = cursor.fetchall()
        return [_row_to_job(cursor, row) for row in rows]


def get_pending_jobs(config: Optional[OrchestratorConfig] = None) -> List[OrchestratorJob]:
    """Get jobs that are pending execution (not in terminal state)."""
    active_states = [
        WorkflowState.INITIALIZED,
        WorkflowState.RESEARCH_PENDING,
        WorkflowState.RESEARCH_RUNNING,
        WorkflowState.RESEARCH_COMPLETED,
        WorkflowState.EDIT_PENDING,
        WorkflowState.EDIT_RUNNING,
        WorkflowState.EDIT_COMPLETED,
        WorkflowState.APPROVAL_PENDING,
        WorkflowState.APPROVED,
        WorkflowState.PUBLISH_PENDING,
        WorkflowState.PUBLISH_RUNNING,
    ]
    return get_jobs_by_state(active_states, config)


def get_scheduled_jobs(config: Optional[OrchestratorConfig] = None) -> List[OrchestratorJob]:
    """Get jobs scheduled for execution (past-due jobs that are ready to run)."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        now = datetime.now(timezone.utc).isoformat()
        cursor.execute("""
            SELECT * FROM orchestrator_jobs
            WHERE scheduled_time IS NOT NULL
            AND scheduled_time <= ?
            AND state IN ('initialized', 'research_pending')
            ORDER BY scheduled_time
        """, (now,))
        rows = cursor.fetchall()
        return [_row_to_job(cursor, row) for row in rows]


# Checkpoint operations

def _save_checkpoint(cursor: sqlite3.Cursor, job_id: int, checkpoint: CheckpointData) -> None:
    """Save a checkpoint."""
    cursor.execute("""
        INSERT INTO job_checkpoints (job_id, workflow_id, state, step_name, data, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        job_id,
        checkpoint.workflow_id,
        checkpoint.state.value,
        checkpoint.step_name,
        json.dumps(checkpoint.data),
        checkpoint.created_at.isoformat() if checkpoint.created_at else datetime.now(timezone.utc).isoformat(),
    ))


def save_checkpoint(job_id: int, checkpoint: CheckpointData, config: Optional[OrchestratorConfig] = None) -> None:
    """Save a checkpoint for a job."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        _save_checkpoint(cursor, job_id, checkpoint)


def get_checkpoints(job_id: int, config: Optional[OrchestratorConfig] = None) -> List[CheckpointData]:
    """Get all checkpoints for a job."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM job_checkpoints WHERE job_id = ? ORDER BY created_at
        """, (job_id,))
        rows = cursor.fetchall()
        return [_row_to_checkpoint(row) for row in rows]


def get_latest_checkpoint(job_id: int, config: Optional[OrchestratorConfig] = None) -> Optional[CheckpointData]:
    """Get the latest checkpoint for a job."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM job_checkpoints WHERE job_id = ? ORDER BY created_at DESC LIMIT 1
        """, (job_id,))
        row = cursor.fetchone()
        if not row:
            return None
        return _row_to_checkpoint(row)


def _row_to_checkpoint(row: sqlite3.Row) -> CheckpointData:
    """Convert database row to CheckpointData."""
    return CheckpointData(
        workflow_id=row['workflow_id'],
        state=WorkflowState(row['state']),
        step_name=row['step_name'],
        data=json.loads(row['data']) if row['data'] else {},
        created_at=datetime.fromisoformat(row['created_at']) if row['created_at'] else datetime.now(timezone.utc),
    )


def _row_to_job(cursor: sqlite3.Cursor, row: sqlite3.Row) -> OrchestratorJob:
    """Convert database row to OrchestratorJob."""
    # Load checkpoints
    cursor.execute("SELECT * FROM job_checkpoints WHERE job_id = ? ORDER BY created_at", (row['id'],))
    checkpoint_rows = cursor.fetchall()
    checkpoints = [_row_to_checkpoint(cr) for cr in checkpoint_rows]

    return OrchestratorJob(
        id=row['id'],
        job_uuid=row['job_uuid'],
        account_token_id=row['account_token_id'],
        target_account=row['target_account'],
        content_keywords=json.loads(row['content_keywords']) if row['content_keywords'] else [],
        content_category=row['content_category'],
        state=WorkflowState(row['state']),
        previous_state=WorkflowState(row['previous_state']) if row['previous_state'] else None,
        research_result=ResearchResult(**json.loads(row['research_result'])) if row['research_result'] else None,
        edit_plan=EditPlan(**json.loads(row['edit_plan'])) if row['edit_plan'] else None,
        edit_result=EditResult(**json.loads(row['edit_result'])) if row['edit_result'] else None,
        publish_result=PublishResult(**json.loads(row['publish_result'])) if row['publish_result'] else None,
        approval_gates=[ApprovalGate(**g) for g in json.loads(row['approval_gates'])] if row['approval_gates'] else [],
        current_gate_index=row['current_gate_index'],
        scheduled_time=datetime.fromisoformat(row['scheduled_time']) if row['scheduled_time'] else None,
        started_at=datetime.fromisoformat(row['started_at']) if row['started_at'] else None,
        completed_at=datetime.fromisoformat(row['completed_at']) if row['completed_at'] else None,
        max_retries=row['max_retries'],
        retry_count=row['retry_count'],
        last_retry_at=datetime.fromisoformat(row['last_retry_at']) if row['last_retry_at'] else None,
        error_message=row['error_message'],
        error_code=row['error_code'],
        error_state=WorkflowState(row['error_state']) if row['error_state'] else None,
        recovery_action=RecoveryAction(row['recovery_action']) if row['recovery_action'] else None,
        checkpoints=checkpoints,
        ai_provider_config=None,  # Complex deserialization, can add if needed
        ai_model_overrides={},  # Complex deserialization
        created_at=datetime.fromisoformat(row['created_at']) if row['created_at'] else None,
        updated_at=datetime.fromisoformat(row['updated_at']) if row['updated_at'] else None,
        metadata=json.loads(row['metadata']) if row['metadata'] else {},
    )


# Statistics

def get_stats(config: Optional[OrchestratorConfig] = None) -> Dict[str, Any]:
    """Get orchestrator statistics."""
    with get_connection(config) as conn:
        cursor = conn.cursor()

        # Total jobs
        cursor.execute("SELECT COUNT(*) FROM orchestrator_jobs")
        total = cursor.fetchone()[0]

        # By state
        cursor.execute("SELECT state, COUNT(*) FROM orchestrator_jobs GROUP BY state")
        by_state = {row[0]: row[1] for row in cursor.fetchall()}

        # By account
        cursor.execute("SELECT account_token_id, COUNT(*) FROM orchestrator_jobs GROUP BY account_token_id")
        by_account = {row[0]: row[1] for row in cursor.fetchall()}

        # Completed today
        today = datetime.now(timezone.utc).date().isoformat()
        cursor.execute("""
            SELECT COUNT(*) FROM orchestrator_jobs
            WHERE state = 'completed' AND DATE(completed_at) = ?
        """, (today,))
        completed_today = cursor.fetchone()[0]

        # Failed today
        cursor.execute("""
            SELECT COUNT(*) FROM orchestrator_jobs
            WHERE state = 'failed' AND DATE(completed_at) = ?
        """, (today,))
        failed_today = cursor.fetchone()[0]

        # Average completion time
        cursor.execute("""
            SELECT AVG(julianday(completed_at) - julianday(started_at)) * 86400
            FROM orchestrator_jobs
            WHERE state = 'completed' AND started_at IS NOT NULL AND completed_at IS NOT NULL
        """)
        avg_time = cursor.fetchone()[0] or 0.0

        return {
            'total_jobs': total,
            'by_state': by_state,
            'by_account': by_account,
            'completed_today': completed_today,
            'failed_today': failed_today,
            'avg_completion_time_seconds': avg_time,
        }


# Cleanup

def cleanup_old_jobs(days: int = 30, config: Optional[OrchestratorConfig] = None) -> int:
    """Delete jobs older than specified days (only terminal states)."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        # Age terminal jobs by completed_at (the natural expiry marker); fall back
        # to updated_at for terminal rows without a completion timestamp.
        cursor.execute("""
            DELETE FROM orchestrator_jobs
            WHERE state IN ('completed', 'failed', 'cancelled')
            AND COALESCE(completed_at, updated_at) < ?
        """, (cutoff,))
        return cursor.rowcount