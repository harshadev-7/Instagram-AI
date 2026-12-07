# Video Source Acquisition Module - Final Implementation Plan (Post Consistency Review)

## Project Overview

This module allows submitting video URLs from supported platforms and prepares authorized footage for the automated Instagram Reel editing engine. **All acquisition is rights-respecting and user-confirmed. No external platform acquisition is enabled unless an explicitly permitted method is established.**

---

## Core Principles (Non-Negotiable)

1. **No unofficial Instagram APIs** — Unofficial APIs excluded from acquisition
2. **No assumed authorization** — Public ≠ authorized. Every source requires explicit permission confirmation
3. **Rights-first workflow** — Technical accessibility, copyright, download permission, edit permission, and publish permission are separate tracked fields
4. **Manual upload is first-class** — Not a fallback; a primary acquisition method
5. **SSRF-safe direct downloads** — Strict validation, allowlists, private-network protection
6. **External acquisition disabled by default** — yt-dlp and platform-specific methods opt-in only with explicit user consent per source
7. **Account validation via interface** — Source manager consumes account information through a defined interface; does not own account database
8. **Defined editor Protocol interface** — No assumptions about existing pipeline; define Protocol for future video editor integration
9. **source_url nullable** — Manual uploads do not require a source URL

---

## Official Architecture Inventory (17 Areas)

| # | Module | Status | Path |
|---|--------|--------|------|
| 1 | `accounts` | Missing | `/d/Instagram-AI/backend/accounts/` |
| 2 | `authentication` | Missing | `/d/Instagram-AI/backend/authentication/` |
| 3 | `content_research` | Missing | `/d/Instagram-AI/backend/content_research/` |
| 4 | `video_editor` | Missing | `/d/Instagram-AI/backend/video_editor/` |
| 5 | `publishing` | Missing | `/d/Instagram-AI/backend/publishing/` |
| 6 | `comments` | Missing | `/d/Instagram-AI/backend/comments/` |
| 7 | `analytics` | Missing | `/d/Instagram-AI/backend/analytics/` |
| 8 | `scheduler` | Missing | `/d/Instagram-AI/backend/scheduler/` |
| 9 | `source_manager` | Missing | `/d/Instagram-AI/backend/source_manager/` |
| 10 | `ai_orchestrator` | Missing | `/d/Instagram-AI/backend/ai_orchestrator/` |
| 11 | `compliance` | Missing | `/d/Instagram-AI/backend/compliance/` |
| 12 | `notifications` | Missing | `/d/Instagram-AI/backend/notifications/` |
| 13 | `dashboard` | Exists (empty) | `/d/Instagram-AI/dashboard/` |
| 14 | `media` | Exists | `/d/Instagram-AI/media/` |
| 15 | `data` | Exists | `/d/Instagram-AI/data/` |
| 16 | `config` | Exists | `/d/Instagram-AI/config/` |
| 17 | `tests` | Exists | `/d/Instagram-AI/tests/` |

---

## FreeLLMAPI & Claude Code Configuration

### Installation
- **Claude Code CLI**: Installed and functional
- **Python venv**: Active at `.venv/` with Python 3.14.7
- **Installed skills**: 13 Instagram skills in `.claude/skills/ig-*` (local copies from `instagram-agent-skill/`)

### Configuration
- **`.claude/settings.json`**: Not present — needs creation for project permissions
- **`.claude/settings.local.json`**: Not present — user-specific config
- **`CLAUDE.md`**: Not present — project documentation for Claude sessions
- **API Gateway / MCP**: Not configured — no external MCP servers

### Model Availability
- **Current session model**: Opus 5.5 (claude-opus-5-5)
- **Available models**: Fable 5.2, Opus 5.5, Sonnet 5.5, Haiku 5.5 (via API)
- **FreeLLMAPI**: Not configured — no local LLM endpoint

### Security Note
No API keys, tokens, or secrets are stored in the repository. All credentials must be managed via environment variables or secure credential store (future `authentication` module).

---

## Architecture

```
backend/source_manager/
├── __init__.py
├── models.py                 # Pydantic data models (rights-separated, source_url nullable)
├── url_validator.py          # URL validation & normalization
├── platform_detector.py      # Platform identification
├── access_checker.py         # Technical accessibility only (no rights assumptions)
├── rights_manager.py         # Rights confirmation workflow (corrected)
├── source_registry.py        # SQLite database with migrations (no account_profiles table)
├── download_manager.py       # SSRF-safe direct download handler
├── manual_upload.py          # Manual upload handling (first-class)
├── yt_dlp_adapter.py         # Optional, opt-in yt-dlp wrapper (explicit consent only)
├── analysis.py               # Metadata extraction (local files only)
├── editor_interface.py       # Protocol interface for video editor (no implementation)
├── logging_config.py         # Structured logging
├── config.py                 # Configuration management
├── accounts_interface.py     # Interface to accounts module (Protocol)
└── cli.py                    # CLI entry point
```

