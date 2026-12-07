# Instagram AI — Architecture Audit & Recommendations (Post Consistency Review)

## Executive Summary

This audit inspects the `D:\Instagram-AI` project against the **17 official architecture areas** and the revised **URL-Based Video Source Module** implementation plan. The project is in **early scaffold state** — media directories exist, Instagram skills are installed, but **no backend modules exist yet**. The audit identifies missing directories, dependency gaps, architectural conflicts, and compliance risks. All corrections from the consistency review have been applied.

---

## 1. Existing Project Structure

### Official Architecture Inventory (17 Areas)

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

### Directories Present (4 of 17)

| Architecture Module | Status | Path | Contents |
|---------------------|--------|------|----------|
| `dashboard` | ✅ Exists | `/d/Instagram-AI/dashboard/` | Empty |
| `media` | ✅ Exists | `/d/Instagram-AI/media/` | `input/`, `processed/`, `published/`, `references/` |
| `data` | ✅ Exists | `/d/Instagram-AI/data/` | Empty |
| `config` | ✅ Exists | `/d/Instagram-AI/config/` | Empty |

### Directories Missing (13 of 17)

All backend modules (1-12 above) are missing. The `backend/` directory exists but is empty.

### Existing Code to Preserve

| Location | Description | Preserve? |
|----------|-------------|-----------|
| `/d/Instagram-AI/.claude/skills/ig-*` | 13 installed Instagram skills | ✅ Yes — working skills |
| `/d/Instagram-AI/instagram-agent-skill/` | Source skill repo (git submodule?) | ✅ Yes — reference |
| `/d/Instagram-AI/instagram-agent-skill/templates/voice.md` | Voice profile template | ✅ Yes — user configuration |
| `/d/Instagram-AI/media/*` | Media directory structure | ✅ Yes — expected layout |
| `/d/Instagram-AI/IMPLEMENTATION_PLAN.md` | Source manager plan | ✅ Yes — reference |
| `/d/Instagram-AI/ARCHITECTURE_AUDIT.md` | This audit document | ✅ Yes — reference |

---

## 2. Python, FFmpeg & FFprobe Integration

### Python Environment

| Item | Status | Details |
|------|--------|---------|
| Python version | ✅ 3.14.7 | `/d/Instagram-AI/.venv/Scripts/python.exe` |
| Virtual environment | ✅ Active | `.venv/` with site-packages |
| `moviepy` | ✅ 2.1.2 | Video processing |
| `imageio-ffmpeg` | ✅ 0.8.2 | Provides `ffmpeg` binary only |
| `instagrapi` | ✅ 3.2.24 | **Installed but excluded from acquisition** — skills-only usage |
| `pydantic` | ✅ 2.14.4 | Data validation |
| `pyyaml` | ✅ 6.0.4 | Config parsing |
| `python-dotenv` | ✅ Installed | Env loading |
| `httpx` | ❌ Missing | Only `httpx2` (2.17.0) — API incompatible |
| `yt-dlp` | ❌ Missing | Optional, opt-in only with explicit per-source consent |
| `python-json-logger` | ❌ Missing | Structured logging (stdlib fallback available) |

### FFmpeg / FFprobe

| Binary | Status | Path |
|--------|--------|------|
| `ffmpeg` | ✅ Via imageio-ffmpeg | `D:\Instagram-AI\.venv\Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v9.0.2.exe` |
| `ffprobe` | ❌ **Missing** | Not in imageio-ffmpeg, not in PATH, not in venv |

**Critical Finding**: `imageio-ffmpeg` only bundles `ffmpeg`, **not `ffprobe`**. The source manager's metadata extraction (`analysis.py`) and video validation (`download_manager.py`) require `ffprobe`. Must install system FFmpeg (provides both) or use alternative.

---

## 3. FreeLLMAPI & Claude Code Configuration

### Installation
- **Claude Code CLI**: Installed and functional
- **Python venv**: Active at `.venv/` with Python 3.14.7
- **Installed skills**: 13 Instagram skills in `.claude/skills/ig-*` (local copies from `instagram-agent-skill/`)

### Configuration
- **`.claude/settings.json`**: Not present — needs creation for project permissions (bash, python, file ops)
- **`.claude/settings.local.json`**: Not present — user-specific config
- **`CLAUDE.md`**: Not present — project documentation for Claude sessions
- **API Gateway / MCP**: Not configured — no external MCP servers

