"""Unified video editor interface.

This module provides the main VideoEditor class that combines all
video editing components into a single easy-to-use API for creating
Instagram Reels.
"""

import os
import logging
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple, Union
from dataclasses import dataclass, field
from datetime import datetime

from .models import (
    VideoAnalysis, Scene, Clip, EditOperation, ColorGrade,
    AudioTrack, Subtitle, EditingPlan, RenderConfig as PydanticRenderConfig, EditResult,
    OutputValidation, AccountEditConfig, EditStyle, OperationType,
    TransformOp
)
from .config import (
    FFmpegConfig, SceneDetectionConfig, ClipSelectionConfig,
    ColorGradingConfig, AudioConfig, SubtitleConfig,
    RenderConfig as DataclassRenderConfig, VideoEditorConfig
)
from .analyzer import VideoAnalyzer
from .scene_detector import SceneDetector
from .clip_selector import ClipSelector
from .transformer import Transformer
from .effects import EffectsApplier, TransitionType, EffectType
from .color_grader import ColorGrader
from .subtitles import SubtitleGenerator
from .audio_processor import AudioProcessor
from .renderer import VideoRenderer, RenderPreset
from .pipeline import EditingPipeline, PipelineConfig, PipelineContext, BatchPipeline


logger = logging.getLogger(__name__)


@dataclass
class EditorConfig:
    """Configuration for the VideoEditor."""
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    temp_dir: str = "media/tmp"
    output_dir: str = "media/output"
    default_preset: RenderPreset = RenderPreset.INSTAGRAM_REEL
    enable_gpu: bool = False
    log_level: int = logging.INFO