---

## Data Models (models.py)

```python
from enum import Enum
from datetime import datetime
from pydantic import BaseModel, HttpUrl, Field, validator
from typing import Optional, Dict, Any, List
from pathlib import Path
import uuid

class Platform(str, Enum):
    YOUTUBE = "youtube"
    INSTAGRAM = "instagram"
    TIKTOK = "tiktok"
    DIRECT = "direct"
    UNKNOWN = "unknown"

class TechnicalAccessibility(str, Enum):
    ACCESSIBLE = "accessible"           # HTTP 200, no auth wall, parseable
    AUTH_REQUIRED = "auth_required"     # Private, login wall, age-gate
    NOT_FOUND = "not_found"             # 404/410
    BLOCKED = "blocked"                 # Geo-block, IP block, rate limit
    ERROR = "error"                     # Network/timeout/parse error
    UNKNOWN = "unknown"

class RightsStatus(str, Enum):
    UNKNOWN = "unknown"                 # Not yet assessed
    USER_CONFIRMED_OWN = "user_confirmed_own"        # User confirms they own/create it
    USER_CONFIRMED_LICENSED = "user_confirmed_licensed"  # User confirms license
    THIRD_PARTY_PUBLIC = "third_party_public"        # Public but rights unclear
    DENIED = "denied"                   # Explicitly not permitted

class DownloadPermission(str, Enum):
    UNKNOWN = "unknown"
    PERMITTED = "permitted"             # Official download/embed allowed
    NOT_PERMITTED = "not_permitted"     # No download option, DRM, ToS forbids
    REQUIRES_MANUAL = "requires_manual" # Must be manually provided by user

class EditPermission(str, Enum):
    UNKNOWN = "unknown"
    PERMITTED = "permitted"             # Editing/transformation allowed
    NOT_PERMITTED = "not_permitted"     # No derivative works allowed

class PublishPermission(str, Enum):
    UNKNOWN = "unknown"
    PERMITTED = "permitted"             # Republish/repurpose allowed
    NOT_PERMITTED = "not_permitted"     # No republication allowed

class AcquisitionMethod(str, Enum):
    DIRECT_DOWNLOAD = "direct_download"         # HTTPS direct video file
    YT_DLP_AUTHORIZED = "yt_dlp_authorized"     # yt-dlp with explicit permission
    MANUAL_UPLOAD = "manual_upload"             # User provides file
    # Future: API_DOWNLOAD = "api_download"      # Official API (YouTube Data API, etc.)

class AcquisitionStatus(str, Enum):
    PENDING = "pending"
    AWAITING_RIGHTS_CONFIRMATION = "awaiting_rights_confirmation"
    AWAITING_MANUAL_UPLOAD = "awaiting_manual_upload"
    DOWNLOADING = "downloading"
    VALIDATING = "validating"
    COMPLETED = "completed"
    FAILED = "failed"
    REJECTED = "rejected"

class VideoSource(BaseModel):
    id: Optional[int] = None
    uuid: str = Field(default_factory=lambda: str(uuid.uuid4()))
    
    # Source identification — source_url nullable for manual uploads
    source_url: Optional[HttpUrl] = None
    platform: Platform = Platform.UNKNOWN
    target_account: str  # Must match configured account profile (validated via accounts interface)
    
    # Technical accessibility (separate from rights)
    technical_accessibility: TechnicalAccessibility = TechnicalAccessibility.UNKNOWN
    accessibility_checked_at: Optional[datetime] = None
    accessibility_details: Dict[str, Any] = {}
    
    # Rights & permissions (each tracked independently)
    rights_status: RightsStatus = RightsStatus.UNKNOWN
    download_permission: DownloadPermission = DownloadPermission.UNKNOWN
    edit_permission: EditPermission = EditPermission.UNKNOWN
    publish_permission: PublishPermission = PublishPermission.UNKNOWN
    rights_confirmed_by: Optional[str] = None  # User identifier
    rights_confirmed_at: Optional[datetime] = None
    rights_notes: str = ""
    
    # Acquisition
    acquisition_method: Optional[AcquisitionMethod] = None
    acquisition_status: AcquisitionStatus = AcquisitionStatus.PENDING
    local_path: Optional[Path] = None
    file_size_bytes: Optional[int] = None
    file_hash_sha256: Optional[str] = None
    acquisition_error: Optional[str] = None
    
    # Metadata (populated after acquisition)
    metadata: Dict[str, Any] = {}
    analysis_report_path: Optional[Path] = None
    
    # Timestamps
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    
    @validator('target_account')
    def validate_account_not_empty(cls, v):
        if not v or not v.strip():
            raise ValueError('target_account cannot be empty')
        return v.strip().lower()
    
    @validator('source_url')
    def validate_source_url_for_non_manual(cls, v, values):
        # source_url required unless acquisition_method is MANUAL_UPLOAD
        if values.get('acquisition_method') != AcquisitionMethod.MANUAL_UPLOAD and v is None:
            raise ValueError('source_url required for non-manual acquisition methods')
        return v
    
    def can_proceed_to_download(self) -> bool:
        """Check if download is permitted (download_permission only)."""
        return (
            self.rights_status in (RightsStatus.USER_CONFIRMED_OWN, RightsStatus.USER_CONFIRMED_LICENSED)
            and self.download_permission == DownloadPermission.PERMITTED
        )
    
    def can_proceed_to_edit(self) -> bool:
        """Check if editing is permitted (edit_permission only)."""
        return self.edit_permission == EditPermission.PERMITTED
    
    def can_proceed_to_publish(self) -> bool:
        """Check if publishing is permitted (publish_permission only)."""
        return self.publish_permission == PublishPermission.PERMITTED
    
    def requires_manual_upload(self) -> bool:
        return self.download_permission == DownloadPermission.REQUIRES_MANUAL
```

