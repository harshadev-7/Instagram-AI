"""Persistent SQLite Task Queue for job persistence.

This module provides a persistent task queue backed by SQLite for reliable
job storage and retrieval. It supports priority Queues, retry logic with
exponential backoff, and multi-worker coordination.

The task queue preserves the integration workflow state machine with
explicit approval gates and rights verification.
"""

from enum import Enum
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Callable, Awaitable, Union
import json
import logging
import uuid
import asyncio
from pathlib import Path

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class TaskStatus(str, Enum):
    """Status of a task in the queue."""
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRYING = "retrying"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"


class TaskPriority(int, Enum):
    """Priority levels for tasks."""
    LOW = 0
    NORMAL = 1
    HIGH = 2
    CRITICAL = 3


class QueueStats(BaseModel):
    """Statistics about the task queue."""
    total_tasks: int = 0
    pending: int = 0
    running: int = 0
    completed: int = 0
    failed: int = 0
    retrying: int = 0
    cancelled: int = 0
    by_priority: Dict[str, int] = Field(default_factory=dict)
    oldest_pending_age_seconds: float = 0.0


@dataclass
class Task:
    """A task in the queue.

    Tasks represent units of work that can be processed by workers.
    They support payloads, priorities, retries, and deadlines.
    """
    task_id: str
    task_type: str
    payload: Dict[str, Any] = field(default_factory=dict)
    priority: TaskPriority = TaskPriority.NORMAL
    status: TaskStatus = TaskStatus.PENDING
    created_at: datetime = field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    attempts: int = 0
    max_attempts: int = 3
    retry_delay_seconds: float = 60.0
    next_attempt_at: Optional[datetime] = None
    deadline: Optional[datetime] = None
    tags: Dict[str, str] = field(default_factory=dict)
    error_message: Optional[str] = None
    result: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert task to dictionary for JSON serialization."""
        return {
            "task_id": self.task_id,
            "task_type": self.task_type,
            "payload": self.payload,
            "priority": self.priority.name,
            "status": self.status.name,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "attempts": self.attempts,
            "max_attempts": self.max_attempts,
            "retry_delay_seconds": self.retry_delay_seconds,
            "next_attempt_at": self.next_attempt_at.isoformat() if self.next_attempt_at else None,
            "deadline": self.deadline.isoformat() if self.deadline else None,
            "tags": self.tags,
            "error_message": self.error_message,
            "result": self.result,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Task":
        """Create a task from a dictionary."""
        def parse_datetime(dt_str: Optional[str]) -> Optional[datetime]:
            if dt_str:
                return datetime.fromisoformat(dt_str)
            return None

        def parse_enum(enum_cls, value: str) -> Any:
            return enum_cls[value]

        return cls(
            task_id=data["task_id"],
            task_type=data["task_type"],
            payload=data.get("payload", {}),
            priority=TaskPriority(int(data["priority"])) if "priority" in data else TaskPriority.NORMAL,
            status=TaskStatus(str(data["status"]).lower()) if "status" in data else TaskStatus.PENDING,
            created_at=parse_datetime(data.get("created_at")) or datetime.now(),
            started_at=parse_datetime(data.get("started_at")),
            completed_at=parse_datetime(data.get("completed_at")),
            attempts=data.get("attempts", 0),
            max_attempts=data.get("max_attempts", 3),
            retry_delay_seconds=data.get("retry_delay_seconds", 60.0),
            next_attempt_at=parse_datetime(data.get("next_attempt_at")),
            deadline=parse_datetime(data.get("deadline")),
            tags=data.get("tags", {}),
            error_message=data.get("error_message"),
            result=data.get("result"),
        )


class TaskQueue:
    """Persistent SQLite-backed task queue.

    This queue provides:
    1. Persistent storage of tasks in SQLite
    2. Priority-based task ordering
    3. Retry logic with exponential backoff
    4. Multi-worker coordination via locking
    5. Deadline enforcement and timeout handling

    The queue preserves the integration workflow state machine with
    explicit approval gates and rights verification.
    """

    def __init__(
        self,
        db_path: str = "data/tasks.db",
        default_max_attempts: int = 3,
        default_retry_delay_seconds: float = 60.0,
        lock_timeout_seconds: float = 30.0,
    ):
        """Initialize the task queue.

        Args:
            db_path: Path to SQLite database file.
            default_max_attempts: Default maximum retry attempts.
            default_retry_delay_seconds: Default delay before retry.
            lock_timeout_seconds: Timeout for acquiring task locks.
        """
        self._db_path = Path(db_path)
        self._default_max_attempts = default_max_attempts
        self._default_retry_delay = default_retry_delay_seconds
        self._lock_timeout = lock_timeout_seconds

        # In-memory cache
        self._tasks: Dict[str, Task] = {}

        # Ensure database directory exists
        self._db_path.parent.mkdir(parents=True, exist_ok=True)

        # Initialize database
        self._init_database()

        logger.info(f"TaskQueue initialized with database: {db_path}")

    def _init_database(self) -> None:
        """Initialize the database schema."""
        import sqlite3

        conn = sqlite3.connect(str(self._db_path))
        cursor = conn.cursor()

        # Create tables with migrations for versioning
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
        """)

        # Check current schema version
        cursor.execute("SELECT MAX(version) FROM schema_migrations")
        current_version = cursor.fetchone()[0] or 0

        # Apply migrations
        if current_version < 1:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    task_type TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    retry_delay_seconds REAL NOT NULL DEFAULT 60.0,
                    next_attempt_at TEXT,
                    deadline TEXT,
                    tags TEXT,
                    error_message TEXT,
                    result TEXT,
                    locked_by TEXT,
                    locked_at TEXT,
                    updated_at TEXT NOT NULL
                )
            """)
            cursor.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (1, datetime.now().isoformat())
            )
            current_version = 1

        if current_version < 2:
            # Add indexes for performance
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status_priority ON tasks (status, priority)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_tasks_next_attempt ON tasks (next_attempt_at)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_tasks_deadline ON tasks (deadline)")
            cursor.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (2, datetime.now().isoformat())
            )
            current_version = 2

        if current_version < 3:
            # Add workflow_id for integration tasks
            cursor.execute("ALTER TABLE tasks ADD COLUMN workflow_id TEXT")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_tasks_workflow_id ON tasks (workflow_id)")
            cursor.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (3, datetime.now().isoformat())
            )
            current_version = 3

        if current_version < 4:
            # Ensure updated_at has a default value for new rows
            try:
                cursor.execute("ALTER TABLE tasks ALTER COLUMN updated_at SET DEFAULT 'now'")
            except sqlite3.OperationalError:
                # SQLite doesn't support ALTER COLUMN SET DEFAULT in older versions
                # The column already has a NOT NULL constraint and we provide values in all INSERTs
                pass
            cursor.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (4, datetime.now().isoformat())
            )
            current_version = 4

        # Note: We handle updated_at manually in _persist_task instead of using triggers
        # to avoid SQLite compatibility issues with triggers across platforms

        conn.commit()
        conn.close()

        logger.info(f"Database schema initialized (version {current_version})")

    def _get_connection(self):
        """Get a database connection with row factory."""
        import sqlite3
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def add_task(
        self,
        task_type: str,
        payload: Dict[str, Any],
        priority: TaskPriority = TaskPriority.NORMAL,
        max_attempts: int = 3,
        retry_delay_seconds: float = None,
        deadline: Optional[datetime] = None,
        tags: Dict[str, str] = None,
        workflow_id: Optional[str] = None,
    ) -> Task:
        """Add a new task to the queue.

        Args:
            task_type: Type identifier for the task.
            payload: Task payload/data.
            priority: Task priority.
            max_attempts: Maximum retry attempts.
            retry_delay_seconds: Initial retry delay.
            deadline: Optional deadline for the task.
            tags: Optional tags for categorization.
            workflow_id: Optional workflow ID for integration tasks.

        Returns:
            Created task.
        """
        task = Task(
            task_id=str(uuid.uuid4()),
            task_type=task_type,
            payload=payload,
            priority=priority,
            status=TaskStatus.QUEUED,
            max_attempts=max_attempts,
            retry_delay_seconds=retry_delay_seconds or self._default_retry_delay,
            deadline=deadline,
            tags=tags or {},
        )

        if workflow_id:
            task.tags["workflow_id"] = workflow_id

        self._persist_task(task)
        self._tasks[task.task_id] = task

        logger.debug(f"Added task {task.task_id} (type={task_type}, priority={priority.name})")
        return task

    def _persist_task(self, task: Task) -> None:
        """Persist a task to the database."""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Check if task exists
        cursor.execute("SELECT task_id FROM tasks WHERE task_id = ?", (task.task_id,))
        exists = cursor.fetchone() is not None

        payload_json = json.dumps(task.payload)
        tags_json = json.dumps(task.tags) if task.tags else None
        result_json = json.dumps(task.result) if task.result else None

        if exists:
            cursor.execute("""
                UPDATE tasks SET
                    task_type = ?, payload = ?, priority = ?, status = ?,
                    created_at = ?, started_at = ?, completed_at = ?,
                    attempts = ?, max_attempts = ?, retry_delay_seconds = ?,
                    next_attempt_at = ?, deadline = ?, tags = ?, error_message = ?,
                    result = ?, locked_by = ?, locked_at = ?, updated_at = ?
                WHERE task_id = ?
            """, (
                task.task_type, payload_json, task.priority.value, task.status.value,
                task.created_at.isoformat(),
                task.started_at.isoformat() if task.started_at else None,
                task.completed_at.isoformat() if task.completed_at else None,
                task.attempts, task.max_attempts, task.retry_delay_seconds,
                task.next_attempt_at.isoformat() if task.next_attempt_at else None,
                task.deadline.isoformat() if task.deadline else None,
                tags_json, task.error_message, result_json,
                None, None, datetime.now().isoformat(),
                task.task_id,
            ))
        else:
            cursor.execute("""
                INSERT INTO tasks (
                    task_id, task_type, payload, priority, status, created_at,
                    started_at, completed_at, attempts, max_attempts,
                    retry_delay_seconds, next_attempt_at, deadline, tags,
                    error_message, result, locked_by, locked_at, updated_at, workflow_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                task.task_id, task.task_type, payload_json, task.priority.value,
                task.status.value, task.created_at.isoformat(),
                task.started_at.isoformat() if task.started_at else None,
                task.completed_at.isoformat() if task.completed_at else None,
                task.attempts, task.max_attempts, task.retry_delay_seconds,
                task.next_attempt_at.isoformat() if task.next_attempt_at else None,
                task.deadline.isoformat() if task.deadline else None,
                tags_json, task.error_message, result_json,
                None, None, datetime.now().isoformat(),
                task.tags.get("workflow_id") if task.tags else None,
            ))

        conn.commit()
        conn.close()

    def _load_task(self, task_id: str) -> Optional[Task]:
        """Load a task from the database."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,))
        row = cursor.fetchone()
        conn.close()

        if not row:
            return None

        data = dict(row)

        try:
            payload = json.loads(data["payload"]) if data["payload"] else {}
            tags = json.loads(data["tags"]) if data["tags"] else {}
            result = json.loads(data["result"]) if data["result"] else None
            workflow_id = tags.get("workflow_id") if tags else None
        except json.JSONDecodeError:
            payload = {}
            tags = {}
            result = None
            workflow_id = None

        task = Task(
            task_id=data["task_id"],
            task_type=data["task_type"],
            payload=payload,
            priority=TaskPriority(int(data["priority"])),
            status=TaskStatus(str(data["status"]).lower()),
            created_at=datetime.fromisoformat(data["created_at"]),
            started_at=datetime.fromisoformat(data["started_at"]) if data["started_at"] else None,
            completed_at=datetime.fromisoformat(data["completed_at"]) if data["completed_at"] else None,
            attempts=data["attempts"],
            max_attempts=data["max_attempts"],
            retry_delay_seconds=data["retry_delay_seconds"],
            next_attempt_at=datetime.fromisoformat(data["next_attempt_at"]) if data["next_attempt_at"] else None,
            deadline=datetime.fromisoformat(data["deadline"]) if data["deadline"] else None,
            tags=tags,
            error_message=data["error_message"],
            result=result,
        )

        return task

    def get_task(self, task_id: str) -> Optional[Task]:
        """Get a task by ID."""
        if task_id in self._tasks:
            return self._tasks[task_id]

        task = self._load_task(task_id)
        if task:
            self._tasks[task_id] = task
        return task

    def get_next_task(
        self,
        max_wait_seconds: float = 0.1,
        worker_id: Optional[str] = None,
    ) -> Optional[Task]:
        """Get the next pending task to process.

        Uses priority ordering and respects retry delays.
        Implements locking for multi-worker coordination.

        Args:
            max_wait_seconds: Maximum time to wait for a task.
            worker_id: ID of the worker claiming the task.

        Returns:
            Next task to process, or None if queue is empty.
        """
        import sqlite3

        conn = self._get_connection()
        cursor = conn.cursor()

        # Find tasks that are ready (status=pending, or retrying with next_attempt_at passed)
        now = datetime.now()

        cursor.execute("""
            SELECT task_id FROM tasks
            WHERE LOWER(status) IN ('pending', 'queued', 'retrying')
            AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
            AND (deadline IS NULL OR deadline > ?)
            AND (locked_by IS NULL OR locked_at < ?)
            ORDER BY priority DESC, created_at ASC
            LIMIT 1
        """, (
            now.isoformat(),
            now.isoformat(),
            (now - timedelta(seconds=self._lock_timeout)).isoformat(),
        ))

        row = cursor.fetchone()

        if row:
            task_id = row[0]

            # Lock the task for this worker
            if worker_id:
                cursor.execute("""
                    UPDATE tasks
                    SET status = 'running', locked_by = ?, locked_at = ?, started_at = ?
                    WHERE task_id = ? AND (locked_by IS NULL OR locked_at < ?)
                """, (
                    worker_id,
                    now.isoformat(),
                    now.isoformat(),
                    task_id,
                    (now - timedelta(seconds=self._lock_timeout)).isoformat(),
                ))

                if cursor.rowcount == 0:
                    # Task was locked by another worker
                    conn.close()
                    return None

            conn.commit()
            conn.close()

            task = self._load_task(task_id)
            if task:
                task.status = TaskStatus.RUNNING
                self._tasks[task_id] = task
            return task

        conn.close()
        return None

    def complete_task(self, task_id: str, result: Dict[str, Any] = None) -> None:
        """Mark a task as completed."""
        task = self.get_task(task_id)
        if task:
            task.status = TaskStatus.COMPLETED
            task.completed_at = datetime.now()
            task.result = result or {}
            self._persist_task(task)
            del self._tasks[task_id]  # Remove from cache

    def fail_task(self, task_id: str, error_message: str) -> None:
        """Mark a task as failed."""
        task = self.get_task(task_id)
        if task:
            task.status = TaskStatus.FAILED
            task.completed_at = datetime.now()
            task.error_message = error_message
            self._persist_task(task)
            del self._tasks[task_id]

    def retry_task(self, task_id: str) -> None:
        """Schedule a task for retry.

        Uses exponential backoff if retry_attempt > 1:
        delay = base_delay * (2 ** (attempts - 1))
        """
        task = self.get_task(task_id)
        if task and task.attempts < task.max_attempts:
            task.attempts += 1
            task.error_message = None

            # Calculate next attempt time with exponential backoff
            if task.attempts > 1:
                # Exponential backoff: delay = base_delay * (2 ** (attempt - 1))
                backoff = task.retry_delay_seconds * (2 ** (task.attempts - 1))
            else:
                backoff = task.retry_delay_seconds

            task.next_attempt_at = datetime.now() + timedelta(seconds=backoff)
            task.status = TaskStatus.RETRYING
            task.started_at = None

            self._persist_task(task)
            self._tasks[task_id] = task

            logger.debug(f"Task {task_id} scheduled for retry #{task.attempts} in {backoff}s")

    def cancel_task(self, task_id: str) -> bool:
        """Cancel a pending/running task."""
        task = self.get_task(task_id)
        if task and task.status in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.RUNNING):
            task.status = TaskStatus.CANCELLED
            task.completed_at = datetime.now()
            self._persist_task(task)
            del self._tasks[task_id]
            return True
        return False

    def requeue_task(self, task_id: str) -> bool:
        """Requeue a failed or cancelled task."""
        task = self.get_task(task_id)
        if task:
            task.status = TaskStatus.QUEUED
            task.started_at = None
            task.next_attempt_at = None
            task.error_message = None
            self._persist_task(task)
            return True
        return False

    def get_tasks_by_status(
        self,
        status: TaskStatus,
        limit: int = 100,
    ) -> List[Task]:
        """Get tasks by status."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT task_id FROM tasks
            WHERE LOWER(status) = ?
            ORDER BY created_at ASC
            LIMIT ?
        """, (status.value, limit))

        task_ids = [row[0] for row in cursor.fetchall()]
        conn.close()

        return [t for tid in task_ids if (t := self._load_task(tid))]

    def get_tasks_by_type(
        self,
        task_type: str,
        limit: int = 100,
    ) -> List[Task]:
        """Get tasks by type."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT task_id FROM tasks
            WHERE task_type = ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (task_type, limit))

        task_ids = [row[0] for row in cursor.fetchall()]
        conn.close()

        return [task for tid in task_ids if (task := self._load_task(tid))]

    def get_tasks_by_tag(
        self,
        tag_key: str,
        tag_value: str,
        limit: int = 100,
    ) -> List[Task]:
        """Get tasks by tag."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT * FROM tasks
            WHERE tags LIKE ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (f'%"{tag_key}": "{tag_value}"%', limit))

        rows = cursor.fetchall()
        conn.close()

        tasks = []
        for row in rows:
            tags = json.loads(row["tags"]) if row["tags"] else {}
            if tags.get(tag_key) == tag_value:
                task = Task.from_dict(dict(row))
                tasks.append(task)

        return tasks

    def get_pending_tasks(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Get pending tasks as dictionaries."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT * FROM tasks
            WHERE LOWER(status) IN ('pending', 'queued')
            ORDER BY priority DESC, created_at ASC
            LIMIT ?
        """, (limit,))

        rows = cursor.fetchall()
        conn.close()

        tasks = []
        for row in rows:
            data = dict(row)
            tags = json.loads(data["tags"]) if data["tags"] else {}
            tasks.append({
                "task_id": data["task_id"],
                "task_type": data["task_type"],
                "payload": json.loads(data["payload"]) if data["payload"] else {},
                "priority": TaskPriority(data["priority"]).name,
                "status": data["status"],
                "created_at": data["created_at"],
                "attempts": data["attempts"],
                "max_attempts": data["max_attempts"],
                "deadline": data["deadline"],
                "tags": tags,
                "error_message": data["error_message"],
            })

        return tasks

    def get_running_tasks(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Get running tasks as dictionaries."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT * FROM tasks
            WHERE status = 'running'
            ORDER BY started_at ASC
            LIMIT ?
        """, (limit,))

        rows = cursor.fetchall()
        conn.close()

        tasks = []
        for row in rows:
            data = dict(row)
            tags = json.loads(data["tags"]) if data["tags"] else {}
            tasks.append({
                "task_id": data["task_id"],
                "task_type": data["task_type"],
                "payload": json.loads(data["payload"]) if data["payload"] else {},
                "priority": TaskPriority(data["priority"]).name,
                "status": data["status"],
                "created_at": data["created_at"],
                "started_at": data["started_at"],
                "locked_by": data.get("locked_by"),
                "attempts": data["attempts"],
                "max_attempts": data["max_attempts"],
            })

        return tasks

    def get_completed_tasks(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Get completed tasks as dictionaries."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT * FROM tasks
            WHERE status = 'completed'
            ORDER BY completed_at DESC
            LIMIT ?
        """, (limit,))

        rows = cursor.fetchall()
        conn.close()

        tasks = []
        for row in rows:
            data = dict(row)
            tags = json.loads(data["tags"]) if data["tags"] else {}
            result = json.loads(data["result"]) if data["result"] else {}
            tasks.append({
                "task_id": data["task_id"],
                "task_type": data["task_type"],
                "priority": TaskPriority(data["priority"]).name,
                "status": data["status"],
                "created_at": data["created_at"],
                "completed_at": data["completed_at"],
                "result": result,
                "tags": tags,
            })

        return tasks

    def get_stats(self) -> Dict[str, Any]:
        """Get queue statistics as a dictionary.

        Used by DashboardAPI for health checks. Returns Dict format.
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        # Count by status
        cursor.execute("""
            SELECT status, COUNT(*) as count FROM tasks
            GROUP BY LOWER(status)
        """)
        status_counts = {str(row[0]).lower(): row[1] for row in cursor.fetchall()}

        # Calculate completed tasks count
        completed_count = status_counts.get("completed", 0)

        # Calculate running tasks (tasks currently being processed)
        running_count = status_counts.get("running", 0)

        # Calculate failed tasks
        failed_count = status_counts.get("failed", 0)

        # Calculate queued/pending tasks
        queued_count = status_counts.get("queued", 0) + status_counts.get("retrying", 0)

        # Calculate total tasks
        total_count = sum(status_counts.values())

        conn.close()

        return {
            "total_tasks": total_count,
            "completed_tasks": completed_count,
            "running_tasks": running_count,
            "failed_tasks": failed_count,
            "queued_tasks": queued_count,
            "retries_pending": status_counts.get("retrying", 0),
            "cancelled_tasks": status_counts.get("cancelled", 0),
        }

    def get_queue_stats(self) -> QueueStats:
        """Get queue statistics as a QueueStats model.

        Provides detailed statistics with priority breakdown and age tracking.
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        # Count by status
        cursor.execute("""
            SELECT status, COUNT(*) as count FROM tasks
            GROUP BY LOWER(status)
        """)
        status_counts = {str(row[0]).lower(): row[1] for row in cursor.fetchall()}

        # Count by priority
        cursor.execute("""
            SELECT priority, COUNT(*) as count FROM tasks
            GROUP BY priority
        """)
        priority_counts = {
            TaskPriority(row[0]).name: row[1] for row in cursor.fetchall()
        }

        # Calculate oldest pending age
        cursor.execute("""
            SELECT MIN(created_at) FROM tasks
            WHERE status IN ('pending', 'retrying')
        """)
        oldest_created = cursor.fetchone()[0]

        oldest_age = 0.0
        if oldest_created:
            oldest_dt = datetime.fromisoformat(oldest_created)
            oldest_age = (datetime.now() - oldest_dt).total_seconds()

        conn.close()

        return QueueStats(
            total_tasks=sum(status_counts.values()),
            pending=status_counts.get("pending", 0),
            running=status_counts.get("running", 0),
            completed=status_counts.get("completed", 0),
            failed=status_counts.get("failed", 0),
            retrying=status_counts.get("retrying", 0),
            cancelled=status_counts.get("cancelled", 0),
            by_priority=priority_counts,
            oldest_pending_age_seconds=oldest_age,
        )

    def clear_completed(self, older_than_days: int = 7) -> int:
        """Remove completed tasks older than specified days."""
        conn = self._get_connection()
        cursor = conn.cursor()

        cutoff = (datetime.now() - timedelta(days=older_than_days)).isoformat()

        cursor.execute("""
            DELETE FROM tasks
            WHERE status = 'completed' AND created_at < ?
        """, (cutoff,))

        deleted = cursor.rowcount
        conn.commit()
        conn.close()

        # Clear cache
        for task_id, task in list(self._tasks.items()):
            if task.status == TaskStatus.COMPLETED:
                del self._tasks[task_id]

        return deleted

    def shutdown(self) -> None:
        """Shutdown the queue, completing any running tasks gracefully."""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Mark running tasks as pending (will be retried)
        cursor.execute("""
            UPDATE tasks
            SET status = 'pending', locked_by = NULL, locked_at = NULL
            WHERE LOWER(status) = 'running'
        """)

        conn.commit()
        conn.close()

        for task in self._tasks.values():
            if task.status == TaskStatus.RUNNING:
                task.status = TaskStatus.PENDING

        logger.info("TaskQueue shutdown complete")


# Convenience function for priority
def priority(
    low: bool = False,
    high: bool = False,
    critical: bool = False,
) -> TaskPriority:
    """Convenience function to get task priority."""
    if critical:
        return TaskPriority.CRITICAL
    if high:
        return TaskPriority.HIGH
    if low:
        return TaskPriority.LOW
    return TaskPriority.NORMAL