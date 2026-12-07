# Phase 0 Safety & Compatibility Review

**Date**: 2026-12-02  
**Project**: D:\Instagram-AI  
**Reviewer**: Automated pre-execution audit  
**Verdict**: **DO NOT APPROVE** — Critical issues require correction before execution

---

## 1. Python 3.14.7 Compatibility Assessment

### Mandatory Dependencies

| Package | Required Version | Available Wheel | Compatibility |
|---------|------------------|-----------------|---------------|
| `httpx` | >=0.27 | `httpx-0.29.0-py3-none-any.whl` | ✅ Universal wheel (any Python 3.8+) |
| `pytest` | latest | `pytest-9.2.0-py3-none-any.whl` | ✅ Universal wheel |
| `pytest-mock` | latest | `pytest_mock-3.17.0-py3-none-any.whl` | ✅ Universal wheel |

**Dependencies of `httpx`** (auto-resolved):
- `httpcore==1.*` → `httpcore-1.0.9-py3-none-any.whl` ✅
- `anyio` → already 4.16.0 ✅
- `h11>=0.16` → already 0.16.0 ✅
- `idna` → already 3.20 ✅
- `certifi` → already 2026.11.20 ✅
- `typing_extensions>=4.16.0` → already 4.16.0 ✅

**Verdict**: ✅ **All mandatory dependencies have universal wheels compatible with Python 3.14.7**. No compilation required.

### Optional Dependencies
| Package | Status |
|---------|--------|
| `yt-dlp` | Universal wheel available (tested separately) |
| `python-json-logger` | Universal wheel available |

### Python Version Recommendation
**Python 3.14.7 is acceptable**. All required packages provide `py3-none-any` wheels. No need to downgrade to 3.13 or 3.12.

**Caveat**: Python 3.14 is very new (released August 2026). If any issues arise, fallback to 3.12/3.13 is straightforward but not currently necessary.

---

## 2. FFmpeg & FFprobe Installation Verification

### Current State
- **winget**: ❌ Not available in this environment
- **Chocolatey**: ✅ Available at `/c/ProgramData/chocolatey/bin/choco` (v2.7.4)
- **Scoop**: ❌ Not available
- **Manual download**: Always available

### Chocolatey Package Verified
```
ffmpeg 9.1.0 [Approved]
```
- Version 9.1.0 (released 2024) — well above minimum 5.0
- Includes both `ffmpeg.exe` and `ffprobe.exe`
- Installs to SYSTEM PATH by default

### Recommended Command (Corrected)
```powershell
# Use Chocolatey (confirmed available)
choco install ffmpeg -y --no-progress

# Verify installation
refreshenv  # or restart shell
ffmpeg -version
ffprobe -version
```