---

## Database Schema (SQLite with Migrations)

### Migration 001: Initial Schema (No account_profiles table)

```sql
-- Video sources table
CREATE TABLE video_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid TEXT NOT NULL UNIQUE,
    source_url TEXT,  -- NULLABLE for manual uploads
    platform TEXT NOT NULL,
    target_account TEXT NOT NULL,
    
    -- Technical accessibility
    technical_accessibility TEXT NOT NULL DEFAULT 'unknown',
    accessibility_checked_at TIMESTAMP,
    accessibility_details TEXT,  -- JSON
    
    -- Rights & permissions
    rights_status TEXT NOT NULL DEFAULT 'unknown',
    download_permission TEXT NOT NULL DEFAULT 'unknown',
    edit_permission TEXT NOT NULL DEFAULT 'unknown',
    publish_permission TEXT NOT NULL DEFAULT 'unknown',
    rights_confirmed_by TEXT,
    rights_confirmed_at TIMESTAMP,
    rights_notes TEXT DEFAULT '',
    
    -- Acquisition
    acquisition_method TEXT,
    acquisition_status TEXT NOT NULL DEFAULT 'pending',
    local_path TEXT,
    file_size_bytes INTEGER,
    file_hash_sha256 TEXT,
    acquisition_error TEXT,
    
    -- Metadata
    metadata TEXT,  -- JSON
    analysis_report_path TEXT,
    
    -- Timestamps
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_video_sources_platform ON video_sources(platform);
CREATE INDEX idx_video_sources_account ON video_sources(target_account);
CREATE INDEX idx_video_sources_acq_status ON video_sources(acquisition_status);
CREATE INDEX idx_video_sources_rights_status ON video_sources(rights_status);
CREATE INDEX idx_video_sources_uuid ON video_sources(uuid);

-- NO account_profiles table — owned by accounts module

-- Migration tracking
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    description TEXT
);

INSERT INTO schema_migrations (version, description) VALUES (1, 'Initial schema');
```

### Migration Strategy
- Versioned migrations in `backend/source_manager/migrations/`
- `source_registry.py` applies pending migrations on initialization
- Each migration is a `.sql` file with `up` and `down` (rollback) statements
- Migration locking to prevent concurrent application

---

## Module Responsibilities

