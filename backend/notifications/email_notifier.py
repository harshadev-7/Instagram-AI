"""Email notification delivery for Instagram AI platform."""

import json
import logging
import smtplib
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email import encoders
from typing import Optional, Dict, List, Any
from zoneinfo import ZoneInfo
from datetime import datetime

from .models import Notification, EmailNotification, DeliveryMethod
from .config import EmailConfig

logger = logging.getLogger(__name__)


class EmailNotifier:
    """Email delivery implementation for notifications."""

    def __init__(self, config: Optional[EmailConfig] = None):
        """Initialize email notifier.

        Args:
            config: Email configuration
        """
        from backend.common.resilience import SafeLogger
        self._logger = SafeLogger(logger)
        self.config = config or EmailConfig()
        self._smtp_connection = None

    def is_enabled(self) -> bool:
        """Check if email notifications are enabled."""
        return self.config.enabled

    def send(self, notification: Notification) -> bool:
        """Send a notification via email.

        Args:
            notification: Notification to send

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled():
            self._logger.debug("Email notifications disabled")
            return False

        # Generate subject from notification
        subject = notification.title
        if isinstance(notification, EmailNotification) and notification.subject:
            subject = notification.subject

        # Generate HTML body
        html_body = self._generate_html(notification)
        text_body = notification.message

        # Create message
        msg = MIMEMultipart()
        msg['From'] = self.config.from_address
        msg['To'] = notification.recipient
        msg['Subject'] = subject
        msg['Date'] = datetime.now(tz=ZoneInfo("UTC")).strftime("%a, %d %b %Y %H:%M:%S %z")

        # Add bodies
        msg.attach(MIMEText(text_body, 'plain'))
        msg.attach(MIMEText(html_body, 'html'))

        try:
            # Connect and send
            self._connect_smtp()
            self._smtp_connection.send_message(msg)
            self._logger.info(
                "Email sent",
                notification_id=notification.notification_id,
                recipient=notification.recipient
            )
            return True
        except Exception as e:
            self._logger.error(
                "Failed to send email notification",
                notification_id=notification.notification_id,
                error=str(e)
            )
            return False
        finally:
            self._disconnect_smtp()

    def _connect_smtp(self) -> None:
        """Connect to SMTP server with retry logic."""
        import time
        max_retries = self.config.max_retries
        for attempt in range(max_retries):
            try:
                # Create SMTP connection
                self._smtp_connection = smtplib.SMTP(self.config.smtp_host, self.config.smtp_port)
                if self.config.smtp_use_tls:
                    self._smtp_connection.starttls()
                if self.config.smtp_username and self.config.smtp_password:
                    self._smtp_connection.login(
                        self.config.smtp_username,
                        self.config.smtp_password
                    )
                return
            except Exception as e:
                self._smtp_connection = None
                if attempt < max_retries - 1:
                    time.sleep(self.config.retry_delay_seconds)
                else:
                    raise e

    def _disconnect_smtp(self) -> None:
        """Disconnect from SMTP server."""
        if self._smtp_connection:
            try:
                self._smtp_connection.quit()
            except Exception:
                pass
            finally:
                self._smtp_connection = None

    def _generate_html(self, notification: Notification) -> str:
        """Generate HTML body for email.

        Args:
            notification: Notification to format

        Returns:
            HTML formatted string
        """
        return f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            line-height: 1.6;
            color: #333;
            max-width: 600px;
            margin: 0 auto;
            padding: 20px;
        }}
        .header {{
            background-color: #f5f5f5;
            padding: 15px;
            border-radius: 8px;
            margin-bottom: 20px;
        }}
        .title {{
            font-size: 24px;
            font-weight: bold;
            color: #262626;
            margin: 0 0 10px 0;
        }}
        .priority-{{
            padding: 3px 8px;
            border-radius: 4px;
            font-size: 12px;
            display: inline-block;
        }}
        .priority-low {{ background: #e7f3ff; color: #0866c6; }}
        .priority-normal {{ background: #fef3cd; color: #b45f06; }}
        .priority-high {{ background: #d6f3d6; color: #0b7252; }}
        .priority-critical {{ background: #f5d6d6; color: #984444; }}
        .content {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}
        .message {{
            font-size: 16px;
            margin-bottom: 20px;
        }}
        .data {{
            background: #f9f9f9;
            padding: 15px;
            border-radius: 4px;
            font-family: monospace;
            font-size: 13px;
            word-break: break-all;
        }}
    </style>
</head>
<body>
    <div class="header">
        <h1 class="title">{notification.title}</h1>
        <span class="priority-{notification.priority.value}">{notification.priority.value.upper()}</span>
    </div>
    <div class="content">
        <div class="message">{notification.message}</div>
        {self._render_data(notification) if notification.data else ''}
    </div>
    <p style="font-size: 12px; color: #888; margin-top: 20px;">
        Generated by Instagram AI Platform
    </p>
</body>
</html>
"""

    def _render_data(self, notification: Notification) -> str:
        """Render notification data as JSON in HTML.

        Args:
            notification: Notification with data

        Returns:
            HTML div with data
        """
        if not notification.data:
            return ''

        data_json = json.dumps(notification.data, indent=2, default=str)
        return f'<div class="data"><strong>Additional Data:</strong><br><pre>{data_json}</pre></div>'