### API Connectivity
- **No API keys or secrets** stored in repository
- **No external LLM endpoints** configured (FreeLLMAPI not set up)
- **Model access**: Via Anthropic API (current session: Opus 5.5)

### Model Availability
- **Current session model**: Opus 5.5 (claude-opus-5-5)
- **Available via API**: Fable 5.2, Opus 5.5, Sonnet 5.5, Haiku 5.5
- **Local models**: None configured

### Security Note
No API keys, tokens, or secrets are stored in the repository. All credentials must be managed via environment variables or secure credential store (future `authentication` module).

---

## 4. Installed Instagram Skills (13/13)

| Skill | Purpose | CLI Tool | Python Tools |
|-------|---------|----------|--------------|
| `ig-reel` | Reel scripts from hooks | `/ig-reel` | `hookscore.py`, `beats.py` |
| `ig-viral` | Viral research, swipe file | `/ig-viral` | `swipe.py` |
| `ig-caption` | Caption linting | `/ig-caption` | `caption.py` |
| `ig-carousel` | Carousel posts | `/ig-carousel` | — |
| `ig-story` | Story sequences | `/ig-story` | — |
| `ig-profile` | Profile audit (100-pt rubric) | `/ig-profile` | — |
| `ig-plan` | Weekly content calendar | `/ig-plan` | — |
| `ig-human` | Humanizer (5-check panel) | `/ig-human` | `humanize.py`, `detect.py` |
| `ig-comment` | Comments on others' posts | `/ig-comment` | — |
| `ig-reply` | Reply to own comments | `/ig-reply` | — |
| `ig-dm` | DM outreach & follow-ups | `/ig-dm` | — |
| `ig-repurpose` | Long-form → Reels/Carousels | `/ig-repurpose` | — |
| `ig-audit` | Post-mortem analytics | `/ig-audit` | — |

**Integration Points with Source Manager**:
- `ig-repurpose` explicitly expects user video files ("If the source is a video the user owns, ask for the file too")
- `ig-reel` beat sheets need video duration → `analysis.py` metadata
- All skills read `voice.md` → `accounts` module should manage this

---

## 5. Dependency Analysis

### Conflicts & Gaps

| Dependency | Required By | Status | Conflict |
|------------|-------------|--------|----------|
| `httpx` | `download_manager.py` (direct downloads) | ❌ Missing (`httpx2` present but incompatible) | Must install `httpx>=0.27` |
| `yt-dlp` | `yt_dlp_adapter.py` (optional) | ❌ Missing | Optional, opt-in only, explicit per-source consent |
| `ffprobe` | `analysis.py`, `download_manager.py` validation | ❌ Missing | **Blocker** — must install system FFmpeg |
| `python-json-logger` | `logging_config.py` | ❌ Missing | Can use stdlib fallback |
| `pytest` | Test suite | ❌ Missing | Install in venv (dev dependency) |
| `pytest-mock` | Unit test mocking | ❌ Missing | Install in venv (dev dependency) |

### Installed But Restricted

| Package | Version | Restriction |
|---------|---------|-------------|
| `instagrapi` | 3.2.24 | **Excluded from acquisition** — unofficial Instagram API, violates ToS; skills-only usage with user consent |
| `curl_cffi` | 0.17.0 | Can substitute for `httpx` but prefer standard lib |

---

## 6. Source Manager Implementation Plan Review

### Alignment with Architecture

| Plan Component | Architecture Module | Status |
|----------------|---------------------|--------|
| `source_registry.py` (SQLite) | `source_manager` + `data` | ✅ Aligned |
| `download_manager.py` | `source_manager` | ✅ Aligned |
| `analysis.py` (ffprobe) | `source_manager` + `video_editor` | ⚠️ `video_editor` missing |
| `editor_interface.py` (Protocol) | `source_manager` → `video_editor` | ✅ Protocol defined, no implementation |
| `accounts_interface.py` (Protocol) | `source_manager` → `accounts` | ✅ Protocol defined, no implementation |
| `rights_manager.py` | `source_manager` + `compliance` | ⚠️ `compliance` missing |