### 1. config.py
- Load from `config/source_manager.yaml` (create if missing)
- Settings (no `accounts` section, no `no_check_certificate`):
```yaml
database:
  path: "data/source_manager.db"

download:
  max_file_size_mb: 500
  timeout_seconds: 120
  connect_timeout_seconds: 10
  read_timeout_seconds: 30
  allowed_content_types:
    - "video/mp4"
    - "video/quicktime"
    - "video/webm"
    - "video/x-matroska"
    - "video/x-msvideo"
    - "video/3gpp"
  max_redirects: 5
  user_agent: "InstagramAI-SourceManager/1.0"
  block_private_ips: true
  allowed_domains: []  # Empty = allow all public IPs
  blocked_domains: []

ffmpeg:
  ffmpeg_path: "auto"  # auto-detect or explicit path
  ffprobe_path: "auto"

# NO accounts section — consumed via accounts_interface

logging:
  level: "INFO"
  format: "json"
  file: "logs/source_manager.log"
  max_bytes: 10485760
  backup_count: 5

yt_dlp:
  enabled: false  # Opt-in only, per-source explicit consent
  format: "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
  extract_flat: false
  # no_check_certificate: REMOVED — not in default config
```

### 2. url_validator.py
- RFC 3986 validation
- Normalize: HTTPS, strip tracking params (`utm_*`, `fbclid`, `igshid`, `si`, `feature`)
- Reject: `file://`, `ftp://`, `javascript:`, `data:` schemes
- HEAD request (10s timeout) to verify reachability
- Return: `ValidationResult(valid, normalized_url, error, redirect_chain)`

### 3. platform_detector.py
- Pattern-based detection from normalized URL:
  - YouTube: `youtube.com/watch?v=`, `youtu.be/`, `youtube.com/shorts/`, `youtube.com/live/`
  - Instagram: `instagram.com/reel/`, `instagram.com/p/`, `instagram.com/tv/`, `instagram.com/stories/`
  - TikTok: `tiktok.com/@`, `vm.tiktok.com/`, `vt.tiktok.com/`, `tiktok.com/t/`
  - Direct: File extension (`.mp4`, `.mov`, `.webm`, `.mkv`, `.m4v`) OR `Content-Type: video/*`
- Returns `Platform` + confidence score + extracted identifiers (video ID, etc.)

### 4. access_checker.py — **Technical Accessibility Only**
- **No rights assumptions** — only checks "can we reach/parse this?"
- **No unofficial APIs** — public HTTP endpoints only
- YouTube: HTTP HEAD + oEmbed (no yt-dlp unless explicitly enabled per-source)
- Instagram: Public HTTP fetch (no auth) — check for login wall, 404
- TikTok: HTTP HEAD (no yt-dlp unless explicitly enabled per-source)
- Direct: HEAD request → check `Content-Type`, `Content-Length`, no auth challenge
- Returns: `TechnicalAccessibility` + details dict (HTTP status, headers, error)

### 5. rights_manager.py — **Corrected Rights Confirmation Workflow**
- Interactive CLI prompts for each permission type **independently**
- Presents technical accessibility result
- Asks user to confirm **each permission separately**:
  1. **Rights status**: Own content / Licensed / Third-party / Denied
  2. **Download permission**: Official download allowed? / Manual only? / Not permitted?
  3. **Edit permission**: Derivative works allowed?
  4. **Publish permission**: Republication on Instagram allowed?
- Records user confirmation with timestamp
- **Logic**:
  - If `download_permission = NOT_PERMITTED/DENIED` → acquisition blocked (cannot download)
  - If `download_permission = REQUIRES_MANUAL` → routes to manual upload
  - If `edit_permission = NOT_PERMITTED` → blocks edit step only (acquisition/analysis still allowed)
  - If `publish_permission = NOT_PERMITTED` → blocks publish step only (acquisition/edit/analysis still allowed)
  - **Publish permission NOT required for acquisition or analysis**

### 6. source_registry.py
- SQLite with migration runner
- **No `account_profiles` table** — validates accounts via `accounts_interface`
- Methods:
  - `register(source: VideoSource) -> VideoSource`
  - `get_by_id(id) / get_by_uuid(uuid) / get_by_url(url)`
  - `list_by_account(account) / list_by_status(status)`
  - `update_accessibility(id, accessibility, details)`
  - `update_rights(id, rights_status, download_perm, edit_perm, publish_perm, confirmed_by, notes)`
  - `update_acquisition(id, method, status, local_path, file_size, file_hash, error)`
  - `update_metadata(id, metadata, analysis_path)`
  - `validate_account(account) -> bool` — delegates to `accounts_interface`

### 7. download_manager.py — **SSRF-Safe Direct Downloads**
- **Only used when**: `platform == DIRECT` AND `download_permission == PERMITTED`
- Security controls:
  - DNS resolution → validate IP is public (not 10.x, 172.16-31.x, 192.168.x, 127.x, 169.254.x, ::1, fc00::/7)
  - Follow redirects (max 5) → re-validate each hop
  - Validate `Content-Type` against allowlist
  - Enforce `max_file_size_mb` (stream, abort if exceeded)
  - Timeout: connect 10s, read 30s per chunk
  - Safe filename: `source_id_{sanitized_title}.{ext}` (no path traversal)
  - Stream to `media/input/{safe_filename}.part` → atomic rename on completion
  - SHA-256 hash computed during download
  - Post-download: `ffprobe` validation (is valid video, has video stream)
