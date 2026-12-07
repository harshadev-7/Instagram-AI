"""Video analysis module using FFmpeg and FFprobe.

This module provides video inspection capabilities including:
- Stream information extraction
- Duration and frame count
- Codec information
- Audio track analysis
"""

import subprocess
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List
import hashlib

from .models import VideoAnalysis, Scene


class VideoAnalyzer:
    """Analyzes video files using FFmpeg and FFprobe.

    This class provides comprehensive video analysis including:
    - Technical metadata extraction
    - Stream information
    - Codec details
    - File characteristics
    """

    def __init__(self, ffmpeg_path: str = "ffmpeg", ffprobe_path: str = "ffprobe"):
        """Initialize the video analyzer.

        Args:
            ffmpeg_path: Path to ffmpeg executable.
            ffprobe_path: Path to ffprobe executable.
        """
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path

    def analyze(self, video_path: str) -> VideoAnalysis:
        """Analyze a video file and return comprehensive metadata.

        Args:
            video_path: Path to the video file.

        Returns:
            VideoAnalysis object with video metadata.

        Raises:
            FileNotFoundError: If video file doesn't exist.
            ValueError: If video cannot be analyzed.
        """
        start_time = time.time()
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        # Get probe information
        probe_data = self._probe_video(video_path)

        # Get file size
        file_size = os.path.getsize(video_path)

        # Extract video stream info
        video_stream = self._get_video_stream(probe_data)
        audio_stream = self._get_audio_stream(probe_data)

        # Calculate frame count
        frame_count = int(video_stream.get('nb_frames', 0))
        if frame_count == 0:
            # Calculate frame count from duration and fps
            duration = float(video_stream.get('duration', video_stream.get('r_frame_rate', '0/1')))
            fps_str = video_stream.get('r_frame_rate', '0/1')
            if '/' in fps_str:
                num, den = map(int, fps_str.split('/'))
                fps = num / den if den > 0 else 0
            else:
                fps = float(fps_str)
            frame_count = int(duration * fps) if fps > 0 else 0

        analysis = VideoAnalysis(
            video_path=video_path,
            duration_seconds=float(video_stream.get('duration', 0)),
            width=int(video_stream.get('width', 0)),
            height=int(video_stream.get('height', 0)),
            fps=float(video_stream.get('r_frame_rate', '0/1').split('/')[0]) if '/' in video_stream.get('r_frame_rate', '0/1') else float(video_stream.get('r_frame_rate', 0)),
            codec=video_stream.get('codec_name', 'unknown'),
            bitrate=int(video_stream.get('bit_rate', 0)) if video_stream.get('bit_rate') else 0,
            frame_count=frame_count,
            audio_channels=int(audio_stream.get('channels', 0)) if audio_stream and audio_stream.get('channels') is not None else 0,
            audio_sample_rate=int(audio_stream.get('sample_rate', 0)) if audio_stream and audio_stream.get('sample_rate') is not None else 0,
            has_audio=audio_stream is not None,
            file_size_bytes=file_size,
            rotation=self._get_rotation(video_stream),
            color_space=video_stream.get('color_space', 'bgr'),
        )

        analysis.analysis_duration = time.time() - start_time

        return analysis

    def _probe_video(self, video_path: str) -> Dict[str, Any]:
        """Get detailed video information using ffprobe.

        Args:
            video_path: Path to video file.

        Returns:
            Probe data as dictionary.
        """
        cmd = [
            self.ffprobe_path,
            "-v", "error",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            "-show_chapters",
            video_path,
        ]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60
        )

        if result.returncode != 0:
            raise ValueError(f"FFprobe failed: {result.stderr}")

        return json.loads(result.stdout)

    def _get_video_stream(self, probe_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Extract video stream from probe data."""
        streams = probe_data.get('streams', [])
        for stream in streams:
            if stream.get('codec_type') == 'video':
                return stream
        return None

    def _get_audio_stream(self, probe_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Extract first audio stream from probe data."""
        streams = probe_data.get('streams', [])
        for stream in streams:
            if stream.get('codec_type') == 'audio':
                return stream
        return None

    def _get_rotation(self, video_stream: Dict[str, Any]) -> int:
        """Get rotation angle from video stream."""
        rotation = int(video_stream.get('side_data_list', [{}])[0].get('rotation', 0))
        # Normalize to 0, 90, 180, 270
        if rotation:
            rotation = int(round(rotation / 90) * 90) % 360
        return rotation

    def get_keyframes(self, video_path: str) -> List[Dict[str, float]]:
        """Get keyframe timestamps from video.

        Args:
            video_path: Path to video file.

        Returns:
            List of keyframes with timestamps.
        """
        cmd = [
            self.ffprobe_path,
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "frame=best_effort_timestamp_time",
            "-of", "csv=p=0",
            video_path,
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)

        if result.returncode != 0:
            return []

        keyframes = []
        for line in result.stdout.strip().split('\n'):
            if line:
                try:
                    keyframes.append({'timestamp': float(line)})
                except ValueError:
                    continue

        return keyframes

    def get_hash(self, video_path: str) -> str:
        """Get MD5 hash of a video file.

        Args:
            video_path: Path to video file.

        Returns:
            MD5 hash string.
        """
        hash_md5 = hashlib.md5()
        with open(video_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_md5.update(chunk)
        return hash_md5.hexdigest()

    def is_playable(self, video_path: str) -> bool:
        """Check if a video file is playable.

        Args:
            video_path: Path to video file.

        Returns:
            True if video can be decoded.
        """
        cmd = [
            self.ffmpeg_path,
            "-v", "error",
            "-i", video_path,
            "-t", "1",  # Decode only 1 second
            "-f", "null",
            "-"
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        return result.returncode == 0

    def get_thumbnail(self, video_path: str, output_path: str, timestamp: float = 0.0) -> bool:
        """Extract a thumbnail at a specific timestamp.

        Args:
            video_path: Path to video file.
            output_path: Path for output thumbnail.
            timestamp: Timestamp in seconds.

        Returns:
            True if thumbnail was extracted successfully.
        """
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-ss", str(timestamp),
            "-i", video_path,
            "-vframes", "1",
            "-q:v", "2",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        return result.returncode == 0