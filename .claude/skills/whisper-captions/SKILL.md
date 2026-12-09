---
name: whisper-captions
description: >-
  Generate accurate word- and segment-level Instagram Reel subtitles and SRT/ASS
  burn-in captions using OpenAI Whisper (https://github.com/openai/whisper.git)
  or compatible Whisper backends in backend/video_editor/subtitles.py.
---

# Whisper Auto-Captions Skill

Backed by `https://github.com/openai/whisper.git` integrated into `backend/video_editor/subtitles.py` (`SubtitleGenerator.auto_caption`).

## Pipeline Integration

1. Extract 16kHz mono PCM audio from the clip (`extract_audio_for_asr`).
2. Run Whisper transcription (`openai-whisper` / `faster-whisper` / CLI fallback) with word timestamps.
3. Align subtitle cues to audio beats via `time_subtitles_to_beats()` and burn stylized mobile-readable `.ass` captions (`burn_subtitles`) into vertical `1080x1920` Reels.
4. Enable per account in `config/accounts.yaml` with `add_captions: true`.
