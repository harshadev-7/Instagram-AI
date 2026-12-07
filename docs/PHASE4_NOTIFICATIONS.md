# Phase 4: Notification System Implementation

## Overview

The Notification System provides real-time alerts, job status updates, and user notifications for the Instagram AI platform. This system integrates with the scheduler, analytics, publishing, and source_manager modules to provide comprehensive notification capabilities.

## Architecture

### Module Structure

```
backend/notifications/
├── __init__.py              # Package initialization and exports
├── models.py                # Notification data models
├── config.py                # Configuration and settings
├── email_notifier.py        # Email notification delivery
├── push_notifier.py         # Push notification delivery
├── slack_notifier.py        # Slack integration
├── webhook_notifier.py      # Webhook notifications
├── notification_service.py  # Central notification service
└── templates/               # Notification templates
    ├── job_status.html
    ├── publish_success.html
    └── error_alert.html
```

### Data Models

The notification system uses Pydantic models for type-safe notification handling:

```python
# Notification types
class NotificationType(str, Enum):
    JOB_STATUS = "job_status"
    PUBLISH_SUCCESS = "publish_success"
    PUBLISH_ERROR = "publish_error"
    DOWNLOAD_COMPLETE = "download_complete"
    EDIT_COMPLETE = "edit_complete"
    SCHEDULED_POST = "scheduled_post"

# Notification priority
class NotificationPriority(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"

# Core notification model
class Notification(BaseModel):
    notification_id: str
    recipient: str  # User ID, email, or channel
    type: NotificationType
    priority: NotificationPriority = NotificationPriority.NORMAL
    title: str
    message: str
    data: Optional[Dict[str, Any]] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(tz=ZoneInfo("UTC")))
    delivered_at: Optional[datetime] = None
    status: NotificationStatus = NotificationStatus.PENDING
```

## Integration Points

### 1. Scheduler Integration

The scheduler emits notifications for job lifecycle events:

```python
# In scheduler/scheduler_engine.py
from backend.notifications import NotificationService, NotificationType

def mark_job_queued(self):
    self.status = AnalyticsJobStatus.QUEUED
    self.started_at = datetime.now(tz=ZoneInfo("UTC"))
    NotificationService().send(JobStatusNotification(
        job_id=self.job_id,
        account_id=self.account_id,
        status="queued"
    ))
```

### 2. Publishing Integration

Notifications are sent for publish success/failure:

```python
# In publishing/publishing_service.py
NotificationService.send_notification(
    type=NotificationType.PUBLISH_SUCCESS,
    title="Post Published",
    message=f"Successfully published: {post_id}",
    data={
        "post_id": post_id,
        "url": post_url,
        "metrics": initial_metrics
    },
    recipient=user_id
)
```

### 3. Source Manager Integration

Notification events for download and processing:

```python
# In source_manager/download_manager.py
self.notification_service.notify_download_complete(
    content_id=content_id,
    platform=platform,
    file_path=file_path,
    duration_seconds=elapsed
)
```

## Delivery Methods

### Email Notifications

- SMTP-based delivery with retry logic
- HTML and plain text templates
- Bulk email support for account alerts

### Push Notifications

- Web push via Web Push Protocol
- Mobile push through Firebase Cloud Messaging
- Desktop notifications via Notification API

### Slack Integration

- Incoming webhooks for channel notifications
- Rich message formatting with attachments
- User and group mentions

### Webhooks

- HTTP/HTTPS endpoint notifications
- JSON payload delivery
- Retry with exponential backoff

## Configuration

### Environment Variables

```bash
NOTIFICATIONS_ENABLED=true
EMAIL_SMTP_HOST=smtp.example.com
EMAIL_SMTP_PORT=587
PUSH_SERVER_KEY=web-push-key
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
```

### Pydantic Configuration Model

```python
class NotificationConfig(BaseModel):
    enabled: bool = True
    delivery_methods: List[str] = ["email", "push"]
    batch_size: int = 100
    max_retries: int = 3
    retry_delay_seconds: float = 5.0
    email: EmailConfig = EmailConfig()
    push: PushConfig = PushConfig()
```

## Usage Examples

### Sending a Notification

```python
from backend.notifications import NotificationService, NotificationType

service = NotificationService()

# Simple notification
await service.send(
    recipient="user_123",
    type=NotificationType.JOB_STATUS,
    title="Processing Complete",
    message="Your video has been processed and is ready for publishing."
)

# Notification with data
await service.send(
    recipient="user_123",
    type=NotificationType.PUBLISH_SUCCESS,
    title="Post Published Successfully",
    message="Your reel is now live on Instagram!",
    data={
        "post_id": "media_456",
        "url": "https://instagram.com/reel/media_456"
    },
    priority=NotificationPriority.HIGH
)
```

### Subscribing to Notification Events

```python
from backend.notifications import NotificationService

service = NotificationService()

# Register an async handler for notifications
async def handle_notification(notification):
    if notification.type == NotificationType.JOB_STATUS:
        # Update UI or perform side effect
        pass

await service.subscribe("user_123", handle_notification)
```

### Batched Notifications

```python
from backend.notifications import NotificationService, NotificationBatch

service = NotificationService()
batch = NotificationBatch()

# Add multiple notifications
batch.add_notification(
    recipient="user_1",
    type=NotificationType.JOB_STATUS,
    title="Job Complete",
    message="Job 1 finished"
)

batch.add_notification(
    recipient="user_2",
    type=NotificationType.JOB_STATUS,
    title="Job Complete",
    message="Job 2 finished"
)

# Send batch
await service.send_batch(batch)
```

## Database Schema

Notifications are stored in SQLite for persistence and audit:

```sql
CREATE TABLE notifications (
    notification_id TEXT PRIMARY KEY,
    recipient TEXT NOT NULL,
    type TEXT NOT NULL,
    priority TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    data TEXT,
    created_at TEXT NOT NULL,
    delivered_at TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING',
    delivery_method TEXT,
    error_message TEXT
);
```

## Error Handling

- Failed deliveries are retried with exponential backoff
- Dead letter queue for notifications that can't be delivered
- Alerting for configuration errors

## Performance Considerations

- Batch processing for high-volume notifications
- Async delivery to avoid blocking
- Caching of delivery configurations

## Security

- TLS for all external communications
- Rate limiting to prevent abuse
- Input validation for all notification data
- No sensitive data in notification payloads