### ImageIO-FFmpeg Compatibility
**No conflict expected**:
- `imageio-ffmpeg` bundles its own `ffmpeg` binary at `~/.venv/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe`
- System FFmpeg installs to `C:\ProgramData\chocolatey\bin\` (or similar) and adds to SYSTEM PATH
- Python's `shutil.which()` searches PATH first, then imageio-ffmpeg fallback in `verify_ffmpeg()`
- Both can coexist; system FFmpeg takes precedence in PATH

**Risk**: None. Imageio-ffmpeg is used only as fallback when system FFmpeg not found.

---

## 3. PowerShell Command Safety Review

### Destructive Operations Check

| Command | Risk Level | Assessment |
|---------|------------|------------|
| `New-Item -Force` | Low | Creates directories/files; `-Force` only overrides if same type |
| `Set-Content` | Low | Writes new files; no existing files to overwrite |
| `Compress-Archive` | Low | Creates backup; excludes venv, cache, media |
| `choco install ffmpeg` | Medium | Installs system package; reversible via `choco uninstall ffmpeg` |
| `pip install` | Medium | Installs to venv; reversible via `pip uninstall` |
| `Expand-Archive` (rollback) | Medium | Restores to separate directory; non-destructive |

### **Critical Issue: `Bash(rm:*)` Permission**
**File**: `.claude/settings.json` (Step 8)
```json
"Bash(rm:*)"
```
**Problem**: Allows unrestricted file deletion via `rm -rf` equivalent. Violates "Reject destructive file operations".

**Correction Required**: Remove `Bash(rm:*)` from allow list. Use `Bash(mv:*)` for safe moves instead.

### **Critical Issue: Network Access Permissions**
**File**: `.claude/settings.json` (Step 8)
```json
"Bash(curl:*)", "Bash(wget:*)", "Bash(nc:*)", "Bash(ssh:*)", "Bash(scp:*)", "Bash(rsync:*)"
```
**Status**: ✅ Correctly **denied**. Good.

### **Issue: Overly Broad `Bash(python:*)`**
**Current**: Allows any python command including `python -c "import os; os.system('rm -rf /')"`
**Recommendation**: Restrict to specific scripts or add `--isolated` flag. However, this is a known limitation of Claude Code's permission model. Acceptable with venv isolation.

---

## 4. `.gitignore` Review

### Current Media Section
```gitignore
# Media (user content - large files)
media/input/*
media/processed/*
media/published/*
!media/input/.gitkeep
!media/processed/.gitkeep
!media/published/.gitkeep
!media/references/.gitkeep
```

### Issues Found

| Issue | Severity | Description |
|-------|----------|-------------|
| `media/references/*` not ignored | **Medium** | Analysis JSON reports in `media/references/` are generated artifacts, not source code. Should be ignored with `.gitkeep` exception. |
| User-provided reference media | **Low** | `media/references/` is for analysis reports (JSON), not user media. User media goes to `media/input/`. Naming is clear. |
| No `.gitkeep` for `media/references/` in ignore pattern | **Medium** | The exception `!media/references/.gitkeep` exists but the ignore pattern `media/references/*` is missing. |

### Corrected Media Section
```gitignore
# Media (user content - large files)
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

## 5. `.claude/settings.json` Review

### Current Permissions
```json
{
  "permissions": {
    "allow": [
      "Bash(python:*)",
      "Bash(pip:*)",
      "Bash(ffmpeg:*)",
      "Bash(ffprobe:*)",
      "Bash(pytest:*)",
      "Bash(cat:*)",
      "Bash(ls:*)",
      "Bash(find:*)",
      "Bash(grep:*)",
      "Bash(mkdir:*)",
      "Bash(cp:*)",
      "Bash(mv:*)",
      "Bash(rm:*)",
      "Read(*)",
      "Write(*)",
      "Edit(*)",
      "Glob(*)",
      "Grep(*)",
      "Task(*)"
    ],
    "deny": [
      "Bash(curl:*)",
      "Bash(wget:*)",
      "Bash(nc:*)",
      "Bash(ssh:*)",
      "Bash(scp:*)",
      "Bash(rsync:*)"
    ]
  }
}
```

### Issues

| Issue | Severity | Fix |
|-------|----------|-----|
| `Bash(rm:*)` allowed | **Critical** | **Remove** — allows destructive deletion |
| `Bash(mv:*)` allowed | Low | Acceptable for file moves |
| `Bash(cp:*)` allowed | Low | Acceptable for copies |
| `Bash(python:*)` broad | Medium | Acceptable with venv isolation; cannot easily restrict further |

### Corrected Permissions
```json
{
  "permissions": {
    "allow": [
      "Bash(python:*)",
      "Bash(pip:*)",
      "Bash(ffmpeg:*)",
      "Bash(ffprobe:*)",
      "Bash(pytest:*)",
      "Bash(cat:*)",
      "Bash(ls:*)",
      "Bash(find:*)",
      "Bash(grep:*)",
      "Bash(mkdir:*)",
      "Bash(cp:*)",
      "Bash(mv:*)",
      "Read(*)",
      "Write(*)",
      "Edit(*)",
      "Glob(*)",
      "Grep(*)",
      "Task(*)"
    ],
    "deny": [
      "Bash(curl:*)",
      "Bash(wget:*)",
      "Bash(nc:*)",
      "Bash(ssh:*)",
      "Bash(scp:*)",
      "Bash(rsync:*)",
      "Bash(rm:*)"
    ]
  }
}
```

---

## 6. `.env.example` Review

**Status**: ✅ **Contains placeholders only** — no real values.
```env
# All values are empty or commented:
DATABASE_PATH=data/app.db
FFMPEG_PATH=
FFPROBE_PATH=
LOG_LEVEL=INFO
LOG_FILE=logs/source_manager.log
# INSTAGRAM_APP_ID=
# INSTAGRAM_APP_SECRET=
# INSTAGRAM_ACCESS_TOKEN=
# FREELLM_API_URL=
# FREELLM_API_KEY=
```
No API keys, tokens, or credentials present.

---

## 7. Database, Logs, Venv, Media Protection

| Asset | Protected? | Mechanism |
|-------|------------|-----------|
| `data/app.db` | ✅ | `.gitignore: data/*.db` |
| `data/*.db-*` (WAL/SHM) | ✅ | `.gitignore: data/*.db-*` |
| `logs/` | ✅ | `.gitignore: logs/` |
| `.venv/` | ✅ | `.gitignore: .venv/` |
| `media/input/` | ✅ | `.gitignore: media/input/*` |
| `media/processed/` | ✅ | `.gitignore: media/processed/*` |
| `media/published/` | ✅ | `.gitignore: media/published/*` |
| `media/references/` | ❌ | **Missing ignore pattern** (see Section 4) |
| `.env` | ✅ | `.gitignore: .env` |
| `*.log` | ✅ | `.gitignore: *.log` |

---

## 8. Backup & Rollback Sufficiency

### Pre-Execution Backup
```powershell
Compress-Archive -Path "D:\Instagram-AI\*" -DestinationPath "D:\Instagram-AI_backup_$timestamp.zip" -Exclude ".venv", "__pycache__", "*.pyc", "*.log", "media/input/*", "media/processed/*", "media/published/*"
```
**Issues**:
- Excludes `media/references/*` — should also exclude or include with note
- `-Exclude` pattern for directories may not recurse correctly in PowerShell 5.1
- Better: Use `Robocopy` with `/MIR` for reliable backup

### Rollback Procedure
```powershell
Expand-Archive -Path "D:\Instagram-AI_backup_YYYYMMDD_HHMMSS.zip" -DestinationPath "D:\Instagram-AI_Rollback" -Force
```
**Issues**:
- Extracts to separate directory — manual file comparison needed
- No automated "restore to original location" command

### Phase 0 Rollback
```powershell
# Dependencies
pip uninstall httpx pytest pytest-mock
# FFmpeg
choco uninstall ffmpeg
# Files
Remove-Item .gitignore, .env.example, .claude/settings.json, CLAUDE.md, config/app.yaml
# Directories
Remove-Item -Recurse backend/source_manager/, logs/
```
**Assessment**: ✅ Adequate for Phase 0 (only additive changes).

---

## 9. Critical Issues Summary

| # | Issue | Severity | Location |
|---|-------|----------|----------|
| 1 | `Bash(rm:*)` allowed in permissions | **Critical** | `.claude/settings.json` Step 8 |
| 2 | `media/references/*` not gitignored | **Medium** | `.gitignore` Step 6 |
| 3 | Backup `-Exclude` patterns may not work reliably | **Medium** | Backup Step 10 |
| 4 | `winget` not available; Chocolatey command needs `-y` flag | **Low** | Step 2 |

---

## 10. Recommended Corrections

### Correction 1: Fix `.claude/settings.json` (Critical)
Remove `Bash(rm:*)` from allow, add to deny.

### Correction 2: Fix `.gitignore` (Medium)
Add `media/references/*` to ignore patterns.

### Correction 3: Update FFmpeg Install Command (Low)
Use `choco install ffmpeg -y --no-progress` with explicit flags.

### Correction 4: Improve Backup Command (Medium)
Use `Robocopy` for reliable backup:
```powershell
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupPath = "D:\Instagram-AI_backup_$timestamp"
Robocopy "D:\Instagram-AI" $backupPath /MIR /XD ".venv" "__pycache__" ".pytest_cache" "media/input" "media/processed" "media/published" "media/references" /XF "*.pyc" "*.log" "*.db" "*.db-*" /R:1 /W:1
```

### Correction 5: Verify Chocolatey Availability in Execution Context
The checklist assumes `choco` in PATH. In PowerShell, may need full path or `RefreshEnv`.

---

## 11. Safe Execution Order (Corrected)

```powershell
# 0. PRE-CHECK: Verify choco in PATH
$choco = Get-Command choco -ErrorAction SilentlyContinue
if (-not $choco) { Write-Error "Chocolatey not found in PATH"; exit 1 }

# 1. BACKUP (Robocopy)
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupPath = "D:\Instagram-AI_backup_$timestamp"
Robocopy "D:\Instagram-AI" $backupPath /MIR /XD ".venv" "__pycache__" ".pytest_cache" "media/input" "media/processed" "media/published" "media/references" /XF "*.pyc" "*.log" "*.db" "*.db-*" /R:1 /W:1

# 2. INSTALL FFMPEG (Chocolatey)
choco install ffmpeg -y --no-progress
# Refresh PATH
$env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")

# 3. VERIFY FFMPEG
ffmpeg -version
ffprobe -version

# 4. INSTALL PYTHON DEPS
/d/Instagram-AI/.venv/Scripts/python.exe -m pip install "httpx>=0.27" pytest pytest-mock

# 5. CREATE DIRECTORIES
New-Item -ItemType Directory -Force -Path @(
  "D:\Instagram-AI\backend\source_manager\migrations",
  "D:\Instagram-AI\config",
  "D:\Instagram-AI\data",
  "D:\Instagram-AI\logs",
  "D:\Instagram-AI\tests\source_manager\fixtures\videos",
  "D:\Instagram-AI\media\input",
  "D:\Instagram-AI\media\processed",
  "D:\Instagram-AI\media\published",
  "D:\Instagram-AI\media\references"
)
New-Item -ItemType File -Force -Path @(
  "D:\Instagram-AI\media\input\.gitkeep",
  "D:\Instagram-AI\media\processed\.gitkeep",
  "D:\Instagram-AI\media\published\.gitkeep",
  "D:\Instagram-AI\media\references\.gitkeep"
)

# 6. CREATE CONFIG FILES (with corrected .gitignore and .claude/settings.json)
# ... (use corrected versions from this review)

# 7. FINAL VERIFICATION
/d/Instagram-AI/.venv/Scripts/python.exe -c "
import sys, shutil, subprocess
sys.path.insert(0, 'D:/Instagram-AI')
import backend.source_manager
import yaml, httpx, pytest
for name in ['ffmpeg', 'ffprobe']:
    p = shutil.which(name)
    r = subprocess.run([p, '-version'], capture_output=True, timeout=5)
    print(f'{name}: {p} -> {r.returncode}')
print('All imports OK')
"
```

---

## 12. Final Approval Recommendation

### **DO NOT APPROVE** ❌

**Blocking Issues**:
1. **Critical**: `.claude/settings.json` allows `Bash(rm:*)` — destructive file deletion
2. **Medium**: `.gitignore` missing `media/references/*` protection

**Required Before Approval**:
- [ ] Correct `.claude/settings.json` (move `rm` to deny list)
- [ ] Correct `.gitignore` (add `media/references/*` with `.gitkeep` exception)
- [ ] Update FFmpeg install command to use `choco install ffmpeg -y --no-progress`
- [ ] Update backup to use `Robocopy` with verified exclusions

**Once Corrected**: **APPROVE** — all other items verified compatible and safe.

---

*Review completed: 2026-12-02*  
*No commands executed. No files modified.*