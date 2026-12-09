"""Structured logging configuration for the Instagram AI Scheduler.

This module provides JSON-formatted structured logging with file rotation.
"""

import logging
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any

from .config import SchedulerLoggingConfig


class JSONFormatter(logging.Formatter):
    """JSON formatter for structured logging."""

    def format(self, record: logging.LogRecord) -> str:
        """Format log record as JSON."""
        log_obj = {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "module": record.name,
            "message": record.getMessage(),
        }

        # Add extra fields if present
        if hasattr(record, 'job_uuid'):
            log_obj['job_uuid'] = record.job_uuid
        if hasattr(record, 'event'):
            log_obj['event'] = record.event
        if hasattr(record, 'account'):
            log_obj['account'] = record.account
        if hasattr(record, 'status'):
            log_obj['status'] = record.status
        if hasattr(record, 'context'):
            log_obj['context'] = record.context

        # Add exception info if present
        if record.exc_info:
            log_obj['exception'] = self.formatException(record.exc_info)

        return json.dumps(log_obj, default=str)


def setup_logging(config: SchedulerLoggingConfig) -> logging.Logger:
    """Set up structured logging.

    Args:
        config: Logging configuration.

    Returns:
        Configured logger instance.
    """
    logger = logging.getLogger('scheduler')
    logger.setLevel(getattr(logging, config.level.upper()))
    logger.handlers = []  # Clear existing handlers

    # JSON formatter
    formatter = JSONFormatter()

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # File handler with rotation
    log_path = Path(config.file)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    from logging.handlers import RotatingFileHandler
    file_handler = RotatingFileHandler(
        config.file,
        maxBytes=config.max_bytes,
        backupCount=config.backup_count
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


# Default logger instance
def get_logger(name: str = 'scheduler') -> logging.Logger:
    """Get a logger instance.

    Args:
        name: Logger name.

    Returns:
        Logger instance.
    """
    return logging.getLogger(name)