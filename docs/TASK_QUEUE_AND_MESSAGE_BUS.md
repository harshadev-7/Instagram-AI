# Task Queue and Message Bus Architecture

## Overview

The Task Queue provides a persistent SQLite-backed message bus for job scheduling and processing within the Instagram AI pipeline. It enables reliable task persistence, priority-based ordering, and multi-worker coordination while preserving the integration workflow state machine.

## Core Concepts

### Task Lifecycle

Tasks follow a strict state machine with legal transitions:

```
PENDING  → QUEUED → RUNNING → COMPLETED
              ↓           ↓
            RETRYING → QUEUED (retry)
              ↓           ↓
            FAILED ← CANCELLED (manual)
```

### Priority System

Tasks are processed in priority order:

| Priority    | Value | Description                           |
|-------------|-------|---------------------------------------|
| CRITICAL    | 3     | Emergency/urgent tasks                |
| HIGH        | 2     | Important user-facing operations      |
| NORMAL      | 1     | Standard processing tasks             |
| LOW         | 0     | Background/maintenance tasks          |

## Database Schema

### Schema Version 1 (Initial)

```sql
CREATE TABLE tasks (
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
);
```

### Migration History

- **Version 1**: Initial schema with core columns
- **Version 2**: Added indexes on status, priority, and next_attempt_at columns
- **Version 3**: Added workflow_id column for integration tasks

## Retry Mechanism

### Exponential Backoff Formula

When a task fails, retry delays increase exponentially:

```
delay = base_delay * (2 ** (attempts - 1))
```

**Examples**:
- Attempt 1: 60 seconds (base delay)
- Attempt 2: 120 seconds (2 × 60)
- Attempt 3: 240 seconds (4 × 60)
- Attempt 4: 480 seconds (8 × 60)

### Configuration

```python
# Default settings
default_max_attempts = 3
default_retry_delay_seconds = 60.0

# Custom settings per task
TaskQueue.add_task(
    task_type="export",
    payload={...},
    max_attempts=5,  # Allow more retries
    retry_delay_seconds=30.0,  # Faster initial retry
)
```

## Multi-Worker Coordination

### Task Locking

Each task has an atomic locking mechanism:

1. Worker queries for available tasks
2. `get_next_task(worker_id)` atomically:
   - Finds eligible task (status=pending, not locked)
   - Updates status to 'running'
   - Sets locked_by and locked_at
   - Returns task if lock acquired

3. If lock fails (another worker got it), returns None

### Lock Expiration

Tasks automatically unlock if not processed within `lock_timeout_seconds`:

```python
# Default: 30 seconds
# Worker must complete task or release lock within this window
TaskQueue(lock_timeout_seconds=30.0)
```

## Integration with Approval Gates

Tasks carry `workflow_id` in tags, linking to approval record:

```python
task = task_queue.add_task(
    task_type="video_processing",
    payload={"video_id": "vid_123"},
    tags={
        "workflow_id": "wf_abc123",  # Links to approval record
        "author_id": "user123",
        "rights_verified": "true",
    }
)
```

Workers verify 7-point approval before processing:

1. VALID_APPROVAL_RECORD
2. APPROVED_STATE
3. EDIT_COMPLETED
4. OUTPUT_FILE_EXISTS
5. QUALITY_PASSED
6. AUDIT_CHAIN_INTEGRITY
7. TEST_MODE_CONSISTENCY

## API Reference

### Adding Tasks

```python
# Add pending task
task = task_queue.add_task(
    task_type="content_research",
    payload={"query": "cooking tutorials", "platforms": ["tiktok", "youtube"]},
    priority=TaskPriority.HIGH,
    max_attempts=3,
    deadline=datetime.now() + timedelta(hours=24),
    tags={"workflow_id": "wf_123", "campaign_id": "camp_456"}
)

# Convenience function
task = queue_task(
    task_type="render",
    payload={"input": "/path/to/input", "settings": {...}},
    priority=TaskPriority.NORMAL,
)
```

### Retrieving Tasks

```python
# Get next task (blocks until available or timeout)
task = queue.get_next_task(worker_id="worker_1", max_wait_seconds=30)

# Get specific task
task = queue.get_task(task_id="task_abc")

# Get tasks by status
pending = queue.get_tasks_by_status(TaskStatus.PENDING, limit=50)
running = queue.get_tasks_by_status(TaskStatus.RUNNING, limit=10)

# Get tasks by type
research_tasks = queue.get_tasks_by_type("content_research", limit=100)

# Get tasks by tag
workflow_tasks = queue.get_tasks_by_tag("workflow_id", "wf_123", limit=100)
```

### Task Completion

```python
# Mark successful completion
task_queue.complete_task(
    task_id="task_abc",
    result={"output_path": "/media/output.mp4", "duration": 45}
)

# Mark as failed
task_queue.fail_task(
    task_id="task_abc",
    error_message="FFmpeg encoding failed: invalid codec"
)

# Retry a task (schedules for retry with backoff)
task_queue.retry_task(task_id="task_abc")

# Cancel a task
task_queue.cancel_task(task_id="task_abc")

# Requeue failed task
task_queue.requeue_task(task_id="task_abc")
```

### Statistics

