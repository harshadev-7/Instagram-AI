#!/usr/bin/env python
"""Run end-to-end test for Instagram Reel creation."""

import os
import sys
import subprocess
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

def create_test_video():
    """Create a 5-second test video using FFmpeg lavfi."""
    output_path = "media/test_inputs/test_reel_5s.mp4"
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=5",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        output_path
    ]

    print(f"Creating test video: {output_path}")
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)

    if result.returncode == 0:
        size = os.path.getsize(output_path)
        print(f"Test video created successfully: {output_path} ({size} bytes)")
        return True
    else:
        print(f"Failed to create test video: {result.stderr}")
        return False

def run_tests():
    """Run the end-to-end tests."""
    if not create_test_video():
        print("Cannot run tests without test video")
        return False

    # Run pytest on the e2e test
    test_file = "tests/video_editor/test_e2e_reel.py"
    if not os.path.exists(test_file):
        print(f"Test file not found: {test_file}")
        return False

    cmd = [sys.executable, "-m", "pytest", test_file, "-v", "--tb=short", "-x"]
    print(f"Running: {' '.join(cmd)}")

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    print(result.stdout)
    if result.stderr:
        print("STDERR:", result.stderr)

    return result.returncode == 0

if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)