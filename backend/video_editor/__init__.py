# Instagram AI - Video Editor Module Package
"""Autonomous video editing engine for Instagram Reels."""

from .models import (
    VideoAnalysis,
    Scene,
    Clip,
    EditingPlan,
    EditStyle,
    EditResult,
    EditOperation,
    OperationType,
    ColorGrade,
    AudioTrack,
    Subtitle,
    RenderConfig,
    OutputValidation,
)
from .analyzer import VideoAnalyzer
from .scene_detector import SceneDetector
from .clip_selector import ClipSelector
from .transformer import Transformer
from .effects import EffectsApplier
from .color_grader import ColorGrader
from .subtitles import SubtitleGenerator
from .audio_processor import AudioProcessor
from .renderer import VideoRenderer
from .pipeline import EditingPipeline
from .editor import VideoEditor
from .adapter import VideoEditorAdapter, get_adapter, set_adapter

# Register the adapter with source_manager on module import
try:
    from backend.source_manager.editor_interface import set_editor_interface
    # Set the global editor interface so source_manager can use it
    set_editor_interface(get_adapter())
except ImportError:
    # source_manager not available, skip registration
    pass

__all__ = [
    # Models
    "VideoAnalysis",
    "Scene",
    "Clip",
    "EditingPlan",
    "EditStyle",
    "EditResult",
    "EditOperation",
    "OperationType",
    "ColorGrade",
    "AudioTrack",
    "Subtitle",
    "RenderConfig",
    "OutputValidation",
    # Processors
    "VideoAnalyzer",
    "SceneDetector",
    "ClipSelector",
    "Transformer",
    "EffectsApplier",
    "ColorGrader",
    "SubtitleGenerator",
    "AudioProcessor",
    "VideoRenderer",
    # Pipeline
    "EditingPipeline",
    "VideoEditor",
    # Adapter
    "VideoEditorAdapter",
    "get_adapter",
    "set_adapter",
]