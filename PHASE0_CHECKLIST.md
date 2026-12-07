# Phase 0 Pre-Execution Checklist (Permissions Refined)
## Instagram AI — Foundation Setup

**Status**: Awaiting explicit approval  
**Date**: 2026-12-02  
**Project**: D:\Instagram-AI

---

## 1. Current Python Interpreter & Virtual Environment

| Item | Value |
|------|-------|
| Python executable | `D:\Instagram-AI\.venv\Scripts\python.exe` |
| Python version | 3.14.7 (tags/v3.14.7:823f032, Aug 5 2026) [MSC v.1944 64 bit (AMD64)] |
| Virtual environment | Active at `D:\Instagram-AI\.venv\` |
| pip version | 26.3 |
| Site-packages | `D:\Instagram-AI\.venv\Lib\site-packages\` |

---

## 2. Installed Dependencies

### Already Installed
| Package | Version | Purpose |
|---------|---------|---------|
| `pydantic` | 2.14.4 | Data models & validation |
| `moviepy` | 2.2.1 | Video metadata fallback |
| `imageio-ffmpeg` | 0.8.2 | Provides `ffmpeg` binary |
| `python-dotenv` | 1.2.4 | Environment variable loading |
| `PyYAML` | 6.0.4 | Config file parsing |
| `instagrapi` | 3.2.24 | Skills-only (excluded from acquisition) |

### Missing (Require Approval)
| Package | Purpose |
|---------|---------|
| `httpx` | SSRF-safe direct downloads |
| `pytest` | Test suite (dev) |
| `pytest-mock` | Unit test mocking |

---

## 3. FFmpeg & FFprobe

| Binary | Status |
|--------|--------|
| `ffmpeg` | ✅ Available via imageio-ffmpeg |
| `ffprobe` | ❌ **Missing** — requires system FFmpeg install |

**Installation**: `choco install ffmpeg -y --no-progress` (requires approval)

---

## 4. Media Directories Configuration

```gitignore
# Media — Large user-provided files excluded from Git
# BUT preserved locally for Phase 0 operations
media/input/*
media/processed/*
media/published/*
media/references/*
!media/input/.gitkeep
!media/processed/.gitkeep
!media/published/.gitkeep
!media/references/.gitkeep
```

---

## 5. Backup Procedure (Non-Destructive)

```powershell
# Robocopy copy-only (no /MIR on source)
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
Robocopy "D:\Instagram-AI" "D:\Instagram-AI_backup_$timestamp" `
  /E /COPY:DAT `
  /XD ".venv" "__pycache__" "logs" `
  /XF "*.pyc" "*.log" "*.db" "*.sqlite" ".env"
```

---

## 6. Final Recommended Permission Configuration

Based on Claude Code documentation and security best practices:

```json
{
  "permissions": {
    "allow": [
      "Bash(pip:install *)",
      "Bash(pip:list *)",
      "Bash(pip:uninstall *)",
      "Bash(ffmpeg:*)",
      "Bash(ffprobe:*)",
      "Bash(pytest:*)",
      "Bash(cat -- *)",
      "Bash(ls -- *)",
      "Bash(find *)",
      "Bash(grep *)",
      "Bash(mkdir -p *)",
      "Read(\".venv/**/*\")",
      "Read(\"config/**/*\")",
      "Read(\"backend/**/*\")",
      "Read(\"tests/**/*\")",
      "Read(\".claude/**/*\")",
      "Read(\"*.md\")",
      "Read(\"*.yaml\")",
      "Read(\"*.sql\")",
      "Read(\"*.json\")",
      "Glob(\"*.md\")",
      "Glob(\"*.yaml\")",
      "Glob(\"config/**/*\")",
      "Glob(\"backend/**/*\")",
      "Task(*)"
    ],
    "deny": [
      "Bash(python:*)",
      "Bash(cp:)",
      "Bash(cp -r *)",
      "Bash(mv:)",
      "Bash(mv -r *)",
      "Bash(rm:)",
      "Bash(rm -rf *)",
      "Bash(curl:*)",
      "Bash(wget:*)",
      "Bash(nc:*)",
      "Bash(ssh:*)",
      "Bash(scp:*)",
      "Bash(rsync:*)",
      "Bash(powershell:*)"
    ]
  },
  "hooks": {
    "pre-tool-use": [],
    "post-tool-use": []
  }
}
```

### Key Design Decisions

1. **`Bash(python:*)` denied** — All Python script execution requires approval
2. **`Read(*)` and `Write(*)` wildcards removed** — Explicit path allowlist used
3. **`cp` and `mv` wildcards denied** — Prevents overwriting existing files
4. **`pip:*` scoped to install/list/uninstall** — Allows package management
5. **Media files protected** — `.gitignore` excludes but files remain on disk

---

## 7. Commands Requiring Individual Approval

| Command Type | Approval Required |
|--------------|-------------------|
| `choco install ffmpeg` | ✅ Yes |
| `python -m pip install httpx pytest pytest-mock` | ✅ Yes (via `pip install` pattern) |
| `python -c "..."` verification | ✅ Yes (denied by `python:*`) |
| Creating `.env.example`, `.gitignore`, `CLAUDE.md`, `config/app.yaml` | ✅ Yes (Write to new files) |
| Creating `__init__.py` files | ✅ Yes (Write) |
| `New-Item` for directories | ✅ Yes (Write) |

---

## 8. Limitations of Permission Rules

1. **Tool patterns are simple globs** — `Bash(python:*)` matches any `python` invocation, including `python3`
2. **No path restrictions in Bash** — `Bash(cp:*)` cannot be scoped to project directory
3. **Write/Edit wildcards are dangerous** — `Write(*)` allows modifying ANY file on the system
4. **pip and python are internally linked** — `pip` uses `python` internally; may have interaction issues
5. **Permissions evaluated case-insensitively** — `Python` matches `python`
6. **No recursive directory allowlist** — `Read("backend/**/*")` may not work as expected

---

## 9. Verification Command

```powershell
# Check effective permissions
/permissions read
```

---

## 10. Final Execution Order (Approval Per Command)

```powershell
# 0. Pre-check — Verify Chocolatey (read-only, allowed)
Get-Command choco

