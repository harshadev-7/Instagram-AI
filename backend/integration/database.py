"""SQLite database layer for Integration Pipeline.

Provides persistent storage for integration workflows, approval gates,
approval decisions, and audit chains with tamper-evident integrity.
"""

import sqlite3
import json
import hashlib
import hmac
import secrets
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, List, Dict, Any, Iterator, Tuple
from contextlib import contextmanager
import threading

from .models import (
    IntegrationWorkflow,
    IntegrationState,
    WorkflowStatus,
    ApprovalGate,
    ContentResearchResult,
    SourceAcquisitionResult,
    EditPlan,
    EditResult,
    QualityResult,
    PipelineStage,
)

logger = logging.getLogger(__name__)

# Database schema version
SCHEMA_VERSION = 1

# Thread-local storage for connections
_thread_local = threading.local()

# Audit chain key derivation (in production, this comes from secure key management)
# For now, derive from a configurable secret
_AUDIT_KEY: Optional[bytes] = None


def set_audit_key(key: bytes) -> None:
    """Set the audit chain HMAC key. Must be called before database initialization."""
    global _AUDIT_KEY
    _AUDIT_KEY = key


def get_audit_key(config: Optional['IntegrationConfig'] = None) -> bytes:
    """Get or derive the audit chain HMAC key."""
    global _AUDIT_KEY
    if _AUDIT_KEY is not None:
        return _AUDIT_KEY
    if config and hasattr(config, 'audit_key') and config.audit_key:
        return config.audit_key.encode() if isinstance(config.audit_key, str) else config.audit_key
    # Fallback: derive from a fixed string (NOT for production use)
    # In production, this MUST be set via set_audit_key() from secure key management
    return b"integration-audit-key-change-in-production"


def get_db_path(config: Optional['IntegrationConfig'] = None) -> Path:
    """Get the database file path."""
    if config is None:
        from .config import get_config
        config = get_config()
    return Path(config.database_paths.integration)


@contextmanager
def get_connection(config: Optional['IntegrationConfig'] = None) -> Iterator[sqlite3.Connection]:
    """Get a database connection with automatic commit/rollback."""
    db_path = get_db_path(config)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    # Use thread-local connection for connection pooling
    if not hasattr(_thread_local, 'connection') or _thread_local.connection is None:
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


def close_connection() -> None:
    """Close the thread-local connection."""
    if hasattr(_thread_local, 'connection') and _thread_local.connection:
        _thread_local.connection.close()
        _thread_local.connection = None


