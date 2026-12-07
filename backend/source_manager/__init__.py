# Instagram AI - Source Manager Package
"""Video source acquisition module with rights-respecting workflow."""

from .models import (
    VideoSource,
    Platform,
    TechnicalAccessibility,
    AcquisitionMethod,
    AcquisitionStatus,
    RightsStatus,
    DownloadPermission,
    EditPermission,
    PublishPermission,
)

from .config import (
    Config,
    DownloadConfig,
    FFmpegConfig,
    LoggingConfig,
    YTDLPConfig,
    DatabaseConfig,
)

from .url_validator import (
    normalize_url,
    validate_url,
    ValidationResult,
)

from .platform_detector import detect_platform, PlatformDetectionResult

from .access_checker import check_http_accessibility, AccessibilityResult

from .rights_manager import RightsManager, RightsWorkflowResult

from .source_registry import SourceRegistry

from .download_manager import DownloadManager, DownloadResult, download_source

from .manual_upload import ManualUploadHandler, ManualUploadResult, upload_video

from .yt_dlp_adapter import YTDLPAdapter, YTDLPResult, YTDLPDisabledError

from .analysis import VideoAnalyzer, VideoAnalysis, AudioAnalysis, AnalysisResult

from .editor_interface import (
    VideoEditor,
    VideoMetadata,
    VideoCodec,
    AudioCodec,
    EditorInput,
    EditorOutput,
    set_editor_interface,
    get_editor_interface,
    submit_for_edit,
)

from .accounts_interface import (
    AccountsInterface,
    AccountProfile,
    set_accounts_interface,
    get_accounts_interface,
    validate_target_account,
    get_target_account_profile,
)