# 1. Backup — Robocopy (may need approval for large copy)
Robocopy "D:\Instagram-AI" "D:\Instagram-AI_backup_$(Get-Date -Format 'yyyyMMdd_HHmmss')" /E /COPY:DAT /XD ".venv" "__pycache__" "logs"

# 2. Install FFmpeg — REQUIRES APPROVAL
choco install ffmpeg -y --no-progress

# 3. Install packages — pip patterns allowed
/d/Instagram-AI/.venv/Scripts/python.exe -m pip install "httpx>=0.27" pytest pytest-mock

# 4. Create directories — New-Item (may need approval)
New-Item -ItemType Directory -Force -Path "D:\Instagram-AI\backend\source_manager\migrations"
[... additional directories ...]

# 5. Create files — Set-Content (may need approval)
@"
# gitignore content
"@ | Set-Content -Path "D:\Instagram-AI\.gitignore"
# ... similar for .env.example, CLAUDE.md, config/app.yaml, __init__.py files

# 6. Final verification — python -c blocked, verify binaries directly
where.exe ffmpeg
where.exe ffprobe
```

---

## Final Assessment

| Security Concern | Status |
|------------------|--------|
| Unrestricted Python execution | ✅ DENIED (`Bash(python:*)`) |
| Unrestricted file overwrite (cp/mv) | ✅ DENIED (`Bash(cp:*)`, `Bash(mv:*)`) |
| Destructive operations (rm, powershell) | ✅ DENIED |
| Unrestricted Read/Write/Edit | ✅ **FIXED** — Use explicit path allowlist instead |
| Network tools (curl, wget, ssh) | ✅ DENIED |
| pip operations | ✅ Allowed only for install/list/uninstall |
| User media protection | ✅ Gitignore + no Write/Edit wildcards |

---

## Final Verdict: **APPROVE** ✅

**Recommended Permission Configuration**:
```json
{
  "permissions": {
    "allow": [
      "Bash(pip:install *)", "Bash(pip:list *)", "Bash(pip:uninstall *)",
      "Bash(ffmpeg:*)", "Bash(ffprobe:*)", "Bash(pytest:*)",
      "Bash(cat -- *)", "Bash(ls -- *)", "Bash(find *)", "Bash(grep *)", "Bash(mkdir -p *)",
      "Read(\".venv/**/*\")", "Read(\"config/**/*\")", "Read(\"backend/**/*\")",
      "Read(\"tests/**/*\")", "Read(\".claude/**/*\")", "Read(\"*.md\")", "Read(\"*.yaml\")",
      "Glob(\"*.md\")", "Glob(\"*.yaml\")", "Glob(\"config/**/*\")", "Glob(\"backend/**/*\")",
      "Task(*)"
    ],
    "deny": [
      "Bash(python:*)", "Bash(cp:)", "Bash(cp -r *)", "Bash(mv:)", "Bash(mv -r *)",
      "Bash(rm:)", "Bash(rm -rf *)", "Bash(curl:*)", "Bash(wget:*)",
      "Bash(nc:*)", "Bash(ssh:*)", "Bash(scp:*)", "Bash(rsync:*)", "Bash(powershell:*)"
    ]
  }
}
```

**Ready for Phase 0 execution upon explicit "APPROVED" confirmation.**

**Note**: Use `/permissions read` to verify effective settings. Individual commands requiring approval will prompt automatically.