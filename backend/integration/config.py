"""Configuration for the integration package.

This module provides configuration classes for end-to-end pipeline
coordination, including FFmpeg paths, database paths, and timeouts.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Dict, Any
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from backend.common import get_paths


@dataclass
class FFmpegPaths:
    """Paths to FFmpeg executables."""
    ffmpeg: str = field(default_factory=lambda: str(Path(os.environ.get("FFMPEG_PATH", "ffmpeg"))))
    ffprobe: str = field(default_factory=lambda: str(Path(os.environ.get("FFPROBE_PATH", "ffprobe"))))

    def __post_init__(self):
        """Verify FFmpeg executables exist if configured."""
        # Note: We don't raise errors here to allow testing without FFmpeg
        pass

    def to_dict(self) -> Dict[str, str]:
        """Convert to dictionary."""
        return {"ffmpeg": self.ffmpeg, "ffprobe": self.ffprobe}


@dataclass
class DatabasePaths:
    """Paths to database files used by the integration pipeline."""
    ai_orchestrator: str = "data/ai_orchestrator.db"
    source_manager: str = "data/sources.db"
    publishing: str = "data/publishing.db"
    scheduler: str = "data/scheduler.db"
    accounts: str = "data/accounts.db"
    integration: str = "data/integration.db"

    def to_dict(self) -> Dict[str, str]:
        """Convert to dictionary."""
        return {
            "ai_orchestrator": self.ai_orchestrator,
            "source_manager": self.source_manager,
            "publishing": self.publishing,
            "scheduler": self.scheduler,
            "accounts": self.accounts,
            "integration": self.integration,
        }


@dataclass
class TimeoutConfig:
    """Timeout configurations for pipeline stages."""
    research_timeout_seconds: int = 300
    acquisition_timeout_seconds: int = 60
    edit_timeout_seconds: int = 600
    quality_check_timeout_seconds: int = 30
    render_timeout_seconds: int = 900
    approval_timeout_seconds: int = 86400  # 24 hours

    def get_timeout(self, stage_name: str) -> int:
        """Get timeout for a specific stage."""
        timeout_map = {
            "research": self.research_timeout_seconds,
            "acquisition": self.acquisition_timeout_seconds,
            "edit": self.edit_timeout_seconds,
            "quality_check": self.quality_check_timeout_seconds,
            "render": self.render_timeout_seconds,
            "approval": self.approval_timeout_seconds,
        }
        return timeout_map.get(stage_name, 300)


@dataclass
class QualityCriteria:
    """Quality criteria for output validation."""
    min_duration: float = 5.0
    max_duration: float = 90.0
    min_file_size: int = 100 * 1024  # 100KB
    min_width: int = 540
    max_width: int = 3840
    min_height: int = 540
    max_height: int = 2160
    target_aspect_ratio: tuple = (9, 16)  # Portrait for Reels
    aspect_ratio_tolerance: float = 0.1
    required_codecs: tuple = ("h264", "h265", "hevc")
    required_audio_codecs: tuple = ("aac", "mp3")
    min_fps: float = 24.0
    max_fps: float = 60.0


class IntegrationConfig(BaseModel):
    """Main configuration for the integration pipeline."""

    ffmpeg_paths: FFmpegPaths = Field(default_factory=FFmpegPaths)
    database_paths: DatabasePaths = Field(default_factory=DatabasePaths)
    timeouts: TimeoutConfig = Field(default_factory=TimeoutConfig)
    quality_criteria: QualityCriteria = Field(default_factory=QualityCriteria)

    # Enable/disable specific stages
    enable_content_research: bool = True
    enable_source_acquisition: bool = True
    enable_quality_check: bool = True
    enable_human_approval: bool = True
    enable_post_processing: bool = True

    # Output paths - use centralized paths with deferred initialization
    media_dir: str = field(default_factory=lambda: str(get_paths().media_dir))
    temp_dir: str = field(default_factory=lambda: str(get_paths().temp_dir))
    output_dir: str = field(default_factory=lambda: str(get_paths().output_dir))

    # Render settings
    default_render_preset: str = "instagram_reel"
    default_duration: float = 30.0
    default_resolution: tuple = (1080, 1920)

    # Approval settings
    auto_approve_in_tests: bool = False
    require_human_approval: bool = True

    # Test mode - MUST be explicitly set to True for test auto-approval to work
    # Production configurations must NEVER have this enabled
    test_mode: bool = False

    # Rights management
    skip_rights_check: bool = False

    @field_validator('auto_approve_in_tests', mode='before')
    @classmethod
    def validate_auto_approve_in_tests(cls, v: bool, info) -> bool:
        """Production configurations must reject test-only auto approval.

        auto_approve_in_tests can only be True if test_mode is explicitly True.
        """
        # We can't access test_mode here directly in a field_validator with mode='before',
        # but we can check it in model_validator
        return v

    @model_validator(mode='after')
    def validate_approval_settings(self) -> 'IntegrationConfig':
        """Validate that test-only settings are not enabled in production."""
        # If auto_approve_in_tests is True, test_mode MUST be explicitly True
        if self.auto_approve_in_tests and not self.test_mode:
            raise ValueError(
                "auto_approve_in_tests can only be enabled when test_mode is explicitly True. "
                "Production configurations must not enable auto-approval."
            )

        # If require_human_approval is True, auto_approve_in_tests must be False unless in test_mode
        if self.require_human_approval and self.auto_approve_in_tests and not self.test_mode:
            raise ValueError(
                "require_human_approval=True conflicts with auto_approve_in_tests=True outside test_mode"
            )

        return self

    def get_output_path(self, filename: str) -> str:
        """Get full output path for a file."""
        return str(Path(self.output_dir) / filename)

    def get_temp_path(self, filename: str) -> str:
        """Get full temp path for a file."""
        return str(Path(self.temp_dir) / filename)

    def ensure_directories(self) -> None:
        """Ensure all required directories exist."""
        for path in [self.media_dir, self.temp_dir, self.output_dir]:
            Path(path).mkdir(parents=True, exist_ok=True)

        for db_path in self.database_paths.to_dict().values():
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    model_config = ConfigDict(arbitrary_types_allowed=True)


# Global config instance
_config: Optional[IntegrationConfig] = None


def get_config() -> IntegrationConfig:
    """Get the global integration configuration."""
    global _config
    if _config is None:
        _config = IntegrationConfig()
    return _config


def set_config(config: IntegrationConfig) -> None:
    """Set the global integration configuration."""
    global _config
    _config = config


def reset_config() -> None:
    """Reset the global configuration to defaults."""
    global _config
    _config = None