class VideoEditor:
    """Unified video editor for creating Instagram Reels.

    This class provides a high-level API that combines all video editing
    components into a single interface for creating professional-quality
    Instagram Reels with rights-respecting workflows.

    Example:
        editor = VideoEditor()
        result = editor.create_reel(
            video_path="input.mp4",
            style="cinematic",
            background_music="music.mp3",
            output_path="reel.mp4"
        )
    """

    def __init__(self, config: Optional[EditorConfig] = None):
        """Initialize the video editor.

        Args:
            config: Editor configuration.
        """
        self.config = config or EditorConfig()

        # Create directories
        Path(self.config.temp_dir).mkdir(parents=True, exist_ok=True)
        Path(self.config.output_dir).mkdir(parents=True, exist_ok=True)

        # Initialize components
        self._init_components()

        # Set up logging
        self._setup_logging()

        logger.info("VideoEditor initialized")

    def _init_components(self):
        """Initialize all video editing components."""
        # Analysis components
        self.analyzer = VideoAnalyzer(
            ffmpeg_path=self.config.ffmpeg_path,
            ffprobe_path=self.config.ffprobe_path
        )

        self.scene_detector = SceneDetector(
            ffmpeg_path=self.config.ffmpeg_path,
            ffprobe_path=self.config.ffprobe_path
        )

        self.clip_selector = ClipSelector()

        # Transformation components
        self.transformer = Transformer(
            ffmpeg_path=self.config.ffmpeg_path,
            ffprobe_path=self.config.ffprobe_path
        )

        # Effects components
        self.effects = EffectsApplier(
            ffmpeg_path=self.config.ffmpeg_path
        )

        self.color_grader = ColorGrader(
            ffmpeg_path=self.config.ffmpeg_path
        )

        # Audio components
        self.audio_processor = AudioProcessor(
            ffmpeg_path=self.config.ffmpeg_path
        )

        # Subtitle components
        self.subtitle_generator = SubtitleGenerator(
            ffmpeg_path=self.config.ffmpeg_path
        )

        # Rendering components
        self.renderer = VideoRenderer(
            ffmpeg_path=self.config.ffmpeg_path
        )

        # Pipeline
        self.pipeline = EditingPipeline(
            ffmpeg_path=self.config.ffmpeg_path,
            ffprobe_path=self.config.ffprobe_path
        )
        self.batch_pipeline = BatchPipeline(
            ffmpeg_path=self.config.ffmpeg_path,
            ffprobe_path=self.config.ffprobe_path
        )

    def _setup_logging(self):
        """Set up logging for the editor."""
        logging.basicConfig(
            level=self.config.log_level,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )

    # ========================================================================
    # High-level API methods
    # ========================================================================

    def create_reel(
        self,
        video_path: str,
        style: Union[str, EditStyle] = EditStyle.DEFAULT,
        target_duration: float = 30.0,
        target_resolution: Tuple[int, int] = (1080, 1920),
        target_fps: float = 30.0,
        background_music: Optional[str] = None,
        music_volume: float = 0.3,
        add_captions: bool = False,
        caption_language: str = "en",
        intro_path: Optional[str] = None,
        outro_path: Optional[str] = None,
        watermark_path: Optional[str] = None,
        color_grade: Optional[ColorGrade] = None,
        output_path: Optional[str] = None,
        preset: Optional[RenderPreset] = None,
        title_text: Optional[str] = None,
    ) -> EditResult:
        """Create an Instagram Reel from a source video.

        This is the main high-level method that handles the complete
        editing pipeline from source to final output.

        Args:
            video_path: Path to source video.
            style: Editing style preset.
            target_duration: Target duration in seconds.
            target_resolution: Target resolution (width, height).
            target_fps: Target frame rate.
            background_music: Path to background music file.
            music_volume: Background music volume (0.0-1.0).
            add_captions: Whether to add auto-generated captions.
            caption_language: Language for auto-captions.
            intro_path: Path to intro clip.
            outro_path: Path to outro clip.
            watermark_path: Path to watermark image.
            color_grade: Custom color grading.
            output_path: Output path (auto-generated if None).
            preset: Render preset to use.

        Returns:
            EditResult with success status and output path.
        """
        start_time = datetime.now()

        # Convert style string to enum if needed
        if isinstance(style, str):
            try:
                style = EditStyle(style.lower())
            except ValueError:
                style = EditStyle.DEFAULT

        # Generate output path if not provided
        if output_path is None:
            timestamp = int(start_time.timestamp() * 1000)
            output_path = str(Path(self.config.output_dir) / f"reel_{timestamp}.mp4")

        # Use provided preset or default
        render_preset = preset or self.config.default_preset

        # Build editing plan
        plan = self._build_editing_plan(
            video_path=video_path,
            style=style,
            target_duration=target_duration,
            target_resolution=target_resolution,
            target_fps=target_fps,
            background_music=background_music,
            music_volume=music_volume,
            add_captions=add_captions,
            caption_language=caption_language,
            intro_path=intro_path,
            outro_path=outro_path,
            watermark_path=watermark_path,
            color_grade=color_grade,
            title_text=title_text,
        )

        # Execute editing pipeline
        try:
            result = self.pipeline.execute(plan, output_path)

            # Validate output
            render_config = PydanticRenderConfig(
                output_path=output_path,
                width=target_resolution[0],
                height=target_resolution[1],
                max_duration=target_duration,
            )
            validation = self.renderer.validate_output(
                result.output_path,
                render_config,
            )

            if not validation.valid:
                result.warnings.extend(validation.warnings)
                result.warnings.extend(validation.issues)

            result.processing_time = (datetime.now() - start_time).total_seconds()
            result.operations_applied = [op.type.value for op in plan.operations]

            logger.info(f"Reel created successfully: {result.output_path}")
            return result

        except Exception as e:
            logger.error(f"Reel creation failed: {e}")
            return EditResult(
                success=False,
                error_message=str(e),
                processing_time=(datetime.now() - start_time).total_seconds(),
            )

    def _build_editing_plan(
        self,
        video_path: str,
        style: EditStyle,
        target_duration: float,
        target_resolution: Tuple[int, int],
        target_fps: float,
        background_music: Optional[str],
        music_volume: float,
        add_captions: bool,
        caption_language: str,
        intro_path: Optional[str],
        outro_path: Optional[str],
        watermark_path: Optional[str],
        color_grade: Optional[ColorGrade],
        title_text: Optional[str] = None,
    ) -> EditingPlan:
        """Build an editing plan from parameters."""
        # Analyze video
        analysis = self.analyzer.analyze(video_path)

        # Detect scenes
        scenes = self.scene_detector.detect_scenes(video_path)

        # Select clips
        clips = self.clip_selector.select_clips(
            scenes=scenes,
            target_style=style,
            preferred_duration=target_duration,
        )

        # Build operations
        operations = []

        # Add transform operation for aspect ratio
        operations.append(EditOperation(
            type=OperationType.RESIZE,
            timestamp=0.0,
            duration=target_duration,
            parameters={
                "target_resolution": target_resolution,
                "target_fps": target_fps,
                "preserve_content": True,
            },
        ))

        # Add color grade
        if color_grade:
            operations.append(EditOperation(
                type=OperationType.COLOR_GRADE,
                timestamp=0.0,
                duration=target_duration,
                parameters=color_grade.model_dump(),
            ))
        else:
            # Apply style-based color grade
            style_grade = self.color_grader.create_grade_from_style(style)
            operations.append(EditOperation(
                type=OperationType.COLOR_GRADE,
                timestamp=0.0,
                duration=target_duration,
                parameters=style_grade.model_dump(),
            ))

        # Add intro/outro
        if intro_path:
            operations.append(EditOperation(
                type=OperationType.TRIM,
                timestamp=0.0,
                duration=3.0,  # Default intro duration
                parameters={"source_path": intro_path, "position": "start"},
            ))

        if outro_path:
            operations.append(EditOperation(
                type=OperationType.TRIM,
                timestamp=target_duration - 3.0,
                duration=3.0,
                parameters={"source_path": outro_path, "position": "end"},
            ))

        # Add watermark
        if watermark_path:
            operations.append(EditOperation(
                type=OperationType.POSITION,
                timestamp=0.0,
                duration=target_duration,
                parameters={"watermark_path": watermark_path, "position": "bottom-right"},
            ))

        # Build audio tracks
        audio_tracks = []
        if background_music:
            audio_tracks.append(AudioTrack(
                path=background_music,
                track_type="background",
                volume=music_volume,
                start_time=0.0,
                duration=target_duration,
                fade_in=1.0,
                fade_out=1.0,
            ))

        # Build subtitles
        subtitles = []
        if add_captions:
            # Generate auto captions
            srt_path = self.subtitle_generator.auto_caption(
                video_path,
                language=caption_language,
            )
            if srt_path:
                subtitles.append(Subtitle(
                    start_time=0.0,
                    end_time=target_duration,
                    text="Auto-generated captions",
                    duration=target_duration,
                    position="bottom",
                ))

        return EditingPlan(
            video_path=video_path,
            target_aspect_ratio=(
                target_resolution[0],
                target_resolution[1]
            ),
            target_duration=target_duration,
            target_fps=target_fps,
            style=style,
            operations=operations,
            clips=clips,
            color_grade=color_grade,
            background_music=audio_tracks[0] if audio_tracks else None,
            sound_effects=[],
            subtitles=subtitles,
            intro=intro_path,
            outro=outro_path,
            watermark=watermark_path,
            plan_metadata={"title": title_text} if title_text else {},
        )

    def quick_edit(
        self,
        video_path: str,
        output_path: Optional[str] = None,
    ) -> EditResult:
        """Quick edit with default settings for Instagram Reels.

        Args:
            video_path: Path to source video.
            output_path: Output path (auto-generated if None).

        Returns:
            EditResult with success status and output path.
        """
        return self.create_reel(
            video_path=video_path,
            output_path=output_path,
        )

    def edit_with_plan(self, plan: EditingPlan, output_path: str) -> EditResult:
        """Execute a custom editing plan.

        Args:
            plan: Complete editing plan.
            output_path: Output path.

        Returns:
            EditResult with success status and output path.
        """
        start_time = datetime.now()

        try:
            result = self.pipeline.execute(plan, output_path)
            result.processing_time = (datetime.now() - start_time).total_seconds()
            result.operations_applied = [op.type.value for op in plan.operations]
            return result
        except Exception as e:
            logger.error(f"Custom plan execution failed: {e}")
            return EditResult(
                success=False,
                error_message=str(e),
                processing_time=(datetime.now() - start_time).total_seconds(),
            )

    # ========================================================================
    # Component access methods (for advanced usage)
    # ========================================================================

    def analyze(self, video_path: str) -> VideoAnalysis:
        """Analyze a video file.

        Args:
            video_path: Path to video file.

        Returns:
            VideoAnalysis with video metadata.
        """
        return self.analyzer.analyze(video_path)

    def detect_scenes(
        self,
        video_path: str,
        threshold: float = 0.3,
        min_scene_duration: float = 0.5,
    ) -> List[Scene]:
        """Detect scenes in a video.

        Args:
            video_path: Path to video file.
            threshold: Scene detection threshold (0-1).
            min_scene_duration: Minimum scene duration in seconds.

        Returns:
            List of detected scenes.
        """
        return self.scene_detector.detect_scenes(
            video_path,
            threshold=threshold,
            min_duration=min_scene_duration,
        )

    def select_best_clips(
        self,
        video_path: str,
        target_duration: float,
        max_clips: int = 10,
    ) -> List[Clip]:
        """Select the best clips from a video.

        Args:
            video_path: Path to video file.
            target_duration: Target total duration.
            max_clips: Maximum number of clips to select.

        Returns:
            List of selected clips.
        """
        analysis = self.analyzer.analyze(video_path)
        scenes = self.scene_detector.detect_scenes(video_path)

        clips = self.clip_selector.select_clips(
            scenes=scenes,
            target_style=EditStyle.DEFAULT,
            preferred_duration=target_duration,
        )

        return clips[:max_clips]

    def transform_video(
        self,
        video_path: str,
        target_resolution: Tuple[int, int] = (1080, 1920),
        target_fps: Optional[float] = None,
        preserve_content: bool = True,
        output_path: Optional[str] = None,
    ) -> str:
        """Transform video to target specifications.

        Args:
            video_path: Input video path.
            target_resolution: Target (width, height).
            target_fps: Target frame rate.
            preserve_content: Whether to preserve visual content.
            output_path: Output path.

        Returns:
            Path to transformed video.
        """
        return self.transformer.transform(
            video_path=video_path,
            target_resolution=target_resolution,
            target_fps=target_fps,
            preserve_content=preserve_content,
            output_path=output_path,
        )

    def apply_color_grade(
        self,
        video_path: str,
        color_grade: ColorGrade,
        output_path: Optional[str] = None,
    ) -> str:
        """Apply color grading to video.

        Args:
            video_path: Input video path.
            color_grade: Color grading parameters.
            output_path: Output path.

        Returns:
            Path to color graded video.
        """
        return self.color_grader.grade(video_path, color_grade, output_path)

    def apply_style(
        self,
        video_path: str,
        style: Union[str, EditStyle],
        intensity: float = 1.0,
        output_path: Optional[str] = None,
    ) -> str:
        """Apply a preset style to video.

        Args:
            video_path: Input video path.
            style: Style to apply.
            intensity: Style intensity (0.0-1.0).
            output_path: Output path.

        Returns:
            Path to styled video.
        """
        if isinstance(style, str):
            try:
                style = EditStyle(style.lower())
            except ValueError:
                style = EditStyle.DEFAULT

        return self.color_grader.apply_style(video_path, style, intensity, output_path)

    def apply_lut(
        self,
        video_path: str,
        lut_path: str,
        intensity: float = 1.0,
        output_path: Optional[str] = None,
    ) -> str:
        """Apply a LUT to video.

        Args:
            video_path: Input video path.
            lut_path: Path to LUT file.
            intensity: LUT intensity (0.0-1.0).
            output_path: Output path.

        Returns:
            Path to LUT-applied video.
        """
        return self.color_grader.apply_lut(
            video_path, lut_path, intensity, output_path
        )

    def add_background_music(
        self,
        video_path: str,
        music_path: str,
        music_volume: float = 0.3,
        duck_original: bool = True,
        output_path: Optional[str] = None,
    ) -> str:
        """Add background music to video.

        Args:
            video_path: Input video path.
            music_path: Music file path.
            music_volume: Music volume (0.0-1.0).
            duck_original: Whether to duck original audio.
            output_path: Output path.

        Returns:
            Path to video with background music.
        """
        return self.audio_processor.add_background_music(
            video_path, music_path, music_volume, duck_original, output_path
        )

    def normalize_audio(
        self,
        video_path: str,
        target_peak_db: float = -3.0,
        output_path: Optional[str] = None,
    ) -> str:
        """Normalize audio levels.

        Args:
            video_path: Input video path.
            target_peak_db: Target peak level in dB.
            output_path: Output path.

        Returns:
            Path to normalized video.
        """
        return self.audio_processor.normalize_audio(
            video_path, target_peak_db, output_path
        )

    def add_subtitles(
        self,
        video_path: str,
        subtitle_path: str,
        style_override: Optional[Dict[str, Any]] = None,
        output_path: Optional[str] = None,
    ) -> str:
        """Burn subtitles into video.

        Args:
            video_path: Input video path.
            subtitle_path: Subtitle file path (SRT, VTT, ASS).
            style_override: Optional style overrides.
            output_path: Output path.

        Returns:
            Path to video with burned-in subtitles.
        """
        return self.subtitle_generator.burn_subtitles(
            video_path, subtitle_path, output_path, style_override
        )

    def auto_caption(
        self,
        video_path: str,
        language: str = "en",
        output_path: Optional[str] = None,
    ) -> Optional[str]:
        """Generate captions using automatic speech recognition.

        Args:
            video_path: Input video path.
            language: Language code.
            output_path: Output subtitle file path.

        Returns:
            Path to generated subtitle file, or None if ASR not available.
        """
        return self.subtitle_generator.auto_caption(
            video_path, language, output_path
        )

    def apply_transition(
        self,
        video1_path: str,
        video2_path: str,
        transition_type: Union[str, TransitionType] = TransitionType.CROSSFADE,
        duration: float = 1.0,
        output_path: Optional[str] = None,
    ) -> str:
        """Apply transition between two videos.

        Args:
            video1_path: First video path.
            video2_path: Second video path.
            transition_type: Type of transition.
            duration: Transition duration in seconds.
            output_path: Output path.

        Returns:
            Path to video with transition.
        """
        if isinstance(transition_type, str):
            try:
                transition_type = TransitionType(transition_type.lower())
            except ValueError:
                transition_type = TransitionType.CROSSFADE

        return self.effects.apply_transition(
            video1_path, video2_path, transition_type, duration, output_path
        )

    def apply_effect(
        self,
        video_path: str,
        effect_type: Union[str, EffectType] = EffectType.VIGNETTE,
        intensity: float = 0.5,
        output_path: Optional[str] = None,
    ) -> str:
        """Apply a visual effect to video.

        Args:
            video_path: Input video path.
            effect_type: Type of effect.
            intensity: Effect intensity (0.0-1.0).
            output_path: Output path.

        Returns:
            Path to video with effect.
        """
        if isinstance(effect_type, str):
            try:
                effect_type = EffectType(effect_type.lower())
            except ValueError:
                effect_type = EffectType.VIGNETTE

        return self.effects.apply_effect(
            video_path, effect_type, intensity, output_path
        )

    def change_speed(
        self,
        video_path: str,
        speed: float,
        output_path: Optional[str] = None,
    ) -> str:
        """Change video playback speed.

        Args:
            video_path: Input video path.
            speed: Speed multiplier (0.5 = 2x slower, 2.0 = 2x faster).
            output_path: Output path.

        Returns:
            Path to speed-changed video.
        """
        return self.effects.apply_speed_change(video_path, speed, output_path)

    def apply_ken_burns(
        self,
        video_path: str,
        start_zoom: float = 1.0,
        end_zoom: float = 1.3,
        duration: Optional[float] = None,
        output_path: Optional[str] = None,
    ) -> str:
        """Apply Ken Burns effect (slow zoom and pan).

        Args:
            video_path: Input video path.
            start_zoom: Initial zoom level.
            end_zoom: Final zoom level.
            duration: Effect duration (defaults to video duration).
            output_path: Output path.

        Returns:
            Path to video with Ken Burns effect.
        """
        return self.effects.apply_ken_burns(
            video_path, start_zoom, end_zoom, duration, output_path
        )

    def add_overlay(
        self,
        video_path: str,
        overlay_path: str,
        position: str = "top-right",
        opacity: float = 1.0,
        start_time: float = 0.0,
        duration: Optional[float] = None,
        output_path: Optional[str] = None,
    ) -> str:
        """Add image/video overlay to video.

        Args:
            video_path: Base video path.
            overlay_path: Overlay image/video path.
            position: Position (top-left, top-right, bottom-left, bottom-right, center).
            opacity: Overlay opacity (0.0-1.0).
            start_time: Start time in seconds.
            duration: Overlay duration.
            output_path: Output path.

        Returns:
            Path to video with overlay.
        """
        return self.effects.apply_overlay(
            video_path, overlay_path, position, opacity,
            start_time, duration, output_path
        )

    def render(
        self,
        video_path: str,
        output_path: str,
        preset: Optional[RenderPreset] = None,
        **kwargs,
    ) -> EditResult:
        """Render video with specified preset.

        Args:
            video_path: Input video path.
            output_path: Output path.
            preset: Render preset.
            **kwargs: Additional render parameters.

        Returns:
            EditResult with success status and output path.
        """
        render_preset = preset or self.config.default_preset
        return self.renderer.render_with_preset(
            video_path, render_preset, output_path, **kwargs
        )

    def validate_output(
        self,
        output_path: str,
        target_resolution: Tuple[int, int] = (1080, 1920),
        target_duration: float = 30.0,
    ) -> OutputValidation:
        """Validate output video meets requirements.

        Args:
            output_path: Path to output video.
            target_resolution: Expected resolution.
            target_duration: Expected duration.

        Returns:
            OutputValidation with validation results.
        """
        render_config = PydanticRenderConfig(
            output_path=output_path,
            width=target_resolution[0],
            height=target_resolution[1],
            max_duration=target_duration,
        )
        return self.renderer.validate_output(output_path, render_config)

    def generate_thumbnail(
        self,
        video_path: str,
        timestamp: float = 1.0,
        output_path: Optional[str] = None,
    ) -> str:
        """Generate thumbnail from video.

        Args:
            video_path: Input video path.
            timestamp: Timestamp to extract thumbnail.
            output_path: Output path.

        Returns:
            Path to thumbnail image.
        """
        return self.renderer.generate_thumbnail(
            video_path, output_path, timestamp
        )

    def generate_thumbnail_sequence(
        self,
        video_path: str,
        count: int = 5,
        output_dir: Optional[str] = None,
    ) -> List[str]:
        """Generate multiple thumbnails from video.

        Args:
            video_path: Input video path.
            count: Number of thumbnails to generate.
            output_dir: Output directory.

        Returns:
            List of thumbnail paths.
        """
        return self.renderer.generate_thumbnail_sequence(
            video_path, count, output_dir
        )

    def extract_frame(
        self,
        video_path: str,
        timestamp: float,
        output_path: Optional[str] = None,
    ) -> str:
        """Extract a single frame from video.

        Args:
            video_path: Input video path.
            timestamp: Timestamp in seconds.
            output_path: Output path.

        Returns:
            Path to extracted frame.
        """
        return self.renderer.extract_frame(video_path, timestamp, output_path)

    def create_gif(
        self,
        video_path: str,
        start_time: float = 0.0,
        duration: float = 5.0,
        fps: int = 10,
        output_path: Optional[str] = None,
    ) -> str:
        """Create GIF from video segment.

        Args:
            video_path: Input video path.
            start_time: Start time in seconds.
            duration: Duration in seconds.
            fps: GIF frame rate.
            output_path: Output path.

        Returns:
            Path to GIF file.
        """
        return self.renderer.create_gif(
            video_path, start_time, duration, fps, output_path
        )

    def render_multi_format(
        self,
        video_path: str,
        output_dir: str,
        presets: Optional[List[RenderPreset]] = None,
    ) -> Dict[RenderPreset, str]:
        """Render video in multiple formats.

        Args:
            video_path: Input video path.
            output_dir: Output directory.
            presets: List of presets (uses all if None).

        Returns:
            Dict mapping preset to output path.
        """
        return self.renderer.render_multi_format(
            video_path, output_dir, presets
        )

    # ========================================================================
    # Batch processing
    # ========================================================================

    def process_batch(
        self,
        video_paths: List[str],
        style: Union[str, EditStyle] = EditStyle.DEFAULT,
        target_duration: float = 30.0,
        output_dir: Optional[str] = None,
        **kwargs,
    ) -> List[EditResult]:
        """Process multiple videos in batch.

        Args:
            video_paths: List of video paths.
            style: Editing style.
            target_duration: Target duration.
            output_dir: Output directory.
            **kwargs: Additional parameters passed to create_reel.

        Returns:
            List of EditResults.
        """
        if output_dir is None:
            output_dir = self.config.output_dir

        Path(output_dir).mkdir(parents=True, exist_ok=True)

        results = []
        for i, video_path in enumerate(video_paths):
            output_path = str(Path(output_dir) / f"batch_{i}_{Path(video_path).stem}.mp4")

            try:
                result = self.create_reel(
                    video_path=video_path,
                    style=style,
                    target_duration=target_duration,
                    output_path=output_path,
                    **kwargs,
                )
                results.append(result)
            except Exception as e:
                logger.error(f"Batch processing failed for {video_path}: {e}")
                results.append(EditResult(
                    success=False,
                    error_message=str(e),
                ))

        return results

    # ========================================================================
    # Utility methods
    # ========================================================================

    def get_video_info(self, video_path: str) -> Dict[str, Any]:
        """Get comprehensive video information.

        Args:
            video_path: Path to video file.

        Returns:
            Dict with video information.
        """
        analysis = self.analyzer.analyze(video_path)
        return {
            "path": video_path,
            "duration": analysis.duration_seconds,
            "width": analysis.width,
            "height": analysis.height,
            "fps": analysis.fps,
            "codec": analysis.codec,
            "bitrate": analysis.bitrate,
            "frame_count": analysis.frame_count,
            "has_audio": analysis.has_audio,
            "audio_channels": analysis.audio_channels,
            "audio_sample_rate": analysis.audio_sample_rate,
            "file_size_bytes": analysis.file_size_bytes,
            "rotation": analysis.rotation,
            "color_space": analysis.color_space,
        }

    def estimate_output_size(
        self,
        video_path: str,
        target_resolution: Tuple[int, int] = (1080, 1920),
        target_duration: float = 30.0,
        crf: int = 23,
    ) -> int:
        """Estimate output file size.

        Args:
            video_path: Input video path.
            target_resolution: Target resolution.
            target_duration: Target duration.
            crf: Constant Rate Factor.

        Returns:
            Estimated file size in bytes.
        """
        analysis = self.analyzer.analyze(video_path)

        # Rough estimation based on resolution, duration, and CRF
        pixel_count = target_resolution[0] * target_resolution[1]
        base_bitrate = (pixel_count * target_duration * 0.1) / 1000  # kbps

        # Adjust for CRF (lower CRF = higher quality = larger file)
        crf_factor = max(0.5, (51 - crf) / 25)

        estimated_kbps = base_bitrate * crf_factor
        estimated_bytes = int(estimated_kbps * 1000 * target_duration / 8)

        return estimated_bytes

    def cleanup_temp_files(self, max_age_hours: int = 24):
        """Clean up temporary files older than specified age.

        Args:
            max_age_hours: Maximum age of temp files in hours.
        """
        import time
        temp_dir = Path(self.config.temp_dir)

        if not temp_dir.exists():
            return

        current_time = time.time()
        max_age_seconds = max_age_hours * 3600

        cleaned = 0
        for file_path in temp_dir.rglob("*"):
            if file_path.is_file():
                file_age = current_time - file_path.stat().st_mtime
                if file_age > max_age_seconds:
                    try:
                        file_path.unlink()
                        cleaned += 1
                    except Exception as e:
                        logger.warning(f"Failed to delete {file_path}: {e}")

        logger.info(f"Cleaned up {cleaned} temporary files")

    def get_supported_presets(self) -> List[str]:
        """Get list of supported render presets."""
        return [preset.value for preset in RenderPreset]

    def get_supported_styles(self) -> List[str]:
        """Get list of supported edit styles."""
        return [style.value for style in EditStyle]

    def get_supported_transitions(self) -> List[str]:
        """Get list of supported transition types."""
        return [t.value for t in TransitionType]

    def get_supported_effects(self) -> List[str]:
        """Get list of supported effect types."""
        return [e.value for e in EffectType]


# Convenience function for quick usage
def create_reel(
    video_path: str,
    output_path: Optional[str] = None,
    **kwargs,
) -> EditResult:
    """Convenience function to create a reel with default settings.

    Args:
        video_path: Path to source video.
        output_path: Output path (auto-generated if None).
        **kwargs: Additional parameters for create_reel.

    Returns:
        EditResult with success status and output path.
    """
    editor = VideoEditor()
    return editor.create_reel(video_path, output_path, **kwargs)


# Export main classes
__all__ = [
    "VideoEditor",
    "EditorConfig",
    "create_reel",
    "RenderPreset",
    "EditStyle",
    "TransitionType",
    "EffectType",
]