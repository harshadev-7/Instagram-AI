"""Video rendering module for final output generation.

This module provides video rendering capabilities including:
- Final output rendering with validation
- Multiple output formats and presets
- Quality control and validation
- Metadata injection
- Thumbnail generation
"""

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from dataclasses import dataclass
from enum import Enum

from .models import OutputValidation, EditResult, VideoAnalysis, RenderConfig as PydanticRenderConfig
from .config import FFmpegConfig, ColorGradingConfig, AudioConfig, SubtitleConfig
from .analyzer import VideoAnalyzer
from backend.common import get_paths


class OutputFormat(str, Enum):
    """Supported output formats."""
    MP4 = "mp4"
    MOV = "mov"
    WEBM = "webm"
    GIF = "gif"


class RenderPreset(str, Enum):
    """Rendering presets for different platforms."""
    INSTAGRAM_REEL = "instagram_reel"
    INSTAGRAM_STORY = "instagram_story"
    INSTAGRAM_FEED = "instagram_feed"
    YOUTUBE_SHORTS = "youtube_shorts"
    TIKTOK = "tiktok"
    GENERIC_HD = "generic_hd"
    GENERIC_4K = "generic_4k"


# Preset configurations
RENDER_PRESETS: Dict[RenderPreset, Dict[str, Any]] = {
    RenderPreset.INSTAGRAM_REEL: {
        "resolution": (1080, 1920),
        "fps": 30,
        "codec": "libx264",
        "crf": 23,
        "preset": "medium",
        "pix_fmt": "yuv420p",
        "audio_codec": "aac",
        "audio_bitrate": "128k",
        "format": "mp4",
        "max_duration": 90,
    },
    RenderPreset.INSTAGRAM_STORY: {
        "resolution": (1080, 1920),
        "fps": 30,
        "codec": "libx264",
        "crf": 23,
        "preset": "medium",
        "pix_fmt": "yuv420p",
        "audio_codec": "aac",
        "audio_bitrate": "128k",
        "format": "mp4",
        "max_duration": 60,
    },
    RenderPreset.INSTAGRAM_FEED: {
        "resolution": (1080, 1080),
        "fps": 30,
        "codec": "libx264",
        "crf": 23,
        "preset": "medium",
        "pix_fmt": "yuv420p",
        "audio_codec": "aac",
        "audio_bitrate": "128k",
        "format": "mp4",
        "max_duration": 60,
    },
    RenderPreset.YOUTUBE_SHORTS: {
        "resolution": (1080, 1920),
        "fps": 30,
        "codec": "libx264",
        "crf": 22,
        "preset": "medium",
        "pix_fmt": "yuv420p",
        "audio_codec": "aac",
        "audio_bitrate": "128k",
        "format": "mp4",
        "max_duration": 60,
    },
    RenderPreset.TIKTOK: {
        "resolution": (1080, 1920),
        "fps": 30,
        "codec": "libx264",
        "crf": 23,
        "preset": "medium",
        "pix_fmt": "yuv420p",
        "audio_codec": "aac",
        "audio_bitrate": "128k",
        "format": "mp4",
        "max_duration": 180,
    },
    RenderPreset.GENERIC_HD: {
        "resolution": (1920, 1080),
        "fps": 30,
        "codec": "libx264",
        "crf": 22,
        "preset": "medium",
        "pix_fmt": "yuv420p",
        "audio_codec": "aac",
        "audio_bitrate": "192k",
        "format": "mp4",
        "max_duration": None,
    },
    RenderPreset.GENERIC_4K: {
        "resolution": (3840, 2160),
        "fps": 30,
        "codec": "libx264",
        "crf": 20,
        "preset": "slow",
        "pix_fmt": "yuv420p",
        "audio_codec": "aac",
        "audio_bitrate": "256k",
        "format": "mp4",
        "max_duration": None,
    },
}


