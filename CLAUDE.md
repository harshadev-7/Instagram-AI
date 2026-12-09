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
│   └── cli.py
├── accounts/            # Account management module
│   └── oauth_manager.py
├── authentication/      # Authentication module
├── content_research/    # Content research module
├── video_editor/        # Video editing module
│   ├── __init__.py
│   ├── models.py
│   ├── editor.py
│   ├── pipeline.py
│   ├── renderer.py
│   ├── effects.py
│   ├── audio_processor.py
│   ├── color_grader.py
│   ├── subtitles.py
│   ├── scene_detector.py
│   ├── clip_selector.py
│   ├── analyzer.py
│   ├── transformer.py
│   ├── frame_analyzer.py
│   ├── production_pipeline.py
│   └── adapter.py
├── publishing/          # Publishing module
│   └── publisher.py
├── comments/            # Comments handling module
├── analytics/           # Analytics module
├── scheduler/           # Content scheduler module
├── ai_orchestrator/     # AI orchestration module
├── compliance/          # Compliance module
│   ├── __init__.py
│   ├── models.py
│   ├── checker.py
│   └── database.py
├── notifications/       # Notifications module
│   ├── __init__.py
│   ├── models.py
│   ├── config.py
│   ├── notification_service.py
│   ├── notification_storage.py
│   ├── email_notifier.py
│   ├── push_notifier.py
│   ├── slack_notifier.py
│   └── webhook_notifier.py
├── operator/            # CLI interfaces
│   ├── __init__.py
│   ├── cli.py
│   └── control_cli.py
├── agent/               # Automation agent module
│   ├── __init__.py
│   └── main.py
├── integration/         # End-to-end integration
├── runtime/             # Runtime infrastructure
├── common/              # Shared utilities
├── accounts/            # Account models and services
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

# Run Instagram automation agent
python -m backend.agent.main --help

# Run batch automation
python run_automation.py --help

# Run with dry-run mode (no actual publishing)
python run_automation.py --dry-run --all

# Run continuous loop (hourly)
python run_automation.py --loop --interval 3600

# Generate daily report
python run_automation.py --report

# Run PowerShell script wrapper
.\run_all.ps1 --dry-run --all

# Pause automation (creates STOP file)
python run_automation.py --stop

# Resume automation (removes STOP file)
python run_automation.py --resume

# Kill switch (halt all operations)
python run_automation.py --kill --kill-reason "maintenance"

# Show system status
python -m backend.operator.cli status

# Show operator CLI help
python -m backend.operator.cli --help
```

## Safety Controls

- **STOP file**: Creates `STOP` file to pause automation (checked every cycle)
- **KILL_SWITCH file**: Creates `KILL_SWITCH` file to halt all operations immediately
- **Error limits**: Maximum 10 errors per account before automatic stop
- **Dry-run mode**: Test automation without actual publishing
- **Stop file auto-cleanup**: Stop file persists until manual resume

## Automation Architecture (Phase 8)

The system orchestrates 4 Instagram accounts through the following pipeline:

1. **Account Configuration**: Each account has defined niche, posting times, daily caps, allowed sources
2. **Content Research**: AI-powered content idea generation per niche
3. **Video Creation**: Rights-verified source processing with niche-specific editing styles
4. **Compliance Check**: Content validation before publishing
5. **Queue Management**: Scheduled posts with approval workflow
6. **Metrics Tracking**: Daily post counts, errors, and performance per account

### Account Flow

```
Configuration → Research → Create Video → Check Compliance → Queue → Publish
                    ↓                                        ↑
                Rights Check -------------------------------|
```

## Account Configuration

Accounts are configured in `config/accounts.yaml` with:

- `handle`: Instagram username
- `niche`: Content category (fitness, cooking, tech, lifestyle)
- `posting_times`: List of hours (local time) for posting
- `daily_post_cap`: Maximum posts per day
- `hashtags`: Default hashtags for the account
- `allowed_content_sources`: Licensed sources permitted
- `auto_approve`: Skip human approval for posts
- `rights_tracking`: Music and image asset permissions

## Security Notes

- `python:*` commands require explicit approval (denied by default)
- No secrets stored in repository
- Media files are gitignored but preserved locally
- All downloads are SSRF-safe with private IP blocking
- Rights verification required for each content source

---
*Generated with [Claude Code](https://claude.ai/code)*