#!/usr/bin/env python
"""Create a 5-second test video using FFmpeg lavfi."""

import subprocess
import os

def create_test_video():
    """Create a 5-second test video for end-to-end testing."""
    output_path = "media/test_inputs/test_reel_5s.mp4"

    # Ensure directories exist
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    # FFmpeg command to create test video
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
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode == 0:
        print(f"Test video created successfully: {output_path}")
        # Verify the file exists and has content
        size = os.path.getsize(output_path)
        print(f"File size: {size} bytes")
        return True
    else:
        print(f"Failed to create test video: {result.stderr}")
        return False

if __name__ == "__main__":
    create_test_video()