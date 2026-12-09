"""Video editing models for the autonomous AI video editor.

This module defines Pydantic models for tracking video editing
states, operations, and results in a rights-respecting manner.
"""

from enum import Enum
from datetime import datetime
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from pathlib import Path


class OperationType(str, Enum):
    """Types of editing operations."""
    TRIM = "trim"
    CROP = "crop"
    RESIZE = "resize"
    TRANSITION = "transition"
    EFFECT = "effect"
    COLOR_GRADE = "color_grade"
    STABILIZE = "stabilize"
    ROTATE = "rotate"
    SCALE = "scale"
    POSITION = "position"


class EditStyle(str, Enum):
    """Preset editing styles for Instagram Reels."""
    DEFAULT = "default"
    CINEMATIC = "cinematic"
    VIBRANT = "vibrant"
    MINIMAL = "minimal"
    HIGH_ENERGY = "high_energy"
    MUSIC_SYNC = "music_sync"
    CLEAN = "clean"
    VINTAGE = "vintage"
    MOODY = "moody"
    BRIGHT = "bright"


class VideoAnalysis(BaseModel):
    """Analysis results for a source video."""
    video_path: str
    duration_seconds: float
    width: int
    height: int
    fps: float
    codec: str
    bitrate: int
    frame_count: int
    audio_channels: Optional[int] = None
    audio_sample_rate: Optional[int] = None
    has_audio: bool = False
    file_size_bytes: int = 0
    rotation: int = 0
    color_space: str = "bgr"

    # Playability
    is_playable: bool = True

    # Scene analysis
    scenes: List['Scene'] = Field(default_factory=list)

    # Metadata
    analyzed_at: datetime = Field(default_factory=datetime.now)
    analysis_duration: float = 0.0


class Scene(BaseModel):
    """A scene within a video."""
    start_time: float  # seconds
    end_time: float  # seconds
    duration: float = Field(default=0)
    confidence: float = 1.0
    visual_energy: float = 0.0  # 0-1 scale
    motion_amount: float = 0.0  # 0-1 scale
    color_temperature: str = "unknown"
    dominant_color: Optional[str] = None

    def __init__(self, **data):
        if 'duration' not in data:
            data['duration'] = data.get('end_time', 0) - data.get('start_time', 0)
        super().__init__(**data)


class Clip(BaseModel):
    """A clip selected for editing."""
    scene: Scene
    start_time: float
    end_time: float
    duration: float
    score: float = 1.0
    is_suitable: bool = True
    notes: str = ""
    source_path: Optional[str] = None


class EditOperation(BaseModel):
    """A single editing operation."""
    type: OperationType
    timestamp: float = 0.0  # Start time in output video
    duration: float = 0.0  # Duration of operation
    parameters: Dict[str, Any] = Field(default_factory=dict)
    confidence: float = 1.0


class TransformOp(BaseModel):
    """A transformation operation for video processing."""
    operation: str  # crop, scale, pad, rotate, etc.
    parameters: Dict[str, Any] = Field(default_factory=dict)
    order: int = 0  # Execution order


class ColorGrade(BaseModel):
    """Color grading parameters."""
    brightness: float = 0.0  # -1 to 1
    contrast: float = 0.0  # -1 to 1
    saturation: float = 0.0  # -1 to 1
    hue_shift: float = 0.0  # degrees
    gamma: float = 1.0
    exposure: float = 0.0
    temperature: float = 0.0
    tint: float = 0.0


class AudioTrack(BaseModel):
    """Audio track information."""
    path: str
    track_type: str = "background"  # background, effect, voiceover
    volume: float = 1.0
    start_time: float = 0.0
    duration: float = 0.0
    fade_in: float = 0.0
    fade_out: float = 0.0


class Subtitle(BaseModel):
    """Subtitle/caption entry."""
    start_time: float
    end_time: float
    text: str
    duration: float = Field(default=0)
    position: str = "bottom"  # top, bottom, center
    font_size: int = 24
    font_color: str = "white"
    background_color: str = "black"
    outline: bool = True

    def __init__(self, **data):
        if 'duration' not in data:
            data['duration'] = data.get('end_time', 0) - data.get('start_time', 0)
        super().__init__(**data)


