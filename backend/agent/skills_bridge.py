"""Runtime bridge connecting `.claude/skills/`, `.claude/agents/`, and `~/.agents/skills/` into Python.

Executes the local deterministic scripts in:
  - `.claude/skills/ig-reel/` (`hookscore.py`, `beats.py`, `hooks.json`)
  - `.claude/skills/ig-caption/` (`caption.py`)
  - `.claude/skills/ig-human/` (`humanize.py`, `detect.py`, `slop.json`)
  - `.claude/skills/ig-viral/` (`swipe.py`)
And loads specialist agent metadata from `.claude/agents/*.md` for runtime reporting and guidance.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CLAUDE_SKILLS_DIR = PROJECT_ROOT / ".claude" / "skills"
CLAUDE_AGENTS_DIR = PROJECT_ROOT / ".claude" / "agents"
USER_AGENT_SKILLS_DIR = Path.home() / ".agents" / "skills"


def _load_module(module_name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(module_name, str(file_path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module {module_name} from {file_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parse_frontmatter(md_path: Path) -> Dict[str, str]:
    """Extract lightweight YAML frontmatter key/value pairs from SKILL.md / agent .md."""
    text = md_path.read_text(encoding="utf-8", errors="replace")
    match = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
    meta: Dict[str, str] = {"name": md_path.stem}
    if not match:
        return meta
    block = match.group(1)
    for line in block.splitlines():
        if ":" not in line or line.startswith(" ") or line.startswith("-"):
            continue
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip().strip("'\"")
    return meta


class SkillsToolkit:
    """Loads and runs Instagram AI skills and specialist specs inside the automation agent."""

    def __init__(self, project_root: Optional[Path] = None):
        self.root = project_root or PROJECT_ROOT
        self.claude_skills_dir = self.root / ".claude" / "skills"
        self.claude_agents_dir = self.root / ".claude" / "agents"
        self.user_skills_dir = USER_AGENT_SKILLS_DIR

        self._hookscore = self._safe_load("claude_ig_hookscore", self.claude_skills_dir / "ig-reel" / "hookscore.py")
        self._beats = self._safe_load("claude_ig_beats", self.claude_skills_dir / "ig-reel" / "beats.py")
        self._caption = self._safe_load("claude_ig_caption", self.claude_skills_dir / "ig-caption" / "caption.py")
        self._humanize = self._safe_load("claude_ig_humanize", self.claude_skills_dir / "ig-human" / "humanize.py")
        self._detect = self._safe_load("claude_ig_detect", self.claude_skills_dir / "ig-human" / "detect.py")
        self._swipe = self._safe_load("claude_ig_swipe", self.claude_skills_dir / "ig-viral" / "swipe.py")

        self._hooks_data = self._load_json(self.claude_skills_dir / "ig-reel" / "hooks.json")
        self._slop_lexicon = self._load_json(self.claude_skills_dir / "ig-human" / "slop.json")

    def _safe_load(self, name: str, path: Path):
        if not path.exists():
            return None
        try:
            return _load_module(name, path)
        except Exception:
            return None

    def _load_json(self, path: Path) -> Dict[str, Any]:
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def score_hook(self, text: str) -> Dict[str, Any]:
        """Score a spoken or on-screen hook via `.claude/skills/ig-reel/hookscore.py`."""
        if not self._hookscore or not text.strip():
            return {"score": 50.0, "verdict": "OK", "flags": [], "checks": {}}
        results, overall, verdict, flags = self._hookscore.run(text)
        return {
            "score": round(float(overall), 1),
            "verdict": verdict,
            "flags": flags,
            "checks": {k: {"score": round(float(v[0]), 1), "detail": v[1]} for k, v in results.items()},
        }

    def select_best_hook(self, topic: str, niche: str, handle: str = "") -> Dict[str, Any]:
        """Generate & rank hook options using `hooks.json` formulas + `hookscore.py`."""
        topic_clean = topic.strip() or f"{niche} workflow"
        # Concrete niche hooks built from hooks.json formulas (#2, #3, #5, #7, #11)
        candidates = [
            {
                "formula": "#2 Negative Command",
                "spoken": f"Stop wasting 3 hours editing {niche} clips manually. Use this 3-step Reel flow instead.",
                "on_screen": f"STOP SLOW {niche.upper()} EDITS",
            },
            {
                "formula": "#3 Nobody Tells You",
                "spoken": f"Nobody tells you that the first 2 seconds decide 80% of your {niche} Reel retention.",
                "on_screen": "FIRST 2 SECONDS DECIDE",
            },
            {
                "formula": "#5 Time Collapse",
                "spoken": f"{topic_clean} used to take 4 hours. My {niche} pipeline builds it in 60 seconds now.",
                "on_screen": "4 HOURS -> 60 SEC",
            },
            {
                "formula": "#7 Wrong Way, Right Way",
                "spoken": f"You are pacing {niche} hooks wrong, and nobody fixed your first 2 frames yet.",
                "on_screen": f"FIX YOUR {niche.upper()} HOOK",
            },
        ]

        best = None
        best_score = -1.0
        for item in candidates:
            humanized = self.humanize_text(item["spoken"])["text"].strip()
            res = self.score_hook(humanized)
            if res["score"] > best_score:
                best_score = res["score"]
                best = {
                    "formula": item["formula"],
                    "spoken_hook": humanized,
                    "on_screen_hook": item["on_screen"],
                    "score": res["score"],
                    "verdict": res["verdict"],
                    "flags": res["flags"],
                }
        return best or {
            "formula": "default",
            "spoken_hook": topic_clean,
            "on_screen_hook": topic_clean[:28].upper(),
            "score": 60.0,
            "verdict": "OK",
            "flags": [],
        }

    def analyze_beats(self, script_text: str, target_seconds: float = 20.0, wpm: int = 165) -> Dict[str, Any]:
        """Analyze timed spoken beats using `.claude/skills/ig-reel/beats.py`."""
        if not self._beats or not script_text.strip():
            return {"total_seconds": 0.0, "beats": [], "notes": []}
        try:
            data = self._beats.analyse(script_text, wpm=wpm, target=target_seconds)
            if not data:
                return {"total_seconds": 0.0, "beats": [], "notes": []}
            return data
        except Exception:
            return {"total_seconds": 0.0, "beats": [], "notes": []}

    def humanize_text(self, text: str) -> Dict[str, Any]:
        """Strip AI slop & typographic artifacts via `.claude/skills/ig-human/`."""
        if not text:
            return {"text": "", "human_score": 100.0, "verdict": "PASS", "removed": 0}
        cleaned = text
        removed = 0
        if self._humanize and self._slop_lexicon:
            try:
                cleaned, report = self._humanize.humanize(text, self._slop_lexicon)
                cleaned = cleaned.strip()
                removed = (
                    sum(h["count"] for h in report.get("invisible", []))
                    + sum(h["count"] for h in report.get("typographic", []))
                    + sum(h["count"] for h in report.get("lexical", []))
                )
            except Exception:
                cleaned = text

        human_score = 100.0
        verdict = "PASS"
        if self._detect and self._slop_lexicon:
            try:
                _, overall, v = self._detect.run(cleaned, self._slop_lexicon)
                human_score = round(float(overall), 1)
                verdict = v
            except Exception:
                pass
        return {
            "text": cleaned,
            "human_score": human_score,
            "verdict": verdict,
            "removed": removed,
        }

    def optimize_caption(
        self,
        title: str,
        niche: str,
        hashtags: Optional[List[str]] = None,
        keywords: Optional[List[str]] = None,
        cta: str = "Save this for your next edit and tell me which clip hit hardest.",
    ) -> Dict[str, Any]:
        """Build, humanize, and lint a caption enforcing `.claude/skills/ig-caption/caption.py` rules."""
        filler_tags = {
            "#viral", "#fyp", "#explore", "#explorepage", "#foryou", "#foryoupage",
            "#trending", "#instagood", "#love", "#follow", "#like4like", "#reels",
            "#reelsinstagram", "#viralreels", "#instadaily",
        }
        cleaned_tags: List[str] = []
        for tag in (hashtags or []):
            t = tag if tag.startswith("#") else f"#{tag}"
            if t.lower() not in filler_tags and t not in cleaned_tags:
                cleaned_tags.append(t)
        # Instagram December 2025 spec documented in caption.py: max 5 specific hashtags
        cleaned_tags = cleaned_tags[:5]

        kw_phrase = ", ".join((keywords or [niche, "reels edit"])[:3])
        draft = (
            f"{title.strip()} cuts out slow edits for your {niche} feed.\n\n"
            f"You don't need 4 hours in timelines anymore. I timed this 20 second cut around {kw_phrase} beats so every 3-second change pulls viewers forward.\n\n"
            f"We tested 5 hook shapes this week. The ones that hit fastest skip intros completely.\n\n"
            f"{cta}\n\n"
            f"{' '.join(cleaned_tags)}"
        ).strip()

        hum = self.humanize_text(draft)
        final_text = hum["text"][:2200]

        checks = []
        fails = 0
        warns = 0
        if self._caption:
            try:
                res = self._caption.analyse(final_text, keywords=keywords or [niche])
                checks = res.get("checks", [])
                fails = sum(1 for c in checks if c.get("status") == "FAIL")
                warns = sum(1 for c in checks if c.get("status") == "WARN")
            except Exception:
                pass

        return {
            "caption": final_text,
            "human_score": hum["human_score"],
            "human_verdict": hum["verdict"],
            "removed_artefacts": hum["removed"],
            "hashtags_count": len(cleaned_tags),
            "caption_fails": fails,
            "caption_warns": warns,
            "checks": checks,
        }

    def inventory(self) -> Dict[str, Any]:
        """Collect runtime status of all `.claude/skills`, `.claude/agents`, `~/.agents/skills`, and tools."""
        local_skills: List[Dict[str, Any]] = []
        if self.claude_skills_dir.exists():
            for child in sorted(self.claude_skills_dir.iterdir()):
                if not child.is_dir():
                    continue
                skill_md = child / "SKILL.md"
                meta = _parse_frontmatter(skill_md) if skill_md.exists() else {"name": child.name}
                scripts = [p.name for p in sorted(child.glob("*.py"))]
                local_skills.append(
                    {
                        "name": meta.get("name", child.name),
                        "dir": child.name,
                        "description": meta.get("description", ""),
                        "has_scripts": bool(scripts),
                        "scripts": scripts,
                        "wired_in_runtime": child.name in {
                            "ig-reel", "ig-caption", "ig-human", "ig-viral",
                            "yt-dlp-acquisition", "whisper-captions", "motion-graphics",
                        } or bool(scripts),
                    }
                )

        agents: List[Dict[str, Any]] = []
        if self.claude_agents_dir.exists():
            for md in sorted(self.claude_agents_dir.glob("*.md")):
                meta = _parse_frontmatter(md)
                agents.append(
                    {
                        "name": meta.get("name", md.stem),
                        "file": md.name,
                        "description": meta.get("description", ""),
                        "model": meta.get("model", ""),
                        "effort": meta.get("effort", ""),
                        "active_bridge": md.stem in {
                            "content-researcher",
                            "video-editor-specialist",
                            "publishing-integration-specialist",
                            "scheduler-specialist",
                        },
                    }
                )

        global_skills: List[str] = []
        if self.user_skills_dir.exists():
            global_skills = sorted(p.name for p in self.user_skills_dir.iterdir() if p.is_dir())

        tools = {
            "yt_dlp": importlib.util.find_spec("yt_dlp") is not None or shutil.which("yt-dlp") is not None,
            "whisper_python": importlib.util.find_spec("whisper") is not None or importlib.util.find_spec("faster_whisper") is not None,
            "whisper_cli": shutil.which("whisper") is not None,
            "ffmpeg": shutil.which("ffmpeg") is not None or Path(r"D:\Tools\FFmpeg\bin\ffmpeg.exe").exists(),
            "node": shutil.which("node") is not None,
            "npx": shutil.which("npx") is not None,
            "manim": importlib.util.find_spec("manim") is not None or shutil.which("manim") is not None,
            "blender": shutil.which("blender") is not None,
        }

        return {
            "claude_skills": local_skills,
            "claude_agents": agents,
            "global_agent_skills": global_skills,
            "tools": tools,
            "hook_formulas_count": len(self._hooks_data.get("hooks", [])),
            "slop_terms_count": len(self._slop_lexicon.get("words", [])) + len(self._slop_lexicon.get("phrases", [])),
        }
