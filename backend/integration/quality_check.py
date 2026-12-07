"""Quality checking module using FFprobe.

This module provides video quality validation using real FFmpeg/FFprobe
to ensure output videos meet Instagram requirements.
"""

import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List

from .models import QualityResult
from .config import IntegrationConfig, QualityCriteria


class QualityChecker:
    """Validates video output quality using FFprobe.

    This class uses real FFprobe to analyze video files and validate
    them against Instagram requirements and quality criteria.
    """

    def __init__(self, config: Optional[IntegrationConfig] = None):
        """Initialize the quality checker.

        Args:
            config: Integration configuration with FFmpeg paths and criteria.
        """
        from .config import get_config
        self.config = config or get_config()
        self.ffmpeg_path = self.config.ffmpeg_paths.ffmpeg
        self.ffprobe_path = self.config.ffmpeg_paths.ffprobe
        self.criteria = QualityCriteria(**self.config.quality_criteria.model_dump() if hasattr(self.config.quality_criteria, 'model_dump') else self.config.quality_criteria.__dict__)

    def validate(self, video_path: Path, custom_criteria: Optional[QualityCriteria] = None) -> QualityResult:
        """Validate a video file against quality criteria.

        Args:
            video_path: Path to the video file to validate.
            custom_criteria: Optional custom quality criteria to use.

        Returns:
            QualityResult with validation details.
        """
        start_time = time.time()
        criteria = custom_criteria or self.criteria

        result = QualityResult(output_path=video_path)

        # Check file exists
        if not video_path.exists():
            result.valid = False
            result.errors.append(f"Video file does not exist: {video_path}")
            result.validation_time = time.time() - start_time
            return result

        # Check file size
        result.file_size_bytes = video_path.stat().st_size
        if result.file_size_bytes < criteria.min_file_size:
            result.warnings.append(f"File size {result.file_size_bytes} bytes is below minimum {criteria.min_file_size}")

        # Analyze with FFprobe
        try:
            analysis = self._analyze_video(video_path)
        except Exception as e:
            result.valid = False
            result.errors.append(f"FFprobe analysis failed: {str(e)}")
            result.validation_time = time.time() - start_time
            return result

        result.actual_duration = analysis.get('duration', 0.0)
        result.actual_resolution = (analysis.get('width', 0), analysis.get('height', 0))
        result.actual_fps = analysis.get('fps', 0.0)
        result.actual_codec = analysis.get('codec', '').lower()
        result.actual_audio_codec = analysis.get('audio_codec', '').lower()

        result.has_audio = analysis.get('has_audio', False)

        # Check duration
        if not (criteria.min_duration <= result.actual_duration <= criteria.max_duration):
            if result.actual_duration < criteria.min_duration:
                result.warnings.append(f"Duration {result.actual_duration:.1f}s is below minimum {criteria.min_duration}s")
            else:
                result.errors.append(f"Duration {result.actual_duration:.1f}s exceeds maximum {criteria.max_duration}s")
            result.correct_duration = False
        else:
            result.correct_duration = True

        # Check resolution
        width, height = result.actual_resolution
        if not (criteria.min_width <= width <= criteria.max_width and
                criteria.min_height <= height <= criteria.max_height):
            result.errors.append(f"Resolution {width}x{height} outside acceptable range")
            result.correct_resolution = False
        else:
            result.correct_resolution = True

        # Check aspect ratio
        if height > 0:
            actual_ratio = width / height
            target_ratio = criteria.target_aspect_ratio[0] / criteria.target_aspect_ratio[1]
            if abs(actual_ratio - target_ratio) > criteria.aspect_ratio_tolerance:
                result.warnings.append(
                    f"Aspect ratio {actual_ratio:.3f} differs from target {target_ratio:.3f}"
                )
            else:
                result.correct_aspect_ratio = True

        # Check codec
        if result.actual_codec and result.actual_codec not in criteria.required_codecs:
            result.warnings.append(f"Video codec '{result.actual_codec}' may not be optimal for Instagram")

        # Check audio
        if not result.has_audio:
            result.warnings.append("Video has no audio track")
        elif result.actual_audio_codec and result.actual_audio_codec not in criteria.required_audio_codecs:
            result.warnings.append(f"Audio codec '{result.actual_audio_codec}' may need conversion")

        # Check FPS
        if not (criteria.min_fps <= result.actual_fps <= criteria.max_fps):
            result.warnings.append(f"FPS {result.actual_fps:.1f} outside optimal range {criteria.min_fps}-{criteria.max_fps}")

        # Check if playable
        result.is_playable = self._check_playable(video_path)

        # Determine overall validity
        result.valid = len(result.errors) == 0
        result.validation_time = time.time() - start_time

        return result

    def _analyze_video(self, video_path: Path) -> Dict[str, Any]:
        """Analyze video using FFprobe.

        Args:
            video_path: Path to video file.

        Returns:
            Dictionary with video analysis data.
        """
        cmd = [
            self.ffprobe_path,
            "-v", "error",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60
        )

        if result.returncode != 0:
            raise ValueError(f"FFprobe failed: {result.stderr}")

        import json
        probe_data = json.loads(result.stdout)

        video_stream = None
        audio_stream = None

        for stream in probe_data.get('streams', []):
            if stream.get('codec_type') == 'video' and video_stream is None:
                video_stream = stream
            elif stream.get('codec_type') == 'audio' and audio_stream is None:
                audio_stream = stream

        # Extract duration from format or video stream
        duration = 0.0
        if 'format' in probe_data and 'duration' in probe_data['format']:
            duration = float(probe_data['format']['duration'])
        elif video_stream and 'duration' in video_stream:
            duration = float(video_stream['duration'])
        elif video_stream and 'r_frame_rate' in video_stream:
            # Calculate from frame rate
            fps_str = video_stream['r_frame_rate']
            if '/' in fps_str:
                num, den = map(int, fps_str.split('/'))
                fps = num / den if den > 0 else 0
            else:
                fps = float(fps_str)
            frame_count = int(video_stream.get('nb_frames', 0))
            duration = frame_count / fps if fps > 0 else 0.0

        # Calculate FPS
        fps = 0.0
        if video_stream:
            if 'r_frame_rate' in video_stream:
                fps_str = video_stream['r_frame_rate']
                if '/' in fps_str:
                    num, den = map(int, fps_str.split('/'))
                    fps = num / den if den > 0 else 0
                else:
                    fps = float(fps_str)

        return {
            'duration': duration,
            'width': int(video_stream.get('width', 0)) if video_stream else 0,
            'height': int(video_stream.get('height', 0)) if video_stream else 0,
            'codec': video_stream.get('codec_name', '') if video_stream else '',
            'fps': fps,
            'bit_rate': int(video_stream.get('bit_rate', 0)) if video_stream and video_stream.get('bit_rate') else 0,
            'has_audio': audio_stream is not None,
            'audio_codec': audio_stream.get('codec_name', '') if audio_stream else '',
        }

    def _check_playable(self, video_path: Path) -> bool:
        """Check if video is playable by decoding 1 second.

        Args:
            video_path: Path to video file.

        Returns:
            True if video can be decoded.
        """
        cmd = [
            self.ffmpeg_path,
            "-v", "error",
            "-i", str(video_path),
            "-t", "1",  # Decode only 1 second
            "-f", "null",
            "-"
        ]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30
        )

        return result.returncode == 0

    def get_video_info(self, video_path: Path) -> Dict[str, Any]:
        """Get detailed video information.

        Args:
            video_path: Path to video file.

        Returns:
            Dictionary with video details.
        """
        return self._analyze_video(video_path)

    def check_aspect_ratio(self, video_path: Path) -> float:
        """Get aspect ratio of a video.

        Args:
            video_path: Path to video file.

        Returns:
            Aspect ratio as width/height.
        """
        analysis = self._analyze_video(video_path)
        height = analysis.get('height', 0)
        if height == 0:
            return 0.0
        return analysis.get('width', 0) / height