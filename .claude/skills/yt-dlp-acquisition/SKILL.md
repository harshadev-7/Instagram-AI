---
name: yt-dlp-acquisition
description: >-
  Acquire rights-confirmed or Creative Commons / user-owned video clips and public
  YouTube Shorts metadata/transcripts using yt-dlp (https://github.com/yt-dlp/yt-dlp.git)
  for Instagram Reel research and licensed clip workflows.
---

# yt-dlp Rights-Safe Acquisition Skill

Powered by `https://github.com/yt-dlp/yt-dlp.git` wired through `backend/source_manager/yt_dlp_adapter.py`.

## Usage Rules

1. **Consent & Rights Gate**:
   - Downloads require `yt_dlp.enabled: true` in `config/app.yaml`, explicit `consent=True`, and verified rights in `SourceRegistry` (`RightsStatus.OWN` or `RightsStatus.LICENSED`).
   - Do **not** download third-party creators' copyrighted Instagram/TikTok/YouTube videos without explicit ownership or license.
2. **Metadata & Hook Research (Safe, No Video Download)**:
   - Extract public Shorts metadata/view baselines (`--flat-playlist -J`) and public captions (`--skip-download --write-auto-subs`) for `.claude/skills/ig-viral/swipe.py`.
3. **Licensed Video Download**:
   - Downloads best MP4 stream into `media/input/<handle>/` with SHA-256 hash verification and audit logging.