### Plan Strengths
- Rights-separated data model (technical accessibility ≠ permissions)
- SSRF-safe download handler with private IP blocking
- Manual upload as first-class method (nullable `source_url`)
- External acquisition disabled by default (yt-dlp opt-in with explicit per-source consent)
- Migration strategy for SQLite
- Structured logging with stdlib fallback
- **Corrected rights workflow**: download/edit/publish permissions independent; publish permission not required for acquisition/analysis

### Plan Gaps vs. Architecture
1. **No `video_editor` module exists** — `editor_interface.py` defines Protocol only
2. **No `accounts` module** — `accounts_interface.py` defines Protocol only
3. **No `compliance` module** — rights workflow should integrate when available
4. **No `ai_orchestrator`** — future workflow coordination undefined
5. **FFprobe missing** — blocks `analysis.py` and download validation

---

## 7. Architectural Conflicts (Resolved in Plan)

| Conflict | Severity | Resolution in Plan |
|----------|----------|-------------------|
| `instagrapi` installed but prohibited | High | Explicitly excluded from acquisition; skills-only usage documented |
| `editor_interface.py` targets non-existent `video_editor` | High | **Resolved**: Defines `VideoEditor` Protocol; implementation deferred |
| `account_profiles` table in `source_manager` DB | Medium | **Resolved**: Removed; account validation via `accounts_interface` Protocol |
| `media/` directories at root vs. backend | Low | Root `media/` correct; backend references via config |
| `config/` empty but plan expects config | Low | Single `config/app.yaml` with module sections (plan updated) |
| Skills use `~/.claude/instagram/voice.md` | Medium | `accounts` module to manage voice profiles per account |

---

## 8. Phased Implementation Roadmap

### Phase 0: Foundation (Week 1) — **Prerequisites**

| Task | Owner | Dependencies |
|------|-------|--------------|
| Install system FFmpeg (includes ffprobe) | DevOps | Blocks Phase 1 |
| Install `httpx`, `pytest`, `pytest-mock` in venv | Dev | — |
| Create `.claude/settings.json` with permissions | Dev | — |
| Create `CLAUDE.md` documenting architecture | Dev | — |
| Create `config/app.yaml` with base config schema | Dev | — |

### Phase 1: Source Manager Core (Week 2-3)

| Task | Module | Dependencies |
|------|--------|--------------|
| `config.py`, `logging_config.py`, `models.py` | `source_manager` | Phase 0 |
| `url_validator.py`, `platform_detector.py` | `source_manager` | Phase 1a |
| `source_registry.py` with migrations (no account_profiles) | `source_manager` | Phase 1a |
| `access_checker.py` (technical only, no yt-dlp by default) | `source_manager` | Phase 1a |
| `accounts_interface.py` (Protocol) | `source_manager` | Phase 1a |
| `editor_interface.py` (Protocol) | `source_manager` | Phase 1a |
| Unit tests for above | `tests/source_manager/` | Phase 1b |

### Phase 2: Rights & Acquisition (Week 3-4)

| Task | Module | Dependencies |
|------|--------|--------------|
| `rights_manager.py` (corrected independent permissions) | `source_manager` | Phase 1 |
| `download_manager.py` (SSRF-safe) | `source_manager` | Phase 1 + FFprobe |
| `manual_upload.py` (nullable source_url) | `source_manager` | Phase 1 |
| `yt_dlp_adapter.py` (optional, disabled, explicit consent) | `source_manager` | Phase 1 + yt-dlp |
| `analysis.py` (ffprobe + moviepy, no publish perm required) | `source_manager` | Phase 1 + FFprobe |
| Integration tests | `tests/source_manager/` | Phase 2a |

### Phase 3: Cross-Module Integration (Week 4-5)

| Task | Module | Dependencies |
|------|--------|--------------|
| Create `accounts` module implementing `AccountsInterface` | `accounts` | Phase 1 |
| Migrate account validation to `accounts` module | `accounts` + `source_manager` | Phase 3a |
| Create `compliance` module for rights policies | `compliance` | Phase 2 |
| Create `video_editor` module implementing `VideoEditor` Protocol | `video_editor` | **Critical path** |
| CLI integration (`cli.py`) | `source_manager` | Phase 2 |

### Phase 4: Remaining Architecture (Week 5+)

