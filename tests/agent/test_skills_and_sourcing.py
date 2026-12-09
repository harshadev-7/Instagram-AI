"""Tests for SkillsToolkit, StockVideoSourcer, AIVisualReelGenerator, and agent wiring."""

import asyncio
from pathlib import Path
from unittest.mock import Mock, patch
import yaml

from backend.agent.main import InstagramAgent
from backend.agent.skills_bridge import SkillsToolkit
from backend.source_manager.stock_sourcer import StockVideoSourcer
from backend.video_editor.ai_visual_generator import AIVisualReelGenerator
from dashboard.app import build_overview_payload


def test_skills_toolkit_inventory_and_scoring():
    tk = SkillsToolkit()
    inv = tk.inventory()
    assert inv["hook_formulas_count"] >= 26
    assert inv["slop_terms_count"] > 50
    skill_dirs = {s["dir"] for s in inv["claude_skills"]}
    assert {"ig-reel", "ig-caption", "ig-human", "ig-viral", "yt-dlp-acquisition", "whisper-captions", "motion-graphics"}.issubset(skill_dirs)
    agent_names = {a["name"] for a in inv["claude_agents"]}
    assert {"content-researcher", "video-editor-specialist", "publishing-integration-specialist", "scheduler-specialist"}.issubset(agent_names)

    hook = tk.select_best_hook("Final Calamity Edit", "lifestyle", "kanki._7")
    assert hook["score"] >= 70
    assert hook["verdict"] == "STRONG"

    cap = tk.optimize_caption(
        title=hook["on_screen_hook"],
        niche="lifestyle",
        hashtags=["#reels", "#viral", "#fyp", "#cinematic", "#anime", "#edits"],
        keywords=["cinematic anime", "after effects pacing"],
    )
    assert cap["caption_fails"] == 0
    assert cap["hashtags_count"] <= 5
    assert "#viral" not in cap["caption"]
    assert "#fyp" not in cap["caption"]


def test_stock_video_sourcer_readiness_and_mock_pexels(tmp_path, monkeypatch):
    monkeypatch.delenv("PEXELS_API_KEY", raising=False)
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    db_path = str(tmp_path / "sources.db")
    sourcer = StockVideoSourcer(registry_path=db_path)
    assert sourcer.readiness()["ready"] is False
    miss = sourcer.acquire_for_account("kanki._7", "lifestyle", output_dir=tmp_path)
    assert not miss.success
    assert "missing_api_key" in miss.reason

    monkeypatch.setenv("PEXELS_API_KEY", "test_pexels_key")
    sample_mp4 = Path("media/test_inputs/test_reel_5s.mp4").read_bytes()

    with patch("backend.source_manager.stock_sourcer.httpx.Client") as mock_client_cls:
        client_inst = Mock()
        search_resp = Mock()
        search_resp.status_code = 200
        search_resp.json.return_value = {
            "videos": [
                {
                    "id": 999111,
                    "url": "https://www.pexels.com/video/999111/",
                    "user": {"name": "TestFilmmaker"},
                    "video_files": [
                        {"file_type": "video/mp4", "width": 1080, "height": 1920, "link": "https://videos.pexels.com/999111.mp4"}
                    ],
                }
            ]
        }
        client_inst.get.return_value = search_resp
        mock_client_cls.return_value.__enter__.return_value = client_inst

        fake_dl_file = tmp_path / "dl_tmp.mp4"
        fake_dl_file.write_bytes(sample_mp4)
        fake_dl_res = Mock(success=True, local_path=fake_dl_file, file_hash_sha256="abc123")
        with patch.object(sourcer.downloader, "download", return_value=fake_dl_res):
            res = sourcer.acquire_for_account("kanki._7", "lifestyle", output_dir=tmp_path / "in")

    assert res.success is True
    assert res.provider == "pexels"
    assert res.local_path and res.local_path.exists()
    stored = sourcer.registry.list_by_target("kanki._7")
    assert len(stored) == 1
    assert stored[0].rights_confirmed_by == "pexels_api"


def test_ai_visual_generator_and_agent_dry_run_pipeline(tmp_path):
    gen = AIVisualReelGenerator(registry_path=str(tmp_path / "sm.db"))
    out = gen.generate_for_account(
        handle="tech_vantage",
        niche="tech",
        hook_text="4 HOURS -> 60 SEC",
        body_text="Automated AI visual cut",
        duration_seconds=2.0,
        output_dir=tmp_path,
    )
    assert out.success is True
    assert out.local_path is not None and out.local_path.exists()
    assert out.local_path.stat().st_size > 10_000

    cfg_path = tmp_path / "accounts.yaml"
    cfg_path.write_text(
        yaml.safe_dump(
            {
                "accounts": {
                    "kanki._7": {
                        "handle": "kanki._7",
                        "enabled": True,
                        "niche": "lifestyle",
                        "edit_style": "cinematic",
                        "auto_source": ["ai_visual"],
                        "content_dir": str(tmp_path / "in"),
                        "daily_post_cap": 1,
                        "hashtags": ["#cinematic", "#reels"],
                    }
                },
                "global": {"dry_run": True, "stop_file": str(tmp_path / "STOP")},
            }
        ),
        encoding="utf-8",
    )
    ag = InstagramAgent(accounts_config_path=str(cfg_path))
    res = asyncio.run(ag.process_account("kanki._7"))
    assert res["success"] is True
    assert res["post_created"] is True


def test_dashboard_overview_includes_skills_agents_and_sourcing():
    ov = build_overview_payload()
    assert "skills_and_agents" in ov
    assert "sourcing" in ov
    assert "agent_activity" in ov
    assert "sources" in ov
    assert len(ov["accounts"]) == 4
    handles = {a["handle"] for a in ov["accounts"]}
    assert {"kanki._7", "core_vantage", "culinora.official", "tech_vantage"} == handles
    assert ov["skills_and_agents"]["tools"]["yt_dlp"] is True
    assert ov["skills_and_agents"]["tools"]["whisper_python"] is True


def test_subtitles_auto_caption_uses_faster_whisper_fallback(tmp_path):
    from backend.video_editor.subtitles import SubtitleGenerator

    gen = SubtitleGenerator()
    audio_tmp = tmp_path / "dummy.wav"
    audio_tmp.write_bytes(b"RIFF")

    fake_seg = Mock(start=0.0, end=1.5, text="First two seconds matter")
    fake_model = Mock()
    fake_model.transcribe.return_value = ([fake_seg], None)

    with patch.object(gen, "extract_audio_for_asr", return_value=str(audio_tmp)):
        with patch.dict("sys.modules", {"whisper": None}):
            with patch("faster_whisper.WhisperModel", return_value=fake_model):
                out_srt = gen.auto_caption(
                    "media/test_inputs/test_reel_5s.mp4",
                    output_path=str(tmp_path / "out.srt"),
                )

    assert out_srt is not None
    assert "First two seconds matter" in Path(out_srt).read_text(encoding="utf-8")