def initialize_database(config: Optional['IntegrationConfig'] = None) -> None:
    """Initialize the database schema with migrations."""
    with get_connection(config) as conn:
        cursor = conn.cursor()

        # Create schema version table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL,
                description TEXT
            )
        """)

        # Check current schema version
        cursor.execute("SELECT MAX(version) FROM schema_migrations")
        row = cursor.fetchone()
        current_version = row[0] if row and row[0] is not None else 0

        if current_version >= SCHEMA_VERSION:
            return  # Already up to date

        # Apply migrations
        if current_version < 1:
            _create_tables_v1(cursor)
            cursor.execute(
                "INSERT INTO schema_migrations (version, applied_at, description) VALUES (?, ?, ?)",
                (1, datetime.now(timezone.utc).isoformat(), 'Initial integration schema')
            )

        conn.commit()
        logger.info(f"Integration database initialized to schema version {SCHEMA_VERSION}")


def _create_tables_v1(cursor: sqlite3.Cursor) -> None:
    """Create version 1 tables for integration workflows."""

    # Main workflows table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS integration_workflows (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workflow_id TEXT UNIQUE NOT NULL,
            state TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            target_account TEXT NOT NULL,
            content_keywords TEXT,  -- JSON array
            content_category TEXT,

            -- Phase results (JSON)
            research_result TEXT,
            source_result TEXT,
            edit_plan TEXT,
            edit_result TEXT,
            quality_result TEXT,

            -- Output
            final_output_path TEXT,

            -- Metadata
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            error_message TEXT,

            -- Test mode flag (for security validation)
            test_mode INTEGER NOT NULL DEFAULT 0
        )
    """)

    # Approval gates table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS approval_gates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workflow_id INTEGER NOT NULL,
            gate_type TEXT NOT NULL,
            required INTEGER NOT NULL DEFAULT 1,
            timeout_hours INTEGER NOT NULL DEFAULT 24,
            approvers TEXT,  -- JSON array
            decision TEXT NOT NULL DEFAULT 'pending',
            decided_by TEXT,
            decided_at TEXT,
            feedback TEXT,
            decision_history TEXT,  -- JSON array
            created_at TEXT NOT NULL,
            FOREIGN KEY (workflow_id) REFERENCES integration_workflows (id) ON DELETE CASCADE
        )
    """)

    # Approval decisions table (immutable audit log)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS approval_decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workflow_id INTEGER NOT NULL,
            gate_id INTEGER NOT NULL,
            decision TEXT NOT NULL,  -- 'approved' or 'rejected'
            decided_by TEXT NOT NULL,
            decided_at TEXT NOT NULL,
            feedback TEXT,
            auth_method TEXT NOT NULL,  -- How the approver was authenticated
            auth_token_hash TEXT,       -- Hash of auth token (never store raw)
            ip_address TEXT,
            user_agent TEXT,
            request_id TEXT,            -- Unique request identifier
            created_at TEXT NOT NULL,
            FOREIGN KEY (workflow_id) REFERENCES integration_workflows (id) ON DELETE CASCADE,
            FOREIGN KEY (gate_id) REFERENCES approval_gates (id) ON DELETE CASCADE
        )
    """)

    # Audit chain table (tamper-evident log)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS audit_chain (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workflow_id INTEGER NOT NULL,
            event_type TEXT NOT NULL,  -- 'state_transition', 'approval_decision', 'config_change', etc.
            event_data TEXT NOT NULL,  -- JSON
            previous_hash TEXT NOT NULL,  -- Hash of previous entry (chain)
            current_hash TEXT NOT NULL,   -- Hash of this entry
            hmac_signature TEXT NOT NULL, -- HMAC of current_hash with audit key
            created_at TEXT NOT NULL,
            FOREIGN KEY (workflow_id) REFERENCES integration_workflows (id) ON DELETE CASCADE
        )
    """)

    # Indexes for common queries
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_uuid ON integration_workflows (workflow_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_state ON integration_workflows (state)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_status ON integration_workflows (status)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_account ON integration_workflows (target_account)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_created ON integration_workflows (created_at)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_test_mode ON integration_workflows (test_mode)")

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_gates_workflow ON approval_gates (workflow_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_gates_decision ON approval_gates (decision)")

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_decisions_workflow ON approval_decisions (workflow_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_decisions_gate ON approval_decisions (gate_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_decisions_decided_by ON approval_decisions (decided_by)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_decisions_created ON approval_decisions (created_at)")

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_audit_workflow ON audit_chain (workflow_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_chain (created_at)")


# =============================================================================
# Cryptographic helpers for audit chain
# =============================================================================

def _compute_hash(data: str) -> str:
    """Compute SHA-256 hash of data."""
    return hashlib.sha256(data.encode('utf-8')).hexdigest()


def _compute_hmac(data: str, key: bytes) -> str:
    """Compute HMAC-SHA256 of data with key."""
    return hmac.new(key, data.encode('utf-8'), hashlib.sha256).hexdigest()


def _create_audit_entry(
    workflow_db_id: int,
    event_type: str,
    event_data: Dict[str, Any],
    previous_hash: str,
    config: Optional['IntegrationConfig'] = None
) -> Tuple[str, str, str]:
    """Create an audit chain entry with hash and HMAC.

    Returns:
        Tuple of (current_hash, hmac_signature, event_data_json)
    """
    key = get_audit_key(config)
    event_json = json.dumps(event_data, sort_keys=True, separators=(',', ':'))

    # Chain hash: hash(previous_hash + event_json)
    chain_input = previous_hash + event_json
    current_hash = _compute_hash(chain_input)

    # HMAC of current_hash
    hmac_sig = _compute_hmac(current_hash, key)

    return current_hash, hmac_sig, event_json


def verify_audit_chain(workflow_db_id: int, config: Optional['IntegrationConfig'] = None) -> Tuple[bool, List[str]]:
    """Verify the integrity of the audit chain for a workflow.

    Returns:
        Tuple of (is_valid, list_of_errors)
    """
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT event_type, event_data, previous_hash, current_hash, hmac_signature, created_at
            FROM audit_chain
            WHERE workflow_id = ?
            ORDER BY id ASC
        """, (workflow_db_id,))
        rows = cursor.fetchall()

    if not rows:
        return True, []  # Empty chain is valid

    key = get_audit_key(config)
    errors = []
    expected_previous = "0" * 64  # Genesis previous hash

    for i, row in enumerate(rows):
        event_type = row['event_type']
        event_json = row['event_data']
        prev_hash = row['previous_hash']
        curr_hash = row['current_hash']
        hmac_sig = row['hmac_signature']

        # Verify chain linkage
        if prev_hash != expected_previous:
            errors.append(f"Entry {i} (event {event_type}): chain broken - previous_hash mismatch")

        # Verify current hash
        chain_input = prev_hash + event_json
        computed_hash = _compute_hash(chain_input)
        if computed_hash != curr_hash:
            errors.append(f"Entry {i} (event {event_type}): current_hash mismatch")

        # Verify HMAC
        computed_hmac = _compute_hmac(curr_hash, key)
        if computed_hmac != hmac_sig:
            errors.append(f"Entry {i} (event {event_type}): HMAC verification failed")

        expected_previous = curr_hash

    return len(errors) == 0, errors


