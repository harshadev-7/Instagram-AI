"""Notification configuration using Pydantic models."""

from typing import List, Optional, Dict, Tuple
from pydantic import BaseModel, Field


class EmailConfig(BaseModel):
    """Email delivery configuration."""
    enabled: bool = True
    smtp_host: str = "localhost"
    smtp_port: int = 587
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_use_tls: bool = True
    from_address: str = "noreply@instagram-ai.local"
    batch_size: int = 50
    max_retries: int = 3
    retry_delay_seconds: float = 5.0


class PushConfig(BaseModel):
    """Push notification configuration."""
    enabled: bool = True
    server_key: Optional[str] = None
    sender_id: Optional[str] = None
    batch_size: int = 100
    max_retries: int = 3


class SlackConfig(BaseModel):
    """Slack notification configuration."""
    enabled: bool = True
    webhook_url: Optional[str] = None
    default_channel: str = "#notifications"
    username: str = "Instagram AI Bot"
    timeout_seconds: int = 10


class WebhookConfig(BaseModel):
    """Webhook notification configuration."""
    enabled: bool = True
    timeout_seconds: float = 10.0
    max_retries: int = 3
    retry_delay_seconds: float = 5.0


class QuietHoursConfig(BaseModel):
    """Quiet hours configuration for notification delivery."""
    enabled: bool = False
    start: str = "22:00"  # HH:MM format
    end: str = "08:00"
    timezone: str = "UTC"


class RetryPolicy(BaseModel):
    """Retry policy for failed deliveries."""
    max_attempts: int = 3
    base_delay_seconds: float = 5.0
    exponential_factor: float = 2.0
    max_delay_seconds: float = 300.0
    retry_on_statuses: List[str] = ["FAILED", "NETWORK_ERROR", "TIMEOUT"]


class DeduplicationConfig(BaseModel):
    """Configuration for notification deduplication."""
    enabled: bool = True
    window_minutes: int = 30
    hash_fields: List[str] = ["type", "recipient", "title", "message"]


class PriorityDeliveryConfig(BaseModel):
    """Priority-based delivery rules."""
    critical_delivery_methods: List[str] = ["email", "push"]
    high_delivery_methods: List[str] = ["email", "push"]
    normal_delivery_methods: List[str] = ["email"]
    low_delivery_methods: List[str] = ["email"]
    critical_bypass_quiet_hours: bool = True


class NotificationConfig(BaseModel):
    """Main notification configuration."""
    enabled: bool = True
    default_delivery_methods: List[str] = ["email"]
    email: EmailConfig = Field(default_factory=EmailConfig)
    push: PushConfig = Field(default_factory=PushConfig)
    slack: SlackConfig = Field(default_factory=SlackConfig)
    webhook: WebhookConfig = Field(default_factory=WebhookConfig)
    quiet_hours: QuietHoursConfig = Field(default_factory=QuietHoursConfig)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    deduplication: DeduplicationConfig = Field(default_factory=DeduplicationConfig)
    priority_delivery: PriorityDeliveryConfig = Field(default_factory=PriorityDeliveryConfig)
    # Legacy quiet hours fields for backward compatibility
    quiet_hours_start: Optional[str] = None
    quiet_hours_end: Optional[str] = None