"""Video editor configuration module.

This module provides configuration for the video editing pipeline,
including FFmpeg settings, GPU options, and account-specific defaults.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Dict, Any, List
import os
from backend.common import get_paths


@dataclass
class FFmpegConfig:
    """FFmpeg configuration settings."""
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"

    # Default encoding presets
    preset: str = "medium"
    crf: int = 23
    codec: str = "libx264"
    pix_fmt: str = "yuv420p"

    # GPU acceleration
    hwaccel: Optional[str] = None  # cuda, qsv, vpy, opencl

    # Speed optimizations
    thread_queue_size: int = 512

    def __post_init__(self):
        # Override with environment variables if set
        self.ffmpeg_path = os.environ.get("FFMPEG_PATH", self.ffmpeg_path)
        self.ffprobe_path = os.environ.get("FFPROBE_PATH", self.ffprobe_path)
        self.preset = os.environ.get("FFMPEG_PRESET", self.preset)

        if os.environ.get("FFMPEG_CRF"):
            self.crf = int(os.environ.get("FFMPEG_CRF"))

        if os.environ.get("FFMPEG_HWACCEL"):
            self.hwaccel = os.environ.get("FFMPEG_HWACCEL")


@dataclass
class SceneDetectionConfig:
    """Configuration for scene detection."""
    # Threshold for scene change detection (0.0 to 1.0)
    threshold: float = 0.3

    # Minimum duration for a scene (seconds)
    min_duration: float = 1.0

    # Maximum duration for a scene (seconds)
    max_duration: float = 10.0

    # Frame sampling rate for analysis
    sample_fps: float = 1.0

    # Motion sensitivity
    motion_threshold: float = 0.01

    # Exclude high motion scenes
    exclude_high_motion: bool = False

    # Motion exclusion threshold
    motion_exclusion_threshold: float = 0.8


@dataclass
class ClipSelectionConfig:
    """Configuration for intelligent clip selection."""
    # How many clips to select overall
    target_clip_count: int = 3

    # Minimum clip duration (seconds)
    min_clip_duration: float = 2.0

    # Maximum clip duration (seconds)
    max_clip_duration: float = 8.0

    # Scoring factors
    motion_weight: float = 0.3
    energy_weight: float = 0.3
    color_weight: float = 0.2
    duration_weight: float = 0.2

    # Exclude scenes with this much motion
    exclude_high_motion: bool = False
    motion_exclusion_threshold: float = 0.8


@dataclass
class ColorGradingConfig:
    """Configuration for color grading."""
    # Default style presets
    presets: Dict[str, Dict[str, float]] = field(default_factory=lambda: {
        "cinematic": {"brightness": -0.03, "contrast": 0.16, "saturation": 0.12},
        "vibrant": {"saturation": 0.25, "contrast": 0.15, "brightness": 0.04},
        "minimal": {"saturation": -0.2, "contrast": -0.1},
        "high_energy": {"brightness": 0.05, "saturation": 0.22, "contrast": 0.25},
        "clean": {"brightness": 0.02, "contrast": 0.08, "saturation": 0.05},
    })

    # Auto-grading options
    auto_detect_style: bool = True
    preserve_skin_tones: bool = True

    # Tone mapping
    tone_mapper: str = "reinhard"  # reinhard, aces, reinhard_extended


@dataclass
class AudioConfig:
    """Configuration for audio processing."""
    # Background music volume
    background_music_volume: float = 0.3

    # Sound effects volume
    sound_effects_volume: float = 0.5

    # Audio transitions
    crossfade_duration: float = 0.5

    # Normalization
    normalize_audio: bool = True
    target_peak_db: float = -3.0

    # Music BPM detection
    auto_bpm_detection: bool = True


@dataclass
class SubtitleConfig:
    """Configuration for subtitle/caption generation."""
    font: str = "Arial"
    font_size_ratio: float = 0.04  # Relative to video height
    position: str = "bottom"  # top, bottom, center
    background_alpha: float = 0.7
    outline_size: int = 2
    outline_color: str = "black"
    font_color: str = "white"


@dataclass
class RenderConfig:
    """Configuration for video rendering."""
    # Output directory
    output_dir: str = field(default_factory=lambda: str(get_paths().output_dir))

    # Temp directory
    temp_dir: str = field(default_factory=lambda: str(get_paths().temp_dir))

    # Quality settings
    crf: int = 23
    preset: str = "medium"
    codec: str = "libx264"
    pix_fmt: str = "yuv420p"

    # GPU acceleration
    use_gpu: bool = False
    hwaccel_device: str = "cuda"

    # Progress tracking
    progress_callback: Optional[str] = None

    # Validation
    auto_validate: bool = True
    fail_on_validation_error: bool = False


@dataclass
class VideoEditorConfig:
    """Main configuration for the video editor."""
    ffmpeg: FFmpegConfig = field(default_factory=FFmpegConfig)
    scene_detection: SceneDetectionConfig = field(default_factory=SceneDetectionConfig)
    clip_selection: ClipSelectionConfig = field(default_factory=ClipSelectionConfig)
    color_grading: ColorGradingConfig = field(default_factory=ColorGradingConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    subtitle: SubtitleConfig = field(default_factory=SubtitleConfig)
    render: RenderConfig = field(default_factory=RenderConfig)

    # Target output format
    target_resolution: tuple = (1080, 1920)  # 9:16 Instagram Reels
    target_fps: Optional[float] = None
    target_aspect_ratio: tuple = (9, 16)

    # Parallel processing
    max_workers: int = 2
    timeout_seconds: int = 300

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> "VideoEditorConfig":
        """Create config from dictionary."""
        return cls(
            ffmpeg=FFmpegConfig(**config_dict.get("ffmpeg", {})),
            scene_detection=SceneDetectionConfig(**config_dict.get("scene_detection", {})),
            clip_selection=ClipSelectionConfig(**config_dict.get("clip_selection", {})),
            color_grading=ColorGradingConfig(**config_dict.get("color_grading", {})),
            audio=AudioConfig(**config_dict.get("audio", {})),
            subtitle=SubtitleConfig(**config_dict.get("subtitle", {})),
            render=RenderConfig(**config_dict.get("render", {})),
            target_resolution=tuple(config_dict.get("target_resolution", (1080, 1920))),
            target_fps=config_dict.get("target_fps"),
            target_aspect_ratio=tuple(config_dict.get("target_aspect_ratio", (9, 16))),
            max_workers=config_dict.get("max_workers", 2),
            timeout_seconds=config_dict.get("timeout_seconds", 300),
        )