# =============================================================================
# Workflow CRUD Operations
# =============================================================================

def _row_to_workflow(row: sqlite3.Row) -> IntegrationWorkflow:
    """Convert database row to IntegrationWorkflow model."""
    data = dict(row)

    # Parse JSON fields
    json_fields = ['content_keywords', 'research_result', 'source_result',
                   'edit_plan', 'edit_result', 'quality_result']
    for field in json_fields:
        if data.get(field):
            try:
                data[field] = json.loads(data[field])
            except json.JSONDecodeError:
                data[field] = None if field != 'content_keywords' else []

    # Convert enums
    if data.get('state'):
        data['state'] = IntegrationState(data['state'])
    if data.get('status'):
        data['status'] = WorkflowStatus(data['status'])

    # Parse datetime fields
    for field in ['created_at', 'updated_at', 'completed_at']:
        if data.get(field):
            try:
                data[field] = datetime.fromisoformat(data[field].replace('Z', '+00:00'))
            except (ValueError, TypeError):
                data[field] = None

    # Convert nested models
    if data.get('research_result'):
        data['research_result'] = ContentResearchResult(**data['research_result'])
    if data.get('source_result'):
        data['source_result'] = SourceAcquisitionResult(**data['source_result'])
    if data.get('edit_plan'):
        data['edit_plan'] = EditPlan(**data['edit_plan'])
    if data.get('edit_result'):
        data['edit_result'] = EditResult(**data['edit_result'])
    if data.get('quality_result'):
        data['quality_result'] = QualityResult(**data['quality_result'])

    # Remove internal id
    db_internal_id = data.pop('id', None)
    test_mode = data.pop('test_mode', 0)

    workflow = IntegrationWorkflow(**data)
    # IntegrationWorkflow doesn't have an 'id' field - only workflow_id
    # The internal DB id is stored in _internal_id for potential internal use
    if db_internal_id:
        workflow._internal_id = db_internal_id  # type: ignore
    workflow._test_mode = bool(test_mode)  # type: ignore

    return workflow


def _workflow_to_row(workflow: IntegrationWorkflow) -> Dict[str, Any]:
    """Convert IntegrationWorkflow model to database row dict."""
    # Serialize JSON fields
    content_keywords = json.dumps(workflow.content_keywords) if workflow.content_keywords else '[]'

    research_result = None
    if workflow.research_result:
        research_result = json.dumps(workflow.research_result.model_dump())

    source_result = None
    if workflow.source_result:
        source_result = json.dumps(workflow.source_result.model_dump())

    edit_plan = None
    if workflow.edit_plan:
        edit_plan = json.dumps(workflow.edit_plan.model_dump())

    edit_result = None
    if workflow.edit_result:
        edit_result = json.dumps(workflow.edit_result.model_dump())

    quality_result = None
    if workflow.quality_result:
        quality_result = json.dumps(workflow.quality_result.model_dump())

    test_mode = getattr(workflow, '_test_mode', False)

    return {
        'workflow_id': workflow.workflow_id,
        'state': workflow.state.value,
        'status': workflow.status.value,
        'target_account': workflow.target_account,
        'content_keywords': content_keywords,
        'content_category': workflow.content_category,
        'research_result': research_result,
        'source_result': source_result,
        'edit_plan': edit_plan,
        'edit_result': edit_result,
        'quality_result': quality_result,
        'final_output_path': str(workflow.final_output_path) if workflow.final_output_path else None,
        'created_at': workflow.created_at.isoformat() if workflow.created_at else datetime.now(timezone.utc).isoformat(),
        'updated_at': datetime.now(timezone.utc).isoformat(),
        'completed_at': workflow.completed_at.isoformat() if workflow.completed_at else None,
        'error_message': workflow.error_message,
        'test_mode': 1 if test_mode else 0,
    }


