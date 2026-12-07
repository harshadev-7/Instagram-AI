# Multi-Agent Runtime Architecture

## Overview

The Multi-Agent Runtime provides autonomous operation infrastructure for the Instagram AI pipeline, separate from Claude Code. This runtime enables continuous background processing, external service integration, and real-time system monitoring while preserving rights verification and approval workflows.

## Architecture Layers

### 1. Agent Service Adapter Layer

The Agent Service Adapter provides external service integration capabilities:

- **Service Discovery**: Register and manage external service endpoints
- **Health Checking**: Configurable health checks with response time tracking
- **Authentication**: HMAC-SHA256 token signing and API key verification
- **Rate Limiting**: Per-service request limits with sliding window
- **Metrics Collection**: Request counting and response time tracking

**Key Classes**:
- `AgentServiceAdapter`: Main adapter class
- `ServiceRegistration`: Service registration record
- `ServiceEndpoint`: Service configuration
- `ServiceHealth`: Health status model
- `ServiceMetrics`: Performance metrics

### 2. Persistent SQLite Task Queue

The Task Queue provides reliable job persistence and worker coordination:

- **SQLite Persistence**: All tasks stored in SQLite database
- **Priority Ordering**: High, Normal, Low priority task processing
- **Exponential Backoff**: Automatic retry delays with exponential backoff
- **Multi-Worker Coordination**: Task locking prevents duplicate processing
- **State Machine**: Tasks follow PENDING → QUEUED → RUNNING → COMPLETED/FAILED

**Task States**:
- `PENDING`: Task created but not yet in queue
- `QUEUED`: Task ready for processing
- `RUNNING`: Task being processed by a worker
- `COMPLETED`: Task finished successfully
- `FAILED`: Task failed after max retries
- `RETRYING`: Task scheduled for retry
- `CANCELLED`: Task cancelled by user

### 3. Background Worker Supervisor

The Worker Supervisor manages daemon processes for autonomous operation:

- **Multi-Worker Management**: Scale worker count dynamically
- **Worker Lifecycle**: Starting, Running, Stopping states
- **Process Monitoring**: Heartbeat-based worker health tracking
- **Automatic Restart**: Workers restart after configurable error threshold
- **Graceful Shutdown**: Signal handling for clean termination

**Worker States**:
- `STARTING`: Worker initializing
- `RUNNING`: Worker processing tasks
- `IDLE`: Worker waiting for tasks
- `STOPPING`: Worker shutting down
- `STOPPED`: Worker terminated
- `ERROR`: Worker encountered error
- `CRASHED`: Worker failed unexpectedly

### 4. Unified Dashboard API

The Dashboard API provides monitoring and control endpoints:

- **Health Checks**: System-wide component health status
- **Statistics**: Task processing metrics and worker status
- **Task Inspection**: View and filter tasks by status/type
- **Worker Control**: Pause, resume, stop workers via API
- **Session Management**: Authenticated dashboard sessions

## Data Flow

```
┌─────────────────┐
│  External       │
│  Service        │
└────────┬────────┘
         │
         │ 1. Service Registration & Health Check
         ▼
┌─────────────────┐
│ Agent Service   │◄──┐
│ Adapter         │   │
│                 │   │ 4. Auth & Rate Limiting
└────────┬────────┘   │
         │            │
         │ 2. Task Creation
         ▼            │
┌─────────────────┐  │
│ Task Queue      │  │
│ (SQLite)        │  │
│                 │  │
│ - Priority      │  │
│ - Retry Logic   │  │
│ - Locking       │  │
└────────┬────────┘  │
         │           │
         │ 3. Task Dispatch
         ▼           │
┌─────────────────┐  │
│ Worker          │  │
│ Supervisor      │──┘
│                 │
│ - Worker Mgmt   │
│ - Health Check  │
│ - Auto Restart  │
└────────┬────────┘
         │
         │ 5. Execution Result
         ▼
┌─────────────────┐
│ Dashboard API   │
│                 │
│ - Health View   │
│ - Stats         │
│ - Control       │
└─────────────────┘
```

## Integration with Instagram AI Pipeline

### Rights Verification Preservation

All layers preserve the rights verification workflow:

1. **Task Queue**: Tasks carry `workflow_id` tags linking to rights verification records
2. **Worker Supervisor**: Workers only process tasks that pass approval gate checks
3. **Dashboard API**: All state changes require authentication for audit trails

### SSRF Protection

- All database operations use parameterized queries
- No direct network calls from task queue (uses adapter layer)
- All external connections validated through Agent Service Adapter

### Approval Workflow

Tasks must follow the 7-point approval gate before processing:
1. VALID_APPROVAL_RECORD
2. APPROVED_STATE
3. EDIT_COMPLETED
4. OUTPUT_FILE_EXISTS
5. QUALITY_PASSED
6. AUDIT_CHAIN_INTEGRITY
7. TEST_MODE_CONSISTENCY

## Usage Examples

### Starting the Runtime

```python
from backend.runtime import (
    TaskQueue,
    WorkerSupervisor,
    DashboardAPI,
)

# Initialize components
task_queue = TaskQueue(db_path="data/runtime_tasks.db")
supervisor = WorkerSupervisor(
    task_queue=task_queue,
    worker_count=4,
)
dashboard = DashboardAPI(
    task_queue=task_queue,
    worker_supervisor=supervisor,
)

# Start workers
asyncio.run(supervisor.start_workers())

# Access via dashboard
session_id = dashboard.create_session(user="admin")
stats = dashboard.get_stats()
```

### Adding a Task

```python
from backend.runtime import TaskPriority

# Create a task
task = task_queue.add_task(
    task_type="reel_processing",
    payload={
        "input_path": "/media/video123.mp4",
        "output_path": "/media/output.mp4",
        "workflow_id": "wf_abc123",
    },
    priority=TaskPriority.HIGH,
    tags={
        "author_id": "user123",
        "rights_verified": "true",
    }
)
```

### Registering a Task Handler

```python
async def process_reel_task(task):
    """Process a reel processing task."""
    # Verify approval gate (7-point check)
    if not verify_approval_gate(task):
        raise ValueError("Task does not pass approval gate")
    
    # Process the reel
    result = await video_editor.process_reel(task.payload)
    return result

# Register handler
supervisor.register_handler("reel_processing", process_reel_task)
```

## Configuration

### Environment Variables

- `RUNNER_DB_PATH`: SQLite database path (default: data/runtime_tasks.db)
- `RUNNER_WORKER_COUNT`: Number of workers (default: 2)
- `RUNNER_API_KEY`: Dashboard API key
- `RUNNER_HEALTH_TIMEOUT`: Health check timeout in seconds (default: 10)

### Configuration File

Create `config/runtime.json`:

```json
{
    "db_path": "data/runtime_tasks.db",
    "worker_count": 4,
    "api_key": "your-secure-api-key",
    "health_check_timeout_seconds": 10,
    "default_task_timeout_seconds": 3600,
    "max_errors_before_restart": 3,
    "restart_delay_seconds": 5.0,
}
```

## Security Considerations

1. **Authentication**: All dashboard API operations require valid session or API key
2. **Authorization**: Workers only process tasks with valid approval records
3. **Audit Trail**: All task state changes logged with timestamps and actor info
4. **Private Network Protection**: No direct database connections from external sources
5. **Secret Management**: API keys stored in environment variables, not in code

## Monitoring and Alerting

The runtime provides built-in monitoring:

- Heartbeat-based worker health monitoring
- Task processing latency tracking
- Error rate monitoring with automatic worker restart
- Dashboard API for real-time inspection

## Extending the Runtime

### Adding New Task Types

1. Create a handler function with signature `async def handler(task: Task) -> Dict[str, Any]`
2. Register the handler: `supervisor.register_handler("new_task_type", handler)`
3. Create tasks with `task_type="new_task_type"`

### Adding New Service Integrations

1. Create ServiceEndpoint with URL and API key
2. Register: `adapter.register_service(endpoint, api_key="...")`
3. Generate token for authentication: `adapter.generate_token("service-name")`

### Custom Metrics

```python
# Add custom metrics in handler
async def custom_handler(task):
    start = time.time()
    # ... processing ...
    duration = time.time() - start
    
    # Update custom metrics
    dashboard.update_custom_metric("custom_processing_time", duration)
```