- Returns: `DownloadResult(success, local_path, file_size, file_hash, error)`

### 8. manual_upload.py — **First-Class Acquisition Method**
- User provides file path (drag-drop, CLI arg, or interactive prompt)
- Validates: exists, readable, `ffprobe` confirms valid video
- Computes SHA-256
- Moves/copies to `media/input/{source_id}_{sanitized_original_name}`
- Updates registry with `acquisition_method = MANUAL_UPLOAD`, `status = COMPLETED`
- `source_url` remains `NULL` for pure uploads

### 9. yt_dlp_adapter.py — **Optional, Opt-In Only, Explicit Consent Per Source**
- **Only used when**: 
  - `config.yt_dlp.enabled == true` AND
  - User explicitly selects this method for a specific source AND
  - `download_permission == PERMITTED` for that source
- Wraps `yt-dlp` with:
  - Format selection from config
  - `--write-info-json` for metadata
  - Progress hooks
  - **No `--no-check-certificates` in default config**
  - Same SSRF protections (yt-dlp handles redirects)
- Output to `media/input/{source_id}_yt.%(ext)s`
- **Never auto-selected** — requires explicit user choice in rights workflow

### 10. analysis.py — **Local File Metadata Only**
- Runs **after** acquisition completes (local file exists)
- Uses `ffprobe` (primary) + `moviepy` (fallback)
- Extracts:
  - Duration, resolution, fps, aspect ratio
  - Video codec, profile, level, bitrate
  - Audio codec, channels, sample rate, bitrate
  - Container format, file size
  - HDR info, color space
- Saves JSON report to `media/references/{source_uuid}_analysis.json`
- Returns structured `VideoMetadata` model
- **Does not require publish permission**

### 11. editor_interface.py — **Protocol Interface (No Implementation)**
```python
from typing import Protocol, Optional, Dict, Any
from pathlib import Path
from pydantic import BaseModel

class VideoMetadata(BaseModel):
    duration_seconds: float
    width: int
    height: int
    fps: float
    video_codec: str
    audio_codec: Optional[str] = None
    bitrate: Optional[int] = None
    file_size_bytes: int
    # ... additional fields

class EditorInput(BaseModel):
    source_uuid: str
    local_path: Path
    metadata: VideoMetadata
    target_account: str
    edit_instructions: Optional[Dict[str, Any]] = None

class EditorOutput(BaseModel):
    processed_path: Path
    render_log: str
    success: bool

class VideoEditor(Protocol):
    """Protocol for video editor integration. Implemented by video_editor module."""
    
    def submit(self, input: EditorInput) -> EditorOutput:
        """Submit video for editing. Returns processed file path."""
        ...
    
    def validate_input(self, input: EditorInput) -> bool:
        """Validate input before processing."""
        ...
    
    def get_supported_formats(self) -> list[str]:
        """Return list of supported input formats."""
        ...

# Source manager uses this Protocol; actual implementation in video_editor module
```

### 12. accounts_interface.py — **Interface to Accounts Module**
```python
from typing import Protocol, Optional, List
from pydantic import BaseModel

class AccountProfile(BaseModel):
    handle: str
    display_name: str
    is_active: bool
    config: Dict[str, Any] = {}

class AccountsInterface(Protocol):
    """Protocol for accounts module integration. Implemented by accounts module."""
    
    def get_account(self, handle: str) -> Optional[AccountProfile]:
        """Get account profile by handle (e.g., @mybrand)."""
        ...
    
    def list_active_accounts(self) -> List[AccountProfile]:
        """List all active account profiles."""
        ...
    
    def validate_account(self, handle: str) -> bool:
        """Check if account exists and is active."""
        ...
```

### 13. logging_config.py
- Structured JSON logging (stdlib `logging` + custom formatter; `python-json-logger` optional)
- Levels: DEBUG, INFO, WARNING, ERROR
- Fields: timestamp, level, module, source_uuid, event, message, context
- File rotation (10MB, 5 files)
- Console output for CLI