def create_workflow(workflow: IntegrationWorkflow, config: Optional['IntegrationConfig'] = None) -> IntegrationWorkflow:
    """Create a new integration workflow."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        row = _workflow_to_row(workflow)

        cursor.execute("""
            INSERT INTO integration_workflows (
                workflow_id, state, status, target_account, content_keywords, content_category,
                research_result, source_result, edit_plan, edit_result, quality_result,
                final_output_path, created_at, updated_at, completed_at, error_message, test_mode
            ) VALUES (
                :workflow_id, :state, :status, :target_account, :content_keywords, :content_category,
                :research_result, :source_result, :edit_plan, :edit_result, :quality_result,
                :final_output_path, :created_at, :updated_at, :completed_at, :error_message, :test_mode
            )
        """, row)

        db_id = cursor.lastrowid

        # Create genesis audit entry
        _append_audit_entry(
            db_id,
            'workflow_created',
            {'workflow_id': workflow.workflow_id, 'initial_state': workflow.state.value},
            config
        )

        return workflow


def get_workflow(workflow_id: str, config: Optional['IntegrationConfig'] = None) -> Optional[IntegrationWorkflow]:
    """Get a workflow by UUID."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM integration_workflows WHERE workflow_id = ?", (workflow_id,))
        row = cursor.fetchone()
        if not row:
            return None
        return _row_to_workflow(row)


def get_workflow_by_db_id(db_id: int, config: Optional['IntegrationConfig'] = None) -> Optional[IntegrationWorkflow]:
    """Get a workflow by database ID."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM integration_workflows WHERE id = ?", (db_id,))
        row = cursor.fetchone()
        if not row:
            return None
        return _row_to_workflow(row)


def update_workflow(workflow: IntegrationWorkflow, config: Optional['IntegrationConfig'] = None) -> bool:
    """Update an existing workflow."""
    if not hasattr(workflow, 'id') or workflow.id is None:  # type: ignore
        raise ValueError("Cannot update workflow without database ID")

    with get_connection(config) as conn:
        cursor = conn.cursor()

        # Get previous state for audit
        cursor.execute("SELECT state FROM integration_workflows WHERE id = ?", (workflow.id,))  # type: ignore
        prev_row = cursor.fetchone()
        previous_state = prev_row['state'] if prev_row else None

        row = _workflow_to_row(workflow)

        cursor.execute("""
            UPDATE integration_workflows SET
                state = :state,
                status = :status,
                target_account = :target_account,
                content_keywords = :content_keywords,
                content_category = :content_category,
                research_result = :research_result,
                source_result = :source_result,
                edit_plan = :edit_plan,
                edit_result = :edit_result,
                quality_result = :quality_result,
                final_output_path = :final_output_path,
                updated_at = :updated_at,
                completed_at = :completed_at,
                error_message = :error_message,
                test_mode = :test_mode
            WHERE id = :id
        """, {**row, 'id': workflow.id})  # type: ignore

        updated = cursor.rowcount > 0

        if updated and previous_state and previous_state != workflow.state.value:
            _append_audit_entry(
                workflow.id,  # type: ignore
                'state_transition',
                {
                    'workflow_id': workflow.workflow_id,
                    'from_state': previous_state,
                    'to_state': workflow.state.value,
                },
                config
            )

        return updated


def list_workflows(
    state: Optional[IntegrationState] = None,
    status: Optional[WorkflowStatus] = None,
    target_account: Optional[str] = None,
    test_mode: Optional[bool] = None,
    limit: int = 100,
    offset: int = 0,
    config: Optional['IntegrationConfig'] = None,
) -> List[IntegrationWorkflow]:
    """List workflows with optional filters."""
    with get_connection(config) as conn:
        cursor = conn.cursor()

        query = "SELECT * FROM integration_workflows WHERE 1=1"
        params = []

        if state:
            query += " AND state = ?"
            params.append(state.value)
        if status:
            query += " AND status = ?"
            params.append(status.value)
        if target_account:
            query += " AND target_account = ?"
            params.append(target_account.lstrip('@').lower())
        if test_mode is not None:
            query += " AND test_mode = ?"
            params.append(1 if test_mode else 0)

        query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor.execute(query, params)
        rows = cursor.fetchall()
        return [_row_to_workflow(row) for row in rows]


def get_workflows_by_state(
    states: List[IntegrationState],
    config: Optional['IntegrationConfig'] = None,
) -> List[IntegrationWorkflow]:
    """Get workflows in specific states."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        placeholders = ",".join("?" * len(states))
        cursor.execute(
            f"SELECT * FROM integration_workflows WHERE state IN ({placeholders}) ORDER BY created_at",
            [s.value for s in states]
        )
        rows = cursor.fetchall()
        return [_row_to_workflow(row) for row in rows]


