"""Frame-level analysis utilities for scene detection.

This module provides low-level frame analysis capabilities.
"""

from typing import Dict, Any, Optional
import math


class FrameAnalyzer:
    """Analyzes individual video frames for scene detection."""

    def compare_frames(self, frame1: Dict[str, Any], frame2: Dict[str, Any]) -> float:
        """Compare two frames and return a difference score.

        Score ranges from 0.0 (identical) to 1.0 (completely different).
        """
        try:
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

            # Resize for faster processing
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

    def calculate_histogram(self, frame: Dict[str, Any]) -> Dict[str, Any]:
        """Calculate color histogram for a frame."""
        try:
            import cv2
            import numpy as np

            img = cv2.imdecode(np.frombuffer(frame['data'], np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                return {'r': {}, 'g': {}, 'b': {}}

            # Calculate histograms for each channel
            r_hist = cv2.calcHist([img], [2], None, [256], [0, 256]).flatten()
            g_hist = cv2.calcHist([img], [1], None, [256], [0, 256]).flatten()
            b_hist = cv2.calcHist([img], [0], None, [256], [0, 256]).flatten()

            return {
                'r': {int(k): int(v) for k, v in enumerate(r_hist)},
                'g': {int(k): int(v) for k, v in enumerate(g_hist)},
                'b': {int(k): int(v) for k, v in enumerate(b_hist)},
            }

        except ImportError:
            return {'r': {}, 'g': {}, 'b': {}}