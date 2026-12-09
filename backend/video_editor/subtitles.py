"""Subtitle/caption generation module.

This module provides subtitle generation and rendering capabilities including:
- Automatic speech recognition (ASR) integration
- Subtitle file parsing (SRT, VTT, ASS)
- Subtitle styling and positioning
- Burn-in rendering
"""

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, List, Dict, Any, Union
from dataclasses import dataclass

from .models import Subtitle
from .config import SubtitleConfig
from backend.common import get_paths


class SubtitleGenerator:
    """Generates and renders subtitles/captions for videos.

    Supports:
    - SRT/VTT/ASS subtitle files
    - Automatic caption generation (requires external ASR)
    - Custom styling and positioning
    - Burn-in rendering
    """

    def __init__(self, ffmpeg_path: str = "ffmpeg",
                 config: Optional[SubtitleConfig] = None):
        """Initialize the subtitle generator.

        Args:
            ffmpeg_path: Path to ffmpeg executable.
            config: Subtitle configuration.
        """
        from .config import FFmpegConfig
        self.ffmpeg_path = ffmpeg_path
        self.config = config or SubtitleConfig()

    def burn_subtitles(self, video_path: str,
                       subtitle_path: str,
                       output_path: Optional[str] = None,
                       style_override: Optional[Dict[str, Any]] = None) -> str:
        """Burn subtitles into video (hardcode them).

        Args:
            video_path: Input video path.
            subtitle_path: Subtitle file path (SRT, VTT, ASS).
            output_path: Output path.
            style_override: Optional style overrides.

        Returns:
            Path to video with burned-in subtitles.
        """
        video_path = str(Path(video_path).resolve())
        subtitle_path = str(Path(subtitle_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if not os.path.exists(subtitle_path):
            raise FileNotFoundError(f"Subtitle file not found: {subtitle_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.subtitles_temp
            import time
            output_path = str(temp_dir / f"subtitled_{int(time.time() * 1000)}.mp4")

        # Build subtitle filter
        filter_str = self._build_subtitle_filter(subtitle_path, style_override)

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
            raise RuntimeError(f"Subtitle burning failed: {result.stderr}")

        return output_path

    def _build_subtitle_filter(self, subtitle_path: str,
                               style_override: Optional[Dict[str, Any]] = None) -> str:
        """Build FFmpeg subtitle filter with styling."""
        # Convert path for FFmpeg (escape colons on Windows)
        sub_path = subtitle_path.replace(":", r"\:")
        sub_path = sub_path.replace("\\", "/")

        style = style_override or {}
        font = style.get("font", self.config.font)
        font_size = style.get("font_size", int(self.config.font_size_ratio * 1080))  # Assume 1080p
        position = style.get("position", self.config.position)
        outline_size = style.get("outline_size", self.config.outline_size)
        outline_color = style.get("outline_color", self.config.outline_color)
        font_color = style.get("font_color", self.config.font_color)
        bg_alpha = style.get("background_alpha", self.config.background_alpha)

        # Build force_style string for subtitles filter
        force_style_parts = [
            f"FontName={font}",
            f"FontSize={font_size}",
            f"PrimaryColour={self._color_to_ass(font_color)}",
            f"Outline={outline_size}",
            f"OutlineColour={self._color_to_ass(outline_color)}",
            f"BackColour={self._color_to_ass('000000', bg_alpha)}",
        ]

        # Position mapping
        pos_map = {
            "bottom": "Alignment=2",
            "top": "Alignment=8",
            "center": "Alignment=5",
        }
        force_style_parts.append(pos_map.get(position, "Alignment=2"))

        force_style = ",".join(force_style_parts)

        return f"subtitles='{sub_path}':force_style='{force_style}'"

    def _color_to_ass(self, color: str, alpha: float = 1.0) -> str:
        """Convert color to ASS format (BBGGRR&HBBGGRR&HBBGGRR)."""
        # ASS format: &HBBGGRR&HBBGGRR&HBBGGRR (Blue, Green, Red with alpha)
        # Simple hex color conversion
        color = color.lstrip('#')
        if len(color) == 6:
            r = color[0:2]
            g = color[2:4]
            b = color[4:6]
            alpha_hex = format(int(alpha * 255), '02X')
            return f"&H{alpha_hex}{b}{g}{r}"
        return "&HFF000000"  # Default black

    def generate_subtitles_from_text(self, text: str,
                                      duration: float,
                                      output_path: Optional[str] = None) -> str:
        """Generate simple SRT subtitle from text.

        Args:
            text: Subtitle text.
            duration: Duration in seconds.
            output_path: Output SRT file path.

        Returns:
            Path to generated SRT file.
        """
        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.subtitles_temp
            import time
            output_path = str(temp_dir / f"generated_{int(time.time() * 1000)}.srt")

        # Simple single-subtitle SRT
        srt_content = f"""1
00:00:00,000 --> 00:00:{int(duration):02d},000
{text}
"""

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(srt_content)

        return output_path

    def generate_subtitles_from_segments(self, segments: List[Dict[str, Any]],
                                          output_path: Optional[str] = None) -> str:
        """Generate SRT from timed segments.

        Args:
            segments: List of dicts with 'start', 'end', 'text' keys.
            output_path: Output SRT file path.

        Returns:
            Path to generated SRT file.
        """
        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.subtitles_temp
            import time
            output_path = str(temp_dir / f"generated_{int(time.time() * 1000)}.srt")

        def format_time(seconds: float) -> str:
            """Convert seconds to SRT time format."""
            hours = int(seconds // 3600)
            minutes = int((seconds % 3600) // 60)
            secs = int(seconds % 60)
            millis = int((seconds % 1) * 1000)
            return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

        srt_lines = []
        for i, seg in enumerate(segments, 1):
            start = format_time(seg.get('start', 0))
            end = format_time(seg.get('end', seg.get('start', 0) + 3))
            text = seg.get('text', '')
            srt_lines.append(f"{i}")
            srt_lines.append(f"{start} --> {end}")
            srt_lines.append(text)
            srt_lines.append("")

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(srt_lines))

        return output_path

    def create_styled_subtitles(self, subtitles: List[Subtitle],
                                 output_path: Optional[str] = None) -> str:
        """Create ASS subtitle file with custom styling.

        Args:
            subtitles: List of Subtitle objects.
            output_path: Output ASS file path.

        Returns:
            Path to generated ASS file.
        """
        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.subtitles_temp
            import time
            output_path = str(temp_dir / f"styled_{int(time.time() * 1000)}.ass")

        # ASS header with styles
        ass_header = f"""[Script Info]
Title: Generated Subtitles
ScriptType: v4.00+
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{self.config.font},{int(self.config.font_size_ratio * 1920)},{self._color_to_ass(self.config.font_color)},{self._color_to_ass('000000')},{self._color_to_ass(self.config.outline_color)},{self._color_to_ass('000000', self.config.background_alpha)},0,0,0,0,100,100,0,0,1,{self.config.outline_size},0,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

        def format_ass_time(seconds: float) -> str:
            """Convert seconds to ASS time format (H:MM:SS.cc)."""
            hours = int(seconds // 3600)
            minutes = int((seconds % 3600) // 60)
            secs = seconds % 60
            return f"{hours}:{minutes:02d}:{secs:05.2f}"

        events = []
        for sub in subtitles:
            start = format_ass_time(sub.start_time)
            end = format_ass_time(sub.end_time)
            # Escape special characters
            text = sub.text.replace('\n', '\\N').replace('{', '\\{').replace('}', '\\}')
            events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(ass_header + '\n'.join(events))

        return output_path

    def auto_caption(self, video_path: str,
                     language: str = "en",
                     model_size: str = "base",
                     output_path: Optional[str] = None,
                     word_level_timestamps: bool = True) -> Optional[str]:
        """Generate captions using automatic speech recognition (Whisper).

        This method uses OpenAI Whisper for speech-to-text transcription.
        Requires whisper to be installed: pip install openai-whisper

        Args:
            video_path: Input video path.
            language: Language code (e.g., 'en', 'es', 'fr', 'auto' for auto-detect).
            model_size: Whisper model size ('tiny', 'base', 'small', 'medium', 'large', 'large-v2', 'large-v3').
                       Larger models are more accurate but slower.
            output_path: Output subtitle file path (SRT format).
            word_level_timestamps: Whether to include word-level timestamps (Whisper default).

        Returns:
            Path to generated subtitle file, or None if ASR not available.

        Raises:
            RuntimeError: If Whisper transcription fails.
            FileNotFoundError: If video file not found.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.subtitles_temp
            import time
            output_path = str(temp_dir / f"auto_caption_{int(time.time() * 1000)}.srt")

        # Extract audio for better transcription quality
        audio_path = self.extract_audio_for_asr(video_path)

        try:
            # 1) Try OpenAI whisper Python module if installed
            try:
                import whisper

                model = whisper.load_model(model_size)
                result = model.transcribe(
                    audio_path,
                    language=language if language != "auto" else None,
                    word_timestamps=word_level_timestamps,
                    verbose=False
                )
                segments = [
                    {
                        'start': seg['start'],
                        'end': seg['end'],
                        'text': seg['text'].strip()
                    }
                    for seg in result.get('segments', [])
                ]
                return self.generate_subtitles_from_segments(segments, output_path)
            except ImportError:
                pass

            # 2) Use faster-whisper (CTranslate2) when installed
            try:
                from faster_whisper import WhisperModel

                model = WhisperModel(model_size, device="cpu", compute_type="int8")
                segs_iter, _ = model.transcribe(
                    audio_path,
                    language=None if language == "auto" else language,
                    word_timestamps=word_level_timestamps,
                )
                segments = [
                    {
                        'start': float(seg.start),
                        'end': float(seg.end),
                        'text': seg.text.strip(),
                    }
                    for seg in segs_iter
                    if seg.text and seg.text.strip()
                ]
                return self.generate_subtitles_from_segments(segments, output_path)
            except ImportError:
                pass

            # 3) Fallback to command-line whisper if installed globally
            return self._auto_caption_cli(video_path, language, model_size, output_path)

        except Exception as e:
            raise RuntimeError(f"Whisper transcription failed: {e}")
        finally:
            # Clean up temporary audio file
            try:
                os.remove(audio_path)
            except OSError:
                pass

    def _auto_caption_cli(self, video_path: str,
                          language: str = "en",
                          model_size: str = "base",
                          output_path: Optional[str] = None) -> Optional[str]:
        """Fallback to command-line whisper if Python API not available."""
        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.subtitles_temp
            import time
            output_path = str(temp_dir / f"auto_caption_{int(time.time() * 1000)}.srt")

        cmd = [
            "whisper", video_path,
            "--model", model_size,
            "--language", language if language != "auto" else "en",
            "--output_format", "srt",
            "--output_dir", str(Path(output_path).parent)
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0:
            # Find generated SRT
            srt_files = list(Path(output_path).parent.glob("*.srt"))
            if srt_files:
                return str(srt_files[0])

        return None

    def extract_audio_for_asr(self, video_path: str,
                               output_path: Optional[str] = None) -> str:
        """Extract audio from video for ASR processing.

        Args:
            video_path: Input video path.
            output_path: Output audio path (WAV recommended).

        Returns:
            Path to extracted audio file.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.audio_temp
            import time
            output_path = str(temp_dir / f"audio_{int(time.time() * 1000)}.wav")

        # Extract audio as 16kHz mono WAV (optimal for ASR)
        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Audio extraction failed: {result.stderr}")

        return output_path

    def time_subtitles_to_beats(self, subtitles: List[Subtitle],
                                 beat_times: List[float]) -> List[Subtitle]:
        """Adjust subtitle timing to align with audio beats.

        Args:
            subtitles: List of subtitles.
            beat_times: List of beat timestamps in seconds.

        Returns:
            Adjusted subtitles.
        """
        adjusted = []

        for sub in subtitles:
            # Find nearest beat for start time
            start_beat = min(beat_times, key=lambda b: abs(b - sub.start_time))
            # Find nearest beat for end time
            end_beat = min(beat_times, key=lambda b: abs(b - sub.end_time))

            # Only adjust if close to a beat (within 0.3 seconds)
            if abs(start_beat - sub.start_time) < 0.3:
                sub.start_time = start_beat
            if abs(end_beat - sub.end_time) < 0.3:
                sub.end_time = end_beat

            sub.duration = sub.end_time - sub.start_time
            adjusted.append(sub)

        return adjusted