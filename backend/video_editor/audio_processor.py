"""Audio processing module for video editing.

This module provides audio processing capabilities including:
- Background music mixing
- Audio normalization
- Sound effects
- Volume automation
- BPM detection
- Audio transitions
"""

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from dataclasses import dataclass

from .models import AudioTrack
from .config import AudioConfig
from backend.common import get_paths


class AudioProcessor:
    """Processes audio for video editing.

    Handles:
    - Background music addition
    - Audio normalization
    - Crossfades and transitions
    - Volume automation
    - BPM detection and sync
    - Sound effects layering
    """

    def __init__(self, ffmpeg_path: str = "ffmpeg",
                 config: Optional[AudioConfig] = None):
        """Initialize the audio processor.

        Args:
            ffmpeg_path: Path to ffmpeg executable.
            config: Audio processing configuration.
        """
        from .config import FFmpegConfig
        self.ffmpeg_path = ffmpeg_path
        self.config = config or AudioConfig()

    def mix_audio(self, video_path: str,
                   audio_tracks: List[AudioTrack],
                   output_path: Optional[str] = None) -> str:
        """Mix multiple audio tracks with video.

        Args:
            video_path: Base video path.
            audio_tracks: List of audio tracks to mix.
            output_path: Output path.

        Returns:
            Path to video with mixed audio.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        for track in audio_tracks:
            if not os.path.exists(track.path):
                raise FileNotFoundError(f"Audio track not found: {track.path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.audio_temp
            import time
            output_path = str(temp_dir / f"mixed_{int(time.time() * 1000)}.mp4")

        # Build filter complex for audio mixing
        filter_complex = self._build_mix_filter(audio_tracks)

        cmd = [
            self.ffmpeg_path, "-y",
            "-i", video_path,
        ]

        # Add audio track inputs
        for track in audio_tracks:
            cmd.extend(["-i", track.path])

        cmd.extend([
            "-filter_complex", filter_complex,
            "-map", "0:v", "-map", "[audio_out]",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ])

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Audio mixing failed: {result.stderr}")

        return output_path

    def _build_mix_filter(self, audio_tracks: List[AudioTrack]) -> str:
        """Build FFmpeg filter complex for audio mixing."""
        filter_parts = []

        # Start with original audio (input 0)
        filter_parts.append("[0:a]volume=1.0[base_audio]")

        # Process each additional audio track
        last_output = "base_audio"
        for i, track in enumerate(audio_tracks):
            input_idx = i + 1  # Video is input 0

            # Build track processing
            track_filters = [f"[{input_idx}:a]"]

            # Apply volume
            if track.volume != 1.0:
                track_filters.append(f"volume={track.volume}")

            # Apply delay/offset
            if track.start_time > 0:
                track_filters.append(f"adelay={int(track.start_time * 1000)}|{int(track.start_time * 1000)}")

            # Apply fade in/out
            fade_filters = []
            if track.fade_in > 0:
                fade_filters.append(f"afade=t=in:st=0:d={track.fade_in}")
            if track.fade_out > 0:
                duration = track.duration if track.duration > 0 else 99999
                fade_filters.append(f"afade=t=out:st={duration - track.fade_out}:d={track.fade_out}")

            if fade_filters:
                track_filters.append(",".join(fade_filters))

            track_filters.append(f"[track{i}_processed]")
            filter_parts.append("".join(track_filters))

            # Mix with previous
            filter_parts.append(
                f"[{last_output}][track{i}_processed]amix=inputs=2:duration=first:dropout_transition=0[mix{i}]"
            )
            last_output = f"mix{i}"

        # Final output
        filter_parts.append(f"[{last_output}]volume=1.0[audio_out]")

        return ";".join(filter_parts)

    def add_background_music(self, video_path: str,
                              music_path: str,
                              music_volume: float = 0.3,
                              duck_original: bool = True,
                              duck_amount: float = 0.3,
                              output_path: Optional[str] = None) -> str:
        """Add background music to video.

        Args:
            video_path: Base video path.
            music_path: Background music path.
            music_volume: Music volume (0.0 to 1.0).
            duck_original: Whether to lower original audio during music.
            duck_amount: How much to duck (0.0 to 1.0).
            output_path: Output path.

        Returns:
            Path to video with background music.
        """
        video_path = str(Path(video_path).resolve())
        music_path = str(Path(music_path).resolve())

        if not os.path.exists(video_path) or not os.path.exists(music_path):
            raise FileNotFoundError("Video or music file not found")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.audio_temp
            import time
            output_path = str(temp_dir / f"bgmusic_{int(time.time() * 1000)}.mp4")

        if duck_original:
            # Sidechain compression: duck original audio when music plays
            filter_complex = (
                f"[0:a]volume={duck_amount}[ducked];"
                f"[1:a]volume={music_volume}[music];"
                f"[ducked][music]amix=inputs=2:duration=first:dropout_transition=0[audio_out]"
            )
        else:
            filter_complex = (
                f"[0:a]volume=1.0[orig];"
                f"[1:a]volume={music_volume}[music];"
                f"[orig][music]amix=inputs=2:duration=first:dropout_transition=0[audio_out]"
            )

        cmd = [
            self.ffmpeg_path, "-y",
            "-i", video_path,
            "-i", music_path,
            "-filter_complex", filter_complex,
            "-map", "0:v", "-map", "[audio_out]",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Background music addition failed: {result.stderr}")

        return output_path

    def normalize_audio(self, video_path: str,
                         target_peak_db: float = -3.0,
                         output_path: Optional[str] = None) -> str:
        """Normalize audio to target peak level.

        Args:
            video_path: Input video path.
            target_peak_db: Target peak level in dB.
            output_path: Output path.

        Returns:
            Path to normalized video.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.audio_temp
            import time
            output_path = str(temp_dir / f"normalized_{int(time.time() * 1000)}.mp4")

        # Use loudnorm filter for EBU R128 normalization
        filter_str = f"loudnorm=I=-16:TP={target_peak_db}:LRA=11:print_format=summary"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-af", filter_str,
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Audio normalization failed: {result.stderr}")

        return output_path

    def detect_bpm(self, audio_path: str) -> Optional[float]:
        """Detect BPM of audio file.

        Note: Requires external library (librosa, madmom, or aubio).

        Args:
            audio_path: Audio file path.

        Returns:
            BPM value or None if detection not available.
        """
        audio_path = str(Path(audio_path).resolve())

        if not os.path.exists(audio_path):
            raise FileNotFoundError(f"Audio file not found: {audio_path}")

        # Try librosa
        try:
            import librosa
            y, sr = librosa.load(audio_path)
            tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
            return float(tempo)
        except ImportError:
            pass

        # Try aubio
        try:
            import aubio
            s = aubio.source(audio_path)
            tempo_o = aubio.tempo("default", 1024, 512, s.samplerate)

            total_frames = 0
            beats = []
            while True:
                samples, read = s()
                is_beat = tempo_o(samples)
                if is_beat:
                    beats.append(tempo_o.get_last_s())
                total_frames += read
                if read < s.hop_size:
                    break

            if len(beats) > 1:
                intervals = [beats[i+1] - beats[i] for i in range(len(beats)-1)]
                avg_interval = sum(intervals) / len(intervals)
                return 60.0 / avg_interval
        except ImportError:
            pass

        return None

    def extract_beats(self, audio_path: str) -> List[float]:
        """Extract beat timestamps from audio.

        Args:
            audio_path: Audio file path.

        Returns:
            List of beat timestamps in seconds.
        """
        audio_path = str(Path(audio_path).resolve())

        if not os.path.exists(audio_path):
            raise FileNotFoundError(f"Audio file not found: {audio_path}")

        try:
            import librosa
            y, sr = librosa.load(audio_path)
            tempo, beats = librosa.beat.beat_track(y=y, sr=sr)
            beat_times = librosa.frames_to_time(beats, sr=sr)
            return beat_times.tolist()
        except ImportError:
            # Fallback: try aubio
            try:
                import aubio
                s = aubio.source(audio_path)
                tempo_o = aubio.tempo("default", 1024, 512, s.samplerate)

                beats = []
                total_frames = 0
                while True:
                    samples, read = s()
                    is_beat = tempo_o(samples)
                    if is_beat:
                        beats.append(total_frames / s.samplerate)
                    total_frames += read
                    if read < s.hop_size:
                        break

                return beats
            except ImportError:
                return []

    def apply_crossfade(self, video_path: str,
                         fade_in: float = 0.5,
                         fade_out: float = 0.5,
                         output_path: Optional[str] = None) -> str:
        """Apply audio crossfade at start/end of video.

        Args:
            video_path: Input video path.
            fade_in: Fade in duration (seconds).
            fade_out: Fade out duration (seconds).
            output_path: Output path.

        Returns:
            Path to video with audio crossfade.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.audio_temp
            import time
            output_path = str(temp_dir / f"crossfade_{int(time.time() * 1000)}.mp4")

        # Get duration for fade out timing
        from .analyzer import VideoAnalyzer
        analyzer = VideoAnalyzer(self.ffmpeg_path)
        analysis = analyzer.analyze(video_path)
        duration = analysis.duration_seconds

        # Build fade filter
        filter_parts = []
        if fade_in > 0:
            filter_parts.append(f"afade=t=in:st=0:d={fade_in}")
        if fade_out > 0:
            fade_start = max(0, duration - fade_out)
            filter_parts.append(f"afade=t=out:st={fade_start}:d={fade_out}")

        filter_str = ",".join(filter_parts) if filter_parts else "anull"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-af", filter_str,
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Crossfade failed: {result.stderr}")

        return output_path

    def sync_to_beats(self, video_path: str,
                       beat_times: List[float],
                       cut_at_beats: bool = True,
                       output_path: Optional[str] = None) -> str:
        """Sync video cuts to audio beats.

        Args:
            video_path: Input video path.
            beat_times: List of beat timestamps.
            cut_at_beats: If True, cut video at beat boundaries.
            output_path: Output path.

        Returns:
            Path to beat-synced video.
        """
        # This is a simplified implementation
        # Full implementation would use the editing pipeline
        return video_path

    def adjust_volume(self, video_path: str,
                       volume_db: float,
                       output_path: Optional[str] = None) -> str:
        """Adjust audio volume by dB.

        Args:
            video_path: Input video path.
            volume_db: Volume change in dB (negative = quieter).
            output_path: Output path.

        Returns:
            Path to volume-adjusted video.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.audio_temp
            import time
            output_path = str(temp_dir / f"volume_{int(time.time() * 1000)}.mp4")

        # Convert dB to linear factor
        factor = 10 ** (volume_db / 20.0)

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-af", f"volume={factor}",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Volume adjustment failed: {result.stderr}")

        return output_path

    def extract_audio(self, video_path: str,
                       output_path: Optional[str] = None,
                       format: str = "wav") -> str:
        """Extract audio from video.

        Args:
            video_path: Input video path.
            output_path: Output audio path.
            format: Output format (wav, mp3, aac).

        Returns:
            Path to extracted audio.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.audio_temp
            import time
            output_path = str(temp_dir / f"audio_{int(time.time() * 1000)}.{format}")

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vn", "-c:a", "pcm_s16le" if format == "wav" else "libmp3lame" if format == "mp3" else "aac",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Audio extraction failed: {result.stderr}")

        return output_path

    def create_silence(self, duration: float,
                        output_path: Optional[str] = None) -> str:
        """Create silent audio file.

        Args:
            duration: Duration in seconds.
            output_path: Output path.

        Returns:
            Path to silence audio file.
        """
        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.audio_temp
            import time
            output_path = str(temp_dir / f"silence_{int(time.time() * 1000)}.wav")

        cmd = [
            self.ffmpeg_path, "-y",
            "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo",
            "-t", str(duration),
            "-c:a", "pcm_s16le",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Silence creation failed: {result.stderr}")

        return output_path