def get_pending_workflows(config: Optional['IntegrationConfig'] = None) -> List[IntegrationWorkflow]:
    """Get workflows that are pending execution (not in terminal state)."""
    active_states = [
        IntegrationState.INITIALIZED,
        IntegrationState.CONTENT_RESEARCH,
        IntegrationState.SOURCE_ACQUISITION,
        IntegrationState.EDIT_PENDING,
        IntegrationState.EDIT_RUNNING,
        IntegrationState.EDIT_COMPLETED,
        IntegrationState.QUALITY_CHECK,
        IntegrationState.APPROVAL_PENDING,
        IntegrationState.APPROVED,
        IntegrationState.RENDERING,
    ]
    return get_workflows_by_state(active_states, config)


def delete_workflow(workflow_id: str, config: Optional['IntegrationConfig'] = None) -> bool:
    """Delete a workflow (cascades to gates, decisions, audit)."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM integration_workflows WHERE workflow_id = ?", (workflow_id,))
        return cursor.rowcount > 0


# =============================================================================
# Approval Gate Operations
# =============================================================================

def _row_to_gate(row: sqlite3.Row) -> ApprovalGate:
    """Convert database row to ApprovalGate model."""
    data = dict(row)

    # Parse JSON fields
    if data.get('approvers'):
        try:
            data['approvers'] = json.loads(data['approvers'])
        except json.JSONDecodeError:
            data['approvers'] = []
    else:
        data['approvers'] = []

    if data.get('decision_history'):
        try:
            data['decision_history'] = json.loads(data['decision_history'])
        except json.JSONDecodeError:
            data['decision_history'] = []
    else:
        data['decision_history'] = []

    # Parse datetime
    if data.get('decided_at'):
        try:
            data['decided_at'] = datetime.fromisoformat(data['decided_at'].replace('Z', '+00:00'))
        except (ValueError, TypeError):
            data['decided_at'] = None

    if data.get('created_at'):
        try:
            data['created_at'] = datetime.fromisoformat(data['created_at'].replace('Z', '+00:00'))
        except (ValueError, TypeError):
            data['created_at'] = datetime.now(timezone.utc)

    # Remove internal fields
    data.pop('id', None)
    data.pop('workflow_id', None)

    return ApprovalGate(**data)


def add_approval_gate(
    workflow_db_id: int,
    gate: ApprovalGate,
    config: Optional['IntegrationConfig'] = None
) -> int:
    """Add an approval gate to a workflow. Returns gate ID."""
    with get_connection(config) as conn:
        cursor = conn.cursor()

        approvers_json = json.dumps(gate.approvers) if gate.approvers else '[]'
        history_json = json.dumps(gate.decision_history) if gate.decision_history else '[]'

        cursor.execute("""
            INSERT INTO approval_gates (
                workflow_id, gate_type, required, timeout_hours, approvers,
                decision, decided_by, decided_at, feedback, decision_history, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            workflow_db_id,
            gate.gate_type,
            1 if gate.required else 0,
            gate.timeout_hours,
            approvers_json,
            gate.decision,
            gate.decided_by,
            gate.decided_at.isoformat() if gate.decided_at else None,
            gate.feedback,
            history_json,
            datetime.now(timezone.utc).isoformat(),
        ))

        gate_id = cursor.lastrowid

        _append_audit_entry(
            workflow_db_id,
            'approval_gate_added',
            {
                'gate_id': gate_id,
                'gate_type': gate.gate_type,
                'required': gate.required,
                'timeout_hours': gate.timeout_hours,
                'approvers': gate.approvers,
            },
            config
        )

        return gate_id


