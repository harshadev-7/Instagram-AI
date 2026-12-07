"""Video transformation module.

This module provides video transformations including:
- Aspect ratio conversion
- Cropping and resizing
- Rotation correction
- Scaling operations
- Transform operations from TransformOp model
"""

import os
import subprocess
from pathlib import Path
from typing import Optional, Tuple, List

from .models import VideoAnalysis, TransformOp, OutputValidation, RenderConfig as PydanticRenderConfig
from .config import FFmpegConfig


class Transformer:
    """Transforms video files to meet target specifications.

    Handles:
    - Aspect ratio conversion (9:16 for Reels)
    - Resolution scaling
    - Rotation correction
    - Cropping/padding
    - Frame rate conversion
    - TransformOp-based transformations
    """

    def __init__(self, ffmpeg_path: str = "ffmpeg",
                 ffprobe_path: str = "ffprobe",
                 config: Optional[FFmpegConfig] = None):
        """Initialize the transformer.

        Args:
            ffmpeg_path: Path to ffmpeg executable.
            ffprobe_path: Path to ffprobe executable.
            config: FFmpeg configuration.
        """
        from .config import FFmpegConfig
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path
        self.config = config or FFmpegConfig()

    def transform(self, video_path: str,
                  transform_op: Optional[TransformOp] = None,
                  target_resolution: Tuple[int, int] = (1080, 1920),
                  target_fps: Optional[float] = None,
                  preserve_content: bool = True,
                  validate: bool = False,
                  output_path: Optional[str] = None,
                  render_config: Optional[PydanticRenderConfig] = None) -> str:
        """Transform video to target specifications.

        Args:
            video_path: Input video path.
            transform_op: TransformOp model with operation and parameters.
            target_resolution: Target (width, height) in pixels.
            target_fps: Target frames per second.
            preserve_content: If True, preserve as much visual content as possible.
            validate: If True, validate output after transformation.
            output_path: Output path. If None, creates temp file.
            render_config: RenderConfig for validation (created from resolution if not provided).

        Returns:
            Path to transformed video.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        # Handle TransformOp if provided
        if transform_op is not None:
            return self._apply_transform_op(video_path, transform_op, output_path, validate, render_config)

        # Generate output path if not provided
        if output_path is None:
            temp_dir = Path("media/tmp/transforms")
            temp_dir.mkdir(parents=True, exist_ok=True)
            import time
            output_path = str(temp_dir / f"transformed_{int(time.time() * 1000)}.mp4")

        # Analyze input video
        analysis = self._analyze_video(video_path)

        # Build transform filter chain
        filter_chain = self._build_transform_filters(
            analysis,
            target_resolution,
            target_fps,
            preserve_content
        )

        # Apply transformation
        cmd = self._build_transform_command(
            video_path,
            str(output_path),
            filter_chain,
            target_fps
        )

        result = subprocess.run(cmd, capture_output=True, text=True)

        if result.returncode != 0:
            raise RuntimeError(f"Transformation failed: {result.stderr}")

        # Validate if requested
        if validate:
            # Create default RenderConfig from resolution if not provided
            if render_config is None:
                render_config = PydanticRenderConfig(
                    output_path=str(output_path),
                    width=target_resolution[0],
                    height=target_resolution[1],
                    fps=target_fps or 30,
                )
            validation = self.validate_output(str(output_path), render_config)
            if not validation.valid:
                raise RuntimeError(f"Validation failed: {validation.errors}")

        return output_path

    def _apply_transform_op(self, video_path: str, transform_op: TransformOp,
                            output_path: Optional[str] = None,
                            validate: bool = False,
                            render_config: Optional[PydanticRenderConfig] = None) -> str:
        """Apply a TransformOp to the video."""
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        # Generate output path if not provided
        if output_path is None:
            temp_dir = Path("media/tmp/transforms")
            temp_dir.mkdir(parents=True, exist_ok=True)
            import time
            output_path = str(temp_dir / f"transformed_{int(time.time() * 1000)}.mp4")

        # Build filter based on operation
        filter_str = self._build_filter_from_transform_op(transform_op)

        # Build and execute command
        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", self.config.codec, "-preset", self.config.preset,
            "-crf", str(self.config.crf), "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            str(output_path)
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)

        if result.returncode != 0:
            raise RuntimeError(f"Transform operation failed: {result.stderr}")

        # Validate if requested
        if validate:
            # Create default RenderConfig if not provided
            if render_config is None:
                render_config = PydanticRenderConfig(output_path=str(output_path))
            validation = self.validate_output(str(output_path), render_config)
            if not validation.valid:
                raise RuntimeError(f"Validation failed: {validation.errors}")

        return str(output_path)

    def _build_filter_from_transform_op(self, transform_op: TransformOp) -> str:
        """Build FFmpeg filter string from TransformOp."""
        op = transform_op.operation.lower()
        params = transform_op.parameters

        if op == "crop":
            return f"crop={params.get('width', 1920)}:{params.get('height', 1080)}:{params.get('x', 0)}:{params.get('y', 0)}"
        elif op == "scale":
            return f"scale={params.get('width', 1080)}:{params.get('height', 1920)}"
        elif op == "pad":
            return f"pad={params.get('width', 1080)}:{params.get('height', 1920)}:{params.get('x', 0)}:{params.get('y', 0)}:{params.get('color', 'black')}"
        elif op == "rotate":
            angle = int(params.get('angle', 90))
            transpose_map = {90: 1, 180: 0, 270: 3}
            trans = transpose_map.get(angle, 1)
            if angle == 180:
                return f"transpose={trans},transpose={trans}"
            return f"transpose={trans}"
        elif op == "resize":
            w, h = params.get('width', 1080), params.get('height', 1920)
            maintain = params.get('maintain_aspect', True)
            if maintain:
                return f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
            return f"scale={w}:{h}"
        elif op == "aspect_ratio":
            w, h = params.get('width', 1080), params.get('height', 1920)
            method = params.get('method', 'fit')
            if method == 'fit':
                return f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
            return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
        elif op == "fps":
            return f"fps={params.get('fps', 30)}"
        elif op == "flip":
            return "hflip" if params.get('horizontal', False) else "vflip"
        elif op == "transposes":
            return f"transpose={params.get('angle', 1)}"
        else:
            # Custom filter string
            return params.get('filter', f"scale=1080:1920")

    def validate_output(self, output_path: str,
                        render_config: PydanticRenderConfig) -> OutputValidation:
        """Validate transformed output video.

        Args:
            output_path: Path to output video.
            render_config: Expected RenderConfig with validation parameters.

        Returns:
            OutputValidation with validation results.
        """
        video_path = str(Path(output_path).resolve())

        if not os.path.exists(video_path):
            return OutputValidation(
                valid=False,
                output_path=output_path,
                is_playable=False,
                errors=[f"Output file not found: {output_path}"],
                warnings=[],
                issues=["Output file does not exist"],
                actual_duration=0.0,
            )

        # Get video info via ffprobe
        duration_result = subprocess.run([
            self.ffprobe_path, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path
        ], capture_output=True, text=True)

        width_result = subprocess.run([
            self.ffprobe_path, "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate",
            "-of", "csv=p=0",
            video_path
        ], capture_output=True, text=True)

        try:
            actual_duration = float(duration_result.stdout.strip()) if duration_result.stdout.strip() else 0.0
        except ValueError:
            actual_duration = 0.0

        try:
            dims = width_result.stdout.strip().split(',')
            actual_width = int(dims[0]) if dims else 0
            actual_height = int(dims[1]) if len(dims) > 1 else 0
        except (ValueError, IndexError):
            actual_width, actual_height = 0, 0

        errors = []
        warnings = []

        # Get validation parameters from render_config
        target_width = render_config.width or 1080
        target_height = render_config.height or 1920
        target_duration = render_config.max_duration or 30.0

        # Check validation criteria
        width_match = actual_width == target_width
        height_match = actual_height == target_height
        duration_match = abs(actual_duration - target_duration) < 0.5  # 0.5s tolerance
        playable = actual_duration > 0

        return OutputValidation(
            valid=width_match and height_match and playable,
            output_path=output_path,
            correct_aspect_ratio=width_match and height_match,
            correct_duration=duration_match,
            correct_resolution=width_match and height_match,
            is_playable=playable,
            actual_duration=actual_duration,
            expected_duration=target_duration,
            file_size_bytes=os.path.getsize(video_path) if os.path.exists(video_path) else 0,
            warnings=warnings,
            errors=errors,
            issues=[] if playable else ["Video may not be playable"],
        )

    def _analyze_video(self, video_path: str) -> VideoAnalysis:
        """Analyze video for transformation decisions."""
        from .analyzer import VideoAnalyzer
        analyzer = VideoAnalyzer(self.ffmpeg_path, self.ffprobe_path)
        return analyzer.analyze(video_path)

    def _build_transform_filters(self, analysis: VideoAnalysis,
                                  target_resolution: Tuple[int, int],
                                  target_fps: Optional[float],
                                  preserve_content: bool) -> str:
        """Build FFmpeg filter chain for transformation."""
        filters = []

        target_w, target_h = target_resolution
        src_w, src_h = analysis.width, analysis.height

        # Handle rotation
        if analysis.rotation != 0 and analysis.rotation != 90:
            # Only rotate if significantly rotated (not 90 degree multiples)
            if analysis.rotation % 180 != 0:
                rotation_angle = -analysis.rotation
                filters.append(f"transpose=angle={rotation_angle}")

        # Calculate scaling based on content preservation preference
        src_aspect = src_w / src_h if src_h > 0 else 1.0
        target_aspect = target_w / target_h if target_h > 0 else 1.0

        if preserve_content:
            # Scale to fit, keeping as much content as possible
            if src_aspect > target_aspect:
                # Source is wider - scale by height
                scale_w = int(target_h * src_aspect)
                scale_h = target_h
            else:
                # Source is taller - scale by width
                scale_w = target_w
                scale_h = int(target_w / src_aspect)

            # Crop to target if content exceeded
            if scale_w > target_w or scale_h > target_h:
                # Need to crop
                crop_filter = f"scale={scale_w}:{scale_h},"
                crop_filter += f"crop={target_w}:{target_h}"
                filters.append(crop_filter)
            else:
                # Pad with black borders
                pad_filter = f"scale={scale_w}:{scale_h},"
                pad_filter += f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2"
                filters.append(pad_filter)
        else:
            # Simple stretch to fill (may distort)
            filters.append(f'scale={target_w}:{target_h}')

        # Frame rate conversion
        if target_fps and target_fps != analysis.fps:
            filters.append(f"fps={target_fps}")

        return ",".join(filters)

    def _build_transform_command(self, input_path: str, output_path: str,
                                  filter_chain: str,
                                  target_fps: Optional[float]) -> List[str]:
        """Build complete FFmpeg transformation command."""
        cmd = [
            self.ffmpeg_path,
            "-y",  # Overwrite output
            "-i", input_path,
            "-vf", filter_chain,
        ]

        # Video codec and quality
        if self.config.hwaccel:
            # Hardware accelerated encoding
            if self.config.hwaccel == "cuda":
                cmd.extend(["-c:v", "h264_nvenc" if "h264" in self.config.codec else "hevc_nvenc"])
            else:
                cmd.extend(["-c:v", "h264_qsv"] if "h264" in self.config.codec else "hevc_qsv")
        else:
            cmd.extend(["-c:v", self.config.codec])

        # Quality settings
        cmd.extend(["-preset", self.config.preset])
        if "264" in self.config.codec:
            cmd.extend(["-crf", str(self.config.crf)])
        cmd.extend(["-pix_fmt", self.config.pix_fmt])

        # Audio handling
        cmd.extend(["-c:a", "aac"])
        cmd.extend(["-b:a", "128k"])

        # Thread settings for performance
        cmd.extend(["-threads", "2"])

        # Output path
        cmd.append(output_path)

        return cmd

    def resize(self, video_path: str,
               target_width: int,
               target_height: int,
               maintain_aspect: bool = True,
               background_color: str = "black") -> str:
        """Resize video to target dimensions.

        Args:
            video_path: Input video path.
            target_width: Target width in pixels.
            target_height: Target height in pixels.
            maintain_aspect: Whether to maintain aspect ratio.
            background_color: Color for padding (if aspect ratio preserved).

        Returns:
            Path to resized video.
        """
        video_path = str(Path(video_path).resolve())

        temp_dir = Path("media/tmp/transforms")
        temp_dir.mkdir(parents=True, exist_ok=True)
        import time
        output_path = str(temp_dir / f"resized_{target_width}x{target_height}_{int(time.time() * 1000)}.mp4")

        if maintain_aspect:
            # Calculate scale and pad
            filter_str = f"scale={target_width}:{target_height}:force_original_aspect_ratio=decrease,pad={target_width}:{target_height}:(ow-iw)/2:(oh-ih)/2,setsar=1"
        else:
            filter_str = f"scale={target_width}:{target_height}"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", self.config.codec, "-preset", self.config.preset,
            "-crf", str(self.config.crf), "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Resize failed: {result.stderr}")

        return output_path

    def crop(self, video_path: str,
             crop_width: int,
             crop_height: int,
             x: int = 0,
             y: int = 0) -> str:
        """Crop video to specified region.

        Args:
            video_path: Input video path.
            crop_width: Crop width in pixels.
            crop_height: Crop height in pixels.
            x: X offset of crop region.
            y: Y offset of crop region.

        Returns:
            Path to cropped video.
        """
        video_path = str(Path(video_path).resolve())

        temp_dir = Path("media/tmp/transforms")
        temp_dir.mkdir(parents=True, exist_ok=True)
        import time
        output_path = str(temp_dir / f"cropped_{crop_width}x{crop_height}_{int(time.time() * 1000)}.mp4")

        filter_str = f"crop={crop_width}:{crop_height}:{x}:{y}"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", self.config.codec, "-preset", self.config.preset,
            "-crf", str(self.config.crf), "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Crop failed: {result.stderr}")

        return output_path

    def rotate(self, video_path: str, angle: int = 90) -> str:
        """Rotate video by specified angle.

        Args:
            video_path: Input video path.
            angle: Rotation angle in degrees (90, 180, 270).

        Returns:
            Path to rotated video.
        """
        video_path = str(Path(video_path).resolve())

        temp_dir = Path("media/tmp/transforms")
        temp_dir.mkdir(parents=True, exist_ok=True)
        import time
        output_path = str(temp_dir / f"rotated_{angle}_{int(time.time() * 1000)}.mp4")

        # Transpose angles: 90=1, 180=2, 270=3
        transpose_map = {90: 1, 180: 0, 270: 3}  # 0 means clockwise
        trans_angle = transpose_map.get(angle, 1)

        if angle == 180:
            filter_str = f"transpose={trans_angle},transpose={trans_angle}"
        elif angle != 90:
            filter_str = f"transpose={trans_angle}"
        else:
            filter_str = f"transpose=1"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", self.config.codec, "-preset", self.config.preset,
            "-crf", str(self.config.crf), "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Rotation failed: {result.stderr}")

        return output_path

    def pad(self, video_path: str,
            target_width: int,
            target_height: int,
            x: int = 0,
            y: int = 0,
            color: str = "black") -> str:
        """Pad video to target dimensions.

        Args:
            video_path: Input video path.
            target_width: Target width in pixels.
            target_height: Target height in pixels.
            x: X offset for padding.
            y: Y offset for padding.
            color: Padding color.

        Returns:
            Path to padded video.
        """
        video_path = str(Path(video_path).resolve())

        temp_dir = Path("media/tmp/transforms")
        temp_dir.mkdir(parents=True, exist_ok=True)
        import time
        output_path = str(temp_dir / f"padded_{target_width}x{target_height}_{int(time.time() * 1000)}.mp4")

        filter_str = f"pad={target_width}:{target_height}:{x}:{y}:{color}"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", self.config.codec, "-preset", self.config.preset,
            "-crf", str(self.config.crf), "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Padding failed: {result.stderr}")

        return output_path

    def apply_filter(self, video_path: str,
                     filter_string: str) -> str:
        """Apply a custom FFmpeg filter.

        Args:
            video_path: Input video path.
            filter_string: FFmpeg filter string.

        Returns:
            Path to filtered video.
        """
        video_path = str(Path(video_path).resolve())

        temp_dir = Path("media/tmp/transforms")
        temp_dir.mkdir(parents=True, exist_ok=True)
        import time
        output_path = str(temp_dir / f"filtered_{int(time.time() * 1000)}.mp4")

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_string,
            "-c:v", self.config.codec, "-preset", self.config.preset,
            "-crf", str(self.config.crf), "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Filter application failed: {result.stderr}")

        return output_path

    def convert_aspect_ratio(self, video_path: str,
                             target_aspect: Tuple[int, int] = (9, 16),
                             method: str = "fit") -> str:
        """Convert video to target aspect ratio.

        Args:
            video_path: Input video path.
            target_aspect: Target aspect ratio (width, height).
            method: "fit" to preserve content, "fill" to fill frame.

        Returns:
            Path to converted video.
        """
        video_path = str(Path(video_path).resolve())

        temp_dir = Path("media/tmp/transforms")
        temp_dir.mkdir(parents=True, exist_ok=True)
        import time
        output_path = str(temp_dir / f"aspect_{target_aspect[0]}x{target_aspect[1]}_{int(time.time() * 1000)}.mp4")

        target_w, target_h = target_aspect

        if method == "fit":
            # Scale to fit, pad to fill
            filter_str = f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2"
        else:
            # Scale to fill, crop if needed
            filter_str = f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,crop={target_w}:{target_h}"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", self.config.codec, "-preset", self.config.preset,
            "-crf", str(self.config.crf), "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Aspect ratio conversion failed: {result.stderr}")

        return output_path