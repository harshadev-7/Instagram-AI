"""Configuration management for the Instagram AI Scheduler.

This module handles loading configuration from YAML files and
providing typed access to scheduler configuration values.
"""

from pathlib import Path
from typing import Optional, List
import yaml
from pydantic import BaseModel, Field


class SchedulerRetryConfig(BaseModel):
    """Retry configuration for scheduler jobs."""
    enabled: bool = True
    max_attempts: int = Field(default=3, ge=0)
    base_delay_seconds: int = Field(default=60, ge=0)
    max_delay_seconds: int = Field(default=3600, ge=0)
    exponential_base: float = Field(default=2.0, gt=0)


class SchedulerQueueConfig(BaseModel):
    """Queue configuration."""
    # How often to check for due jobs (seconds)
    check_interval_seconds: int = Field(default=10, gt=0)
    # Maximum jobs to process in one batch
    max_batch_size: int = Field(default=10, gt=0)
    # Maximum concurrent jobs per account
    max_concurrent_per_account: int = Field(default=1, ge=1)


class SchedulerDatabaseConfig(BaseModel):
    """Database configuration."""
    path: str = "data/scheduler.db"


class SchedulerLoggingConfig(BaseModel):
    """Scheduler logging configuration."""
    level: str = Field(default="INFO", pattern="^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$")
    format: str = "json"
    file: str = "logs/scheduler.log"
    max_bytes: int = Field(default=10485760, gt=0)
    backup_count: int = Field(default=5, ge=0)


class SchedulerConfig(BaseModel):
    """Main scheduler configuration class."""
    database: SchedulerDatabaseConfig = Field(default_factory=SchedulerDatabaseConfig)
    queue: SchedulerQueueConfig = Field(default_factory=SchedulerQueueConfig)
    retry: SchedulerRetryConfig = Field(default_factory=SchedulerRetryConfig)
    logging: SchedulerLoggingConfig = Field(default_factory=SchedulerLoggingConfig)

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "SchedulerConfig":
        """Load configuration from YAML file.

        Args:
            config_path: Path to config file. Defaults to config/scheduler.yaml.

        Returns:
            SchedulerConfig instance with loaded values.
        """
        if config_path is None:
            config_path = Path("config/scheduler.yaml")

        if config_path.exists():
            with open(config_path, 'r') as f:
                data = yaml.safe_load(f) or {}
            return cls(**data)
        else:
            return cls()

    @classmethod
    def from_app_config(cls, app_config_path: Optional[Path] = None) -> "SchedulerConfig":
        """Load scheduler config from main app.yaml if it contains scheduler settings.

        Args:
            app_config_path: Path to app.yaml. Defaults to config/app.yaml.

        Returns:
            SchedulerConfig instance.
        """
        if app_config_path is None:
            app_config_path = Path("config/app.yaml")

        if app_config_path.exists():
            with open(app_config_path, 'r') as f:
                data = yaml.safe_load(f) or {}

            scheduler_data = data.get('scheduler', {})
            if scheduler_data:
                return cls(**scheduler_data)

        return cls()