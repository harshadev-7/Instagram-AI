# Worker Supervisor Documentation

## Overview

The Worker Supervisor manages daemon processes for autonomous task processing in the Instagram AI pipeline. It provides multi-worker lifecycle management, process monitoring, health checking, and graceful shutdown capabilities while preserving rights verification and approval workflows.

## Architecture

### Components

```
┌─────────────────────────────────────────────────────────────┐
│                    Worker Supervisor                         │
├─────────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌──────────────┐  ┌────────────────────┐ │
│  │ Worker 1    │  │ Worker 2     │  │ Worker N           │ │
│  │ (running)   │  │ (idle)       │  │ (starting)         │ │
│  └──────┬──────┘  └──────┬───────┘  └────────┬───────────┘ │
│         │                │                     │             │
├─────────┴────────────────┴─────────────────────┴─────────────┤
│                    Task Queue                            │
│  - Persistent SQLite storage                               │
│  - Priority-based task dispatch                          │
│  - Multi-worker locking                                  │
│  - Retry with exponential backoff                        │
└─────────────────────────────────────────────────────────────┘
```

## Worker States

Workers transition through well-defined states:

```
STARTING → RUNNING ⇄ IDLE → STOPPING → STOPPED
     ↓                                          ↑
   ERROR ────────────────────────────────────────┘
     ↓
  CRASHED → (auto-restart to STARTING)
```

### State Transitions

| From State | To State | Trigger                            |
|------------|----------|-------------------------------------|
| STARTING   | RUNNING  | Worker ready, first task picked up  |
| RUNNING    | IDLE     | No tasks available                  |
| IDLE       | RUNNING  | Task received from queue            |
| RUNNING    | ERROR    | Unhandled exception                 |
| ERROR      | STARTING | Auto-restart after error threshold  |
| RUNNING    | CRASHED  | Process crash (emulated in asyncio) |
| CRASHED    | STARTING | Worker detected and restarted       |
| *          | STOPPING | Shutdown signal received            |
| STOPPING   | STOPPED  | Completion of in-flight tasks       |

## Configuration

### WorkerConfig Parameters

| Parameter                | Type    | Default     | Description                          |
|---------------------------|---------|-------------|--------------------------------------|
| worker_id                 | str     | uuid4()     | Unique worker identifier             |
| name                      | str     | "default-worker" | Human-readable name            |
| max_concurrent_tasks      | int     | 1           | Concurrent task processing limit     |
| max_wait_time_seconds     | float   | 60.0        | Max wait time for next task          |
| idle_timeout_seconds      | float   | 300.0       | Time to live when idle               |
| heartbeat_interval_seconds| float   | 30.0        | Interval between heartbeats          |
| task_timeout_seconds      | float   | 3600.0      | Max execution time per task          |
| max_errors_before_restart | int     | 3           | Error threshold for auto-restart     |
| restart_delay_seconds     | float   | 5.0         | Delay before restart                 |

### Runtime Configuration

```python
from backend.runtime import WorkerSupervisor, WorkerConfig

# Custom configuration
config = WorkerConfig(
    worker_id="worker-prod-001",
    name="production-worker",
    max_concurrent_tasks=2,
    max_wait_time_seconds=30.0,
    idle_timeout_seconds=180.0,
    task_timeout_seconds=7200.0,  # 2 hours
    max_errors_before_restart=5,
    restart_delay_seconds=10.0,
)

supervisor = WorkerSupervisor(
    task_queue=queue,
    worker_count=4,
    heartbeat_timeout_seconds=120.0,
    auto_restart=True,
)

# Start with custom config
await supervisor.start_workers(config)
```

## Task Processing Flow

```
┌─────────┐
│ Worker  │
│ Loop    │
└────┬────┘
     │
     ▼
┌──────────────┐     No    ┌─────────┐
│ Task Queue   │ ────────► │ Worker  │
│ get_next()   │           │ Status  │
└────┬─────────┘           │ = Idle  │
     │ Yes                 └─────────┘
     ▼
┌──────────────┐
│ Get Handler  │
│ by Task Type │
└────┬─────────┘
     │
     ▼
┌──────────────┐    Fail    ┌─────────────┐
│ Execute Task │ ────────►  │ Retry /     │
│ (timeout)    │            │ Fail        │
└────┬─────────┘            └─────┬───────┘
     │ Success                   │
     ▼                           ▼
┌──────────────┐         ┌──────────────┐
│ Complete     │         │ Mark Failed  │
│ Task         │         │ Task         │
└────┬─────────┘         └──────────────┘
     │
     ▼
┌──────────────┐
│ Update       │
│ Metrics      │
└────┬─────────┘
     │
     ▼
┌──────────────┐
│ Continue Loop│
└──────────────┘
```