class VideoRenderer:
    """Renders final video output with validation.

    Handles:
    - Platform-specific rendering presets
    - Quality validation
    - Metadata injection
    - Thumbnail generation
    - Multi-format output
    """

    def __init__(self, ffmpeg_path: str = "ffmpeg",
                 ffprobe_path: str = "ffprobe",
                 config: Optional[PydanticRenderConfig] = None):
        """Initialize the video renderer.

        Args:
            ffmpeg_path: Path to ffmpeg executable.
            ffprobe_path: Path to ffprobe executable.
            config: Rendering configuration.
        """
        from .config import FFmpegConfig
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path
        self.config = config or PydanticRenderConfig(output_path="")
        self.analyzer = VideoAnalyzer(ffmpeg_path, ffprobe_path)

    def render(self, video_path: str,
               render_config: PydanticRenderConfig,
               output_path: Optional[str] = None,
               validate: bool = True) -> EditResult:
        """Render video with specified configuration.

        Args:
            video_path: Input video path.
            render_config: Rendering configuration.
            output_path: Output path (auto-generated if None).
            validate: Whether to validate output after rendering.

        Returns:
            EditResult with output path and validation info.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Input video not found: {video_path}")

        # Generate output path if not provided
        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.renders_temp
            import time
            ext = render_config.format or "mp4"
            output_path = str(temp_dir / f"render_{int(time.time() * 1000)}.{ext}")

        output_path = str(Path(output_path).resolve())

        # Build FFmpeg command
        cmd = self._build_render_command(video_path, output_path, render_config)

        # Execute render
        result = subprocess.run(cmd, capture_output=True, text=True)

        if result.returncode != 0:
            raise RuntimeError(f"Rendering failed: {result.stderr}")

        # Validate output if requested
        validation = None
        if validate:
            validation = self.validate_output(output_path, render_config)

        # Get output file info
        file_size = os.path.getsize(output_path)

        # Analyze output for metadata
        output_analysis = self.analyzer.analyze(output_path)

        # Build warnings list
        warnings = []
        if validation:
            warnings.extend(validation.warnings or [])
            warnings.extend(validation.errors or [])
            warnings.extend(validation.issues or [])

        return EditResult(
            success=True,
            output_path=output_path,
            duration_seconds=output_analysis.duration_seconds,
            file_size_bytes=file_size,
            frame_count=output_analysis.frame_count,
            operations_applied=[],
            warnings=warnings,
            processing_time=0.0,
            completed_at=output_analysis.analyzed_at,
        )

    def _build_render_command(self, input_path: str, output_path: str,
                               render_config: PydanticRenderConfig) -> List[str]:
        """Build FFmpeg command for rendering."""
        cmd = [
            self.ffmpeg_path,
            "-y",  # Overwrite output
            "-i", input_path,
        ]

        # Video filters
        video_filters = []

        # Scale to target resolution
        if render_config.width and render_config.height:
            video_filters.append(
                f"scale={render_config.width}:{render_config.height}:force_original_aspect_ratio=decrease,"
                f"pad={render_config.width}:{render_config.height}:(ow-iw)/2:(oh-ih)/2:color=black,"
                f"setsar=1"
            )

        # FPS conversion
        if render_config.fps:
            video_filters.append(f"fps={render_config.fps}")

        if video_filters:
            cmd.extend(["-vf", ",".join(video_filters)])

        # Video codec settings
        if render_config.codec:
            cmd.extend(["-c:v", render_config.codec])
        else:
            cmd.extend(["-c:v", "libx264"])

        if render_config.preset:
            cmd.extend(["-preset", render_config.preset])
        else:
            cmd.extend(["-preset", "medium"])

        if render_config.crf:
            cmd.extend(["-crf", str(render_config.crf)])
        else:
            cmd.extend(["-crf", "23"])

        if render_config.pix_fmt:
            cmd.extend(["-pix_fmt", render_config.pix_fmt])
        else:
            cmd.extend(["-pix_fmt", "yuv420p"])

        # Audio settings
        cmd.extend(["-c:a", render_config.audio_codec or "aac"])
        cmd.extend(["-b:a", render_config.audio_bitrate or "128k"])

        # Metadata
        if render_config.metadata:
            for key, value in render_config.metadata.items():
                cmd.extend(["-metadata", f"{key}={value}"])

        # Format-specific options
        fmt = render_config.format or "mp4"
        if fmt == "mp4":
            cmd.extend(["-movflags", "+faststart"])
        elif fmt == "webm":
            cmd.extend(["-c:v", "libvpx-vp9", "-b:v", "2M"])

        # Thread settings
        cmd.extend(["-threads", "2"])

        # Output
        cmd.append(output_path)

        return cmd

    def render_with_preset(self, video_path: str,
                            preset: RenderPreset,
                            output_path: Optional[str] = None,
                            **overrides) -> EditResult:
        """Render video using a platform preset.

        Args:
            video_path: Input video path.
            preset: Rendering preset.
            output_path: Output path.
            **overrides: Override preset settings.

        Returns:
            EditResult with output path and validation info.
        """
        preset_config = RENDER_PRESETS.get(preset, RENDER_PRESETS[RenderPreset.INSTAGRAM_REEL]).copy()
        preset_config.update(overrides)

        # Generate output_path if not provided
        if output_path is None:
            temp_dir = Path("media/tmp/renders")
            temp_dir.mkdir(parents=True, exist_ok=True)
            import time
            ext = overrides.get("format", "mp4")
            output_path = str(temp_dir / f"render_{int(time.time() * 1000)}.{ext}")

        render_config = PydanticRenderConfig(
            output_path=output_path,
            width=preset_config.get("resolution", (1080, 1920))[0],
            height=preset_config.get("resolution", (1080, 1920))[1],
            fps=preset_config.get("fps", 30),
            codec=preset_config.get("codec", "libx264"),
            crf=preset_config.get("crf", 23),
            preset=preset_config.get("preset", "medium"),
            pix_fmt=preset_config.get("pix_fmt", "yuv420p"),
            audio_codec=preset_config.get("audio_codec", "aac"),
            audio_bitrate=preset_config.get("audio_bitrate", "128k"),
            format=overrides.get("format", "mp4"),
            metadata=overrides.get("metadata", {}),
        )

        return self.render(video_path, render_config, output_path, validate=True)

    def validate_output(self, video_path: str,
                         render_config: PydanticRenderConfig) -> OutputValidation:
        """Validate rendered output meets requirements.

        Args:
            video_path: Rendered video path.
            render_config: Expected configuration.

        Returns:
            OutputValidation with results.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            return OutputValidation(
                valid=False,
                output_path=video_path,
                errors=["Output file does not exist"],
                warnings=[],
                issues=["Output file does not exist"],
                width=0,
                height=0,
                fps=0.0,
                duration=0.0,
                actual_duration=0.0,
            )

        # Analyze output
        analysis = self.analyzer.analyze(video_path)

        errors = []
        warnings = []

        # Check resolution
        if render_config.width and analysis.width != render_config.width:
            errors.append(f"Width mismatch: expected {render_config.width}, got {analysis.width}")

        if render_config.height and analysis.height != render_config.height:
            errors.append(f"Height mismatch: expected {render_config.height}, got {analysis.height}")

        # Check FPS
        if render_config.fps and abs(analysis.fps - render_config.fps) > 1:
            warnings.append(f"FPS mismatch: expected {render_config.fps}, got {analysis.fps:.1f}")

        # Check duration
        if render_config.max_duration and analysis.duration_seconds > render_config.max_duration:
            warnings.append(f"Duration {analysis.duration_seconds:.1f}s exceeds max {render_config.max_duration}s")

        # Check file size
        file_size = os.path.getsize(video_path)
        if file_size == 0:
            errors.append("Output file is empty")

        # Check if playable
        is_playable = analysis.duration_seconds > 0

        # Check aspect ratio (9:16 for portrait)
        target_ratio = 9 / 16
        actual_ratio = analysis.width / analysis.height if analysis.height > 0 else 0
        aspect_ok = abs(actual_ratio - target_ratio) < 0.05  # Within 5%

        return OutputValidation(
            valid=len(errors) == 0,
            output_path=video_path,
            is_playable=is_playable,
            has_audio=analysis.has_audio,
            width=analysis.width,
            height=analysis.height,
            fps=analysis.fps,
            duration=analysis.duration_seconds,
            file_size_bytes=file_size,
            expected_duration=render_config.max_duration or 0,
            actual_duration=analysis.duration_seconds,
            errors=errors,
            issues=warnings,
            warnings=[],
            correct_aspect_ratio=aspect_ok,
            correct_duration=(render_config.max_duration is None or
                             analysis.duration_seconds <= render_config.max_duration),
            correct_resolution=(render_config.width is None or
                               analysis.width == render_config.width),
        )

    def generate_thumbnail(self, video_path: str,
                           output_path: Optional[str] = None,
                           timestamp: float = 1.0,
                           width: int = 320,
                           height: int = 568) -> str:
        """Generate thumbnail from video.

        Args:
            video_path: Input video path.
            output_path: Output thumbnail path.
            timestamp: Timestamp to extract frame (seconds).
            width: Thumbnail width.
            height: Thumbnail height.

        Returns:
            Path to generated thumbnail.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.thumbnails_temp
            import time
            output_path = str(temp_dir / f"thumb_{int(time.time() * 1000)}.jpg")

        cmd = [
            self.ffmpeg_path, "-y",
            "-ss", str(timestamp),
            "-i", video_path,
            "-vframes", "1",
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease",
            "-q:v", "2",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Thumbnail generation failed: {result.stderr}")

        return output_path

    def generate_thumbnail_sequence(self, video_path: str,
                                     output_dir: str,
                                     count: int = 10,
                                     width: int = 320,
                                     height: int = 568) -> List[str]:
        """Generate multiple thumbnails across video duration.

        Args:
            video_path: Input video path.
            output_dir: Output directory.
            count: Number of thumbnails to generate.
            width: Thumbnail width.
            height: Thumbnail height.

        Returns:
            List of thumbnail paths.
        """
        video_path = str(Path(video_path).resolve())
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        analysis = self.analyzer.analyze(video_path)
        duration = analysis.duration_seconds

        if duration <= 0:
            return []

        # Generate timestamps evenly spaced
        timestamps = [duration * (i + 1) / (count + 1) for i in range(count)]

        thumbnails = []
        for i, ts in enumerate(timestamps):
            output_path = output_dir / f"thumb_{i:03d}.jpg"
            try:
                thumb_path = self.generate_thumbnail(
                    video_path, str(output_path), ts, width, height
                )
                thumbnails.append(thumb_path)
            except RuntimeError:
                continue

        return thumbnails

    def extract_frame(self, video_path: str,
                       timestamp: float,
                       output_path: Optional[str] = None) -> str:
        """Extract a single frame as image.

        Args:
            video_path: Input video path.
            timestamp: Timestamp in seconds.
            output_path: Output image path.

        Returns:
            Path to extracted frame.
        """
        return self.generate_thumbnail(video_path, output_path, timestamp)

    def create_gif(self, video_path: str,
                    output_path: Optional[str] = None,
                    start_time: float = 0,
                    duration: float = 5,
                    fps: int = 10,
                    width: int = 480) -> str:
        """Create animated GIF from video segment.

        Args:
            video_path: Input video path.
            output_path: Output GIF path.
            start_time: Start time in seconds.
            duration: Duration in seconds.
            fps: GIF frame rate.
            width: GIF width (height auto-scaled).

        Returns:
            Path to generated GIF.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.gifs_temp
            import time
            output_path = str(temp_dir / f"gif_{int(time.time() * 1000)}.gif")

        # Create palette first for better quality
        palette_path = str(Path(output_path).with_suffix(".png"))

        # Generate palette
        cmd_palette = [
            self.ffmpeg_path, "-y",
            "-ss", str(start_time),
            "-t", str(duration),
            "-i", video_path,
            "-vf", f"fps={fps},scale={width}:-1:flags=lanczos,palettegen",
            palette_path
        ]

        result = subprocess.run(cmd_palette, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Palette generation failed: {result.stderr}")

        # Generate GIF using palette
        cmd_gif = [
            self.ffmpeg_path, "-y",
            "-ss", str(start_time),
            "-t", str(duration),
            "-i", video_path,
            "-i", palette_path,
            "-lavfi", f"fps={fps},scale={width}:-1:flags=lanczos[x];[x][1:v]paletteuse",
            output_path
        ]

        result = subprocess.run(cmd_gif, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"GIF generation failed: {result.stderr}")

        # Clean up palette
        try:
            os.remove(palette_path)
        except OSError:
            pass

        return output_path

    def render_multi_format(self, video_path: str,
                            formats: List[OutputFormat],
                            base_output_path: str,
                            render_config: Optional[PydanticRenderConfig] = None) -> Dict[OutputFormat, str]:
        """Render video to multiple formats.

        Args:
            video_path: Input video path.
            formats: List of output formats.
            base_output_path: Base output path (without extension).
            render_config: Base render config.

        Returns:
            Dictionary mapping format to output path.
        """
        results = {}

        for fmt in formats:
            output_path = f"{base_output_path}.{fmt.value}"

            # Create RenderConfig with required output_path
            if render_config:
                fmt_config = PydanticRenderConfig(
                    output_path=output_path,
                    width=render_config.width,
                    height=render_config.height,
                    fps=render_config.fps,
                    codec="libvpx-vp9" if fmt == OutputFormat.WEBM else render_config.codec,
                    crf=30 if fmt == OutputFormat.WEBM else render_config.crf,
                    preset=render_config.preset,
                    pix_fmt=render_config.pix_fmt,
                    audio_codec=render_config.audio_codec,
                    audio_bitrate=render_config.audio_bitrate,
                    max_bitrate=render_config.max_bitrate,
                    bufsize=render_config.bufsize,
                    profile=render_config.profile,
                    level=render_config.level,
                    format=fmt.value,
                    title=render_config.title,
                    artist=render_config.artist,
                    description=render_config.description,
                    metadata=render_config.metadata,
                )
            else:
                fmt_config = PydanticRenderConfig(
                    output_path=output_path,
                    format=fmt.value,
                    codec="libvpx-vp9" if fmt == OutputFormat.WEBM else "libx264",
                    crf=30 if fmt == OutputFormat.WEBM else 23
                )

            try:
                result = self.render(video_path, fmt_config, output_path)
                results[fmt] = result.output_path
            except RuntimeError as e:
                print(f"Failed to render {fmt.value}: {e}")

        return results

    def inject_metadata(self, video_path: str,
                         metadata: Dict[str, str],
                         output_path: Optional[str] = None) -> str:
        """Inject metadata into video file.

        Args:
            video_path: Input video path.
            metadata: Dictionary of metadata key-value pairs.
            output_path: Output path.

        Returns:
            Path to video with injected metadata.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.renders_temp
            import time
            output_path = str(temp_dir / f"meta_{int(time.time() * 1000)}.mp4")

        cmd = [self.ffmpeg_path, "-y", "-i", video_path]

        for key, value in metadata.items():
            cmd.extend(["-metadata", f"{key}={value}"])

        cmd.extend([
            "-c:v", "copy",
            "-c:a", "copy",
            output_path
        ])

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Metadata injection failed: {result.stderr}")

        return output_path