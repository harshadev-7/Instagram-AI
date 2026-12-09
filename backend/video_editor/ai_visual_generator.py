"""AI-generated Visual & Motion-Graphics Reel Synthesizer.

Produces vertical 9:16 (1080x1920) motion-graphics Reels using:
  1. Optional Cloud AI Visuals (Gemini / OpenAI Image APIs when keys are set in .env)
     animated with smooth Ken Burns camera motion via FFmpeg.
  2. Built-in NumPy + Pillow + FFmpeg Procedural Motion Graphics Renderer
     (particles, aurora gradients, kinetic typography, beat-timed overlays,
      cinematic framing, and warm harmonic ambient audio) with zero API keys.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from backend.source_manager.models import (
    AcquisitionMethod,
    AcquisitionStatus,
    DownloadPermission,
    EditPermission,
    Platform,
    PublishPermission,
    RightsStatus,
    TechnicalAccessibility,
    VideoSource,
)
from backend.source_manager.source_registry import SourceRegistry


@dataclass
class GeneratedReelSource:
    """Result of generating an original AI/motion-graphics source video."""

    success: bool
    local_path: Optional[Path] = None
    source_uuid: str = ""
    provider: str = "motion_graphics"
    width: int = 1080
    height: int = 1920
    duration_seconds: float = 10.0
    error: Optional[str] = None


_NICHE_PALETTES: Dict[str, Dict[str, Tuple[int, int, int]]] = {
    "lifestyle": {
        "bg_top": (10, 12, 24),
        "bg_bot": (28, 14, 30),
        "accent_a": (235, 70, 95),
        "accent_b": (60, 195, 235),
        "accent_c": (250, 190, 95),
    },
    "fitness": {
        "bg_top": (14, 10, 16),
        "bg_bot": (36, 12, 18),
        "accent_a": (255, 75, 45),
        "accent_b": (255, 195, 40),
        "accent_c": (65, 225, 245),
    },
    "cooking": {
        "bg_top": (26, 15, 10),
        "bg_bot": (45, 24, 12),
        "accent_a": (255, 155, 55),
        "accent_b": (255, 215, 120),
        "accent_c": (220, 90, 65),
    },
    "tech": {
        "bg_top": (8, 14, 28),
        "bg_bot": (10, 28, 42),
        "accent_a": (55, 210, 255),
        "accent_b": (110, 120, 255),
        "accent_c": (45, 235, 175),
    },
}


class AIVisualReelGenerator:
    """Generates bespoke 9:16 visual source clips for automated Reel editing."""

    def __init__(
        self,
        ffmpeg_path: Optional[str] = None,
        registry_path: str = "data/source_manager.db",
    ):
        if ffmpeg_path:
            self.ffmpeg_path = ffmpeg_path
        elif Path(r"D:\Tools\FFmpeg\bin\ffmpeg.exe").exists():
            self.ffmpeg_path = r"D:\Tools\FFmpeg\bin\ffmpeg.exe"
        else:
            self.ffmpeg_path = os.environ.get("FFMPEG_PATH", "ffmpeg")
        self.registry_path = registry_path

    def _load_font(self, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        for candidate in (
            r"C:\Windows\Fonts\impact.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\arial.ttf",
        ):
            if Path(candidate).exists():
                try:
                    return ImageFont.truetype(candidate, size=size)
                except OSError:
                    continue
        return ImageFont.load_default()

    def _try_cloud_images(self, prompt: str, out_dir: Path, count: int = 3) -> List[Path]:
        """Try generating visual stills via Gemini Imagen or OpenAI Images if API keys exist."""
        gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
        openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
        paths: List[Path] = []

        if gemini_key:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"imagen-3.0-generate-002:predict?key={gemini_key}"
            )
            try:
                import base64

                with httpx.Client(timeout=45.0) as client:
                    resp = client.post(
                        url,
                        json={
                            "instances": [{"prompt": f"Vertical 9:16 ultra-detailed cinematic scene: {prompt}"}],
                            "parameters": {"sampleCount": count, "aspectRatio": "9:16"},
                        },
                    )
                if resp.status_code == 200:
                    preds = resp.json().get("predictions", [])
                    for idx, item in enumerate(preds[:count]):
                        b64 = item.get("bytesBase64Encoded")
                        if b64:
                            p = out_dir / f"ai_scene_{idx}.png"
                            p.write_bytes(base64.b64decode(b64))
                            paths.append(p)
                    if paths:
                        return paths
            except Exception:
                pass

        if openai_key:
            try:
                import base64

                with httpx.Client(timeout=60.0) as client:
                    for idx in range(count):
                        resp = client.post(
                            "https://api.openai.com/v1/images/generations",
                            headers={"Authorization": f"Bearer {openai_key}"},
                            json={
                                "model": "gpt-image-1",
                                "prompt": f"Vertical 9:16 cinematic scene #{idx + 1}: {prompt}",
                                "size": "1024x1536",
                            },
                        )
                        if resp.status_code == 200:
                            b64 = (resp.json().get("data") or [{}])[0].get("b64_json")
                            if b64:
                                p = out_dir / f"ai_scene_{idx}.png"
                                p.write_bytes(base64.b64decode(b64))
                                paths.append(p)
                if paths:
                    return paths
            except Exception:
                pass

        return []

    def _render_cloud_slideshow(
        self,
        images: List[Path],
        output_path: Path,
        duration_seconds: float,
    ) -> bool:
        """Turn AI-generated images into a smooth vertical Ken Burns clip with ambient audio."""
        per_clip = max(2.0, duration_seconds / max(len(images), 1))
        frames_per = int(round(per_clip * 30))
        inputs: List[str] = []
        filter_parts: List[str] = []
        for idx, img_path in enumerate(images):
            inputs.extend(["-loop", "1", "-t", f"{per_clip:.2f}", "-i", str(img_path)])
            filter_parts.append(
                f"[{idx}:v]scale=1242:2208:force_original_aspect_ratio=increase,"
                f"crop=1242:2208,"
                f"zoompan=z='min(zoom+0.0012,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={frames_per}:s=1080x1920:fps=30[v{idx}]"
            )
        concat_in = "".join(f"[v{i}]" for i in range(len(images)))
        filter_parts.append(f"{concat_in}concat=n={len(images)}:v=1:a=0[vout]")

        # Synthesize warm harmonic ambient audio track via ffmpeg aevalsrc
        audio_expr = "0.08*sin(2*PI*110*t)+0.05*sin(2*PI*164.81*t)+0.04*sin(2*PI*220*t)"
        cmd = [
            self.ffmpeg_path, "-y",
            *inputs,
            "-f", "lavfi", "-t", f"{duration_seconds:.2f}", "-i", f"aevalsrc={audio_expr}:s=44100",
            "-filter_complex", ";".join(filter_parts),
            "-map", "[vout]",
            "-map", f"{len(images)}:a",
            "-c:v", "libx264", "-preset", "fast", "-crf", "21", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            "-shortest",
            str(output_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        return res.returncode == 0 and output_path.exists()

    def _generate_ambient_wav(self, wav_path: Path, duration: float, niche: str) -> None:
        """Synthesize a clean multi-harmonic ambient chord bed with beat pulse."""
        import wave

        sr = 44100
        n_samples = int(duration * sr)
        t = np.linspace(0.0, duration, n_samples, endpoint=False, dtype=np.float32)

        root_hz = {"lifestyle": 130.81, "fitness": 146.83, "cooking": 164.81, "tech": 123.47}.get(niche, 130.81)
        bpm = {"fitness": 124.0, "tech": 116.0, "cooking": 100.0}.get(niche, 92.0)
        beat_hz = bpm / 60.0
        pulse = 0.55 + 0.45 * np.maximum(0.0, np.sin(2.0 * math.pi * beat_hz * t)) ** 4

        sig = (
            0.35 * np.sin(2.0 * math.pi * root_hz * t)
            + 0.25 * np.sin(2.0 * math.pi * (root_hz * 1.5) * t)
            + 0.18 * np.sin(2.0 * math.pi * (root_hz * 2.0) * t)
            + 0.12 * np.sin(2.0 * math.pi * (root_hz * 1.2) * t)
        ) * pulse * 0.22

        fade_len = min(int(0.5 * sr), n_samples // 4)
        if fade_len > 0:
            sig[:fade_len] *= np.linspace(0.0, 1.0, fade_len, dtype=np.float32)
            sig[-fade_len:] *= np.linspace(1.0, 0.0, fade_len, dtype=np.float32)

        pcm = np.clip(sig * 32767.0, -32768, 32767).astype(np.int16)
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())

    def _render_procedural_motion_reel(
        self,
        output_path: Path,
        niche: str,
        hook_text: str,
        body_text: str,
        cta_text: str,
        duration_seconds: float = 10.0,
    ) -> bool:
        """Render a vertical 1080x1920 procedural motion-graphics clip via NumPy + Pillow + FFmpeg."""
        width, height, fps = 1080, 1920, 30
        rw, rh = 360, 640  # Vectorized shader resolution upscaled smoothly by FFmpeg
        total_frames = max(30, int(round(duration_seconds * fps)))
        palette = _NICHE_PALETTES.get(niche, _NICHE_PALETTES["lifestyle"])

        y_grid, x_grid = np.mgrid[0:rh, 0:rw].astype(np.float32)
        xn = x_grid / rw
        yn = y_grid / rh

        # Fixed pseudo-random star/bokeh particles
        rng = np.random.default_rng(abs(hash((niche, hook_text))) % (2**31))
        n_particles = 26
        px0 = rng.uniform(0.05, 0.95, n_particles)
        py0 = rng.uniform(0.05, 0.95, n_particles)
        pspeed = rng.uniform(0.04, 0.14, n_particles)
        prad = rng.uniform(3, 12, n_particles)

        wav_path = output_path.with_suffix(".wav")
        self._generate_ambient_wav(wav_path, duration_seconds, niche)

        font_title = self._load_font(62)
        font_sub = self._load_font(40)
        font_tag = self._load_font(28)

        cmd = [
            self.ffmpeg_path, "-y",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-pix_fmt", "rgb24",
            "-s", f"{width}x{height}",
            "-r", str(fps),
            "-i", "-",
            "-i", str(wav_path),
            "-c:v", "libx264", "-preset", "fast", "-crf", "21",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            "-shortest",
            str(output_path),
        ]

        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None

        bg_top = np.array(palette["bg_top"], dtype=np.float32)
        bg_bot = np.array(palette["bg_bot"], dtype=np.float32)
        acc_a = np.array(palette["accent_a"], dtype=np.float32)
        acc_b = np.array(palette["accent_b"], dtype=np.float32)
        acc_c = np.array(palette["accent_c"], dtype=np.float32)

        base_grad = bg_top[None, None, :] * (1.0 - yn[:, :, None]) + bg_bot[None, None, :] * yn[:, :, None]

        try:
            for f_idx in range(total_frames):
                t = f_idx / fps
                frac = f_idx / max(total_frames - 1, 1)

                # Dual animated plasma aurora waves
                w1 = 0.5 + 0.5 * np.sin(xn * 5.2 + t * 1.4 + np.cos(yn * 3.8 - t * 0.9))
                w2 = 0.5 + 0.5 * np.cos(yn * 6.0 - t * 1.8 + np.sin(xn * 4.1 + t * 0.7))
                ribbon = np.exp(-((yn - (0.48 + 0.14 * np.sin(xn * 4.5 + t * 1.6))) ** 2) * 32.0)

                frame_small = (
                    base_grad
                    + acc_a[None, None, :] * (w1[:, :, None] * 0.34)
                    + acc_b[None, None, :] * (w2[:, :, None] * 0.28)
                    + acc_c[None, None, :] * (ribbon[:, :, None] * 0.48)
                )

                # Vignette falloff at small res
                dist2 = (xn - 0.5) ** 2 + (yn - 0.5) ** 2
                vig = np.clip(1.12 - dist2 * 1.35, 0.28, 1.0)
                frame_small = np.clip(frame_small * vig[:, :, None], 0, 255).astype(np.uint8)

                img = Image.fromarray(frame_small, mode="RGB").resize((width, height), Image.Resampling.BILINEAR)
                draw = ImageDraw.Draw(img, "RGBA")

                # Floating bokeh/glow particles at full HD
                for i in range(n_particles):
                    px = int(((px0[i] + 0.06 * math.sin(t * 1.2 + i)) % 1.0) * width)
                    py = int(((py0[i] - t * pspeed[i]) % 1.0) * height)
                    r = int(prad[i] * (1.0 + 0.25 * math.sin(t * 3.0 + i)))
                    col = palette["accent_b"] if i % 2 == 0 else palette["accent_c"]
                    draw.ellipse((px - r * 2, py - r * 2, px + r * 2, py + r * 2), fill=(*col, 48))
                    draw.ellipse((px - r, py - r, px + r, py + r), fill=(255, 255, 255, 130))

                # Beat phase text cards (0..35% Hook, 35%..72% Story Beat, 72%..100% Payoff CTA)
                if frac < 0.36:
                    headline = hook_text
                    sublabel = f"{niche.upper()} • HOOK"
                    alpha = int(255 * min(1.0, (t + 0.1) * 3.2))
                elif frac < 0.72:
                    headline = body_text
                    sublabel = "PACED SEQUENCE"
                    alpha = 255
                else:
                    headline = cta_text
                    sublabel = "SAVE & FOLLOW"
                    alpha = int(255 * min(1.0, max(0.0, (duration_seconds - t) * 2.8 + 0.3)))

                # Animated accent progress bar at top of frame
                draw.rectangle((60, 145, width - 60, 154), fill=(255, 255, 255, 45))
                draw.rectangle((60, 145, 60 + int((width - 120) * frac), 154), fill=(*palette["accent_c"], 230))

                draw.text((width // 2, 230), sublabel, font=font_tag, fill=(*palette["accent_b"], alpha), anchor="mm")

                # Word-wrap headline cleanly inside safe vertical frame
                words = (headline or niche.upper()).split()
                lines: List[str] = []
                cur = ""
                for w in words:
                    cand = f"{cur} {w}".strip()
                    if len(cand) <= 18:
                        cur = cand
                    else:
                        if cur:
                            lines.append(cur)
                        cur = w
                if cur:
                    lines.append(cur)

                start_y = height // 2 - (len(lines) * 42)
                for idx, line in enumerate(lines[:4]):
                    ly = start_y + idx * 84
                    draw.text((width // 2 + 4, ly + 4), line, font=font_title, fill=(0, 0, 0, min(alpha, 200)), anchor="mm")
                    draw.text((width // 2, ly), line, font=font_title, fill=(255, 255, 255, alpha), anchor="mm")

                if frac >= 0.36:
                    draw.text((width // 2, height - 260), f"@{niche} • auto-edited", font=font_sub, fill=(225, 232, 248, 175), anchor="mm")

                proc.stdin.write(img.tobytes())

            proc.stdin.close()
        finally:
            if wav_path.exists():
                try:
                    # Wait for ffmpeg exit before removing wav
                    _, err = proc.communicate(timeout=120)
                finally:
                    try:
                        wav_path.unlink()
                    except OSError:
                        pass

        return proc.returncode == 0 and output_path.exists()

    def generate_for_account(
        self,
        handle: str,
        niche: str,
        hook_text: str,
        body_text: str = "",
        cta_text: str = "Save this clip & drop your thoughts below",
        duration_seconds: float = 10.0,
        output_dir: Optional[Path] = None,
    ) -> GeneratedReelSource:
        """Generate an original visual clip (Cloud AI images or procedural motion graphics) and register ownership."""
        norm_handle = handle.lstrip("@").lower()
        target_dir = output_dir or (Path("media/input") / norm_handle)
        target_dir.mkdir(parents=True, exist_ok=True)
        out_path = target_dir / f"ai_visual_{norm_handle}_{int(time.time())}.mp4"

        body = body_text or f"{niche.title()} cut built for retention"
        cloud_imgs = self._try_cloud_images(f"{niche} {hook_text}", target_dir, count=3)
        provider = "motion_graphics_procedural"
        ok = False

        if cloud_imgs:
            provider = "cloud_ai_visuals"
            ok = self._render_cloud_slideshow(cloud_imgs, out_path, duration_seconds)
            for p in cloud_imgs:
                try:
                    p.unlink()
                except OSError:
                    pass

        if not ok:
            provider = "motion_graphics_procedural"
            ok = self._render_procedural_motion_reel(
                output_path=out_path,
                niche=niche,
                hook_text=hook_text,
                body_text=body,
                cta_text=cta_text,
                duration_seconds=duration_seconds,
            )

        if not ok:
            return GeneratedReelSource(success=False, provider=provider, error="Visual generation failed")

        source_uuid = f"ai-{norm_handle}-{int(time.time())}"
        try:
            registry = SourceRegistry(self.registry_path)
            src = VideoSource(
                uuid=source_uuid,
                platform=Platform.MANUAL,
                target_account=norm_handle,
                technical_accessibility=TechnicalAccessibility.MANUAL,
                rights_status=RightsStatus.USER_CONFIRMED_OWN,
                download_permission=DownloadPermission.PERMITTED,
                edit_permission=EditPermission.PERMITTED,
                publish_permission=PublishPermission.PERMITTED,
                rights_confirmed_by="ai_visual_generator",
                rights_notes=f"Original AI/motion-graphics asset ({provider})",
                acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
                acquisition_status=AcquisitionStatus.COMPLETED,
                local_path=out_path,
                file_size_bytes=out_path.stat().st_size,
                original_filename=out_path.name,
            )
            registry.add(src)
        except Exception:
            pass

        return GeneratedReelSource(
            success=True,
            local_path=out_path,
            source_uuid=source_uuid,
            provider=provider,
            duration_seconds=duration_seconds,
        )
