"""Color grading module for video editing.

This module provides color grading capabilities including:
- LUT application
- Color correction
- Style-based grading
- Auto color balancing
"""

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, Dict, Any, Tuple, List
from dataclasses import dataclass

from .models import ColorGrade, EditStyle
from .config import FFmpegConfig, ColorGradingConfig
from backend.common import get_paths


class ColorGrader:
    """Applies color grading to videos.

    Supports:
    - Manual color grade parameters
    - Preset styles
    - LUT (Look-Up Table) application
    - Auto color balancing
    """

    def __init__(self, ffmpeg_path: str = "ffmpeg",
                 config: Optional[ColorGradingConfig] = None):
        """Initialize the color grader.

        Args:
            ffmpeg_path: Path to ffmpeg executable.
            config: Color grading configuration.
        """
        from .config import FFmpegConfig
        self.ffmpeg_path = ffmpeg_path
        self.config = config or ColorGradingConfig()

    def grade(self, video_path: str,
              color_grade: ColorGrade,
              output_path: Optional[str] = None) -> str:
        """Apply color grading to video.

        Args:
            video_path: Input video path.
            color_grade: Color grading parameters.
            output_path: Output path.

        Returns:
            Path to color graded video.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.grading_temp
            import time
            output_path = str(temp_dir / f"graded_{int(time.time() * 1000)}.mp4")

        # Build color grading filter
        filter_str = self._build_color_filter(color_grade)

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Color grading failed: {result.stderr}")

        return output_path

    def _build_color_filter(self, grade: ColorGrade) -> str:
        """Build FFmpeg color grading filter chain."""
        filters = []

        # Brightness/Contrast
        if grade.brightness != 0 or grade.contrast != 0:
            # eq filter: brightness -1 to 1, contrast 0 to 10
            brightness = grade.brightness  # -1 to 1
            contrast = 1.0 + grade.contrast  # 0 to 10, centered at 1
            filters.append(f"eq=brightness={brightness}:contrast={contrast}")

        # Saturation
        if grade.saturation != 0:
            # saturation in eq: 0 to 3, 1 is normal
            sat = 1.0 + grade.saturation
            filters.append(f"eq=saturation={sat}")

        # Hue shift
        if grade.hue_shift != 0:
            # hue in degrees, -180 to 180
            filters.append(f"hue=h={grade.hue_shift}")

        # Gamma
        if grade.gamma != 1.0:
            filters.append(f"eq=gamma={grade.gamma}")

        # Exposure
        if grade.exposure != 0:
            # exposure in stops, roughly -10 to 10
            # Use curves for exposure
            exp = grade.exposure
            if exp > 0:
                # Positive exposure - lift midtones
                filters.append(f"curves=all='0/0 0.5/{0.5 + exp * 0.1} 1/1'")
            else:
                # Negative exposure - lower midtones
                filters.append(f"curves=all='0/0 0.5/{0.5 + exp * 0.1} 1/1'")

        # Color temperature (warm/cool)
        if grade.temperature != 0:
            temp = grade.temperature  # -1 to 1
            if temp > 0:
                # Warmer - more red, less blue
                filters.append(f"colorbalance=rs=0.303:gs=0.587:bs=0.114")
            else:
                # Cooler - more blue, less red
                filters.append(f"colorbalance=rs=0.114:gs=0.587:bs=0.303")

        # Tint (magenta/green)
        if grade.tint != 0:
            tint = grade.tint  # -1 to 1
            if tint > 0:
                # Magenta tint
                filters.append(f"colorbalance=rs=0.3:gs=0.4:bs=0.3")
            else:
                # Green tint
                filters.append(f"colorbalance=rs=0.2:gs=0.6:bs=0.2")

        if not filters:
            return "null"

        return ",".join(filters)

    def apply_style(self, video_path: str,
                    style: EditStyle,
                    intensity: float = 1.0,
                    output_path: Optional[str] = None) -> str:
        """Apply a preset style to video.

        Args:
            video_path: Input video path.
            style: Edit style to apply.
            intensity: Style intensity (0.0 to 1.0).
            output_path: Output path.

        Returns:
            Path to styled video.
        """
        # Get preset for style
        preset = self.config.presets.get(style.value, {})

        if not preset:
            # Fallback to default
            preset = self.config.presets.get("default", {})

        # Create color grade from preset
        grade = ColorGrade(
            brightness=preset.get("brightness", 0) * intensity,
            contrast=preset.get("contrast", 0) * intensity,
            saturation=preset.get("saturation", 0) * intensity,
        )

        return self.grade(video_path, grade, output_path)

    def apply_lut(self, video_path: str,
                  lut_path: str,
                  intensity: float = 1.0,
                  output_path: Optional[str] = None) -> str:
        """Apply a LUT (Look-Up Table) to video.

        Args:
            video_path: Input video path.
            lut_path: Path to .cube or .3dl LUT file.
            intensity: LUT intensity (0.0 to 1.0).
            output_path: Output path.

        Returns:
            Path to LUT-applied video.
        """
        video_path = str(Path(video_path).resolve())
        lut_path = str(Path(lut_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if not os.path.exists(lut_path):
            raise FileNotFoundError(f"LUT file not found: {lut_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.grading_temp
            import time
            output_path = str(temp_dir / f"lut_{int(time.time() * 1000)}.mp4")

        # Build LUT filter
        if intensity < 1.0:
            filter_str = f"lut3d={lut_path},mix=1:{intensity}"
        else:
            filter_str = f"lut3d={lut_path}"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"LUT application failed: {result.stderr}")

        return output_path

    def auto_balance(self, video_path: str,
                      output_path: Optional[str] = None) -> str:
        """Auto-balance color (white balance, exposure, contrast).

        Uses FFmpeg's color correction filters.

        Args:
            video_path: Input video path.
            output_path: Output path.

        Returns:
            Path to auto-balanced video.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.grading_temp
            import time
            output_path = str(temp_dir / f"autobalance_{int(time.time() * 1000)}.mp4")

        # Use auto white balance and normalize
        filter_str = "colorcorrect,normalize"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Auto balance failed: {result.stderr}")

        return output_path

    def match_color(self, video_path: str,
                     reference_path: str,
                     output_path: Optional[str] = None) -> str:
        """Match video color to reference video.

        Args:
            video_path: Input video path.
            reference_path: Reference video path.
            output_path: Output path.

        Returns:
            Path to color-matched video.
        """
        video_path = str(Path(video_path).resolve())
        reference_path = str(Path(reference_path).resolve())

        if not os.path.exists(video_path) or not os.path.exists(reference_path):
            raise FileNotFoundError("Video or reference file not found")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.grading_temp
            import time
            output_path = str(temp_dir / f"colormatch_{int(time.time() * 1000)}.mp4")

        # Use colormatrix filter to match colors
        # This is a simplified approach - full color matching would need more complex analysis
        filter_str = "colormatrix=bt709:bt601"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Color matching failed: {result.stderr}")

        return output_path

    def create_grade_from_style(self, style: EditStyle, intensity: float = 1.0) -> ColorGrade:
        """Create ColorGrade object from style preset.

        Args:
            style: Edit style.
            intensity: Intensity multiplier.

        Returns:
            ColorGrade object.
        """
        preset = self.config.presets.get(style.value, {})

        return ColorGrade(
            brightness=preset.get("brightness", 0) * intensity,
            contrast=preset.get("contrast", 0) * intensity,
            saturation=preset.get("saturation", 0) * intensity,
        )

    def adjust_skin_tones(self, video_path: str,
                           output_path: Optional[str] = None) -> str:
        """Adjust skin tones to look natural.

        Uses selective color correction.

        Args:
            video_path: Input video path.
            output_path: Output path.

        Returns:
            Path to skin-tone adjusted video.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.grading_temp
            import time
            output_path = str(temp_dir / f"skintone_{int(time.time() * 1000)}.mp4")

        # Use selective color for skin tone adjustment
        filter_str = "selectivecolor=reds=0.0:0.1:0.0:0.0:yellows=0.0:0.0:0.1:0.0"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Skin tone adjustment failed: {result.stderr}")

        return output_path