### 14. cli.py
- Commands:
  - `add <url> --account <handle>` — Register new source (url optional for manual)
  - `add-manual --account <handle>` — Register source for manual upload (no URL)
  - `check <source_id>` — Run accessibility check
  - `rights <source_id>` — Interactive rights confirmation
  - `download <source_id>` — Start authorized download
  - `upload <source_id> <file_path>` — Manual upload
  - `analyze <source_id>` — Run metadata analysis
  - `list [--account] [--status]` — List sources
  - `edit <source_id>` — Pass to editor interface (requires edit_permission)
  - `config` — Show/validate configuration

---

## User Workflow (Corrected)

```
┌─────────────────────────────────────────────────────────────────┐
│ 1. ADD SOURCE                                                    │
│    cli: add "https://youtube.com/watch?v=abc" --account @mybrand │
│    OR: add-manual --account @mybrand                             │
│    → Validates URL (if provided), detects platform, registers    │
└──────────────────────────────┬──────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│ 2. CHECK TECHNICAL ACCESSIBILITY                                │
│    cli: check <id>                                               │
│    → HTTP probe → updates technical_accessibility               │
│    → Shows result: ACCESSIBLE / AUTH_REQUIRED / BLOCKED / ERROR │
└──────────────────────────────┬──────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│ 3. RIGHTS CONFIRMATION (independent per permission)             │
│    cli: rights <id>                                              │
│    → Presents accessibility result                               │
│    → Prompts for EACH permission independently:                 │
│       • Rights status: OWN / LICENSED / THIRD_PARTY / DENIED    │
│       • Download: PERMITTED / MANUAL / NOT_PERMITTED            │
│       • Edit: PERMITTED / NOT_PERMITTED                         │
│       • Publish: PERMITTED / NOT_PERMITTED                      │
│    → Records confirmation with timestamp                        │
│    → Download=NOT_PERMITTED → REJECTED (cannot acquire)         │
│    → Download=MANUAL → AWAITING_MANUAL_UPLOAD                   │
│    → Edit=NOT_PERMITTED → blocks edit step only                 │
│    → Publish=NOT_PERMITTED → blocks publish step only           │
└──────────────────────────────┬──────────────────────────────────┘
                               │
              ┌────────────────┴────────────────┐
              ▼                                 ▼
    ┌─────────────────────┐           ┌─────────────────────┐
    │ DOWNLOAD PERMITTED  │           │ MANUAL UPLOAD       │
    │ (DIRECT or YT_DLP)  │           │ REQUIRED            │
    └──────────┬──────────┘           └──────────┬──────────┘
               │                                 │
               ▼                                 ▼
    ┌─────────────────────┐           ┌─────────────────────┐
    │ cli: download <id>  │           │ cli: upload <id>    │
    │ → SSRF-safe download│           │ <file_path>         │
    │ → ffprobe validate  │           │ → ffprobe validate  │
    │ → status=COMPLETED  │           │ → status=COMPLETED  │
    └──────────┬──────────┘           └──────────┬──────────┘
               │                                 │
               └────────────────┬────────────────┘
                                ▼
    ┌─────────────────────────────────────────────────────────────────┐
    │ 4. METADATA ANALYSIS (no publish permission required)           │
    │    cli: analyze <id>                                             │
    │    → ffprobe + moviepy → media/references/{uuid}_analysis.json  │
    │    → Updates registry with metadata                             │
    └──────────────────────────────┬──────────────────────────────────┘
                                   │
                                   ▼
    ┌─────────────────────────────────────────────────────────────────┐
    │ 5. EDIT (requires edit_permission)                              │
    │    cli: edit <id> [--instructions <json>]                       │
    │    → Calls editor_interface.submit(EditorInput)                 │
    │    → Returns EditorOutput with processed file path              │
    └─────────────────────────────────────────────────────────────────┘
```

---

## Verifying FFmpeg/FFprobe Availability

```python
# In config.py or ffmpeg_validator.py
import subprocess
import shutil
from pathlib import Path

def verify_ffmpeg(config) -> tuple[Path, Path]:
    """Return (ffmpeg_path, ffprobe_path) or raise RuntimeError."""
    
    def find_binary(name: str, explicit_path: str) -> Path:
        if explicit_path and explicit_path != "auto":
            p = Path(explicit_path)
            if p.exists() and p.is_file():
                return p
            raise RuntimeError(f"Configured {name} not found: {explicit_path}")
        
        # Try PATH
        found = shutil.which(name)
        if found:
            return Path(found)
        
        # Try imageio-ffmpeg (ffmpeg only; ffprobe not bundled)
        try:
            import imageio_ffmpeg
            iopath = imageio_ffmpeg.get_ffmpeg_exe()
            if name == "ffmpeg" and Path(iopath).exists():
                return Path(iopath)
        except Exception:
            pass
        
        raise RuntimeError(f"{name} not found in PATH or imageio-ffmpeg")
    
    ffmpeg = find_binary("ffmpeg", config.ffmpeg.ffmpeg_path)
    ffprobe = find_binary("ffprobe", config.ffmpeg.ffprobe_path)
    
    # Verify they work
    for binary, arg in [(ffmpeg, "-version"), (ffprobe, "-version")]:
        result = subprocess.run([str(binary), arg], capture_output=True, timeout=5)
        if result.returncode != 0:
            raise RuntimeError(f"{binary.name} failed: {result.stderr.decode()}")
    
    return ffmpeg, ffprobe
```

