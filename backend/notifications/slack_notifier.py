"""Slack notification delivery for Instagram AI platform."""

import logging
import json
from typing import Optional, Dict, Any, List
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

from .models import Notification, SlackNotification, NotificationPriority
from .config import SlackConfig

logger = logging.getLogger(__name__)


class SlackNotifier:
    """Slack notification delivery implementation."""

    # Priority colors
    PRIORITY_COLORS = {
        "low": "#36a64f",
        "normal": "#77b5fe",
        "high": "#f2c744",
        "critical": "#ff4b4b",
    }

    def __init__(self, config: Optional[SlackConfig] = None):
        """Initialize Slack notifier.

        Args:
            config: Slack configuration
        """
        from backend.common.resilience import SafeLogger
        self._logger = SafeLogger(logger)
        self.config = config or SlackConfig()

    def is_enabled(self) -> bool:
        """Check if Slack notifications are enabled."""
        return self.config.enabled and self.config.webhook_url is not None

    def send(self, notification: Notification) -> bool:
        """Send a notification to Slack.

        Args:
            notification: Notification to send

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled():
            self._logger.debug("Slack notifications disabled")
            return False

        try:
            payload = self._build_payload(notification)
            return self._send_webhook(payload)
        except Exception as e:
            self._logger.error(
                "Failed to send Slack notification",
                notification_id=notification.notification_id,
                error=str(e)
            )
            return False

    def _build_payload(self, notification: Notification) -> Dict[str, Any]:
        """Build Slack webhook payload.

        Args:
            notification: Notification to format

        Returns:
            Slack message payload
        """
        color = self.PRIORITY_COLORS.get(
            notification.priority.value,
            "#36a64f"
        )

        text = f"*{notification.title}*\n{notification.message}"

        blocks = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*{notification.title}*"
                }
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": notification.message
                    }
                ]
            }
        ]

        attachments = [
            {
                "color": color,
                "title": notification.type.value.replace("_", " ").title(),
                "text": notification.message,
                "fields": self._build_fields(notification),
                "footer": "Instagram AI Platform",
                "ts": int(notification.created_at.timestamp()),
            }
        ]

        if notification.data:
            attachments[0]["fields"].extend([
                {
                    "title": "Data",
                    "value": f"```{json.dumps(notification.data, default=str)[:200]}```",
                    "short": False,
                }
            ])

        return {
            "text": text,
            "blocks": blocks,
            "attachments": attachments,
            "channel": self._get_channel(notification),
        }

    def _build_fields(self, notification: Notification) -> List[Dict[str, Any]]:
        """Build Slack attachment fields.

        Args:
            notification: Notification with data

        Returns:
            List of field objects
        """
        fields = [
            {"title": "Priority", "value": notification.priority.value.upper(), "short": True},
            {"title": "ID", "value": notification.notification_id[:8], "short": True},
        ]

        if notification.data:
            for key, value in list(notification.data.items())[:3]:
                fields.append({
                    "title": str(key),
                    "value": str(value)[:50],
                    "short": True,
                })

        return fields

    def _get_channel(self, notification: Notification) -> Optional[str]:
        """Get Slack channel for notification.

        Args:
            notification: Notification to route

        Returns:
            Channel name or None for default
        """
        # Route based on priority and type
        if notification.priority == NotificationPriority.CRITICAL:
            return "#alerts-critical"
        elif notification.priority == NotificationPriority.HIGH:
            return "#alerts-high"

        if isinstance(notification, SlackNotification) and notification.channel:
            return notification.channel

        return self.config.default_channel

    def _send_webhook(self, payload: Dict[str, Any]) -> bool:
        """Send payload to Slack webhook.

        Args:
            payload: Message payload

        Returns:
            True if successful
        """
        if not self.config.webhook_url:
            return False

        data = json.dumps(payload).encode('utf-8')
        req = Request(
            self.config.webhook_url,
            data=data,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )

        try:
            response = urlopen(req, timeout=self.config.timeout_seconds if hasattr(self.config, 'timeout_seconds') else 10)
            return response.status == 200
        except HTTPError as e:
            self._logger.error(f"Slack webhook error: {e.code} - {e.read().decode()}")
            return False
        except URLError as e:
            self._logger.error(f"Slack webhook URL error: {e.reason}")
            return False