## Handler Registration

### Registering Task Handlers

```python
import asyncio
from backend.runtime import Task

async def download_video_handler(task: Task) -> dict:
    """Download video from source URL."""
    video_url = task.payload["video_url"]
    output_path = task.payload["output_path"]
    
    # Verify approval gate (7-point check)
    if not verify_approval_gate(task):
        raise ValueError("Task does not pass approval gate")
    
    # Download video
    await download_service.download(video_url, output_path)
    
    return {
        "status": "success",
        "output_path": output_path,
        "size_bytes": get_file_size(output_path),
    }

async def render_reel_handler(task: Task) -> dict:
    """Render reel with edits."""
    # Processing logic
    pass

# Register handlers
supervisor.register_handler("download_video", download_video_handler)
supervisor.register_handler("render_reel", render_reel_handler)
```

### Handler Requirements

Handlers must be:

1. **Async functions**: `async def handler(task: Task) -> dict`
2. **Short-circuit verification**: Check approval gates before processing
3. **Exception handling**: Let exceptions propagate for retry logic
4. **Timeout aware**: Complete within `task_timeout_seconds`

### Handler Return Values

```python
async def handler(task: Task) -> dict:
    # Return any dictionary
    return {
        "status": "completed",
        "processing_time": 45.5,
        "output_files": ["/path/to/output.mp4"],
    }

# Or simple status
async def handler(task: Task) -> dict:
    return {"success": True}
```

## Health Monitoring

### Heartbeat System

Workers send heartbeats every `heartbeat_interval_seconds`:

```python
# Heartbeat is updated in worker loop
registration.metrics.last_heartbeat = datetime.now()
```

### Health Check

```python
health = supervisor.health_check()
# Returns:
# {
#     "healthy": True,
#     "status": "healthy",
#     "workers": {
#         "worker-1": True,
#         "worker-2": False,
#     },
#     "issues": {
#         "worker-2": "Stale heartbeat: 180s",
#     },
#     "worker_count": 4,
#     "running": True,
# }
```

### Integrity Validation

```python
validation = supervisor.validate_system_integrity()
# Returns:
# {
#     "healthy": True,
#     "issues": [],
#     "checked_at": "2024-01-15T10:00:00",
# }
```

## Worker Control

### Pause/Resume Workers

```python
# Pause a worker
success = supervisor.pause_worker("worker-1")

# Resume a paused worker
success = supervisor.resume_worker("worker-1")
```

### Stop Workers

```python
# Stop a specific worker
success = supervisor.stop_worker("worker-1")

# Shutdown all workers
supervisor.shutdown()
await supervisor._wait_for_workers(timeout=30.0)
```

## Metrics and Statistics

### Per-Worker Metrics

```python
metrics = supervisor.get_all_metrics()
# Returns: Dict[str, WorkerMetrics]
# {
#     "worker-1": WorkerMetrics(
#         tasks_processed=150,
#         tasks_success=145,
#         tasks_failed=5,
#         uptime_seconds=3600,
#         last_heartbeat=datetime(...),
#         processing_rate_per_minute=25.0,
#         error_rate=0.033,
#     ),
#     ...
# }
```

### Overall Statistics

```python
stats = supervisor.get_overall_stats()
# {
#     "total_workers": 4,
#     "running_workers": 3,
#     "total_tasks_processed": 600,
#     "total_success": 590,
#     "total_failed": 10,
#     "success_rate": 0.983,
#     "avg_uptime": 3600.0,
# }
```

## Signal Handling

Workers respond to standard POSIX signals:

```python
def _signal_handler(self, signum, frame):
    """Handle shutdown signals gracefully."""
    signal_name = signal.Signals(signum).name
    logger.info(f"Received signal {signal_name}, initiating graceful shutdown")
    self.request_shutdown()
```

Supported signals:
- `SIGTERM`: Graceful shutdown
- `SIGINT`: Graceful shutdown (Ctrl+C)

