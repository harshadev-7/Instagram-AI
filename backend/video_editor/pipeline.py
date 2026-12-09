"""Editing pipeline module for orchestrating the full video editing workflow.

This module provides the main pipeline that coordinates all editing stages:
- Scene detection
- Clip selection
- Transformation
- Effects application
- Color grading
- Subtitle burning
- Audio processing
- Final rendering
"""

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple, Callable
from dataclasses import dataclass, field
from enum import Enum
import time

from .models import (
    VideoAnalysis, Scene, Clip, EditingPlan, EditOperation,
    ColorGrade, AudioTrack, Subtitle, RenderConfig as PydanticRenderConfig, EditResult,
    OutputValidation, OperationType, EditStyle
)
from .config import VideoEditorConfig
from .analyzer import VideoAnalyzer
from .scene_detector import SceneDetector
from .clip_selector import ClipSelector
from .transformer import Transformer
from .effects import EffectsApplier, TransitionType, EffectType
from .color_grader import ColorGrader
from .subtitles import SubtitleGenerator
from .audio_processor import AudioProcessor
from .renderer import VideoRenderer, RenderPreset
from backend.common import get_paths


class PipelineStage(str, Enum):
    """Stages in the editing pipeline."""
    ANALYZE = "analyze"
    DETECT_SCENES = "detect_scenes"
    SELECT_CLIPS = "select_clips"
    TRANSFORM = "transform"
    APPLY_EFFECTS = "apply_effects"
    COLOR_GRADE = "color_grade"
    ADD_SUBTITLES = "add_subtitles"
    PROCESS_AUDIO = "process_audio"
    RENDER = "render"
    VALIDATE = "validate"


@dataclass
class PipelineContext:
    """Context passed through pipeline stages."""
    input_path: str
    output_path: Optional[str] = None
    analysis: Optional[VideoAnalysis] = None
    scenes: List[Scene] = field(default_factory=list)
    clips: List[Clip] = field(default_factory=list)
    editing_plan: Optional[EditingPlan] = None
    current_video: Optional[str] = None
    intermediate_files: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class PipelineConfig:
    """Configuration for the editing pipeline."""
    # Stage enable/disable
    enable_scene_detection: bool = True
    enable_clip_selection: bool = True
    enable_transform: bool = True
    enable_effects: bool = True
    enable_color_grade: bool = True
    enable_subtitles: bool = True
    enable_audio_processing: bool = True
    enable_validation: bool = True

    # Scene detection
    scene_threshold: float = 0.3
    min_scene_duration: float = 1.0

    # Clip selection
    max_clips: int = 10
    target_duration: float = 30.0
    prefer_high_energy: bool = True

    # Transform
    target_resolution: Tuple[int, int] = (1080, 1920)
    target_fps: int = 30

    # Effects
    transition_type: Optional[TransitionType] = TransitionType.CROSSFADE
    transition_duration: float = 0.5
    effect_intensity: float = 0.3

    # Color grading
    color_style: Optional[EditStyle] = None
    color_intensity: float = 1.0

    # Subtitles
    auto_caption: bool = False
    caption_language: str = "en"
    subtitle_style: Optional[Dict[str, Any]] = None

    # Audio
    background_music: Optional[str] = None
    music_volume: float = 0.3
    normalize_audio: bool = True
    target_peak_db: float = -3.0

    # Rendering
    render_preset: RenderPreset = RenderPreset.INSTAGRAM_REEL
    render_config: Optional[PydanticRenderConfig] = None

    # Cleanup
    cleanup_intermediates: bool = True