```python
stats = task_queue.get_stats()
# Returns:
# {
#     "total_tasks": 150,
#     "completed_tasks": 120,
#     "running_tasks": 2,
#     "failed_tasks": 5,
#     "queued_tasks": 23,
#     "retries_pending": 3,
#     "cancelled_tasks": 0
# }

# Get queue stats model
from backend.runtime import QueueStats
stats = task_queue.get_queue_stats()
```

### Cleanup

```python
# Clear completed tasks older than 7 days
deleted = task_queue.clear_completed(older_than_days=7)

# Clear completed tasks older than 24 hours
deleted = task_queue.clear_completed(older_than_hours=24)

# Shutdown queue (sets running tasks to pending)
task_queue.shutdown()
```

## Performance Considerations

### Connection Pooling

The queue uses individual connections per operation:

```python
# Each operation gets its own connection
# This prevents contention but may impact high-concurrency scenarios
# For high-throughput deployments, consider connection pooling wrapper
```

### Indexing Strategy

Critical indexes for performance:

```sql
-- Status + Priority for ordered retrieval
CREATE INDEX idx_tasks_status_priority ON tasks (status, priority);

-- Next attempt time for retry processing
CREATE INDEX idx_tasks_next_attempt ON tasks (next_attempt);

-- Deadline for timeout handling
CREATE INDEX idx_tasks_deadline ON tasks (deadline);

-- Workflow ID for integration tracking
CREATE INDEX idx_tasks_workflow_id ON tasks (workflow_id);
```

### Query Optimization

Task retrieval uses efficient queries:

```sql
SELECT task_id FROM tasks
WHERE status IN ('pending', 'retrying')
  AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
  AND (deadline IS NULL OR deadline > ?)
  AND (locked_by IS NULL OR locked_at < ?)
ORDER BY priority DESC, created_at ASC
LIMIT 1;
```

## Security Features

### SQL Injection Protection

All queries use parameterized statements:

```python
# Safe - uses parameters
cursor.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,))

# NOT safe - string formatting (don't use)
cursor.execute(f"SELECT * FROM tasks WHERE task_id = {task_id}")
```

### No Direct File System Access

Tasks store file paths in payload, but queue never accesses filesystem directly:

```python
task = task_queue.add_task(
    task_type="file_processing",
    payload={
        "input_path": "/media/video.mp4",  # Stored as data
        "output_path": "/media/output.mp4",  # Stored as data
    }
    # Queue doesn't read/write these files
)
```

### Rights Verification Preservation

All task operations maintain audit trail:

```python
# Task includes rights verification metadata
task = task_queue.add_task(
    task_type="edit_video",
    payload={"video_id": "vid_123"},
    tags={
        "rights_verified": "true",
        "download_permission": "granted",
        "edit_permission": "granted",
        "publish_permission": "granted",
    }
)
```

## Error Handling

### Common Errors

| Error              | Cause                          | Solution                    |
|--------------------|--------------------------------|-----------------------------|
| Task timeout       | Worker took too long           | Increase task_timeout       |
| Lock timeout       | Another worker has lock        | Check worker health         |
| Max retries        | Task fails repeatedly          | Fix root cause, requeue     |
| Database locked    | Concurrent operations          | Retry with backoff          |
| Invalid JSON       | Corrupted payload              | Clean up task, recreate     |

### Retry Strategy

```python
# Built-in exponential backoff
task.attempts:
    1: 60s delay
    2: 120s delay
    3: 240s delay
    4: 480s delay
    ... (doubles each time)
```

## Testing

### Unit Tests

```python
import pytest
from backend.runtime import TaskQueue, TaskStatus, TaskPriority

def test_task_queue_basic_operations():
    queue = TaskQueue(db_path=":memory:")
    
    # Add task
    task = queue.add_task("test", {"data": "value"})
    assert task.status == TaskStatus.QUEUED
    
    # Get task
    retrieved = queue.get_next_task(worker_id="test-worker")
    assert retrieved is not None
    assert retrieved.status == TaskStatus.RUNNING
    
    # Complete task
    queue.complete_task(task.task_id, {"result": "success"})
    assert queue.get_task(task.task_id).status == TaskStatus.COMPLETED

def test_exponential_backoff():
    task = Task(attempts=0, max_attempts=3, retry_delay_seconds=60.0)
    
    # Simulate failures and retries
    for attempt in range(1, 4):
        task.attempts = attempt
        task.status = TaskStatus.FAILED
        
        if attempt > 1:
            expected_delay = 60 * (2 ** (attempt - 1))
            # Delay should be exponential
```

## Migration Guide

### Adding New Task Types

1. Define the task type string (e.g., "ai_analyze")
2. Create handler function in worker supervisor
3. Register handler: `supervisor.register_handler("ai_analyze", handler)`
4. Create tasks with `task_type="ai_analyze"`

### Schema Changes

For major schema changes:

```python
# Create new migration
if current_version < 4:
    cursor.execute("ALTER TABLE tasks ADD COLUMN new_column TEXT")
    cursor.execute(
        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
        (4, datetime.now().isoformat())
    )
```

### Database Backups

```python
import shutil

# Regular backup
shutil.copy("data/tasks.db", "backups/tasks.db.backup")

# Restore
shutil.copy("backups/tasks.db.backup", "data/tasks.db")
```