"""Scene detection module using frame difference analysis.

This module provides automatic scene detection capabilities using:
- Frame difference analysis
- Color histogram comparison
- Motion detection
"""

import subprocess
import json
import os
import math
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple, Dict, Any

from .models import Scene
from .config import SceneDetectionConfig


class SceneDetector:
    """Detects scenes within a video using frame analysis.

    Uses multiple techniques to identify scene changes:
    - Frame difference analysis for major cuts
    - Color histogram comparison
    - Motion activity analysis
    """

    def __init__(self, ffmpeg_path: str = "ffmpeg", ffprobe_path: str = "ffprobe", config: Optional[SceneDetectionConfig] = None):
        """Initialize the scene detector.

        Args:
            ffmpeg_path: Path to ffmpeg executable.
            ffprobe_path: Path to ffprobe executable.
            config: Scene detection configuration.
        """
        from .config import FFmpegConfig
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path
        self.config = config or SceneDetectionConfig()
        self._frame_cache: Dict[int, Dict[str, Any]] = {}

    def detect_scenes(self, video_path: str, threshold: Optional[float] = None, min_duration: Optional[float] = None) -> List[Scene]:
        """Detect all scenes in a video.

        Args:
            video_path: Path to video file.
            threshold: Scene change threshold (overrides config).
            min_duration: Minimum scene duration in seconds (overrides config).

        Returns:
            List of Scene objects with timing and metadata.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        # Get video duration
        duration = self._get_duration(video_path)

        # Sample frames at regular intervals
        sample_interval = 1.0 / self.config.sample_fps  # seconds per sample
        keyframes = self._find_keyframes(video_path)

        # Calculate frame timestamps for analysis
        frame_timestamps = self._get_analysis_timestamps(video_path, sample_interval)

        # Extract frames for comparison
        frames = self._extract_frames(video_path, frame_timestamps)

        # Get configurable parameters (allow override via parameters)
        scene_threshold = threshold if threshold is not None else self.config.threshold
        scene_min_duration = min_duration if min_duration is not None else self.config.min_duration

        # Detect scene changes
        scenes = []
        scene_start = 0.0
        last_change_time = 0.0

        for i in range(1, len(frames)):
            prev_frame = frames[i - 1]
            curr_frame = frames[i]
            prev_ts = frame_timestamps[i - 1]
            curr_ts = frame_timestamps[i]

            # Calculate frame difference
            diff_score = self._calculate_frame_diff(prev_frame, curr_frame)

            # Check for scene change
            if diff_score > scene_threshold:
                # Check minimum duration between scenes
                if curr_ts - last_change_time >= scene_min_duration:
                    scene_duration = curr_ts - scene_start
                    if scene_duration >= scene_min_duration:
                        scene = self._create_scene(
                            scene_start, curr_ts, prev_frame, curr_frame
                        )
                        scenes.append(scene)
                        last_change_time = curr_ts
                        scene_start = curr_ts
                else:
                    # Merge into current scene
                    scene_start = curr_ts

        # Add final scene
        final_duration = duration - scene_start
        if final_duration >= scene_min_duration:
            scene = self._create_scene(
                scene_start, duration, frames[-1], None
            )
            scenes.append(scene)

        # Filter and validate scenes
        filtered_scenes = self._filter_scenes(scenes)

        return filtered_scenes

    def _get_duration(self, video_path: str) -> float:
        """Get video duration in seconds."""
        cmd = [
            self.ffprobe_path,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path,
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0:
            return float(result.stdout.strip()) if result.stdout.strip() else 0.0
        return 0.0

    def _find_keyframes(self, video_path: str) -> List[float]:
        """Find keyframe timestamps in video."""
        cmd = [
            self.ffprobe_path,
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "frame=best_effort_timestamp_time,pict_type",
            "-of", "csv=p=0",
            video_path,
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            return []

        keyframes = []
        for line in result.stdout.strip().split('\n'):
            if line and ',' in line:
                parts = line.split(',')
                if len(parts) >= 2 and parts[1] == 'I':
                    try:
                        keyframes.append(float(parts[0]))
                    except ValueError:
                        continue

        return sorted(keyframes)

    def _get_analysis_timestamps(self, video_path: str, sample_interval: float) -> List[float]:
        """Get timestamps for frame sampling."""
        duration = self._get_duration(video_path)
        timestamps = []
        t = 0.0
        while t < duration:
            timestamps.append(t)
            t += sample_interval
        timestamps.append(duration - 0.001)  # Near the end
        return timestamps

    def _extract_frames(self, video_path: str, timestamps: List[float]) -> List[Dict[str, Any]]:
        """Extract frames at given timestamps for analysis."""
        frames = []
        temp_dir = Path("media/tmp/frames")
        temp_dir.mkdir(parents=True, exist_ok=True)

        for ts in timestamps:
            # Extract frame as raw image data
            frame_path = temp_dir / f"frame_{int(ts * 1000)}.png"

            cmd = [
                self.ffprobe_path.replace('ffprobe', 'ffmpeg'),
                "-y",
                "-ss", str(ts),
                "-i", video_path,
                "-vframes", "1",
                "-f", "image2",
                str(frame_path),
            ]

            subprocess.run(cmd, capture_output=True)

            if frame_path.exists():
                # Read frame data
                with open(frame_path, 'rb') as f:
                    frames.append({
                        'path': str(frame_path),
                        'data': f.read(),
                        'timestamp': ts,
                    })
                # Clean up
                frame_path.unlink()

        return frames

    def _calculate_frame_diff(self, frame1: Dict[str, Any], frame2: Dict[str, Any]) -> float:
        """Calculate difference between two frames.

        Uses multiple metrics:
        - Pixel difference
        - Color histogram comparison
        """
        from .frame_analyzer import FrameAnalyzer

        if not frame2:
            return 0.0

        analyzer = FrameAnalyzer()
        return analyzer.compare_frames(frame1, frame2)

    def _create_scene(self, start_time: float, end_time: float,
                      prev_frame: Dict[str, Any], curr_frame: Optional[Dict[str, Any]]) -> Scene:
        """Create a Scene object with metadata."""
        from .frame_analyzer import FrameAnalyzer

        analyzer = FrameAnalyzer()

        if prev_frame is not None:
            motion = analyzer.calculate_motion(prev_frame)
            energy = analyzer.calculate_energy(prev_frame)
            color_temp = analyzer.get_color_temperature(prev_frame)
        else:
            motion = 0.0
            energy = 0.5
            color_temp = "unknown"

        return Scene(
            start_time=start_time,
            end_time=end_time,
            confidence=0.8,
            visual_energy=energy,
            motion_amount=motion,
            color_temperature=color_temp,
        )

    def _filter_scenes(self, scenes: List[Scene]) -> List[Scene]:
        """Filter and merge scenes based on configuration."""
        if not scenes:
            return []

        filtered = []
        for scene in scenes:
            duration = scene.end_time - scene.start_time

            # Skip scenes too short
            if duration < self.config.min_duration:
                continue

            # Cap maximum scene duration
            if duration > self.config.max_duration:
                scene.end_time = scene.start_time + self.config.max_duration
                scene.duration = self.config.max_duration

            # Skip high motion scenes if configured
            if self.config.exclude_high_motion and scene.motion_amount > self.config.motion_exclusion_threshold:
                continue

            filtered.append(scene)

        return filtered

    def detect_transitions(self, scenes: List[Scene]) -> List[Tuple[float, str]]:
        """Detect transitions between scenes.

        Returns:
            List of (timestamp, transition_type) tuples.
        """
        transitions = []

        for i in range(1, len(scenes)):
            prev_scene = scenes[i - 1]
            curr_scene = scenes[i]

            # Check for fade, cut, dissolve, etc.
            transition_time = prev_scene.end_time
            transition_type = self._classify_transition(prev_scene, curr_scene)
            transitions.append((transition_time, transition_type))

        return transitions

    def _classify_transition(self, prev_scene: Scene, curr_scene: Scene) -> str:
        """Classify the type of transition between scenes."""
        # Simple heuristic based on visual energy and motion
        if abs(prev_scene.visual_energy - curr_scene.visual_energy) > 0.5:
            return "fade"
        elif prev_scene.motion_amount > 0.5 and curr_scene.motion_amount > 0.5:
            return "cut"
        elif prev_scene.color_temperature != curr_scene.color_temperature:
            return "dissolve"
        else:
            return "cut"


class FrameAnalyzer:
    """Analyzes individual frames for scene detection."""

    def compare_frames(self, frame1: Dict[str, Any], frame2: Dict[str, Any]) -> float:
        """Compare two frames and return a difference score.

        Score ranges from 0.0 (identical) to 1.0 (completely different).
        """
        try:
            # Use OpenCV if available, otherwise fall back to simple comparison
            import cv2
            import numpy as np

            # Decode images
            img1 = cv2.imdecode(np.frombuffer(frame1['data'], np.uint8), cv2.IMREAD_COLOR)
            img2 = cv2.imdecode(np.frombuffer(frame2['data'], np.uint8), cv2.IMREAD_COLOR)

            if img1 is None or img2 is None:
                return 0.0

            # Resize for faster comparison
            h, w = min(img1.shape[0], 240), min(img1.shape[1], 426)
            img1_small = cv2.resize(img1, (w, h))
            img2_small = cv2.resize(img2, (w, h))

            # Calculate frame difference
            diff = cv2.absdiff(img1_small, img2_small)
            diff_score = np.mean(diff) / 255.0

            return float(diff_score)

        except ImportError:
            # Fallback: byte-level comparison
            if 'data' in frame1 and 'data' in frame2:
                # Simple byte difference (very approximate)
                min_len = min(len(frame1['data']), len(frame2['data']))
                diff = sum(1 for i in range(min_len) if frame1['data'][i] != frame2['data'][i])
                return diff / max(len(frame1['data']), len(frame2['data']), 1)
            return 0.0

    def calculate_motion(self, frame: Dict[str, Any]) -> float:
        """Calculate motion amount in a frame."""
        try:
            import cv2
            import numpy as np

            img = cv2.imdecode(np.frombuffer(frame['data'], np.uint8), cv2.IMREAD_GRAYSCALE)
            if img is None:
                return 0.0

            # Calculate optical flow approximation
            h, w = min(img.shape[0], 240), min(img.shape[1], 426)
            img_small = cv2.resize(img, (w, h))

            # Use Sobel operator for edge detection (proxy for motion)
            sobelx = cv2.Sobel(img_small, cv2.CV_64F, 1, 0, ksize=3)
            sobely = cv2.Sobel(img_small, cv2.CV_64F, 0, 1, ksize=3)
            motion = np.mean(np.sqrt(sobelx**2 + sobely**2)) / 255.0

            return float(min(motion, 1.0))

        except ImportError:
            return 0.0

    def calculate_energy(self, frame: Dict[str, Any]) -> float:
        """Calculate visual energy of a frame (brightness, contrast)."""
        try:
            import cv2
            import numpy as np

            img = cv2.imdecode(np.frombuffer(frame['data'], np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                return 0.5

            # Convert to grayscale for brightness
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

            # Brightness (mean pixel value)
            brightness = np.mean(gray) / 255.0

            # Contrast (standard deviation)
            contrast = np.std(gray) / 255.0

            # Combine metrics
            energy = (brightness + contrast) / 2.0
            return float(min(energy, 1.0))

        except ImportError:
            return 0.5

    def get_color_temperature(self, frame: Dict[str, Any]) -> str:
        """Estimate color temperature of a frame."""
        try:
            import cv2
            import numpy as np

            img = cv2.imdecode(np.frombuffer(frame['data'], np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                return "unknown"

            # Sample center region
            h, w = img.shape[:2]
            center = img[h//2-50:h//2+50, w//2-50:w//2+50]

            # Calculate average BGR values
            avg_b = np.mean(center[:, :, 0])
            avg_g = np.mean(center[:, :, 1])
            avg_r = np.mean(center[:, :, 2])

            # Simple heuristic
            if avg_r > avg_b + 20:
                return "warm"
            elif avg_b > avg_r + 20:
                return "cool"
            else:
                return "neutral"

        except ImportError:
            return "unknown"