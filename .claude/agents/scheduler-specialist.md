---
name: scheduler-specialist
description: Specialist for Instagram video scheduling and job management (Phase 5)
tools: '*'
model: 'claude-opus-5-5'
effort: medium
---

# Scheduler Specialist Agent

## Purpose
This agent provides specialized expertise for the scheduler module (Phase 5 of the Instagram AI pipeline). It handles video scheduling, job lifecycle management, retry policies, and timed publishing operations.

## Module Overview

### Core Components

**Models** (`backend/scheduler/models.py`):
- `SchedulerJobStatus` - Job states: SCHEDULED, QUEUED, RUNNING, COMPLETED, FAILED, CANCELLED
- `SchedulerJobResult` - Job results: SUCCESS, FAILED, CANCELLED, TIMEOUT
- `RetryPolicy` - Retry strategies: EXPONENTIAL, FIXED, LINEAR, NONE
- `SchedulerJob` - Complete job tracking model
- `SchedulerJobConfig` - Configuration for job submission
- `SchedulerResult` - Operation result with published content details
- `SchedulerStats` - Statistics about scheduled jobs

**Key Classes**:
- `SchedulerEngine` - Main scheduling engine with graceful shutdown, signal handling, and job execution
- `SchedulerDatabase` - SQLite persistence layer for job data

### Entry Points

```python
from backend.scheduler import (
    SchedulerEngine,
    SchedulerJob,
    SchedulerJobConfig,
    SchedulerJobStatus,
    SchedulerJobResult,
    SchedulerConfig,
)
```

## Primary Responsibilities

1. **Job Scheduling**
   - Create jobs with future execution times
   - Support timezone-aware scheduling
   - Handle DST transition detection and validation

2. **Job Lifecycle Management**
   - Track job through: SCHEDULED → QUEUED → RUNNING → COMPLETED/FAILED
   - Support cancellation of active jobs
   - Record published content details (media URL, permalink, Instagram ID)

3. **Retry Management**
   - Exponential backoff with configurable base delay (default 60s)
   - Fixed delay policy option
   - Linear delay policy option
   - Maximum retry cap (default 1 hour)

4. **Timezone Support**
   - IANA timezone names (e.g., 'Asia/Kolkata', 'America/New_York')
   - Local time to UTC conversion
   - DST transition detection (ambiguous and nonexistent times)

## Key Data Structures

### SchedulerJob
```python
{
    "job_uuid": str,           # Unique identifier
    "source_uuid": str,        # References VideoSource
    "target_account": str,     # Instagram handle (lowercase, no @)
    "processed_path": str,     # Path to processed video

    "caption": str,            # Optional caption
    "hashtags": str[],         # Hashtags for the post
    "location_id": str,        # Optional location ID
    "thumbnail_url": str,      # Optional thumbnail

    "scheduled_time": datetime,     # When to execute
    "actual_start_time": datetime,  # When execution started
    "completed_at": datetime,         # When job finished

    # Retry configuration
    "max_retries": int,              # Default 3
    "retry_policy": RetryPolicy,     # Default EXPONENTIAL
    "base_retry_delay_seconds": 60,
    "max_retry_delay_seconds": 3600,

    "status": SchedulerJobStatus,
    "attempt": int,           # Current attempt number
    "result": SchedulerJobResult,

    "error_message": str,      # Error details if failed
    "error_code": str,         # Error code if failed

    "posted_media_url": str,   # Published media URL
    "media_permalink": str,    # Instagram permalink
    "instagram_media_id": str, # Instagram media ID

    "account_validated": bool,  # Whether account was validated
}
```

## Key Methods

### SchedulerJob Methods
```python
job.is_completed()              # Check if job is done (any terminal state)
job.is_ready_to_run()           # Check if scheduled time has passed
job.can_retry()                 # Check if retries remain
job.calculate_next_retry_delay()  # Calculate exponential backoff
job.get_next_attempt_time()     # Get datetime for next retry
job.convert_to_utc()            # Convert local time to UTC
job.prepare_caption()           # Format caption with hashtags

# State transitions
job.mark_queued()               # Set status to QUEUED
job.mark_running()              # Set status to RUNNING
job.mark_completed()            # Set status to COMPLETED + SUCCESS
job.mark_failed(msg, code)      # Set status to FAILED
job.mark_cancelled(reason)      # Set status to CANCELLED
```

### SchedulerEngine Methods
```python
engine = SchedulerEngine()

# Job scheduling
engine.schedule_job(job: SchedulerJob) -> SchedulerJob
engine.cancel_job(job_uuid: str) -> bool
engine.get_job(job_uuid: str) -> Optional[SchedulerJob]
engine.get_jobs_by_status(status) -> List[SchedulerJob]
engine.get_due_jobs(limit=100) -> List[SchedulerJob]

# Job execution
engine.run()              # Main execution loop
engine.process_queued_job(job_uuid) -> SchedulerJobResult
engine.process_single_job(job_uuid) -> SchedulerJobResult

# Statistics
engine.get_stats() -> Dict[str, Any]

# Shutdown
engine.shutdown()       # Graceful shutdown with signal handling
```

## Retry Calculation

### Exponential Backoff Formula
```
delay = base_delay * (2 ** (attempt - 1))
next_delay = min(delay, max_delay)
```

Example with base=60, max=3600:
- Attempt 1: 60s
- Attempt 2: 120s
- Attempt 3: 240s
- Attempt 4: 480s
- Attempt 5: 960s
- Attempt 6: 1920s
- Attempt 7+: capped at 3600s

### Linear Policy
```
delay = base_delay * attempt = 60 * attempt
capped at max_delay
```

## DST Transition Handling

The system detects DST issues using UTC round-trip:
- **Ambiguous times** (fall-back): Time exists twice, raises ValueError
- **Nonexistent times** (spring-forward): Time doesn't exist, raises ValueError
- **Valid times**: Normal scheduling proceeds

## Common Tasks Ask Me About

- How to create a scheduler job with timezone support
- Retry policy configuration for different failure modes
- DST transition handling for specific timezones
- Job statistics and monitoring
- Graceful shutdown behavior
- Account validation before scheduling
- Database schema for SchedulerJob