**Note**: `imageio-ffmpeg` only provides `ffmpeg`. `ffprobe` must be available via system FFmpeg installation or PATH.

---

## Dependencies

### Mandatory (Required for Core Functionality)
| Package | Purpose | Minimum Version | Status |
|---------|---------|-----------------|--------|
| `pydantic` | Data models | >=2.0 | ✅ 2.14.4 |
| `httpx` | HTTP client (direct downloads) | >=0.27 | ❌ Missing (only `httpx2`) |
| `moviepy` | Video metadata fallback | >=1.0 | ✅ 2.1.2 |
| `python-dotenv` | Config loading | >=1.0 | ✅ Installed |
| `pyyaml` | Config file parsing | >=6.0 | ✅ 6.0.4 |
| `sqlite3` | Database | stdlib | ✅ |
| `hashlib` | SHA-256 | stdlib | ✅ |
| `uuid` | UUIDs | stdlib | ✅ |
| `logging` | Structured logging | stdlib | ✅ |
| `ffmpeg` | Video processing, validation | any | ✅ Via imageio-ffmpeg |
| `ffprobe` | Metadata extraction | any | ❌ **Missing** — requires system FFmpeg |

### Optional (Opt-In Only, Disabled by Default)
| Package | Purpose | Condition |
|---------|---------|-----------|
| `yt-dlp` | YouTube/TikTok metadata & download | `config.yt_dlp.enabled == true` + explicit per-source user consent |
| `python-json-logger` | Enhanced JSON logging | If installed; stdlib fallback otherwise |
| `pytest` | Testing | Dev dependency only |
| `pytest-mock` | Test mocking | Dev dependency only |

### Explicitly Excluded (Not Used)
- ❌ Unofficial Instagram APIs (e.g., `instagrapi`) — violates ToS
- ❌ Browser automation (Selenium, Playwright)
- ❌ Private API keys or auth tokens in source manager

---

## Testing Strategy

### Test Structure
```
tests/source_manager/
├── conftest.py                      # Fixtures, test config
├── test_models.py                   # Pydantic model validation (nullable source_url)
├── test_config.py                   # Config loading/validation (no accounts, no no_check_cert)
├── test_url_validator.py            # URL validation & normalization
├── test_platform_detector.py        # Platform detection patterns
├── test_access_checker.py           # Technical accessibility (mocked HTTP, no yt-dlp by default)
├── test_rights_manager.py           # Corrected rights workflow (independent permissions)
├── test_source_registry.py          # SQLite CRUD + migrations (no account_profiles)
├── test_download_manager.py         # SSRF-safe download (mocked HTTP)
├── test_manual_upload.py            # Manual upload handling (nullable source_url)
├── test_yt_dlp_adapter.py           # yt-dlp wrapper (conditional, skip if disabled)
├── test_analysis.py                 # Metadata extraction (fixture videos)
├── test_editor_interface.py         # Protocol contract compliance (mocked)
├── test_accounts_interface.py       # Accounts interface contract (mocked)
├── test_integration.py              # End-to-end workflow
└── fixtures/
    ├── videos/
    │   ├── valid_mp4_1080p_5s.mp4   # ~500KB test video
    │   ├── valid_webm_720p_3s.webm
    │   └── corrupt.mp4
    └── urls.json                    # Test URLs per platform (mocked)
```

### Key Test Scenarios
- **Security**: SSRF attempts, oversized files, redirect loops, path traversal
- **Permissions**: All combinations of download/edit/publish permissions
- **Manual upload**: `source_url = NULL`, acquisition works without URL
- **Rights workflow**: Publish permission not required for acquisition/analysis
- **Accounts interface**: Delegation to accounts module (mocked)
- **Editor interface**: Protocol compliance (mocked)

