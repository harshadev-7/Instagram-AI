"""Centralized path configuration for the Instagram AI project.

This module provides a single source of truth for all media and temp paths,
configurable via environment variables or a config file.
"""

import os
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field


@dataclass
class PathConfig:
    """Configuration for all media-related paths.

    All paths can be configured via environment variables:
    - INSTAGRAM_AI_MEDIA_DIR: Base media directory (default: "media")
    - INSTAGRAM_AI_INPUT_DIR: Input videos directory (default: "media/input")
    - INSTAGRAM_AI_OUTPUT_DIR: Output/processed videos directory (default: "media/processed")
    - INSTAGRAM_AI_TEMP_DIR: Temporary files directory (default: "media/tmp")
    - INSTAGRAM_AI_UPLOADS_DIR: Upload staging directory (default: "media/uploads")
    - INSTAGRAM_AI_REFERENCES_DIR: Analysis reports directory (default: "media/references")
    - INSTAGRAM_AI_FFMPEG_PATH: FFmpeg executable path
    - INSTAGRAM_AI_FFPROBE_PATH: FFprobe executable path
    """

    # Base media directory
    media_dir: Path = field(default_factory=lambda: Path(
        os.environ.get("INSTAGRAM_AI_MEDIA_DIR", "media")
    ))

    # Subdirectories
    input_dir: Path = field(default_factory=lambda: Path(
        os.environ.get("INSTAGRAM_AI_INPUT_DIR", "media/input")
    ))
    output_dir: Path = field(default_factory=lambda: Path(
        os.environ.get("INSTAGRAM_AI_OUTPUT_DIR", "media/processed")
    ))
    temp_dir: Path = field(default_factory=lambda: Path(
        os.environ.get("INSTAGRAM_AI_TEMP_DIR", "media/tmp")
    ))
    uploads_dir: Path = field(default_factory=lambda: Path(
        os.environ.get("INSTAGRAM_AI_UPLOADS_DIR", "media/uploads")
    ))
    references_dir: Path = field(default_factory=lambda: Path(
        os.environ.get("INSTAGRAM_AI_REFERENCES_DIR", "media/references")
    ))

    # Temp subdirectories (auto-created under temp_dir)
    subtitles_temp: Path = field(init=False)
    audio_temp: Path = field(init=False)
    grading_temp: Path = field(init=False)
    effects_temp: Path = field(init=False)
    renders_temp: Path = field(init=False)
    thumbnails_temp: Path = field(init=False)
    gifs_temp: Path = field(init=False)
    pipeline_temp: Path = field(init=False)
    transforms_temp: Path = field(init=False)
    frames_temp: Path = field(init=False)
    publish_temp: Path = field(init=False)

    # FFmpeg paths
    ffmpeg_path: str = field(default_factory=lambda: os.environ.get(
        "INSTAGRAM_AI_FFMPEG_PATH", "ffmpeg"
    ))
    ffprobe_path: str = field(default_factory=lambda: os.environ.get(
        "INSTAGRAM_AI_FFPROBE_PATH", "ffprobe"
    ))

    def __post_init__(self):
        """Initialize computed paths."""
        # Ensure all paths are Path objects
        self.media_dir = Path(self.media_dir)
        self.input_dir = Path(self.input_dir)
        self.output_dir = Path(self.output_dir)
        self.temp_dir = Path(self.temp_dir)
        self.uploads_dir = Path(self.uploads_dir)
        self.references_dir = Path(self.references_dir)

        # Compute temp subdirectories
        self.subtitles_temp = self.temp_dir / "subtitles"
        self.audio_temp = self.temp_dir / "audio"
        self.grading_temp = self.temp_dir / "grading"
        self.effects_temp = self.temp_dir / "effects"
        self.renders_temp = self.temp_dir / "renders"
        self.thumbnails_temp = self.temp_dir / "thumbnails"
        self.gifs_temp = self.temp_dir / "gifs"
        self.pipeline_temp = self.temp_dir / "pipeline"
        self.transforms_temp = self.temp_dir / "transforms"
        self.frames_temp = self.temp_dir / "frames"
        self.publish_temp = self.temp_dir / "publish"

    def ensure_directories(self) -> None:
        """Create all configured directories."""
        for path in [
            self.media_dir,
            self.input_dir,
            self.output_dir,
            self.temp_dir,
            self.uploads_dir,
            self.references_dir,
            self.subtitles_temp,
            self.audio_temp,
            self.grading_temp,
            self.effects_temp,
            self.renders_temp,
            self.thumbnails_temp,
            self.gifs_temp,
            self.pipeline_temp,
            self.transforms_temp,
            self.frames_temp,
            self.publish_temp,
        ]:
            path.mkdir(parents=True, exist_ok=True)

    def get_temp_subdir(self, name: str) -> Path:
        """Get a temp subdirectory by name, creating it if needed.

        Args:
            name: Subdirectory name (e.g., "subtitles", "audio", "custom")

        Returns:
            Path to the subdirectory.
        """
        subdir = self.temp_dir / name
        subdir.mkdir(parents=True, exist_ok=True)
        return subdir


# Global path config instance
_config: Optional[PathConfig] = None


def get_paths() -> PathConfig:
    """Get the global path configuration instance."""
    global _config
    if _config is None:
        _config = PathConfig()
    return _config


def set_paths(config: PathConfig) -> None:
    """Set the global path configuration."""
    global _config
    _config = config


def reset_paths() -> None:
    """Reset the global path configuration to defaults."""
    global _config
    _config = None


def ensure_all_directories() -> None:
    """Ensure all configured directories exist."""
    get_paths().ensure_directories()