| Module | Priority | Notes |
|--------|----------|-------|
| `authentication` | High | Instagram Graph API tokens |
| `publishing` | High | Requires `authentication` |
| `scheduler` | Medium | Cron-based, uses `publishing` |
| `content_research` | Medium | Uses `ig-viral` skill |
| `analytics` | Medium | Instagram Insights API |
| `comments` | Low | Uses `ig-reply`, `ig-comment` |
| `notifications` | Low | Webhooks, email, push |
| `ai_orchestrator` | Low | LLM workflow coordination |
| `dashboard` | Low | Already exists (empty) |

---

## 9. Security, Privacy, Copyright & Compliance Risks

### Critical Risks (Must Address)

| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| **Instagram ToS violation** via unofficial APIs | High | Account ban, legal | **Excluded from acquisition**; skills-only with user consent |
| **Copyright infringement** downloading third-party content | High | Legal, DMCA, account strike | Rights workflow enforces `download_permission=PERMITTED` + user confirmation |
| **SSRF via direct downloads** | Medium | Internal network access | DNS rebinding protection, IP allowlist, redirect validation |
| **Private data in logs** (URLs, paths) | Medium | Privacy leak | Structured logging with redaction, no PII in logs |
| **FFmpeg/FFprobe command injection** | Low | RCE | Use subprocess with args list, validate file paths |

### High Risks

| Risk | Mitigation |
|------|------------|
| **No authentication module** — tokens stored insecurely | Create `authentication` module with encrypted token storage |
| **No compliance module** — brand safety, FTC disclosure | Create `compliance` module with policy engine |
| **Manual upload path traversal** | Sanitize filenames, use `pathlib`, restrict to `media/input/` |
| **SQLite concurrent access** | WAL mode, connection pooling, migration locking |

### Medium Risks

| Risk | Mitigation |
|------|------------|
| **yt-dlp downloads private content** | Disabled by default; only enabled with explicit user consent per source |
| **Large file DoS** (disk fill) | `max_file_size_mb` enforced during streaming download |
| **Redirect loops** | `max_redirects=5`, redirect chain logging |
| **Skill prompt injection** | Skills run locally, no network; sanitize user input to skills |

### Instagram API Compliance

| Requirement | Status | Action |
|-------------|--------|--------|
| Use official Graph API for publishing | ❌ Not implemented | Build `authentication` + `publishing` modules |
| No automated scraping | ✅ Plan respects this | `access_checker` uses public endpoints only |
| User consent for data use | ✅ Plan has rights workflow | `rights_manager.py` records explicit confirmation |
| Rate limiting | ⚠️ Not addressed | `scheduler` + `publishing` must implement |
| App Review for production | ⚠️ Future | Document required permissions |

---

## 10. Testing Strategy

### Test Pyramid

```
                    ┌─────────────┐
                    │  E2E Tests  │  ← 2-3 scenarios (manual upload → edit → publish)
                    │   (Manual)  │
                   ┌┴─────────────┴┐
                  │ Integration    │  ← Real ffprobe, SQLite, HTTP (httpbin/local)
                  │  (Automated)   │
                 ┌┴────────────────┴┐
                │ Unit Tests        │  ← 100% coverage target, all mocks
                │  (Automated)      │
                └───────────────────┘
```

### Test Organization

```
tests/
├── conftest.py                      # Shared fixtures, test config
├── source_manager/
│   ├── test_models.py               # Pydantic validation (nullable source_url)
│   ├── test_config.py               # Config loading (no accounts, no no_check_cert)
│   ├── test_url_validator.py        # URL normalization, scheme blocking
│   ├── test_platform_detector.py    # Pattern matching per platform
│   ├── test_access_checker.py       # Technical accessibility (mocked HTTP, no yt-dlp default)
│   ├── test_rights_manager.py       # Corrected rights workflow (independent permissions)
│   ├── test_source_registry.py      # SQLite CRUD + migrations (no account_profiles)
│   ├── test_download_manager.py     # SSRF, size limits, redirects, hash
│   ├── test_manual_upload.py        # Path safety, ffprobe validation, nullable source_url
│   ├── test_yt_dlp_adapter.py       # Conditional (skip if disabled)
│   ├── test_analysis.py             # Metadata extraction (fixture videos)
│   ├── test_editor_interface.py     # Protocol contract compliance (mocked)
│   ├── test_accounts_interface.py   # Accounts interface contract (mocked)
│   └── test_integration.py          # End-to-end workflow
├── accounts/
│   └── test_account_profiles.py     # Account CRUD, validation
├── compliance/
│   └── test_rights_policy.py        # Permission evaluation logic
└── fixtures/
    ├── videos/
    │   ├── valid_mp4_1080p_5s.mp4   # ~500KB test video
    │   ├── valid_webm_720p_3s.webm
    │   └── corrupt.mp4
    └── urls.json                    # Test URLs per platform (mocked)
```

