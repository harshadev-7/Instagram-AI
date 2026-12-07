"""Instagram AI Scheduler Module.

This module provides scheduled job management for Instagram publishing with:
- Multi-account isolation
- Proper database integration
- Retry policies with exponential backoff
- Cancellation support
- Graceful shutdown handling
"""

from .models import (
    SchedulerJob,
    SchedulerJobStatus,
    SchedulerJobResult,
    SchedulerJobConfig,
    SchedulerResult,
    SchedulerStats,
    RetryPolicy,
)
from .database import SchedulerDatabase
from .scheduler_engine import SchedulerEngine
from .config import SchedulerConfig
from .logging_config import setup_logging, get_logger

__all__ = [
    # Models
    'SchedulerJob',
    'SchedulerJobStatus',
    'SchedulerJobResult',
    'SchedulerJobConfig',
    'SchedulerResult',
    'SchedulerStats',
    'RetryPolicy',
    # Database
    'SchedulerDatabase',
    # Engine
    'SchedulerEngine',
    # Config
    'SchedulerConfig',
    # Logging
    'setup_logging',
    'get_logger',
]

__version__ = '1.0.0'