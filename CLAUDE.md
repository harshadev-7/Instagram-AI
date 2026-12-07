# Instagram AI - Claude Code Project

## Project Overview

This project is an automated Instagram Reel editing engine built with Python and Claude Code. It processes video sources from various platforms and prepares them for Instagram publishing with rights-respecting workflows.

## Core Principles

1. **No unofficial Instagram APIs** — Only official, rights-respecting acquisition methods
2. **No assumed authorization** — Public ≠ authorized. Every source requires explicit permission
3. **Rights-first workflow** — Technical accessibility, copyright, download permission, edit permission, and publish permission are tracked separately
4. **SSRF-safe operations** — All downloads use strict validation and private-network protection

## Project Structure

```
backend/
├── source_manager/      # Video source acquisition module
│   ├── __init__.py
│   ├── models.py
│   ├── url_validator.py
│   ├── platform_detector.py
│   ├── access_checker.py
│   ├── rights_manager.py
│   ├── source_registry.py
│   ├── download_manager.py
│   ├── manual_upload.py
│   ├── yt_dlp_adapter.py
│   ├── analysis.py
│   ├── editor_interface.py
│   ├── accounts_interface.py
│   ├── logging_config.py
│   ├── config.py
│   ├── cli.py
├── accounts/            # Account management module
├── authentication/      # Authentication module
├── content_research/    # Content research module
├── video_editor/        # Video editing module
├── publishing/          # Publishing module
├── comments/            # Comments handling module
├── analytics/           # Analytics module
├── scheduler/           # Content scheduler module
├── ai_orchestrator/     # AI orchestration module
├── compliance/          # Compliance module
├── notifications/       # Notifications module
└── dashboard/           # Dashboard module (exists, empty)

media/                    # User media files (gitignored)
config/                   # Configuration files
data/                     # SQLite databases (gitignored)
tests/                    # Test suite
logs/                     # Log files (gitignored)
```

## Development Commands

```powershell
# Activate virtual environment
.\.venv\Scripts\Activate.ps1

# Run tests
python -m pytest tests/ -v

# Run CLI
python -m backend.source_manager.cli --help

# Check FFmpeg availability
where.exe ffmpeg
where.exe ffprobe
```

## Security Notes

- `python:*` commands require explicit approval (denied by default)
- No secrets stored in repository
- Media files are gitignored but preserved locally
- All downloads are SSRF-safe with private IP blocking

---
*Generated with [Claude Code](https://claude.com/claude-code)*