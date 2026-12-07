"""Persistent notification storage for Instagram AI platform."""

import sqlite3
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any
from zoneinfo import ZoneInfo

from .models import (
    Notification,
    NotificationType,
    NotificationPriority,
    NotificationStatus,
    DeliveryMethod,
)


logger = logging.getLogger(__name__)


class NotificationStorage:
    """SQLite-based persistent storage for notifications."""

    def __init__(self, db_path: str = "data/notifications.db"):
        """Initialize notification storage.

        Args:
            db_path: Path to SQLite database file
        """
        from backend.common.resilience import SafeLogger
        self._logger = SafeLogger(logger)
        self.db_path = db_path
        self._ensure_db_directory()
        self._init_database()

    def _ensure_db_directory(self) -> None:
        """Ensure database directory exists."""
        db_file = Path(self.db_path)
        db_file.parent.mkdir(parents=True, exist_ok=True)

    def _get_connection(self) -> sqlite3.Connection:
        """Get database connection."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_database(self) -> None:
        """Initialize database schema."""
        with self._get_connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS notifications (
                    notification_id TEXT PRIMARY KEY,
                    recipient TEXT NOT NULL,
                    type TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    data TEXT,
                    created_at TEXT NOT NULL,
                    delivered_at TEXT,
                    status TEXT NOT NULL,
                    delivery_methods TEXT NOT NULL,
                    quiet_hours_start TEXT,
                    quiet_hours_end TEXT,
                    deduplicated INTEGER DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_notifications_recipient
                    ON notifications(recipient);

                CREATE INDEX IF NOT EXISTS idx_notifications_type
                    ON notifications(type);

                CREATE INDEX IF NOT EXISTS idx_notifications_status
                    ON notifications(status);

                CREATE INDEX IF NOT EXISTS idx_notifications_created_at
                    ON notifications(created_at);

                CREATE TABLE IF NOT EXISTS notification_status_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    notification_id TEXT NOT NULL,
                    old_status TEXT NOT NULL,
                    new_status TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    FOREIGN KEY (notification_id) REFERENCES notifications(notification_id)
                );
            """)
            self._logger.debug("Notification storage initialized")

    def save(self, notification: Notification) -> bool:
        """Save a notification to persistent storage.

        Args:
            notification: Notification to save

        Returns:
            True if successful
        """
        try:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO notifications
                    (notification_id, recipient, type, priority, title, message,
                     data, created_at, delivered_at, status, delivery_methods,
                     quiet_hours_start, quiet_hours_end, deduplicated)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    notification.notification_id,
                    notification.recipient,
                    notification.type.value,
                    notification.priority.value,
                    notification.title,
                    notification.message,
                    json.dumps(notification.data) if notification.data else None,
                    notification.created_at.isoformat(),
                    notification.delivered_at.isoformat() if notification.delivered_at else None,
                    notification.status.value,
                    json.dumps([dm.value for dm in notification.delivery_methods]),
                    notification.quiet_hours_start,
                    notification.quiet_hours_end,
                    1 if notification.deduplicated else 0,
                ))
            return True
        except Exception as e:
            self._logger.error("Failed to save notification", error=str(e))
            return False

    def get(self, notification_id: str) -> Optional[Notification]:
        """Retrieve a notification by ID.

        Args:
            notification_id: Notification identifier

        Returns:
            Notification or None if not found
        """
        try:
            with self._get_connection() as conn:
                row = conn.execute(
                    "SELECT * FROM notifications WHERE notification_id = ?",
                    (notification_id,)
                ).fetchone()

                if not row:
                    return None

                return Notification(
                    notification_id=row["notification_id"],
                    recipient=row["recipient"],
                    type=NotificationType(row["type"]),
                    priority=NotificationPriority(row["priority"]),
                    title=row["title"],
                    message=row["message"],
                    data=json.loads(row["data"]) if row["data"] else None,
                    created_at=datetime.fromisoformat(row["created_at"]),
                    delivered_at=datetime.fromisoformat(row["delivered_at"]) if row["delivered_at"] else None,
                    status=NotificationStatus(row["status"]),
                    delivery_methods=[DeliveryMethod(dm) for dm in json.loads(row["delivery_methods"])],
                    quiet_hours_start=row["quiet_hours_start"],
                    quiet_hours_end=row["quiet_hours_end"],
                    deduplicated=bool(row["deduplicated"]),
                )
        except Exception as e:
            self._logger.error("Failed to get notification", error=str(e))
            return None

    def get_by_status(self, status: NotificationStatus) -> List[Notification]:
        """Get all notifications with a specific status.

        Args:
            status: Status to filter by

        Returns:
            List of matching notifications
        """
        try:
            with self._get_connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM notifications WHERE status = ?",
                    (status.value,)
                ).fetchall()

                return [self._row_to_notification(row) for row in rows]
        except Exception as e:
            self._logger.error("Failed to get notifications by status", error=str(e))
            return []

    def get_by_type(self, notification_type: NotificationType) -> List[Notification]:
        """Get all notifications of a specific type.

        Args:
            notification_type: Type to filter by

        Returns:
            List of matching notifications
        """
        try:
            with self._get_connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM notifications WHERE type = ?",
                    (notification_type.value,)
                ).fetchall()

                return [self._row_to_notification(row) for row in rows]
        except Exception as e:
            self._logger.error("Failed to get notifications by type", error=str(e))
            return []

    def get_by_recipient(self, recipient: str) -> List[Notification]:
        """Get all notifications for a recipient.

        Args:
            recipient: Recipient identifier

        Returns:
            List of matching notifications
        """
        try:
            with self._get_connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM notifications WHERE recipient = ?",
                    (recipient,)
                ).fetchall()

                return [self._row_to_notification(row) for row in rows]
        except Exception as e:
            self._logger.error("Failed to get notifications by recipient", error=str(e))
            return []

    def update_status(self, notification_id: str, new_status: NotificationStatus) -> bool:
        """Update notification status.

        Args:
            notification_id: Notification identifier
            new_status: New status

        Returns:
            True if successful
        """
        try:
            # Get current status for logging
            old_notification = self.get(notification_id)
            old_status = old_notification.status if old_notification else NotificationStatus.PENDING

            with self._get_connection() as conn:
                conn.execute(
                    "UPDATE notifications SET status = ?, delivered_at = ? WHERE notification_id = ?",
                    (new_status.value, datetime.now(tz=ZoneInfo("UTC")).isoformat(), notification_id)
                )

                # Log status change
                conn.execute("""
                    INSERT INTO notification_status_log
                    (notification_id, old_status, new_status, timestamp)
                    VALUES (?, ?, ?, ?)
                """, (
                    notification_id,
                    old_status.value,
                    new_status.value,
                    datetime.now(tz=ZoneInfo("UTC")).isoformat(),
                ))

            return True
        except Exception as e:
            self._logger.error("Failed to update notification status", error=str(e))
            return False

    def delete(self, notification_id: str) -> bool:
        """Delete a notification.

        Args:
            notification_id: Notification identifier

        Returns:
            True if successful
        """
        try:
            with self._get_connection() as conn:
                conn.execute(
                    "DELETE FROM notifications WHERE notification_id = ?",
                    (notification_id,)
                )
            return True
        except Exception as e:
            self._logger.error("Failed to delete notification", error=str(e))
            return False

    def clear_all(self) -> bool:
        """Clear all notifications and logs.

        Returns:
            True if successful
        """
        try:
            with self._get_connection() as conn:
                conn.execute("DELETE FROM notifications")
                conn.execute("DELETE FROM notification_status_log")
            return True
        except Exception as e:
            self._logger.error("Failed to clear all notifications", error=str(e))
            return False

    def get_statistics(self) -> Dict[str, Any]:
        """Get notification statistics.

        Returns:
            Dictionary with statistics
        """
        try:
            with self._get_connection() as conn:
                # Count by status
                status_counts = dict(conn.execute("""
                    SELECT status, COUNT(*) as count
                    FROM notifications
                    GROUP BY status
                """).fetchall())

                # Count by type
                type_counts = dict(conn.execute("""
                    SELECT type, COUNT(*) as count
                    FROM notifications
                    GROUP BY type
                """).fetchall())

                # Count by priority
                priority_counts = dict(conn.execute("""
                    SELECT priority, COUNT(*) as count
                    FROM notifications
                    GROUP BY priority
                """).fetchall())

                # Total count
                total = conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0]

                return {
                    "total_notifications": total,
                    "by_status": {k: v for k, v in status_counts.items()},
                    "by_type": {k: v for k, v in type_counts.items()},
                    "by_priority": {k: v for k, v in priority_counts.items()},
                }
        except Exception as e:
            self._logger.error("Failed to get notification statistics", error=str(e))
            return {}

    def _row_to_notification(self, row: sqlite3.Row) -> Notification:
        """Convert database row to Notification object.

        Args:
            row: Database row

        Returns:
            Notification object
        """
        return Notification(
            notification_id=row["notification_id"],
            recipient=row["recipient"],
            type=NotificationType(row["type"]),
            priority=NotificationPriority(row["priority"]),
            title=row["title"],
            message=row["message"],
            data=json.loads(row["data"]) if row["data"] else None,
            created_at=datetime.fromisoformat(row["created_at"]),
            delivered_at=datetime.fromisoformat(row["delivered_at"]) if row["delivered_at"] else None,
            status=NotificationStatus(row["status"]),
            delivery_methods=[DeliveryMethod(dm) for dm in json.loads(row["delivery_methods"])],
            quiet_hours_start=row["quiet_hours_start"],
            quiet_hours_end=row["quiet_hours_end"],
            deduplicated=bool(row["deduplicated"]),
        )