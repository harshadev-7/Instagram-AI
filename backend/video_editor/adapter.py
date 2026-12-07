"""Video Editor Adapter for Source Manager integration.

This module implements the VideoEditor Protocol from source_manager/editor_interface.py
and delegates to the VideoEditor class from backend/video_editor/editor.py.
"""

import logging
from pathlib import Path
from typing import List, Dict, Any, Optional

from backend.source_manager.editor_interface import (
    VideoEditor as VideoEditorProtocol,
    EditorInput,
    EditorOutput,
    VideoMetadata,
    VideoCodec,
    AudioCodec,
)
from backend.video_editor.editor import VideoEditor, EditorConfig
from backend.video_editor.models import (
    EditingPlan,
    EditResult,
    EditStyle,
    OperationType,
    EditOperation,
    ColorGrade,
    AudioTrack,
    Subtitle,
)
from backend.video_editor.renderer import VideoRenderer, RenderPreset

logger = logging.getLogger(__name__)


class VideoEditorAdapter:
    """Adapter implementing VideoEditor Protocol for source_manager integration.

    This adapter translates between the Source Manager's EditorInput/EditorOutput
    and the VideoEditor's EditingPlan/EditResult models.
    """

    # Supported input formats (container extensions)
    SUPPORTED_FORMATS = ['mp4', 'mov', 'mkv', 'webm', 'avi', 'flv', 'm4v']

    # Supported codecs by type
    SUPPORTED_CODECS = {
        'video': ['h264', 'h265', 'vp9', 'vp8', 'av1', 'dnvideo'],
        'audio': ['aac', 'mp3', 'opus', 'flac'],
    }

    def __init__(self, config: Optional[EditorConfig] = None):
        """Initialize the adapter with a VideoEditor instance.

        Args:
            config: Optional EditorConfig for VideoEditor initialization.
        """
        self.editor = VideoEditor(config=config)
        self.renderer = VideoRenderer(
            ffmpeg_path=self.editor.config.ffmpeg_path,
            ffprobe_path=self.editor.config.ffprobe_path,
        )
        logger.info("VideoEditorAdapter initialized")

    def submit(self, input: EditorInput) -> EditorOutput:
        """Submit video for editing via the VideoEditor pipeline.

        Args:
            input: EditorInput with source details and edit instructions.

        Returns:
            EditorOutput with processed file path and status.

        Raises:
            EditorError: If processing fails.
        """
        logger.info(f"Submitting source {input.source_uuid} for editing")

        # Validate input first
        if not self.validate_input(input):
            raise ValueError(f"Invalid editor input for source {input.source_uuid}")

        # Build editing plan from EditorInput
        plan = self._build_editing_plan(input)

        # Determine output path
        output_path = self._generate_output_path(input.source_uuid)

        # Execute editing via VideoEditor
        try:
            result = self.editor.edit_with_plan(plan, output_path)
        except Exception as e:
            logger.error(f"Editing failed for source {input.source_uuid}: {e}")
            return EditorOutput(
                processed_path=Path(output_path),
                render_log=str(e),
                success=False,
                warnings=[str(e)],
                duration_seconds=0.0,
                file_size_bytes=0,
            )

        # Convert EditResult to EditorOutput
        return self._convert_result(result)

    def validate_input(self, input: EditorInput) -> bool:
        """Validate EditorInput before processing.

        Checks:
        - Source file exists and is readable
        - Format is supported
        - Video codec is supported
        - Audio codec is supported (if present)
        - Target account is valid

        Args:
            input: EditorInput to validate.

        Returns:
            True if input is valid and can be processed.
        """
        # Check file exists
        if not input.local_path.exists():
            logger.warning(f"Source file does not exist: {input.local_path}")
            return False

        # Check file is readable
        if not input.local_path.is_file():
            logger.warning(f"Source path is not a file: {input.local_path}")
            return False

        # Check format
        extension = input.local_path.suffix.lower().lstrip('.')
        if extension not in self.SUPPORTED_FORMATS:
            logger.warning(f"Unsupported format: {extension}")
            return False

        # Check video codec support
        video_codec = input.metadata.video.codec.value if isinstance(input.metadata.video.codec, VideoCodec) else str(input.metadata.video.codec)
        if video_codec and video_codec.lower() != 'unknown':
            if video_codec.lower() not in [c.lower() for c in self.SUPPORTED_CODECS['video']]:
                logger.warning(f"Unsupported video codec: {video_codec}")
                return False

        # Check audio codec support (if audio present)
        if input.metadata.audio:
            audio_codec = input.metadata.audio.codec.value if isinstance(input.metadata.audio.codec, AudioCodec) else str(input.metadata.audio.codec)
            if audio_codec and audio_codec.lower() != 'unknown':
                if audio_codec.lower() not in [c.lower() for c in self.SUPPORTED_CODECS['audio']]:
                    logger.warning(f"Unsupported audio codec: {audio_codec}")
                    return False

        # Check target account is not empty
        if not input.target_account or not input.target_account.strip():
            logger.warning("Target account is empty")
            return False

        return True

    def get_supported_formats(self) -> List[str]:
        """Get list of supported input formats.

        Returns:
            List of supported container extensions.
        """
        return self.SUPPORTED_FORMATS.copy()

    def get_supported_codecs(self) -> Dict[str, List[str]]:
        """Get supported codecs by type.

        Returns:
            Dict with 'video' and 'audio' keys containing codec lists.
        """
        return {
            'video': self.SUPPORTED_CODECS['video'].copy(),
            'audio': self.SUPPORTED_CODECS['audio'].copy(),
        }

    def _build_editing_plan(self, input: EditorInput) -> EditingPlan:
        """Build an EditingPlan from EditorInput.

        Args:
            input: EditorInput from source manager.

        Returns:
            EditingPlan for the VideoEditor pipeline.
        """
        # Determine target resolution from metadata or default to Instagram Reel
        target_resolution = (
            input.metadata.video.width,
            input.metadata.video.height,
        )
        if target_resolution == (0, 0):
            target_resolution = (1080, 1920)

        # Determine target FPS
        target_fps = input.metadata.video.fps
        if target_fps <= 0:
            target_fps = 30.0

        # Determine target duration (default to 30s for Reels, or use source duration if shorter)
        source_duration = input.metadata.duration_seconds
        target_duration = min(30.0, source_duration) if source_duration > 0 else 30.0

        # Extract edit instructions if provided
        edit_instructions = input.edit_instructions or {}

        # Determine style from edit instructions
        style_str = edit_instructions.get('style', 'default')
        try:
            style = EditStyle(style_str.lower())
        except ValueError:
            style = EditStyle.DEFAULT

        # Determine render preset
        preset_str = edit_instructions.get('preset', 'instagram_reel')
        try:
            preset = RenderPreset(preset_str.lower())
        except ValueError:
            preset = RenderPreset.INSTAGRAM_REEL

        # Build operations from edit instructions
        operations = []

        # Add resize operation if needed
        if (target_resolution[0] != input.metadata.video.width or
                target_resolution[1] != input.metadata.video.height):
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

        # Add color grade if specified
        color_grade_params = edit_instructions.get('color_grade')
        color_grade = None
        if color_grade_params:
            color_grade = ColorGrade(**color_grade_params)
            operations.append(EditOperation(
                type=OperationType.COLOR_GRADE,
                timestamp=0.0,
                duration=target_duration,
                parameters=color_grade_params,
            ))
        else:
            # Apply style-based color grade
            style_grade = self.editor.color_grader.create_grade_from_style(style)
            color_grade = style_grade
            operations.append(EditOperation(
                type=OperationType.COLOR_GRADE,
                timestamp=0.0,
                duration=target_duration,
                parameters=style_grade.model_dump(),
            ))

        # Add background music if specified
        audio_tracks = []
        background_music = edit_instructions.get('background_music')
        if background_music:
            music_volume = edit_instructions.get('music_volume', 0.3)
            audio_tracks.append(AudioTrack(
                path=background_music,
                track_type="background",
                volume=music_volume,
                start_time=0.0,
                duration=target_duration,
                fade_in=1.0,
                fade_out=1.0,
            ))

        # Add subtitles if specified
        subtitles = []
        subtitle_path = edit_instructions.get('subtitle_path')
        if subtitle_path:
            subtitles.append(Subtitle(
                start_time=0.0,
                end_time=target_duration,
                text="Subtitles",
                duration=target_duration,
                position="bottom",
            ))

        # Add intro/outro if specified
        intro_path = edit_instructions.get('intro_path')
        outro_path = edit_instructions.get('outro_path')

        # Add watermark if specified
        watermark_path = edit_instructions.get('watermark_path')

        # Create the editing plan
        plan = EditingPlan(
            source_video=str(input.local_path),
            video_path=str(input.local_path),  # Backward compatibility
            target_aspect_ratio=(
                target_resolution[0],
                target_resolution[1]
            ) if target_resolution[1] > 0 else (9, 16),
            target_duration=target_duration,
            target_fps=target_fps,
            target_resolution=target_resolution,
            style=style,
            operations=operations,
            clips=[],  # Will be populated by clip selector in pipeline
            color_grade=color_grade,
            background_music=audio_tracks[0] if audio_tracks else None,
            sound_effects=[],
            subtitles=subtitles,
            intro=intro_path,
            outro=outro_path,
            watermark=watermark_path,
        )

        return plan

    def _generate_output_path(self, source_uuid: str) -> str:
        """Generate an output path for the edited video.

        Args:
            source_uuid: UUID of the source being processed.

        Returns:
            Output file path string.
        """
        import time
        timestamp = int(time.time() * 1000)
        output_dir = Path(self.editor.config.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        return str(output_dir / f"edited_{source_uuid}_{timestamp}.mp4")

    def _convert_result(self, result: EditResult) -> EditorOutput:
        """Convert VideoEditor EditResult to EditorOutput.

        Args:
            result: EditResult from VideoEditor.

        Returns:
            EditorOutput for source manager.
        """
        output_path = Path(result.output_path) if result.output_path else Path("")

        return EditorOutput(
            processed_path=output_path,
            render_log="",
            success=result.success,
            warnings=result.warnings or [],
            duration_seconds=result.duration_seconds,
            file_size_bytes=result.file_size_bytes,
        )


# Convenience function to get/set the global adapter instance
_adapter_instance: Optional[VideoEditorAdapter] = None


def get_adapter(config: Optional[EditorConfig] = None) -> VideoEditorAdapter:
    """Get or create the global VideoEditorAdapter instance.

    Args:
        config: Optional EditorConfig for initialization (only used on first call).

    Returns:
        VideoEditorAdapter instance.
    """
    global _adapter_instance
    if _adapter_instance is None:
        _adapter_instance = VideoEditorAdapter(config=config)
    return _adapter_instance


def set_adapter(adapter: VideoEditorAdapter) -> None:
    """Set the global VideoEditorAdapter instance.

    Args:
        adapter: VideoEditorAdapter instance to use globally.
    """
    global _adapter_instance
    _adapter_instance = adapter