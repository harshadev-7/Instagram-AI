"""Video effects module.

This module provides visual effects including:
- Transitions (fade, crossfade, slide, zoom)
- Filters (blur, sharpen, color adjustments)
- Speed changes (slow motion, fast motion)
- Overlays and text
"""

import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from enum import Enum

from .models import EditOperation, OperationType
from .config import FFmpegConfig
from backend.common import get_paths


class TransitionType(str, Enum):
    """Types of video transitions."""
    FADE = "fade"
    CROSSFADE = "crossfade"
    SLIDE_LEFT = "slide_left"
    SLIDE_RIGHT = "slide_right"
    SLIDE_UP = "slide_up"
    SLIDE_DOWN = "slide_down"
    ZOOM_IN = "zoom_in"
    ZOOM_OUT = "zoom_out"
    DISSOLVE = "dissolve"
    WIPE = "wipe"
    PUSH = "push"
    WHIP = "whip"


class EffectType(str, Enum):
    """Types of video effects."""
    BLUR = "blur"
    SHARPEN = "sharpen"
    VIGNETTE = "vignette"
    GLOW = "glow"
    NOISE = "noise"
    FILM_GRAIN = "film_grain"
    CHROMATIC_ABERRATION = "chromatic_aberration"
    LENS_FLARE = "lens_flare"
    LIGHT_LEAK = "light_leak"
    PRISM = "prism"


