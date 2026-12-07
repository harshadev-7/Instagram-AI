"""Webhook notification delivery for Instagram AI platform."""

import logging
import json
import hmac
import hashlib
from typing import Optional, Dict, Any, Callable
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from datetime import datetime

from .models import Notification
from .config import WebhookConfig

logger = logging.getLogger(__name__)


class WebhookNotifier:
    """Webhook notification delivery implementation."""

    # Content-Type mapping by notification data type
    CONTENT_TYPES = {
        "metrics": "application/json",
        "analytics": "application/json",
        "publish": "application/json",
        "error": "application/json",
        "default": "application/json",
    }

    def __init__(self, config: Optional[WebhookConfig] = None):
        """Initialize webhook notifier.

        Args:
            config: Webhook configuration
        """
        from backend.common.resilience import SafeLogger
        self._logger = SafeLogger(logger)
        self.config = config or WebhookConfig()
        self._handlers: Dict[str, Callable] = {}

    def is_enabled(self) -> bool:
        """Check if webhook notifications are enabled."""
        return self.config.enabled

    def register_handler(self, event_type: str, handler: Callable[[Notification, Dict[str, Any]], Dict[str, Any]]):
        """Register a handler for a specific event type.

        Args:
            event_type: Type of event to handle
            handler: Function that formats webhook payload for the event
        """
        self._handlers[event_type] = handler
        self._logger.debug("Handler registered", event_type=event_type)

    def send(self, notification: Notification, webhook_url: Optional[str] = None) -> bool:
        """Send a notification via webhook.

        Args:
            notification: Notification to send
            webhook_url: Optional override of configured URL

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled():
            self._logger.debug("Webhook notifications disabled")
            return False

        url = webhook_url or self._get_default_webhook()
        if not url:
            self._logger.warning("No webhook URL configured")
            return False

        try:
            payload = self._build_payload(notification)
            return self._send_webhook(url, payload)
        except Exception as e:
            self._logger.error(
                "Failed to send webhook notification",
                notification_id=notification.notification_id,
                error=str(e)
            )
            return False

    def _get_default_webhook(self) -> Optional[str]:
        """Get default webhook URL from config.

        Returns:
            Configured webhook URL or None
        """
        # For now, check if there's a webhook URL in config
        # In production, this could be loaded from environment or config file
        return None

    def _build_payload(self, notification: Notification) -> Dict[str, Any]:
        """Build webhook payload from notification.

        Args:
            notification: Notification to format

        Returns:
            Formatted payload dict
        """
        # Check for registered handler
        event_type = notification.type.value
        if event_type in self._handlers:
            return self._handlers[event_type](notification, {})

        # Default payload structure
        payload = {
            "event": event_type,
            "timestamp": notification.created_at.isoformat(),
            "notification_id": notification.notification_id,
            "title": notification.title,
            "message": notification.message,
            "priority": notification.priority.value.upper(),
            "recipient": notification.recipient,
        }

        # Include data if present
        if notification.data:
            payload["data"] = notification.data

        # Add metadata
        payload["metadata"] = {
            "source": "instagram-ai",
            "version": "1.0.0",
        }

        return payload

    def _send_webhook(self, url: str, payload: Dict[str, Any]) -> bool:
        """Send payload to webhook URL.

        Args:
            url: Webhook URL
            payload: Message payload

        Returns:
            True if successful
        """
        data = json.dumps(payload).encode('utf-8')
        content_type = self._get_content_type(payload)

        req = Request(
            url,
            data=data,
            headers={
                'Content-Type': content_type,
                'User-Agent': 'Instagram-AI-Webhook/1.0',
            },
            method='POST'
        )

        # Add signature if secret is configured
        if self._should_sign_payload():
            self._add_signature_header(req, data)

        return self._execute_request(req)

    def _get_content_type(self, payload: Dict[str, Any]) -> str:
        """Get content type based on payload content."""
        event_type = payload.get("event", "")
        return self.CONTENT_TYPES.get(event_type, self.CONTENT_TYPES["default"])

    def _should_sign_payload(self) -> bool:
        """Check if payloads should be signed."""
        # In production, this would check for a configured secret
        return False

    def _add_signature_header(self, request: Request, data: bytes) -> None:
        """Add HMAC signature header for payload verification.

        Args:
            request: Request to modify
            data: Payload data to sign
        """
        # Sign with SHA256
        signature = hmac.new(
            self._get_signing_secret().encode(),
            data,
            hashlib.sha256
        ).hexdigest()
        request.add_header('X-Signature', f'sha256={signature}')

    def _get_signing_secret(self) -> str:
        """Get signing secret from config."""
        # In production, this would come from config
        return ""

    def _execute_request(self, request: Request) -> bool:
        """Execute HTTP request with retry logic.

        Args:
            request: Request to execute

        Returns:
            True if successful
        """
        max_retries = int(self.config.max_retries) if self.config else 3
        retry_delay = float(self.config.retry_delay_seconds) if self.config and hasattr(self.config, 'retry_delay_seconds') else 1.0

        for attempt in range(max_retries):
            try:
                response = urlopen(request, timeout=10)
                if response.status in (200, 201, 202, 204):
                    self._logger.debug(
                        "Webhook delivered",
                        status=response.status
                    )
                    return True
                else:
                    self._logger.warning(
                        "Unexpected webhook response",
                        status=response.status
                    )
            except HTTPError as e:
                if e.code >= 500 and attempt < max_retries - 1:
                    self._logger.warning("Webhook server error, retrying")
                    import time
                    time.sleep(retry_delay)
                    continue
                self._logger.error(f"Webhook HTTP error: {e.code}")
                return False
            except URLError as e:
                if attempt < max_retries - 1:
                    self._logger.warning("Webhook URL error, retrying")
                    import time
                    time.sleep(retry_delay)
                    continue
                self._logger.error(f"Webhook URL error: {e.reason}")
                return False

        return False

    def send_batch(
        self,
        notifications: list,
        url: Optional[str] = None
    ) -> Dict[str, bool]:
        """Send multiple notifications as a batch.

        Args:
            notifications: List of notifications to send
            url: Webhook URL (uses default if not specified)

        Returns:
            Dict mapping notification IDs to delivery status
        """
        results = {}
        batched_payload = {
            "event": "batch",
            "timestamp": datetime.now().isoformat(),
            "notifications": [],
        }

        for notification in notifications:
            payload = self._build_payload(notification)
            batched_payload["notifications"].append(payload)
            results[notification.notification_id] = None  # Will be set after send

        # Send batch
        batch_url = url or self._get_default_webhook()
        if batch_url:
            success = self._send_webhook(batch_url, batched_payload)
            for notification in notifications:
                results[notification.notification_id] = success

        return results