## Graceful Shutdown Process

1. **Signal received**: Supervisor sets shutdown flag
2. **Workers exit loops**: After completing current task or timeout
3. **Tasks re-queued**: Running tasks returned to pending queue
4. **Connections closed**: Database connections closed cleanly
5. **Metrics flushed**: Statistics logged before termination

```python
def shutdown(self):
    """Initiate graceful shutdown."""
    self._running = False
    self._shutdown_requested = True
    self._shutdown_event.set()
    logger.info("Shutdown initiated")
```

## Multi-Worker Patterns

### Work Distribution

Workers compete for tasks using atomic locking:

```python
# get_next_task uses atomic UPDATE with WHERE clause
# Only one worker can acquire a given task
cursor.execute("""
    UPDATE tasks
    SET status = 'running', locked_by = ?, locked_at = ?
    WHERE task_id = ? AND (locked_by IS NULL OR locked_at < ?)
""", (worker_id, now, task_id, lock_expiration))
```

### Error Isolation

Each worker runs in its own async task:

```python
async def _worker_loop(self, worker_id: str):
    """Main worker loop for processing tasks."""
    registration = self._workers.get(worker_id)
    if not registration:
        return
    
    while self._running and not self._shutdown_requested:
        try:
            # Process tasks
            task = await self._get_next_task_with_timeout(config)
            if task:
                await self._process_task(worker_id, task)
        except Exception as e:
            registration.error_count += 1
            logger.error(f"Worker {worker_id} error: {e}")
```

## Monitoring Integrations

### Prometheus Metrics Example

```python
from prometheus_client import Counter, Gauge

TASKS_PROCESSED = Counter('worker_tasks_processed', 'Tasks processed')
TASKS_FAILED = Counter('worker_tasks_failed', 'Tasks failed')
WORKER_STATUS = Gauge('worker_status', 'Worker status (1=running, 0=stopped)')

async def handler(task):
    try:
        result = await process(task)
        TASKS_PROCESSED.inc()
        return result
    except Exception:
        TASKS_FAILED.inc()
        raise
```

### Log Aggregation

```python
import structlog

logger = structlog.get_logger()

async def _worker_loop(self, worker_id):
    logger.info("worker_started", worker_id=worker_id)
    
    while self._running:
        # Processing...
        logger.info("task_completed", 
                   worker_id=worker_id, 
                   task_id=task.task_id)
```

## Best Practices

### Worker Sizing

```python
# Start with conservative count
worker_count = 2  # For I/O bound tasks

# Scale based on:
# - Number of CPU cores (CPU-bound tasks)
# - Database connection limits
# - Memory constraints
# - External API rate limits

# Example: 4 cores + 2 for I/O wait
recommended_workers = cpu_count + 2
```

### Error Rate Monitoring

```python
def check_error_rates(self):
    for wid, reg in self._workers.items():
        if reg.metrics.error_rate > 0.1:  # 10%
            logger.warning(f"High error rate for {wid}: {reg.metrics.error_rate}")
```

### Dead Letter Queue Pattern

```python
# For tasks that repeatedly fail
async def handler_with_dlq(task):
    try:
        return await process(task)
    except PermanentError:
        # Send to dead letter queue
        dlq_task = task_queue.add_task(
            task_type="dlq_handler",
            payload={"original_task": task.to_dict()},
            priority=TaskPriority.HIGH,
        )
        raise
```

## Troubleshooting

### Worker Not Processing Tasks

1. Check `supervisor.health_check()` for issues
2. Verify handler is registered: `supervisor._handlers.get("task_type")`
3. Check task queue stats: `task_queue.get_stats()`
4. Verify task exists with correct status

### High Error Rate

1. Check error message in task record
2. Review handler code for edge cases
3. Check external dependencies (API availability)
4. Consider increasing `max_attempts` or fixing root cause

### Worker Crashes

1. Check logs for exception trace
2. Verify task timeout settings
3. Check memory usage for large payloads
4. Ensure handler is properly registered

### Deadlock Prevention

```python
# Always set locked_at with lock expiration
# Task queue auto-unlocks stale locks
MAX_WAIT = 30  # seconds
lock_timeout = 30.0  # should match

# If heartbeat stops, lock expires
now - timedelta(seconds=lock_timeout)
```