class EditingPipeline:
    """Main editing pipeline orchestrator.

    Coordinates all editing stages to produce final output.
    """

    def __init__(self,
                 ffmpeg_path: str = "ffmpeg",
                 ffprobe_path: str = "ffprobe",
                 config: Optional[PipelineConfig] = None,
                 editor_config: Optional[VideoEditorConfig] = None):
        """Initialize the editing pipeline.

        Args:
            ffmpeg_path: Path to ffmpeg executable.
            ffprobe_path: Path to ffprobe executable.
            config: Pipeline configuration.
            editor_config: Video editor configuration.
        """
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path
        self.config = config or PipelineConfig()
        self.editor_config = editor_config or VideoEditorConfig()

        # Initialize components
        self.analyzer = VideoAnalyzer(ffmpeg_path, ffprobe_path)
        self.scene_detector = SceneDetector(ffmpeg_path, ffprobe_path)
        self.clip_selector = ClipSelector()
        self.transformer = Transformer(ffmpeg_path, ffprobe_path)
        self.effects = EffectsApplier(ffmpeg_path)
        self.color_grader = ColorGrader(ffmpeg_path)
        self.subtitles = SubtitleGenerator(ffmpeg_path)
        self.audio_processor = AudioProcessor(ffmpeg_path)
        self.renderer = VideoRenderer(ffmpeg_path, ffprobe_path)

        # Progress callback
        self.progress_callback: Optional[Callable[[PipelineStage, float, str], None]] = None

    def set_progress_callback(self, callback: Callable[[PipelineStage, float, str], None]):
        """Set progress callback function.

        Args:
            callback: Function(stage, progress, message) called during processing.
        """
        self.progress_callback = callback

    def _report_progress(self, stage: PipelineStage, progress: float, message: str):
        """Report progress if callback is set."""
        if self.progress_callback:
            self.progress_callback(stage, progress, message)

    def run(self, input_path: str,
            editing_plan: Optional[EditingPlan] = None,
            output_path: Optional[str] = None) -> EditResult:
        """Run the full editing pipeline.

        Args:
            input_path: Input video path.
            editing_plan: Optional editing plan to follow.
            output_path: Output video path.

        Returns:
            EditResult with final output path and metadata.
        """
        context = PipelineContext(
            input_path=str(Path(input_path).resolve()),
            output_path=output_path,
            editing_plan=editing_plan
        )

        start_time = time.time()

        try:
            # Stage 1: Analyze
            self._report_progress(PipelineStage.ANALYZE, 0.05, "Analyzing video...")
            self._stage_analyze(context)

            # Stage 2: Detect scenes
            if self.config.enable_scene_detection:
                self._report_progress(PipelineStage.DETECT_SCENES, 0.1, "Detecting scenes...")
                self._stage_detect_scenes(context)

            # Stage 3: Select clips
            if self.config.enable_clip_selection:
                self._report_progress(PipelineStage.SELECT_CLIPS, 0.2, "Selecting clips...")
                self._stage_select_clips(context)

            # Stage 4: Transform
            if self.config.enable_transform:
                self._report_progress(PipelineStage.TRANSFORM, 0.3, "Transforming video...")
                self._stage_transform(context)

            # Stage 5: Apply effects
            if self.config.enable_effects:
                self._report_progress(PipelineStage.APPLY_EFFECTS, 0.45, "Applying effects...")
                self._stage_apply_effects(context)

            # Stage 6: Color grade
            if self.config.enable_color_grade:
                self._report_progress(PipelineStage.COLOR_GRADE, 0.55, "Color grading...")
                self._stage_color_grade(context)

            # Stage 7: Add subtitles
            if self.config.enable_subtitles:
                self._report_progress(PipelineStage.ADD_SUBTITLES, 0.65, "Adding subtitles...")
                self._stage_add_subtitles(context)

            # Stage 8: Process audio
            if self.config.enable_audio_processing:
                self._report_progress(PipelineStage.PROCESS_AUDIO, 0.75, "Processing audio...")
                self._stage_process_audio(context)

            # Stage 9: Render
            self._report_progress(PipelineStage.RENDER, 0.85, "Rendering final output...")
            result = self._stage_render(context)

            # Stage 10: Validate
            if self.config.enable_validation:
                self._report_progress(PipelineStage.VALIDATE, 0.95, "Validating output...")
                self._stage_validate(context, result)

            # Cleanup
            if self.config.cleanup_intermediates:
                self._cleanup_intermediates(context)

            elapsed = time.time() - start_time
            self._report_progress(PipelineStage.VALIDATE, 1.0, f"Completed in {elapsed:.1f}s")

            return result

        except Exception as e:
            # Cleanup on error
            if self.config.cleanup_intermediates:
                self._cleanup_intermediates(context)
            raise

    def execute(self, plan: EditingPlan, output_path: Optional[str] = None) -> EditResult:
        """Execute the pipeline with an editing plan.

        This is an alias for run_plan() for API compatibility.

        Args:
            plan: EditingPlan with detailed operations.
            output_path: Output video path.

        Returns:
            EditResult with final output.
        """
        return self.run_plan(plan, output_path)

    def _stage_analyze(self, context: PipelineContext):
        """Analyze input video."""
        context.analysis = self.analyzer.analyze(context.input_path)
        context.current_video = context.input_path

        if not context.analysis.is_playable:
            raise RuntimeError("Input video is not playable")

    def _stage_detect_scenes(self, context: PipelineContext):
        """Detect scenes in video."""
        if context.analysis is None:
            return

        context.scenes = self.scene_detector.detect_scenes(
            context.input_path,
            threshold=self.config.scene_threshold,
            min_duration=self.config.min_scene_duration
        )

        context.metadata["scene_count"] = len(context.scenes)

    def _stage_select_clips(self, context: PipelineContext):
        """Select best clips for final edit."""
        if not context.scenes:
            # If no scenes, create single clip from full video
            if context.analysis:
                context.clips = [Clip(
                    source_path=context.input_path,
                    start_time=0,
                    end_time=context.analysis.duration_seconds,
                    duration=context.analysis.duration_seconds,
                    score=1.0
                )]
            return

        context.clips = self.clip_selector.select_clips(
            context.scenes,
            target_style=self.config.color_style or (EditStyle.HIGH_ENERGY if self.config.prefer_high_energy else EditStyle.DEFAULT),
            preferred_duration=self.config.target_duration
        )

        context.metadata["clip_count"] = len(context.clips)
        context.metadata["total_clip_duration"] = sum(c.duration for c in context.clips)

    def _stage_transform(self, context: PipelineContext):
        """Transform video to target specifications."""
        if not context.current_video:
            return

        # If we have multiple clips, concatenate them first
        if len(context.clips) > 1:
            context.current_video = self._concatenate_clips(context.clips, context)
        elif len(context.clips) == 1:
            # Trim clip if needed
            clip = context.clips[0]
            if clip.start_time > 0 or clip.end_time < context.analysis.duration_seconds:
                context.current_video = self._trim_clip(context.current_video, clip, context)

        # Transform to target resolution/fps
        if context.current_video:
            context.current_video = self.transformer.transform(
                context.current_video,
                target_resolution=self.config.target_resolution,
                target_fps=self.config.target_fps,
                preserve_content=True
            )
            context.intermediate_files.append(context.current_video)

    def _concatenate_clips(self, clips: List[Clip], context: PipelineContext) -> str:
        """Concatenate multiple clips into single video."""
        if not clips:
            return context.input_path

        if len(clips) == 1:
            return clips[0].source_path

        # Create concat file
        paths = get_paths()
        paths.ensure_directories()
        temp_dir = paths.pipeline_temp
        concat_file = temp_dir / f"concat_{int(time.time() * 1000)}.txt"

        with open(concat_file, 'w') as f:
            for clip in clips:
                f.write(f"file '{clip.source_path}'\n")

        output_path = temp_dir / f"concat_{int(time.time() * 1000)}.mp4"
        temp_dir.mkdir(parents=True, exist_ok=True)

        cmd = [
            self.ffmpeg_path, "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(concat_file),
            "-c", "copy",
            str(output_path)
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Clip concatenation failed: {result.stderr}")

        context.intermediate_files.append(str(concat_file))
        return str(output_path)

    def _trim_clip(self, video_path: str, clip: Clip, context: PipelineContext) -> str:
        """Trim video to clip boundaries."""
        paths = get_paths()
        paths.ensure_directories()
        temp_dir = paths.pipeline_temp
        output_path = temp_dir / f"trim_{int(time.time() * 1000)}.mp4"

        cmd = [
            self.ffmpeg_path, "-y",
            "-i", video_path,
            "-ss", str(clip.start_time),
            "-t", str(clip.duration),
            "-c", "copy",
            str(output_path)
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Clip trimming failed: {result.stderr}")

        context.intermediate_files.append(str(output_path))
        return str(output_path)

    def _stage_apply_effects(self, context: PipelineContext):
        """Apply visual effects, style motion, framing, and transitions."""
        if not context.current_video:
            return

        if len(context.clips) > 1 and self.config.transition_type:
            context.current_video = self.effects.apply_effect(
                context.current_video,
                EffectType.VIGNETTE,
                intensity=self.config.effect_intensity * 0.3
            )
            context.intermediate_files.append(context.current_video)

        if self.config.color_style and self.config.color_style != EditStyle.DEFAULT:
            plan_title = None
            if context.editing_plan and context.editing_plan.plan_metadata:
                plan_title = context.editing_plan.plan_metadata.get("title")
            dur = context.analysis.duration_seconds if context.analysis else None
            context.current_video = self.effects.apply_style_finish(
                context.current_video,
                style=self.config.color_style.value,
                duration=dur,
                title=plan_title,
            )
            context.intermediate_files.append(context.current_video)

    def _stage_color_grade(self, context: PipelineContext):
        """Apply color grading."""
        if not context.current_video:
            return

        if self.config.color_style:
            context.current_video = self.color_grader.apply_style(
                context.current_video,
                self.config.color_style,
                intensity=self.config.color_intensity
            )
        else:
            # Auto balance
            context.current_video = self.color_grader.auto_balance(context.current_video)

        context.intermediate_files.append(context.current_video)

    def _stage_add_subtitles(self, context: PipelineContext):
        """Add subtitles/captions."""
        if not context.current_video:
            return

        if self.config.auto_caption:
            # Generate captions using ASR
            subtitle_path = self.subtitles.auto_caption(
                context.current_video,
                language=self.config.caption_language
            )

            if subtitle_path and Path(subtitle_path).exists() and Path(subtitle_path).read_text(encoding='utf-8').strip():
                context.current_video = self.subtitles.burn_subtitles(
                    context.current_video,
                    subtitle_path,
                    style_override=self.config.subtitle_style
                )
                context.intermediate_files.append(subtitle_path)
                context.intermediate_files.append(context.current_video)

    def _stage_process_audio(self, context: PipelineContext):
        """Process audio tracks."""
        if not context.current_video:
            return

        # Add background music if specified
        if self.config.background_music:
            context.current_video = self.audio_processor.add_background_music(
                context.current_video,
                self.config.background_music,
                music_volume=self.config.music_volume,
                duck_original=True,
                duck_amount=0.3
            )
            context.intermediate_files.append(context.current_video)

        # Normalize audio
        if self.config.normalize_audio:
            context.current_video = self.audio_processor.normalize_audio(
                context.current_video,
                target_peak_db=self.config.target_peak_db
            )
            context.intermediate_files.append(context.current_video)

    def _stage_render(self, context: PipelineContext) -> EditResult:
        """Render final output."""
        if not context.current_video:
            raise RuntimeError("No video to render")

        # Determine output path
        output_path = context.output_path
        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.renders_temp
            import time
            output_path = str(temp_dir / f"final_{int(time.time() * 1000)}.mp4")

        # Use render config or preset
        if self.config.render_config:
            # Create a copy with updated output_path
            render_config_dict = self.config.render_config.model_dump()
            render_config_dict['output_path'] = output_path
            render_config = PydanticRenderConfig(**render_config_dict)
        else:
            preset_config = {
                RenderPreset.INSTAGRAM_REEL: {
                    "width": 1080, "height": 1920, "fps": 30,
                    "codec": "libx264", "crf": 23, "preset": "medium",
                    "pix_fmt": "yuv420p", "audio_codec": "aac",
                    "audio_bitrate": "128k", "format": "mp4"
                }
            }
            p = preset_config.get(self.config.render_preset, preset_config[RenderPreset.INSTAGRAM_REEL])
            render_config = PydanticRenderConfig(output_path=output_path, **p)

        result = self.renderer.render(
            context.current_video,
            render_config,
            output_path,
            validate=False  # We validate in next stage
        )

        return result

    def _stage_validate(self, context: PipelineContext, result: EditResult):
        """Validate rendered output."""
        if self.config.render_config:
            validation = self.renderer.validate_output(
                result.output_path,
                self.config.render_config
            )
            result.validation = validation

            if not validation.valid:
                context.errors.extend(validation.errors)
                raise RuntimeError(f"Validation failed: {validation.errors}")

            context.warnings.extend(validation.warnings)

    def _cleanup_intermediates(self, context: PipelineContext):
        """Clean up intermediate files."""
        for f in context.intermediate_files:
            try:
                if os.path.exists(f):
                    os.remove(f)
            except OSError:
                pass

        # Clean up temp directories
        paths = get_paths()
        for temp_dir in [paths.pipeline_temp, paths.transforms_temp, paths.effects_temp]:
            try:
                Path(temp_dir).rmdir()
            except OSError:
                pass

    def run_plan(self, plan: EditingPlan, output_path: Optional[str] = None) -> EditResult:
        """Run pipeline with a specific editing plan.

        Args:
            plan: EditingPlan with detailed operations.
            output_path: Output path.

        Returns:
            EditResult with final output.
        """
        # For now, use standard pipeline with plan parameters
        # Full implementation would execute operations in sequence
        context = PipelineContext(
            input_path=plan.source_video,
            output_path=output_path,
            editing_plan=plan
        )

        # Apply plan-specific config
        if plan.target_resolution:
            self.config.target_resolution = plan.target_resolution
        if plan.target_fps:
            self.config.target_fps = plan.target_fps
        if plan.target_duration:
            self.config.target_duration = plan.target_duration
        if plan.style:
            self.config.color_style = plan.style
        if plan.background_music and Path(plan.background_music.path).exists():
            self.config.background_music = plan.background_music.path
            self.config.music_volume = plan.background_music.volume

        return self.run(plan.source_video, plan, output_path)


class BatchPipeline:
    """Pipeline for batch processing multiple videos."""

    def __init__(self,
                 ffmpeg_path: str = "ffmpeg",
                 ffprobe_path: str = "ffprobe",
                 config: Optional[PipelineConfig] = None):
        """Initialize batch pipeline."""
        self.pipeline = EditingPipeline(ffmpeg_path, ffprobe_path, config)
        self.results: List[EditResult] = []
        self.errors: List[Tuple[str, Exception]] = []

    def process(self, video_paths: List[str],
                output_dir: str,
                progress_callback: Optional[Callable[[int, int, str], None]] = None) -> List[EditResult]:
        """Process multiple videos.

        Args:
            video_paths: List of input video paths.
            output_dir: Output directory.
            progress_callback: Optional callback(current, total, filename).

        Returns:
            List of EditResults.
        """
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        self.results = []
        self.errors = []

        for i, video_path in enumerate(video_paths):
            if progress_callback:
                progress_callback(i + 1, len(video_paths), Path(video_path).name)

            try:
                output_path = str(output_dir / f"{Path(video_path).stem}_edited.mp4")
                result = self.pipeline.run(video_path, output_path=output_path)
                self.results.append(result)
            except Exception as e:
                self.errors.append((video_path, e))

        return self.results

    def get_summary(self) -> Dict[str, Any]:
        """Get batch processing summary."""
        return {
            "total": len(self.results) + len(self.errors),
            "successful": len(self.results),
            "failed": len(self.errors),
            "results": [r.output_path for r in self.results],
            "errors": [{"file": f, "error": str(e)} for f, e in self.errors]
        }