def get_approval_gates(workflow_db_id: int, config: Optional['IntegrationConfig'] = None) -> List[ApprovalGate]:
    """Get all approval gates for a workflow."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM approval_gates WHERE workflow_id = ? ORDER BY id", (workflow_db_id,))
        rows = cursor.fetchall()
        return [_row_to_gate(row) for row in rows]


def update_approval_gate(
    workflow_db_id: int,
    gate_index: int,
    gate: ApprovalGate,
    config: Optional['IntegrationConfig'] = None
) -> bool:
    """Update an approval gate by index (0-based)."""
    with get_connection(config) as conn:
        cursor = conn.cursor()

        # Get gate ID by index
        cursor.execute("SELECT id FROM approval_gates WHERE workflow_id = ? ORDER BY id", (workflow_db_id,))
        rows = cursor.fetchall()
        if gate_index >= len(rows):
            return False

        gate_id = rows[gate_index]['id']

        approvers_json = json.dumps(gate.approvers) if gate.approvers else '[]'
        history_json = json.dumps(gate.decision_history) if gate.decision_history else '[]'

        cursor.execute("""
            UPDATE approval_gates SET
                gate_type = ?,
                required = ?,
                timeout_hours = ?,
                approvers = ?,
                decision = ?,
                decided_by = ?,
                decided_at = ?,
                feedback = ?,
                decision_history = ?
            WHERE id = ?
        """, (
            gate.gate_type,
            1 if gate.required else 0,
            gate.timeout_hours,
            approvers_json,
            gate.decision,
            gate.decided_by,
            gate.decided_at.isoformat() if gate.decided_at else None,
            gate.feedback,
            history_json,
            gate_id,
        ))

        updated = cursor.rowcount > 0

        if updated:
            _append_audit_entry(
                workflow_db_id,
                'approval_gate_updated',
                {
                    'gate_id': gate_id,
                    'gate_index': gate_index,
                    'decision': gate.decision,
                    'decided_by': gate.decided_by,
                },
                config
            )

        return updated


def record_approval_decision(
    workflow_db_id: int,
    gate_index: int,
    decision: str,
    decided_by: str,
    feedback: Optional[str],
    auth_method: str,
    auth_token_hash: Optional[str],
    ip_address: Optional[str],
    user_agent: Optional[str],
    request_id: str,
    config: Optional['IntegrationConfig'] = None
) -> Tuple[bool, Optional[str]]:
    """Record an approval decision with full audit trail.

    Returns:
        Tuple of (success, error_message)
    """
    if decision not in ('approved', 'rejected'):
        return False, "Invalid decision: must be 'approved' or 'rejected'"

    if not decided_by or not decided_by.strip():
        return False, "Approver identity cannot be empty"

    if not request_id or not request_id.strip():
        return False, "Request ID is required"

    with get_connection(config) as conn:
        cursor = conn.cursor()

        # Get gate ID by index
        cursor.execute("SELECT id FROM approval_gates WHERE workflow_id = ? ORDER BY id", (workflow_db_id,))
        rows = cursor.fetchall()
        if gate_index >= len(rows):
            return False, f"Gate index {gate_index} out of range"

        gate_id = rows[gate_index]['id']

        # Verify gate exists and get current state
        cursor.execute("SELECT * FROM approval_gates WHERE id = ?", (gate_id,))
        gate_row = cursor.fetchone()
        if not gate_row:
            return False, "Gate not found"

        # Check for duplicate/conflicting decisions in gate's decision_history
        history = []
        if gate_row['decision_history']:
            try:
                history = json.loads(gate_row['decision_history'])
            except json.JSONDecodeError:
                history = []

        for entry in history:
            if entry.get('decided_by') == decided_by and entry.get('decision') == decision:
                return False, f"Duplicate decision: {decided_by} already {decision}"
            if entry.get('decided_by') == decided_by and entry.get('decision') != decision:
                return False, f"Conflicting decision: {decided_by} previously {entry.get('decision')}"

        # Check if gate already has a final decision
        if gate_row['decision'] in ('approved', 'rejected'):
            return False, f"Gate already decided: {gate_row['decision']}"

        # Check if approver is authorized
        approvers = []
        if gate_row['approvers']:
            try:
                approvers = json.loads(gate_row['approvers'])
            except json.JSONDecodeError:
                approvers = []

        if approvers and decided_by not in approvers:
            return False, f"Approver {decided_by} not authorized for this gate"

        # Record the decision in approval_decisions (immutable log)
        now = datetime.now(timezone.utc)
        cursor.execute("""
            INSERT INTO approval_decisions (
                workflow_id, gate_id, decision, decided_by, decided_at,
                feedback, auth_method, auth_token_hash, ip_address, user_agent, request_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            workflow_db_id,
            gate_id,
            decision,
            decided_by,
            now.isoformat(),
            feedback,
            auth_method,
            auth_token_hash,
            ip_address,
            user_agent,
            request_id,
            now.isoformat(),
        ))

        # Update the gate with the decision
        new_history = history + [{
            'decision': decision,
            'decided_by': decided_by,
            'decided_at': now.isoformat(),
            'feedback': feedback,
        }]

        cursor.execute("""
            UPDATE approval_gates SET
                decision = ?,
                decided_by = ?,
                decided_at = ?,
                feedback = ?,
                decision_history = ?
            WHERE id = ?
        """, (
            decision,
            decided_by,
            now.isoformat(),
            feedback,
            json.dumps(new_history),
            gate_id,
        ))

        # Append audit entry
        _append_audit_entry(
            workflow_db_id,
            'approval_decision',
            {
                'gate_id': gate_id,
                'gate_index': gate_index,
                'decision': decision,
                'decided_by': decided_by,
                'auth_method': auth_method,
                'request_id': request_id,
            },
            config
        )

        return True, None


