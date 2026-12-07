"""Configuration management for the Instagram AI Source Manager.

This module handles loading configuration from YAML files and
providing typed access to configuration values.
"""

from pathlib import Path
from typing import Optional, List, Any
import yaml
from pydantic import BaseModel, Field


class DownloadConfig(BaseModel):
    """Download-related configuration."""
    max_file_size_mb: int = Field(default=500, gt=0)
    timeout_seconds: int = Field(default=120, gt=0)
    connect_timeout_seconds: int = Field(default=10, gt=0)
    read_timeout_seconds: int = Field(default=30, gt=0)
    allowed_content_types: List[str] = Field(default=[
        "video/mp4", "video/quicktime", "video/webm",
        "video/x-matroska", "video/x-msvideo", "video/3gpp"
    ])
    max_redirects: int = Field(default=5, ge=0)
    user_agent: str = "InstagramAI-SourceManager/1.0"
    block_private_ips: bool = True
    allowed_domains: List[str] = Field(default_factory=list)
    blocked_domains: List[str] = Field(default_factory=list)


class FFmpegConfig(BaseModel):
    """FFmpeg-related configuration."""
    ffmpeg_path: str = "auto"
    ffprobe_path: str = "auto"


class LoggingConfig(BaseModel):
    """Logging configuration."""
    level: str = Field(default="INFO", pattern="^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$")
    format: str = "json"
    file: str = "logs/source_manager.log"
    max_bytes: int = Field(default=10485760, gt=0)
    backup_count: int = Field(default=5, ge=0)


class YTDLPConfig(BaseModel):
    """yt-dlp configuration (disabled by default)."""
    enabled: bool = False
    format: str = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
    extract_flat: bool = False


class DatabaseConfig(BaseModel):
    """Database configuration."""
    path: str = "data/source_manager.db"


class Config(BaseModel):
    """Main configuration class."""
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    download: DownloadConfig = Field(default_factory=DownloadConfig)
    ffmpeg: FFmpegConfig = Field(default_factory=FFmpegConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    yt_dlp: YTDLPConfig = Field(default_factory=YTDLPConfig)

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "Config":
        """Load configuration from YAML file.

        Args:
            config_path: Path to config file. Defaults to config/app.yaml or config/source_manager.yaml.

        Returns:
            Config instance with loaded values.
        """
        if config_path is None:
            config_path = Path("config/app.yaml")
            if not config_path.exists():
                config_path = Path("config/source_manager.yaml")

        if config_path.exists():
            with open(config_path, 'r') as f:
                data = yaml.safe_load(f) or {}
            return cls(**data)
        else:
            return cls()

    @classmethod
    def load_from_source_manager_config(cls, config_path: Optional[Path] = None) -> "Config":
        """Load configuration specifically designed for source_manager.yaml format."""
        return cls.load(config_path)