class EffectsApplier:
    """Applies visual effects and transitions to video.

    Uses FFmpeg filters for real-time effect application.
    """

    def __init__(self, ffmpeg_path: str = "ffmpeg", config: Optional[FFmpegConfig] = None):
        """Initialize the effects applier.

        Args:
            ffmpeg_path: Path to ffmpeg executable.
            config: FFmpeg configuration.
        """
        from .config import FFmpegConfig
        self.ffmpeg_path = ffmpeg_path
        self.config = config or FFmpegConfig()

    def apply_transition(self, video1_path: str, video2_path: str,
                         transition_type: TransitionType,
                         duration: float = 1.0,
                         output_path: Optional[str] = None) -> str:
        """Apply transition between two videos.

        Args:
            video1_path: First video path.
            video2_path: Second video path.
            transition_type: Type of transition.
            duration: Transition duration in seconds.
            output_path: Output path. If None, creates temp file.

        Returns:
            Path to video with transition.
        """
        video1_path = str(Path(video1_path).resolve())
        video2_path = str(Path(video2_path).resolve())

        if not os.path.exists(video1_path) or not os.path.exists(video2_path):
            raise FileNotFoundError("One or both video files not found")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.effects_temp
            import time
            output_path = str(temp_dir / f"transition_{transition_type.value}_{int(time.time() * 1000)}.mp4")

        filter_complex = self._build_transition_filter(transition_type, duration)

        cmd = [
            self.ffmpeg_path, "-y",
            "-i", video1_path,
            "-i", video2_path,
            "-filter_complex", filter_complex,
            "-c:v", self.config.codec,
            "-preset", self.config.preset,
            "-crf", str(self.config.crf),
            "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Transition failed: {result.stderr}")

        return output_path

    def _build_transition_filter(self, transition_type: TransitionType,
                                  duration: float) -> str:
        """Build FFmpeg filter complex for transition."""
        if transition_type == TransitionType.FADE:
            # Fade out first, fade in second
            return f"[0:v]fade=t=out:st=0:d={duration}[v0];[1:v]fade=t=in:st=0:d={duration}[v1];[v0][v1]concat=n=2:v=1:a=0"
        elif transition_type == TransitionType.CROSSFADE:
            return f"[0:v][1:v]xfade=transition=fade:duration={duration}:offset=0"
        elif transition_type == TransitionType.DISSOLVE:
            return f"[0:v][1:v]xfade=transition=dissolve:duration={duration}:offset=0"
        elif transition_type == TransitionType.WIPE:
            return f"[0:v][1:v]xfade=transition=wipeleft:duration={duration}:offset=0"
        elif transition_type == TransitionType.SLIDE_LEFT:
            return f"[0:v][1:v]xfade=transition=slideleft:duration={duration}:offset=0"
        elif transition_type == TransitionType.SLIDE_RIGHT:
            return f"[0:v][1:v]xfade=transition=slideright:duration={duration}:offset=0"
        elif transition_type == TransitionType.SLIDE_UP:
            return f"[0:v][1:v]xfade=transition=slideup:duration={duration}:offset=0"
        elif transition_type == TransitionType.SLIDE_DOWN:
            return f"[0:v][1:v]xfade=transition=slidedown:duration={duration}:offset=0"
        elif transition_type == TransitionType.ZOOM_IN:
            return f"[0:v][1:v]xfade=transition=zoomin:duration={duration}:offset=0"
        elif transition_type == TransitionType.ZOOM_OUT:
            return f"[0:v][1:v]xfade=transition=zoomout:duration={duration}:offset=0"
        else:
            # Default to crossfade
            return f"[0:v][1:v]xfade=transition=fade:duration={duration}:offset=0"

    def apply_effect(self, video_path: str,
                     effect_type: EffectType,
                     intensity: float = 0.5,
                     output_path: Optional[str] = None) -> str:
        """Apply a visual effect to video.

        Args:
            video_path: Input video path.
            effect_type: Type of effect.
            intensity: Effect intensity (0.0 to 1.0).
            output_path: Output path.

        Returns:
            Path to video with effect.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.effects_temp
            import time
            output_path = str(temp_dir / f"effect_{effect_type.value}_{int(time.time() * 1000)}.mp4")

        filter_str = self._build_effect_filter(effect_type, intensity)

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", filter_str,
            "-c:v", self.config.codec,
            "-preset", self.config.preset,
            "-crf", str(self.config.crf),
            "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Effect application failed: {result.stderr}")

        return output_path

    def _build_effect_filter(self, effect_type: EffectType, intensity: float) -> str:
        """Build FFmpeg filter for visual effect."""
        intensity = max(0.0, min(1.0, intensity))  # Clamp

        if effect_type == EffectType.BLUR:
            sigma = intensity * 20
            return f"boxblur={int(sigma)}:{int(sigma)}"
        elif effect_type == EffectType.SHARPEN:
            strength = intensity * 2.0
            return f"unsharp={strength}:{strength}:{strength}:{strength}:{strength}:{strength}"
        elif effect_type == EffectType.VIGNETTE:
            angle = intensity * 1.5
            return f"vignette=angle={angle}"
        elif effect_type == EffectType.GLOW:
            strength = intensity * 10
            return f"gblur=sigma={strength}"
        elif effect_type == EffectType.NOISE:
            strength = intensity * 100
            return f"noise=alls={int(strength)}:allf=t+u"
        elif effect_type == EffectType.FILM_GRAIN:
            strength = intensity * 1.0
            return f"film_grain=strength={strength}"
        elif effect_type == EffectType.CHROMATIC_ABERRATION:
            strength = intensity * 10
            return f"chromatic_aberration=strength={strength}"
        elif effect_type == EffectType.LENS_FLARE:
            strength = intensity * 0.5
            return f"lensflare=strength={strength}"
        elif effect_type == EffectType.LIGHT_LEAK:
            return f"colorlevels=rimin=0:gimin=0:bimin={intensity}:rimax=1:gimax=1:bimax=1"
        elif effect_type == EffectType.PRISM:
            return f"rgb2yuv,rotate=1:1:1,yuv2rgb"
        else:
            return ""

    def apply_speed_change(self, video_path: str,
                            speed: float,
                            output_path: Optional[str] = None) -> str:
        """Change video playback speed.

        Args:
            video_path: Input video path.
            speed: Speed multiplier (0.5 = 2x slower, 2.0 = 2x faster).
            output_path: Output path.

        Returns:
            Path to speed-changed video.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.effects_temp
            import time
            output_path = str(temp_dir / f"speed_{speed}x_{int(time.time() * 1000)}.mp4")

        # Use setpts for video, atempo for audio
        video_filter = f"setpts={1/speed}*PTS"

        # Audio atempo only supports 0.5 to 2.0, chain if needed
        if 0.5 <= speed <= 2.0:
            audio_filter = f"atempo={speed}"
        elif speed > 2.0:
            # Chain multiple atempo
            steps = []
            remaining = speed
            while remaining > 2.0:
                steps.append(2.0)
                remaining /= 2.0
            steps.append(remaining)
            audio_filter = ",".join([f"atempo={s}" for s in steps])
        else:  # speed < 0.5
            steps = []
            remaining = speed
            while remaining < 0.5:
                steps.append(0.5)
                remaining /= 0.5
            steps.append(remaining)
            audio_filter = ",".join([f"atempo={s}" for s in steps])

        filter_complex = f"[0:v]{video_filter}[v];[0:a]{audio_filter}[a]"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-filter_complex", filter_complex,
            "-map", "[v]", "-map", "[a]",
            "-c:v", self.config.codec,
            "-preset", self.config.preset,
            "-crf", str(self.config.crf),
            "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Speed change failed: {result.stderr}")

        return output_path

    def apply_zoom(self, video_path: str,
                    zoom_factor: float = 1.1,
                    center_x: float = 0.5,
                    center_y: float = 0.5,
                    output_path: Optional[str] = None) -> str:
        """Apply zoom/pan effect to video.

        Args:
            video_path: Input video path.
            zoom_factor: Zoom multiplier (>1.0 zooms in).
            center_x: Horizontal center (0.0 to 1.0).
            center_y: Vertical center (0.0 to 1.0).
            output_path: Output path.

        Returns:
            Path to zoomed video.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.effects_temp
            import time
            output_path = str(temp_dir / f"zoom_{zoom_factor}x_{int(time.time() * 1000)}.mp4")

        # Calculate crop parameters
        # Use zoompan filter for dynamic zoom
        zoompan = f"zoompan=z='min(zoom+{zoom_factor},1.5)':x='iw*{center_x}-iw/zoom/2':y='ih*{center_y}-ih/zoom/2':d=1"

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", zoompan,
            "-c:v", self.config.codec,
            "-preset", self.config.preset,
            "-crf", str(self.config.crf),
            "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Zoom failed: {result.stderr}")

        return output_path

    def apply_ken_burns(self, video_path: str,
                         start_zoom: float = 1.0,
                         end_zoom: float = 1.3,
                         duration: Optional[float] = None,
                         output_path: Optional[str] = None) -> str:
        """Apply Ken Burns effect (slow zoom and pan).

        Args:
            video_path: Input video path.
            start_zoom: Initial zoom level.
            end_zoom: Final zoom level.
            duration: Duration of effect (defaults to video duration).
            output_path: Output path.

        Returns:
            Path to video with Ken Burns effect.
        """
        video_path = str(Path(video_path).resolve())

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.effects_temp
            import time
            output_path = str(temp_dir / f"kenburns_{int(time.time() * 1000)}.mp4")

        if duration is None:
            # Get video duration
            from .analyzer import VideoAnalyzer
            analyzer = VideoAnalyzer(self.ffmpeg_path)
            analysis = analyzer.analyze(video_path)
            duration = analysis.duration_seconds

        # Build zoompan filter with animated zoom
        zoompan = (
            f"zoompan="
            f"z='{start_zoom}+({end_zoom}-{start_zoom})*t/{duration}':"
            f"x='iw/2-(iw/zoom/2)':"
            f"y='ih/2-(ih/zoom/2)':"
            f"d=1:s=1920x1080"
        )

        cmd = [
            self.ffmpeg_path, "-y", "-i", video_path,
            "-vf", zoompan,
            "-c:v", self.config.codec,
            "-preset", self.config.preset,
            "-crf", str(self.config.crf),
            "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            "-t", str(duration),
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Ken Burns effect failed: {result.stderr}")

        return output_path

    def apply_overlay(self, video_path: str,
                       overlay_path: str,
                       position: str = "top-right",
                       opacity: float = 1.0,
                       start_time: float = 0.0,
                       duration: Optional[float] = None,
                       output_path: Optional[str] = None) -> str:
        """Apply image/video overlay to video.

        Args:
            video_path: Base video path.
            overlay_path: Overlay image/video path.
            position: Position (top-left, top-right, bottom-left, bottom-right, center).
            opacity: Overlay opacity (0.0 to 1.0).
            start_time: Start time in seconds.
            duration: Overlay duration.
            output_path: Output path.

        Returns:
            Path to video with overlay.
        """
        video_path = str(Path(video_path).resolve())
        overlay_path = str(Path(overlay_path).resolve())

        if not os.path.exists(video_path) or not os.path.exists(overlay_path):
            raise FileNotFoundError("Video or overlay file not found")

        if output_path is None:
            temp_dir = Path("media/tmp/effects")
            temp_dir.mkdir(parents=True, exist_ok=True)
            import time
            output_path = str(temp_dir / f"overlay_{int(time.time() * 1000)}.mp4")

        # Position mapping
        pos_map = {
            "top-left": "10:10",
            "top-right": "main_w-overlay_w-10:10",
            "bottom-left": "10:main_h-overlay_h-10",
            "bottom-right": "main_w-overlay_w-10:main_h-overlay_h-10",
            "center": "(main_w-overlay_w)/2:(main_h-overlay_h)/2",
        }
        x_y = pos_map.get(position, "10:10")

        # Build filter
        filter_parts = []

        if duration:
            filter_parts.append(
                f"[1:v]format=rgba,colorchannelmixer=aa={opacity},"
                f"setpts=PTS-STARTPTS,"
                f"trim=start={start_time}:end={start_time+duration}"
                f"[overlay]"
            )
        else:
            filter_parts.append(
                f"[1:v]format=rgba,colorchannelmixer=aa={opacity},"
                f"setpts=PTS-STARTPTS[overlay]"
            )

        filter_parts.append(
            f"[0:v][overlay]overlay={x_y}:enable='between(t,{start_time},{start_time+(duration or 99999)})'"
        )

        filter_complex = ";".join(filter_parts)

        cmd = [
            self.ffmpeg_path, "-y",
            "-i", video_path,
            "-i", overlay_path,
            "-filter_complex", filter_complex,
            "-c:v", self.config.codec,
            "-preset", self.config.preset,
            "-crf", str(self.config.crf),
            "-pix_fmt", self.config.pix_fmt,
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Overlay failed: {result.stderr}")

        return output_path

    def create_styled_transition(self, style: str, duration: float = 1.0) -> str:
        """Get a styled transition filter string.

        Args:
            style: Transition style (cinematic, vibrant, minimal, etc.).
            duration: Transition duration.

        Returns:
            FFmpeg filter complex string.
        """
        styles = {
            "cinematic": f"xfade=transition=fade:duration={duration}",
            "vibrant": f"xfade=transition=dissolve:duration={duration}",
            "minimal": f"xfade=transition=fade:duration={duration*0.5}",
            "high_energy": f"xfade=transition=wipeleft:duration={duration*0.7}",
            "music_sync": f"xfade=transition=slideleft:duration={duration*0.5}",
            "vintage": f"xfade=transition=fade:duration={duration*1.5}",
            "moody": f"xfade=transition=dissolve:duration={duration*1.2}",
            "bright": f"xfade=transition=wipeup:duration={duration}",
        }

        return styles.get(style, styles["cinematic"])

    def _probe_stream_info(self, video_path: str) -> Dict[str, Any]:
        """Inspect video resolution, duration, fps, and audio presence via ffprobe."""
        import json

        ffprobe = "ffprobe"
        if Path(self.ffmpeg_path).name.lower().startswith("ffmpeg"):
            candidate = Path(self.ffmpeg_path).with_name(
                Path(self.ffmpeg_path).name.lower().replace("ffmpeg", "ffprobe")
            )
            if candidate.exists():
                ffprobe = str(candidate)

        cmd = [
            ffprobe, "-v", "error",
            "-show_entries", "format=duration",
            "-show_entries", "stream=codec_type,width,height,r_frame_rate",
            "-of", "json",
            video_path,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        info: Dict[str, Any] = {"width": 1080, "height": 1920, "duration": 5.0, "fps": 30, "has_audio": False}
        if res.returncode != 0:
            return info
        try:
            data = json.loads(res.stdout)
            dur = float(data.get("format", {}).get("duration") or 5.0)
            info["duration"] = max(0.5, dur)
            for stream in data.get("streams", []):
                if stream.get("codec_type") == "video":
                    info["width"] = int(stream.get("width") or 1080)
                    info["height"] = int(stream.get("height") or 1920)
                    rate_raw = str(stream.get("r_frame_rate") or "30/1")
                    if "/" in rate_raw:
                        num, den = rate_raw.split("/", 1)
                        fps_val = float(num) / max(1.0, float(den))
                    else:
                        fps_val = float(rate_raw)
                    info["fps"] = max(15, min(60, int(round(fps_val))))
                elif stream.get("codec_type") == "audio":
                    info["has_audio"] = True
        except Exception:
            pass
        return info

    def apply_style_finish(
        self,
        video_path: str,
        style: str = "cinematic",
        duration: Optional[float] = None,
        title: Optional[str] = None,
        output_path: Optional[str] = None,
    ) -> str:
        """Apply cohesive style-aware visual motion, framing, vignette, and fades."""
        video_path = str(Path(video_path).resolve())
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        if output_path is None:
            paths = get_paths()
            paths.ensure_directories()
            temp_dir = paths.effects_temp
            import time
            output_path = str(temp_dir / f"styled_{style}_{int(time.time() * 1000)}.mp4")

        info = self._probe_stream_info(video_path)
        w, h, fps = info["width"], info["height"], info["fps"]
        dur = max(0.8, float(duration or info["duration"]))
        frames = max(15, int(round(dur * fps)))
        fade_in = min(0.45, dur * 0.15)
        fade_out = min(0.55, dur * 0.18)
        fade_out_start = max(0.1, round(dur - fade_out, 3))
        style_key = str(style or "default").lower()

        vfilters: List[str] = []
        if style_key == "cinematic":
            # Smooth push-in camera motion + teal/orange grade + detail crispness + vignette + letterbox matte
            up_w, up_h = int(w * 1.15), int(h * 1.15)
            bar_h = max(40, int(h * 0.068))
            vfilters.extend([
                f"scale={up_w}:{up_h}:flags=bicubic",
                f"zoompan=z='1+0.08*min(on/{frames},1)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={w}x{h}:fps={fps}",
                "colorbalance=rs=-0.06:gs=-0.01:bs=0.07:rh=0.07:gh=0.02:bh=-0.04",
                "unsharp=5:5:0.75:5:5:0.0",
                "vignette=angle=PI/4.5",
                f"drawbox=x=0:y=0:w=iw:h={bar_h}:color=black@0.92:t=fill",
                f"drawbox=x=0:y=ih-{bar_h}:w=iw:h={bar_h}:color=black@0.92:t=fill",
            ])
        elif style_key == "high_energy":
            up_w, up_h = int(w * 1.18), int(h * 1.18)
            vfilters.extend([
                f"scale={up_w}:{up_h}:flags=bicubic",
                f"zoompan=z='1+0.12*min(on/{frames},1)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={w}x{h}:fps={fps}",
                "unsharp=5:5:0.9:5:5:0.0",
                "vignette=angle=PI/6",
            ])
        elif style_key == "vibrant":
            vfilters.extend([
                "colorbalance=rh=0.05:gh=0.03:bh=-0.03",
                "unsharp=5:5:0.5:5:5:0.0",
            ])
        elif style_key in ("clean", "minimal"):
            vfilters.append("unsharp=5:5:0.55:5:5:0.0")

        if title and style_key in ("cinematic", "high_energy", "vibrant", "clean"):
            safe_title = (
                title.replace("\\", "")
                .replace(":", " ")
                .replace("'", "")
                .replace("%", "")
                .replace("\n", " ")
                .strip()[:42]
            )
            font_candidate = Path("C:/Windows/Fonts/arial.ttf")
            if safe_title:
                font_opt = "fontfile='C\\:/Windows/Fonts/arial.ttf':" if font_candidate.exists() else ""
                fsize = max(24, int(h * 0.024))
                y_pos = max(int(h * 0.09), 50)
                t_end = min(dur - 0.3, 2.8)
                if t_end > 0.4:
                    vfilters.append(
                        f"drawtext={font_opt}text='{safe_title}':fontcolor=white@0.95:"
                        f"fontsize={fsize}:x=(w-text_w)/2:y={y_pos}:"
                        f"shadowcolor=black@0.85:shadowx=2:shadowy=2:"
                        f"enable='between(t,0.3,{t_end:.2f})'"
                    )

        vfilters.extend([
            f"fade=t=in:st=0:d={fade_in:.2f}",
            f"fade=t=out:st={fade_out_start:.2f}:d={fade_out:.2f}",
        ])

        cmd = [
            self.ffmpeg_path, "-y",
            "-i", video_path,
            "-vf", ",".join(vfilters),
        ]
        if info["has_audio"]:
            cmd.extend([
                "-af",
                f"afade=t=in:st=0:d={fade_in:.2f},afade=t=out:st={fade_out_start:.2f}:d={fade_out:.2f}",
                "-c:a", "aac", "-b:a", "128k",
            ])
        else:
            cmd.extend(["-an"])

        cmd.extend([
            "-c:v", self.config.codec,
            "-preset", self.config.preset,
            "-crf", str(self.config.crf),
            "-pix_fmt", self.config.pix_fmt,
            output_path,
        ])

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Style finish failed: {result.stderr}")

        return output_path