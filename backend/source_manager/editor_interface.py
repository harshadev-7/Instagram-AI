"""Video editor protocol interface for the Instagram AI Source Manager.

This module defines the Protocol interface that the source manager uses
to submit videos for editing. The video_editor module implements this protocol.
"""

from typing import Protocol, Optional, Dict, Any, List
from pathlib import Path
from pydantic import BaseModel, Field
from enum import Enum


class VideoCodec(str, Enum):
    """Common video codecs."""
    H264 = "h264"
    H265 = "h265"
    VP9 = "vp9"
    VP8 = "vp8"
    AV1 = "av1"
    PRORES = "prores"
    DNVIDEO = "dnvideo"
    UNKNOWN = "unknown"


class AudioCodec(str, Enum):
    """Common audio codecs."""
    AAC = "aac"
    MP3 = "mp3"
    OPUS = "opus"
    FLAC = "flac"
    PCM = "pcm"
    UNKNOWN = "unknown"


class AudioAnalysis(BaseModel):
    """Audio stream analysis results."""
    codec: AudioCodec = AudioCodec.UNKNOWN
    channels: int = 2
    sample_rate: int = 44100
    bitrate: int = 0


class VideoAnalysis(BaseModel):
    """Video stream analysis results."""
    codec: VideoCodec = VideoCodec.UNKNOWN
    profile: str = ""
    level: str = ""
    bitrate: int = 0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    time_base: str = ""
    pix_fmt: str = ""
    color_space: str = ""
    color_range: str = ""
    color_primaries: str = ""
    color_trc: str = ""


class VideoMetadata(BaseModel):
    """Video metadata from analysis."""
    duration_seconds: float = 0.0
    video: VideoAnalysis = Field(default_factory=VideoAnalysis)
    audio: Optional[AudioAnalysis] = None
    file_size_bytes: int = 0
    container: str = ""
    bitrate: int = 0

    def get_resolution(self) -> str:
        """Get resolution as 'WxH' string."""
        return f"{self.video.width}x{self.video.height}"

    def get_fps(self) -> float:
        """Get frames per second."""
        return self.video.fps


class EditorInput(BaseModel):
    """Input for video editor submission."""
    source_uuid: str
    local_path: Path
    metadata: VideoMetadata
    target_account: str
    edit_instructions: Optional[Dict[str, Any]] = None


class EditorOutput(BaseModel):
    """Output from video editor processing."""
    processed_path: Path
    render_log: str = ""
    success: bool = True
    warnings: List[str] = Field(default_factory=list)
    duration_seconds: float = 0.0
    file_size_bytes: int = 0


class VideoEditor(Protocol):
    """Protocol for video editor integration.

    Implementations of this protocol should be provided by the video_editor module.
    The source manager uses this protocol to submit video sources for processing.
    """

    def submit(self, input: EditorInput) -> EditorOutput:
        """Submit video for editing.

        Args:
            input: EditorInput with source details and edit instructions.

        Returns:
            EditorOutput with processed file path and status.

        Raises:
            EditorError: If processing fails.
        """
        ...

    def validate_input(self, input: EditorInput) -> bool:
        """Validate input before processing.

        Args:
            input: EditorInput to validate.

        Returns:
            True if input is valid and can be processed.
        """
        ...

    def get_supported_formats(self) -> List[str]:
        """Get list of supported input formats.

        Returns:
            List of supported container extensions (e.g., ['mp4', 'mov', 'mkv']).
        """
        ...

    def get_supported_codecs(self) -> Dict[str, List[str]]:
        """Get supported codecs by type.

        Returns:
            Dict with 'video' and 'audio' keys, each containing list of codecs.
        """
        ...


# Global editor interface instance (set by video_editor module)
_editor_interface: Optional[VideoEditor] = None


def set_editor_interface(editor: VideoEditor) -> None:
    """Set the global editor interface instance.

    This should be called by the video_editor module during initialization.

    Args:
        editor: VideoEditor implementation instance.
    """
    global _editor_interface
    _editor_interface = editor


def get_editor_interface() -> Optional[VideoEditor]:
    """Get the global editor interface instance.

    Returns:
        The editor interface, or None if not set.
    """
    return _editor_interface


def submit_for_edit(
    source_uuid: str,
    local_path: Path,
    metadata: VideoMetadata,
    target_account: str,
    edit_instructions: Optional[Dict[str, Any]] = None
) -> Optional[EditorOutput]:
    """Submit a video for editing through the editor interface.

    Args:
        source_uuid: UUID of the source.
        local_path: Path to the local video file.
        metadata: Video metadata from analysis.
        target_account: Target Instagram account.
        edit_instructions: Optional edit instructions.

    Returns:
        EditorOutput if successful, None if no editor available.

    Raises:
        EditorError: If processing fails.
    """
    editor = get_editor_interface()
    if editor is None:
        return None

    input_data = EditorInput(
        source_uuid=source_uuid,
        local_path=local_path,
        metadata=metadata,
        target_account=target_account,
        edit_instructions=edit_instructions
    )

    if not editor.validate_input(input_data):
        raise ValueError(f"Invalid editor input for source {source_uuid}")

    return editor.submit(input_data)