class EditingPlan(BaseModel):
    """Complete editing plan for a video."""
    source_video: str
    video_path: str = ""  # Kept for backward compatibility
    target_aspect_ratio: tuple = (9, 16)  # Default for Instagram Reels
    target_duration: float = 30.0  # seconds
    target_fps: Optional[float] = None
    target_resolution: Optional[tuple] = None  # (width, height)
    style: EditStyle = EditStyle.DEFAULT

    # Operations
    operations: List[EditOperation] = Field(default_factory=list)

    # Scene/cut information
    clips: List[Clip] = Field(default_factory=list)

    # Color grading
    color_grade: Optional[ColorGrade] = None

    # Audio
    background_music: Optional[AudioTrack] = None
    sound_effects: List[AudioTrack] = Field(default_factory=list)
    subtitles: List[Subtitle] = Field(default_factory=list)

    # Branding
    intro: Optional[str] = None  # Path to intro clip
    outro: Optional[str] = None  # Path to outro clip
    watermark: Optional[str] = None  # Path to watermark

    plan_metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.now)

    def __init__(self, **data):
        # Handle backward compatibility: video_path -> source_video
        if 'source_video' not in data and 'video_path' in data:
            data['source_video'] = data['video_path']
        super().__init__(**data)


class RenderConfig(BaseModel):
    """Configuration for video rendering."""
    output_path: str
    overwrite: bool = False
    crf: int = 23  # Constant Rate Factor (quality: 18-28, lower = better)
    preset: str = "medium"  # ultrafast, superfast, veryfast, fast, medium, slow, slower, placebo
    codec: str = "libx264"
    audio_codec: str = "aac"
    bitrate: Optional[str] = None
    max_bitrate: Optional[str] = None
    bufsize: Optional[str] = None
    profile: str = "high"
    level: str = "4.2"
    pix_fmt: str = "yuv420p"

    # GPU acceleration
    use_gpu: bool = False
    hardware_acceleration: str = "auto"  # auto, cuda, qsv, vpy

    # Container
    format: str = "mp4"

    # Resolution and FPS
    width: Optional[int] = None
    height: Optional[int] = None
    fps: Optional[int] = None

    # Audio bitrate
    audio_bitrate: Optional[str] = None

    # Duration limits
    max_duration: Optional[float] = None

    # Metadata
    title: Optional[str] = None
    artist: Optional[str] = None
    description: Optional[str] = None
    metadata: Optional[Dict[str, str]] = None

    render_at: datetime = Field(default_factory=datetime.now)


class EditResult(BaseModel):
    """Result of an editing operation."""
    success: bool
    output_path: Optional[str] = None
    error_message: Optional[str] = None
    duration_seconds: float = 0.0
    file_size_bytes: int = 0
    frame_count: int = 0

    # Operation details
    operations_applied: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)

    # Validation result
    validation: Optional[OutputValidation] = None

    completed_at: datetime = Field(default_factory=datetime.now)
    processing_time: float = 0.0


class OutputValidation(BaseModel):
    """Validation results for output video."""
    valid: bool
    output_path: str

    # Format validation
    correct_aspect_ratio: bool = False
    correct_duration: bool = False
    correct_resolution: bool = False
    is_playable: bool = False
    has_audio: bool = False

    # Quality metrics
    width: int = 0
    height: int = 0
    fps: float = 0.0
    duration: float = 0.0
    file_size_bytes: int = 0
    expected_duration: float = 0.0
    actual_duration: float = 0.0

    # Issues found
    errors: List[str] = Field(default_factory=list)
    issues: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)

    validated_at: datetime = Field(default_factory=datetime.now)


class AccountEditConfig(BaseModel):
    """Account-specific editing configuration."""
    handle: str
    preferred_style: EditStyle = EditStyle.DEFAULT
    default_duration: float = 30.0
    default_aspect_ratio: tuple = (9, 16)
    default_fps: float = 30.0
    preferred_audio_profile: str = "energetic"  # energetic, calm, cinematic
    color_preferences: Dict[str, Any] = Field(default_factory=dict)
    branding: Dict[str, Any] = Field(default_factory=dict)
    watermark_enabled: bool = False
    watermark_path: Optional[str] = None

    updated_at: datetime = Field(default_factory=datetime.now)