### Running Tests

```bash
# Unit tests only (fast, mocked)
/d/Instagram-AI/.venv/Scripts/python.exe -m pytest tests/source_manager/ -v -k "not integration"

# Integration tests (requires ffprobe, local HTTP server)
/d/Instagram-AI/.venv/Scripts/python.exe -m pytest tests/source_manager/test_integration.py -v

# Full suite with coverage
/d/Instagram-AI/.venv/Scripts/python.exe -m pytest tests/ --cov=backend --cov-report=term-missing
```

### CI/CD Gates (Future)

| Gate | Threshold |
|------|-----------|
| Unit test coverage | ≥ 90% |
| Integration tests | Pass |
| Security tests | Pass (SSRF, path traversal, size limits) |
| Lint (ruff) | Pass |
| Type check (mypy) | Pass |

---

## 11. Recommendations Summary

### Immediate (Before Any Implementation)

1. **Install system FFmpeg** — provides `ffprobe` required by `analysis.py` and `download_manager.py`
2. **Install mandatory Python deps**: `httpx` (not `httpx2`), `pytest`, `pytest-mock`
3. **Isolate `instagrapi`** — document skills-only usage; exclude from backend acquisition code
4. **Create `CLAUDE.md`** — document architecture for future Claude sessions
5. **Create `.claude/settings.json`** — define permissions for bash, python, file ops
6. **Create `config/app.yaml`** — single config with module sections

### Architecture Decisions Needed (Unresolved)

| # | Decision | Options | Recommendation |
|---|----------|---------|----------------|
| 1 | **Video editor module approach** | A) Inspect existing editor elsewhere<br>B) Create new `video_editor` module first<br>C) Define Protocol only, implement later | **C** — Define Protocol in `editor_interface.py`; implement `video_editor` in Phase 3 |
| 2 | **Accounts module interface** | A) Source manager calls accounts module via Python import<br>B) Source manager calls accounts via CLI/subprocess<br>C) Shared SQLite database with defined schema | **A** — Python Protocol interface (`accounts_interface.py`); accounts module implements it |
| 3 | **Single vs. per-module databases** | A) Single `data/app.db` with namespaced tables<br>B) Per-module SQLite files | **A** — Single DB easier for transactions, migrations, backups |
| 4 | **Single vs. per-module config** | A) Single `config/app.yaml` with module sections<br>B) Per-module config files | **A** — Single config file; modules read their section |
| 5 | **FFprobe installation** | A) Require system FFmpeg install (provides both)<br>B) Bundle static ffprobe binary<br>C) Use alternative metadata library | **A** — System FFmpeg standard; document as prerequisite |
| 6 | **Configuration of `accounts_interface` implementation** | A) Environment variable pointing to module path<br>B) Config file entry<br>C) Auto-discovery via entry points | **B** — Config entry: `accounts_module: "backend.accounts"` |
| 7 | **Claude Code project settings** | A) Create `.claude/settings.json` with permissions<br>B) Rely on user global settings | **A** — Project-specific permissions for bash, python, file ops |

---

## 12. Approval Request

This audit is **inspection only**. No files modified. Please approve to proceed with:

1. **Resolve unresolved decisions** (especially #1, #2, #5)
2. **Phase 0** — Foundation (FFmpeg, deps, config, docs)
3. **Phase 1** — Source Manager Core
4. **Phase 2** — Rights & Acquisition
5. **Phase 3** — Cross-Module Integration (requires `video_editor` and `accounts` modules)

**Key Decisions Required**: 
- Video editor approach (Protocol-first recommended)
- Accounts module interface (Protocol + Python import recommended)
- FFprobe via system FFmpeg (recommended)

---

*Audit completed: 2026-12-02 (Post Consistency Review)*
*Project: D:\Instagram-AI*
*Next: Awaiting approval for Phase 0 implementation*