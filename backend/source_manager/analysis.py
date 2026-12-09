"""Video analysis module for the Instagram AI Source Manager.

This module extracts metadata from local video files using ffprobe
and moviepy (as fallback), saving results as JSON reports.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, Tuple
import json
import subprocess
import hashlib

from .models import VideoSource
from .source_registry import SourceRegistry
from .config import Config, FFmpegConfig
from .editor_interface import VideoMetadata, VideoAnalysis, AudioAnalysis, VideoCodec, AudioCodec
from backend.common import get_paths


@dataclass
class AnalysisResult:
    """Result of video analysis."""
    video_uuid: str
    success: bool
    metadata: Optional[VideoMetadata]
    report_path: Optional[Path] = None
    duration_seconds: float = 0.0
    file_size_bytes: int = 0
    error: Optional[str] = None


def find_ffprobe(ffmpeg_config: FFmpegConfig) -> Optional[Path]:
    """Find ffprobe binary.

    Args:
        ffmpeg_config: FFmpeg configuration.

    Returns:
        Path to ffprobe binary, or None if not found.
    """
    import shutil

    if ffmpeg_config.ffprobe_path and ffmpeg_config.ffprobe_path != "auto":
        path = Path(ffmpeg_config.ffprobe_path)
        if path.exists():
            return path

    # Try PATH
    found = shutil.which("ffprobe")
    if found:
        return Path(found)

    return None


def extract_metadata_ffprobe(
    video_path: Path,
    ffprobe_path: Path
) -> Optional[Dict[str, Any]]:
    """Extract video metadata using ffprobe.

    Args:
        video_path: Path to video file.
        ffprobe_path: Path to ffprobe binary.

    Returns:
        Dictionary of metadata, or None if extraction failed.
    """
    try:
        result = subprocess.run(
            [
                str(ffprobe_path),
                '-v', 'quiet',
                '-print_format', 'json',
                '-show_format',
                '-show_streams',
                str(video_path)
            ],
            capture_output=True,
            text=True,
            timeout=30
        )

        if result.returncode != 0:
            return None

        return json.loads(result.stdout)

    except (subprocess.TimeoutExpired, json.JSONDecodeError, FileNotFoundError):
        return None


def parse_ffprobe_output(data: Dict[str, Any]) -> VideoMetadata:
    """Parse ffprobe JSON output into VideoMetadata model.

    Args:
        data: ffprobe JSON output.

    Returns:
        VideoMetadata instance.
    """
    metadata = VideoMetadata()

    # Format info
    format_info = data.get('format', {})
    metadata.duration_seconds = float(format_info.get('duration', 0))
    metadata.file_size_bytes = int(format_info.get('size', 0))
    metadata.container = format_info.get('format_name', '')
    metadata.bitrate = int(format_info.get('bit_rate', 0))

    # Stream info
    streams = data.get('streams', [])
    for stream in streams:
        codec_type = stream.get('codec_type', '')
        if codec_type == 'video':
            video = metadata.video
            codec_name = stream.get('codec_name', 'unknown').upper()

            # Map codec names
            codec_map = {
                'H264': VideoCodec.H264, 'AVC': VideoCodec.H264,
                'H265': VideoCodec.H265, 'HEVC': VideoCodec.H265,
                'VP9': VideoCodec.VP9,
                'VP8': VideoCodec.VP8,
                'AV1': VideoCodec.AV1,
                'PRORES': VideoCodec.PRORES,
                'DNXHD': VideoCodec.DNVIDEO, 'DNXHR': VideoCodec.DNVIDEO,
            }
            video.codec = codec_map.get(codec_name, VideoCodec.UNKNOWN)
            video.profile = stream.get('profile', '')
            video.level = str(stream.get('level', ''))
            video.bitrate = int(stream.get('bit_rate', 0))
            video.width = int(stream.get('width', 0))
            video.height = int(stream.get('height', 0))
            video.fps = float(stream.get('r_frame_rate', '0/1').split('/')[0] or 0)
            video.time_base = stream.get('time_base', '')
            video.pix_fmt = stream.get('pix_fmt', '')
            video.color_space = stream.get('color_space', '')
            video.color_range = stream.get('color_range', '')
            video.color_primaries = stream.get('color_primaries', '')
            video.color_trc = stream.get('color_transfer', '')

        elif codec_type == 'audio':
            audio = AudioAnalysis()
            codec_name = stream.get('codec_name', 'unknown').lower()

            audio_map = {
                'aac': AudioCodec.AAC,
                'mp3': AudioCodec.MP3,
                'opus': AudioCodec.OPUS,
                'flac': AudioCodec.FLAC,
                'pcm': AudioCodec.PCM,
            }
            audio.codec = audio_map.get(codec_name, AudioCodec.UNKNOWN)
            audio.channels = int(stream.get('channels', 2))
            audio.sample_rate = int(stream.get('sample_rate', 44100))
            audio.bitrate = int(stream.get('bit_rate', 0))

            metadata.audio = audio

    return metadata


def compute_file_hash(video_path: Path) -> str:
    """Compute SHA-256 hash of a file.

    Args:
        video_path: Path to file.

    Returns:
        SHA-256 hash as hex string.
    """
    sha256 = hashlib.sha256()
    with open(video_path, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            sha256.update(chunk)
    return sha256.hexdigest()


def analyze_video(
    source: VideoSource,
    config: Config,
    save_reports: bool = True
) -> AnalysisResult:
    """Analyze a video file and extract metadata.

    Args:
        source: VideoSource with local_path set.
        config: Application configuration.
        save_reports: Whether to save JSON reports.

    Returns:
        AnalysisResult with metadata and report path.
    """
    if not source.local_path or not source.local_path.exists():
        return AnalysisResult(
            video_uuid=source.uuid,
            success=False,
            metadata=None,
            error="Local file not found"
        )

    video_path = source.local_path

    # Find ffprobe
    ffprobe_path = find_ffprobe(config.ffmpeg)
    if ffprobe_path is None:
        return AnalysisResult(
            video_uuid=source.uuid,
            success=False,
            metadata=None,
            error="ffprobe not found"
        )

    # Extract metadata
    data = extract_metadata_ffprobe(video_path, ffprobe_path)
    if data is None:
        return AnalysisResult(
            video_uuid=source.uuid,
            success=False,
            metadata=None,
            error="Failed to extract metadata from video"
        )

    # Parse into model
    metadata = parse_ffprobe_output(data)

    # Compute file hash
    file_hash = compute_file_hash(video_path)

    # Get file size
    file_size = video_path.stat().st_size

    # Save report
    report_path = None
    if save_reports:
        paths = get_paths()
        paths.ensure_directories()
        report_dir = paths.references_dir
        report_path = report_dir / f"{source.uuid}_analysis.json"

        report_data = {
            'video_uuid': source.uuid,
            'source_url': str(source.source_url) if source.source_url else None,
            'target_account': source.target_account,
            'platform': source.platform.value if source.platform else 'unknown',
            'metadata': metadata.model_dump(),
            'file_hash_sha256': file_hash,
            'analyzed_at': datetime.now().isoformat(),
            'ffprobe_version': data.get('format', {}).get('_tags', {}).get('FFPROBE_VERSION', 'unknown'),
        }

        with open(report_path, 'w') as f:
            json.dump(report_data, f, indent=2, default=str)

    # Update source with metadata
    source.metadata = {
        'analyzed': True,
        'duration_seconds': metadata.duration_seconds,
        'resolution': metadata.get_resolution(),
        'fps': metadata.get_fps(),
        'video_codec': metadata.video.codec.value,
        'audio_codec': metadata.audio.codec.value if metadata.audio else None,
        'file_hash_sha256': file_hash,
    }
    source.analysis_report_path = report_path
    source.file_hash_sha256 = file_hash

    return AnalysisResult(
        video_uuid=source.uuid,
        success=True,
        metadata=metadata,
        report_path=report_path,
        duration_seconds=metadata.duration_seconds,
        file_size_bytes=file_size
    )


class VideoAnalyzer:
    """Class for analyzing video files."""

    def __init__(self, config: Config):
        """Initialize the video analyzer.

        Args:
            config: Application configuration.
        """
        self.config = config
        self.registry = SourceRegistry(config.database.path)

    def analyze(self, source: VideoSource) -> AnalysisResult:
        """Analyze a video source.

        Args:
            source: VideoSource to analyze.

        Returns:
            AnalysisResult with metadata.
        """
        return analyze_video(source, self.config)

    def analyze_file(
        self,
        file_path: Path,
        video_uuid: str,
        target_account: str
    ) -> AnalysisResult:
        """Analyze a video file by path.

        Args:
            file_path: Path to video file.
            video_uuid: UUID to assign to the source.
            target_account: Target Instagram account.

        Returns:
            AnalysisResult with metadata.
        """
        source = VideoSource(
            uuid=video_uuid,
            local_path=file_path,
            target_account=target_account
        )
        return self.analyze(source)


def create_video_analyzer(config: Config) -> VideoAnalyzer:
    """Factory function to create a VideoAnalyzer instance.

    Args:
        config: Application configuration.

    Returns:
        VideoAnalyzer instance.
    """
    return VideoAnalyzer(config)