def get_approval_decisions(
    workflow_db_id: int,
    config: Optional['IntegrationConfig'] = None
) -> List[Dict[str, Any]]:
    """Get all approval decisions for a workflow."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM approval_decisions
            WHERE workflow_id = ?
            ORDER BY created_at
        """, (workflow_db_id,))
        rows = cursor.fetchall()
        return [dict(row) for row in rows]


# =============================================================================
# Audit Chain Operations
# =============================================================================

def _append_audit_entry(
    workflow_db_id: int,
    event_type: str,
    event_data: Dict[str, Any],
    config: Optional['IntegrationConfig'] = None
) -> None:
    """Append an entry to the audit chain."""
    with get_connection(config) as conn:
        cursor = conn.cursor()

        # Get previous hash
        cursor.execute("""
            SELECT current_hash FROM audit_chain
            WHERE workflow_id = ?
            ORDER BY id DESC LIMIT 1
        """, (workflow_db_id,))
        row = cursor.fetchone()
        previous_hash = row['current_hash'] if row else "0" * 64

        # Create new entry
        current_hash, hmac_sig, event_json = _create_audit_entry(
            workflow_db_id, event_type, event_data, previous_hash, config
        )

        cursor.execute("""
            INSERT INTO audit_chain (
                workflow_id, event_type, event_data, previous_hash,
                current_hash, hmac_signature, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            workflow_db_id,
            event_type,
            event_json,
            previous_hash,
            current_hash,
            hmac_sig,
            datetime.now(timezone.utc).isoformat(),
        ))


def get_audit_chain(
    workflow_db_id: int,
    config: Optional['IntegrationConfig'] = None
) -> List[Dict[str, Any]]:
    """Get the full audit chain for a workflow."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM audit_chain
            WHERE workflow_id = ?
            ORDER BY id
        """, (workflow_db_id,))
        rows = cursor.fetchall()
        return [dict(row) for row in rows]


def verify_workflow_integrity(
    workflow_db_id: int,
    config: Optional['IntegrationConfig'] = None
) -> Tuple[bool, List[str]]:
    """Verify the complete integrity of a workflow's audit chain.

    Returns:
        Tuple of (is_valid, list_of_errors)
    """
    return verify_audit_chain(workflow_db_id, config)


# =============================================================================
# Restart Recovery
# =============================================================================

def get_recoverable_workflows(config: Optional['IntegrationConfig'] = None) -> List[IntegrationWorkflow]:
    """Get workflows that can be recovered after a restart.

    Returns workflows in non-terminal states that were interrupted.
    """
    recoverable_states = [
        IntegrationState.INITIALIZED,
        IntegrationState.CONTENT_RESEARCH,
        IntegrationState.SOURCE_ACQUISITION,
        IntegrationState.EDIT_PENDING,
        IntegrationState.EDIT_RUNNING,
        IntegrationState.EDIT_COMPLETED,
        IntegrationState.QUALITY_CHECK,
        IntegrationState.APPROVAL_PENDING,
        IntegrationState.APPROVED,
        IntegrationState.RENDERING,
    ]
    return get_workflows_by_state(recoverable_states, config)


def validate_workflow_for_recovery(
    workflow: IntegrationWorkflow,
    config: Optional['IntegrationConfig'] = None
) -> Tuple[bool, List[str]]:
    """Validate a workflow is safe to resume after restart.

    Checks:
    1. Audit chain integrity
    2. State machine consistency
    3. Approval gate validity (not expired)
    4. Test mode consistency

    Returns:
        Tuple of (is_valid, list_of_errors)
    """
    errors = []

    if not hasattr(workflow, 'id') or workflow.id is None:  # type: ignore
        errors.append("Workflow missing database ID")
        return False, errors

    # 1. Verify audit chain integrity
    is_valid, audit_errors = verify_audit_chain(workflow.id, config)  # type: ignore
    if not is_valid:
        errors.extend([f"Audit chain: {e}" for e in audit_errors])

    # 2. Validate state machine consistency
    # (This is implicitly validated by the state machine, but check for impossible states)
    terminal_states = {IntegrationState.COMPLETED, IntegrationState.FAILED,
                       IntegrationState.REJECTED, IntegrationState.CANCELLED}
    if workflow.state in terminal_states:
        errors.append(f"Workflow in terminal state {workflow.state.value} should not be recovered")

    # 3. Check approval gates for expiry
    for i, gate in enumerate(workflow.approval_gates):
        if gate.decision == 'approved' and gate.is_expired():
            errors.append(f"Gate {i} ({gate.gate_type}): approval expired")
        if gate.decision == 'pending' and gate.required:
            # Check if gate has timed out from creation
            # (We'd need gate creation time; for now, rely on workflow-level timeout)
            pass

    # 4. Test mode consistency check
    test_mode = getattr(workflow, '_test_mode', False)
    if test_mode:
        # In test mode, verify this is actually a test environment
        import os
        if not os.environ.get('PYTEST_CURRENT_TEST') and not os.environ.get('INTEGRATION_TEST_MODE'):
            errors.append("Workflow marked as test_mode but not running in test environment")

    return len(errors) == 0, errors


# =============================================================================
# Statistics and Cleanup
# =============================================================================

def get_workflow_stats(config: Optional['IntegrationConfig'] = None) -> Dict[str, Any]:
    """Get workflow statistics."""
    with get_connection(config) as conn:
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM integration_workflows")
        total = cursor.fetchone()[0]

        cursor.execute("SELECT state, COUNT(*) FROM integration_workflows GROUP BY state")
        by_state = {row[0]: row[1] for row in cursor.fetchall()}

        cursor.execute("SELECT status, COUNT(*) FROM integration_workflows GROUP BY status")
        by_status = {row[0]: row[1] for row in cursor.fetchall()}

        cursor.execute("SELECT test_mode, COUNT(*) FROM integration_workflows GROUP BY test_mode")
        by_test_mode = {bool(row[0]): row[1] for row in cursor.fetchall()}

        return {
            'total': total,
            'by_state': by_state,
            'by_status': by_status,
            'by_test_mode': by_test_mode,
        }


def cleanup_old_workflows(days: int = 30, config: Optional['IntegrationConfig'] = None) -> int:
    """Delete workflows older than specified days (only terminal states)."""
    with get_connection(config) as conn:
        cursor = conn.cursor()
        cutoff = (datetime.now(timezone.utc) - __import__('datetime').timedelta(days=days)).isoformat()
        cursor.execute("""
            DELETE FROM integration_workflows
            WHERE state IN ('completed', 'failed', 'rejected', 'cancelled')
            AND COALESCE(completed_at, updated_at) < ?
        """, (cutoff,))
        return cursor.rowcount


# Import IntegrationConfig for type hints
from .config import IntegrationConfig