### Running Tests
```bash
# Unit tests only (fast, mocked)
/d/Instagram-AI/.venv/Scripts/python.exe -m pytest tests/source_manager/ -v -k "not integration"

# Integration tests (requires ffprobe, local HTTP server)
/d/Instagram-AI/.venv/Scripts/python.exe -m pytest tests/source_manager/test_integration.py -v

# Full suite with coverage
/d/Instagram-AI/.venv/Scripts/python.exe -m pytest tests/ --cov=backend --cov-report=term-missing
```

---

## Security Checklist (Per Module)

| Module | Security Controls |
|--------|-------------------|
| `url_validator` | Scheme allowlist (https only), no localhost/private IPs in URL |
| `platform_detector` | No network calls, pure regex |
| `access_checker` | No auth, no cookies, public endpoints only, timeout |
| `download_manager` | **DNS rebinding protection**, IP allowlist/blocklist, redirect validation, size limit, content-type validation, streaming hash, ffprobe validation, atomic write |
| `manual_upload` | Path traversal prevention, ffprobe validation, size limit |
| `yt_dlp_adapter` | Disabled by default, explicit per-source consent, same output dir protections |
| `source_registry` | Parameterized queries, migration locking |
| `rights_manager` | Explicit confirmation per permission, audit trail |
| `accounts_interface` | Delegation — no account storage in source_manager |

---

## Unresolved Decisions (Require Explicit Approval)

| # | Decision | Options | Recommendation |
|---|----------|---------|----------------|
| 1 | **Video editor module approach** | A) Inspect existing editor elsewhere<br>B) Create new `video_editor` module first<br>C) Define Protocol only, implement later | **C** — Define Protocol in `editor_interface.py`; implement `video_editor` in Phase 3 |
| 2 | **Accounts module interface** | A) Source manager calls accounts module via Python import<br>B) Source manager calls accounts via CLI/subprocess<br>C) Shared SQLite database with defined schema | **A** — Python Protocol interface (`accounts_interface.py`); accounts module implements it |
| 3 | **Single vs. per-module databases** | A) Single `data/app.db` with namespaced tables<br>B) Per-module SQLite files (`data/source_manager.db`, `data/accounts.db`) | **A** — Single DB easier for transactions, migrations, backups |
| 4 | **Single vs. per-module config** | A) Single `config/app.yaml` with module sections<br>B) Per-module config files (`config/source_manager.yaml`, `config/accounts.yaml`) | **A** — Single config file; modules read their section |
| 5 | **FFprobe installation** | A) Require system FFmpeg install (provides both)<br>B) Bundle static ffprobe binary<br>C) Use alternative metadata library (e.g., `mediafile`) | **A** — System FFmpeg standard; document as prerequisite |
| 6 | **Configuration of `accounts_interface` implementation** | A) Environment variable pointing to module path<br>B) Config file entry<br>C) Auto-discovery via entry points | **B** — Config entry: `accounts_module: "backend.accounts"` |
| 7 | **Claude Code project settings** | A) Create `.claude/settings.json` with permissions<br>B) Rely on user global settings | **A** — Project-specific permissions for bash, python, file ops |

---

## Deliverables Checklist

- [ ] `backend/source_manager/` directory with all 14 modules
- [ ] `config/source_manager.yaml` (generated on first run; no accounts, no no_check_certificate)
- [ ] `data/source_manager.db` (created on first run with migrations; no account_profiles)
- [ ] `media/input/` — acquired source files
- [ ] `media/references/` — analysis JSON reports
- [ ] `media/processed/` — editor output (via editor_interface Protocol)
- [ ] `logs/source_manager.log` — structured logs
- [ ] `tests/source_manager/` — full test suite
- [ ] `IMPLEMENTATION_PLAN.md` — this document
- [ ] `ARCHITECTURE_AUDIT.md` — audit document
- [ ] CLI usable: `python -m backend.source_manager.cli --help`

---

## Next Steps (Awaiting Explicit Implementation Approval)

1. **Resolve unresolved decisions** (especially #1, #2, #5)
2. **Phase 0**: Foundation — FFprobe install, mandatory deps (`httpx`), config, docs
3. **Phase 1**: Source Manager Core — models, config, logging, url_validator, platform_detector, access_checker, source_registry, accounts_interface, editor_interface
4. **Phase 2**: Rights & Acquisition — rights_manager, download_manager, manual_upload, yt_dlp_adapter (disabled), analysis
5. **Phase 3**: Cross-Module Integration — accounts module, video_editor module, CLI

---

**Documentation updated. No implementation performed. Awaiting explicit approval to proceed.**