#!/usr/bin/env python3
"""Main entry point for the Instagram Account Automation Agent.

This module orchestrates the automated management of multiple Instagram accounts,
handling content creation, scheduling, compliance, and publishing.

Usage:
    python -m backend.agent.main [--dry-run] [--all] [--account ACCOUNT_HANDLE]
"""

import argparse
import asyncio
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any
import random
import yaml

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.video_editor.editor import VideoEditor, EditorConfig, EditResult
from backend.video_editor.renderer import RenderPreset
from backend.video_editor.models import EditStyle
from backend.compliance.checker import ComplianceChecker
from backend.compliance.models import ComplianceStatus
from backend.publishing.publisher import InstagramGraphPublisher
from backend.publishing.client import PublishingClient
from backend.publishing.models import PublishingConfig as PubJobConfig, JobStatus
from backend.publishing.config import PublishingConfig, StorageConfig, StorageType
from backend.notifications.notification_service import NotificationService
from backend.content_research.researcher import ContentResearcher
from backend.accounts.oauth_manager import OAuthManager
from backend.accounts.account_service import AccountService
from backend.source_manager.source_registry import SourceRegistry
from backend.source_manager.stock_sourcer import StockVideoSourcer
from backend.video_editor.ai_visual_generator import AIVisualReelGenerator
from backend.agent.skills_bridge import SkillsToolkit

# Lazy import flag
_CAPTION_GENERATOR_AVAILABLE = True


def _generate_caption_simple(title: str, niche: str, hashtags: list) -> str:
    """Simple fallback caption generator when the module isn't available."""
    hashtag_str = " ".join(hashtags) if hashtags else "#content #reel #video"
    return f"{title}\n\n{hashtag_str}"

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class AccountMetrics:
    """Account-specific metrics tracker with internal tracking of posts and errors."""

    def __init__(self, account_id: str):
        self.account_id = account_id
        self._posts_today = 0
        self._error_count = 0

    @property
    def posts_today(self) -> int:
        """Number of posts made today."""
        return self._posts_today

    @property
    def error_count(self) -> int:
        """Number of errors encountered."""
        return self._error_count

    def increment_posts(self) -> None:
        """Increment the posts counter."""
        self._posts_today += 1

    def increment_errors(self) -> None:
        """Increment the error counter."""
        self._error_count += 1

    def reset_daily(self) -> None:
        """Reset daily counters (call at midnight or new day)."""
        self._posts_today = 0
        self._error_count = 0


class SimpleScheduler:
    """Simple scheduler wrapper for queuing posts."""

    def __init__(self, account: str):
        self.account = account
        self._pending_count = 0
        self._queue: List[Dict] = []

    @property
    def pending_count(self) -> int:
        """Number of pending posts."""
        return len(self._queue)

    def queue_post(self, post_data: Dict) -> bool:
        """Queue a post for publishing."""
        self._queue.append(post_data)
        self._pending_count = len(self._queue)
        return True

    def clear_completed(self) -> None:
        """Clear completed posts from queue."""
        self._queue = [p for p in self._queue if not p.get('approved', False)]
        self._pending_count = len(self._queue)


class AccountConfig:
    """Configuration for a single Instagram account."""

    def __init__(self, handle: str, config_data: Dict[str, Any]):
        self.key = handle
        self.handle = config_data.get('handle', handle).lstrip('@').lower()
        self.niche = config_data.get('niche', 'general')
        self.voice_profile = config_data.get('voice_profile', {})
        self.posting_times = config_data.get('posting_times', [9, 12, 18])
        self.daily_post_cap = config_data.get('daily_post_cap', 1)
        self.hashtags = config_data.get('hashtags', [])
        self.allowed_sources = config_data.get('allowed_sources', config_data.get('allowed_content_sources', []))
        self.auto_approve = config_data.get('auto_approve', False)
        self.risk_tracking = config_data.get('rights_tracking', {})
        self.content_dir = Path(config_data.get('content_dir', f"media/input/{self.handle}"))
        self.edit_style = config_data.get('edit_style')
        self.target_duration = float(config_data.get('target_duration', 15.0))
        self.background_music = config_data.get('background_music')
        self.add_captions = bool(config_data.get('add_captions', False))
        self.auto_source = config_data.get(
            'auto_source', ['local_clips', 'pexels', 'pixabay', 'ai_visual']
        )
        self.source_queries = config_data.get('source_queries', [])
        self.enabled = config_data.get('enabled', True)
        # Instagram API credentials (prefer data/accounts.db at runtime)
        self.ig_user_id = config_data.get('instagram_user_id', self.handle)
        self.access_token = config_data.get('access_token')
        self.account_id = config_data.get('account_id')  # For metrics tracking


class InstagramAgent:
    """Main automation agent for managing Instagram accounts."""

    def __init__(self, accounts_config_path: str = "config/accounts.yaml"):
        self.config_path = Path(accounts_config_path)
        self.accounts: Dict[str, AccountConfig] = {}
        self.dry_run = False
        self.stop_flag = False

        # Global settings
        self.max_retries = 3
        self.base_delay = 5
        self.max_delay = 30
        self.stop_file = "STOP"

        # Initialize components (lazy loaded per account)
        self._editors: Dict[str, VideoEditor] = {}
        self._publishers: Dict[str, InstagramGraphPublisher] = {}
        self._schedulers: Dict[str, SimpleScheduler] = {}
        self._metrics: Dict[str, AccountMetrics] = {}
        self._notifiers: Dict[str, NotificationService] = {}
        self._checkers: Dict[str, ComplianceChecker] = {}
        self._researchers: Dict[str, ContentResearcher] = {}
        self._oauth_managers: Dict[str, OAuthManager] = {}
        self.skills = SkillsToolkit()
        self.stock_sourcer = StockVideoSourcer("data/source_manager.db")
        self.visual_generator = AIVisualReelGenerator()

        self._load_config()

    def _load_config(self):
        """Load account configurations from YAML file."""
        try:
            with open(self.config_path, 'r') as f:
                config = yaml.safe_load(f)

            accounts_data = config.get('accounts', {})
            for handle, data in accounts_data.items():
                self.accounts[handle] = AccountConfig(handle, data)

            global_config = config.get('global', {})
            self.max_retries = global_config.get('max_retries', 3)
            self.base_delay = global_config.get('base_delay_seconds', 5)
            self.max_delay = global_config.get('max_delay_seconds', 30)
            self.stop_file = global_config.get('stop_file', 'STOP')
            self.dry_run = global_config.get('dry_run', False)

            logger.info(f"Loaded {len(self.accounts)} account configurations")
        except FileNotFoundError:
            logger.error(f"Config file not found: {self.config_path}")
            raise
        except yaml.YAMLError as e:
            logger.error(f"Error parsing config file: {e}")
            raise

    def _should_stop(self) -> bool:
        """Check if the stop flag file exists."""
        return Path(self.stop_file).exists()

    def _random_delay(self):
        """Apply random delay between operations."""
        delay = random.uniform(self.base_delay, self.max_delay)
        time.sleep(delay)

    def _retry_with_backoff(self, func, *args, **kwargs):
        """Execute function with retry and exponential backoff."""
        last_error = None
        for attempt in range(self.max_retries):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                last_error = e
                if attempt < self.max_retries - 1:
                    delay = self.base_delay * (2 ** attempt) + random.uniform(0, 1)
                    logger.warning(f"Attempt {attempt + 1} failed: {e}. Retrying in {delay:.1f}s...")
                    time.sleep(delay)
        raise last_error

    def _get_editor(self, account: str) -> VideoEditor:
        """Get or create video editor for an account."""
        if account not in self._editors:
            config = EditorConfig(
                temp_dir=f"media/tmp/{account}",
                output_dir=f"media/output/{account}",
                default_preset=RenderPreset.INSTAGRAM_REEL,
                log_level=logging.INFO,
            )
            self._editors[account] = VideoEditor(config)
        return self._editors[account]

    def _get_connected_credentials(self, account: str) -> tuple[Optional[str], Optional[str]]:
        """Resolve ig_user_id and decrypted access_token from AccountsDatabase."""
        config = self.accounts[account]
        if config.access_token and config.ig_user_id:
            return config.ig_user_id, config.access_token
        try:
            service = AccountService("data/accounts.db")
            acc = service.db.get_by_handle(config.handle) or service.db.get_by_handle(account)
            if acc and acc.access_token:
                tokens = service.get_access_tokens(acc)
                return acc.instagram_user_id or config.ig_user_id, tokens.get('access_token')
        except Exception as e:
            logger.debug(f"[{account}] Could not load DB credentials: {e}")
        return config.ig_user_id, config.access_token

    def _get_publisher(self, account: str) -> InstagramGraphPublisher:
        """Get or create publisher for an account."""
        if account not in self._publishers:
            ig_user_id, access_token = self._get_connected_credentials(account)
            if not access_token or not ig_user_id:
                logger.warning(f"[{account}] Missing Instagram API credentials - publisher unavailable")
                raise ValueError(f"Account {account} missing access_token or ig_user_id")
            pub_config = PublishingConfig.load_from_env()
            if pub_config.storage is None:
                redirect_uri = os.environ.get("META_REDIRECT_URI", "")
                if "ngrok" in redirect_uri:
                    base_origin = redirect_uri.split("/oauth/callback")[0].rstrip("/")
                    pub_config.storage = StorageConfig(
                        type=StorageType.LOCAL_NGROK,
                        base_url=f"{base_origin}/media",
                    )
                    pub_config._storage_adapter = None
            self._publishers[account] = InstagramGraphPublisher(
                access_token=access_token,
                ig_user_id=ig_user_id,
                config=pub_config,
            )
        return self._publishers[account]

    def _get_scheduler(self, account: str) -> SimpleScheduler:
        """Get or create scheduler for an account."""
        if account not in self._schedulers:
            self._schedulers[account] = SimpleScheduler(account)
        return self._schedulers[account]

    def _get_metrics(self, account: str) -> AccountMetrics:
        """Get or create metrics tracker for an account."""
        if account not in self._metrics:
            self._metrics[account] = AccountMetrics(account)
        return self._metrics[account]

    def _get_notifier(self, account: str) -> NotificationService:
        """Get or create notification service for an account."""
        if account not in self._notifiers:
            self._notifiers[account] = NotificationService()
        return self._notifiers[account]

    def _get_checker(self, account: str) -> ComplianceChecker:
        """Get or create content checker for an account."""
        if account not in self._checkers:
            self._checkers[account] = ComplianceChecker()
        return self._checkers[account]

    def _get_researcher(self, account: str) -> ContentResearcher:
        """Get or create content researcher for an account."""
        if account not in self._researchers:
            self._researchers[account] = ContentResearcher()
        return self._researchers[account]

    def _get_content_ideas(self, account: str) -> List[Dict]:
        """Get content ideas for an account based on niche and configuration."""
        config = self.accounts[account]
        niche = config.niche

        logger.info(f"[{account}] Generating content ideas for {niche} niche...")

        # Generate ideas based on niche and account configuration
        ideas = []

        # Create sample ideas based on niche
        niche_ideas = {
            'fitness': [
                {'title': 'Morning workout motivation', 'type': 'workout', 'priority': 1},
                {'title': 'Home exercise routine', 'type': 'routine', 'priority': 2},
                {'title': 'Fitness tips and tricks', 'type': 'tips', 'priority': 3}
            ],
            'cooking': [
                {'title': 'Quick 15-minute meals', 'type': 'recipe', 'priority': 1},
                {'title': 'Dinner inspiration', 'type': 'inspiration', 'priority': 2},
                {'title': 'Cooking hacks', 'type': 'hacks', 'priority': 3}
            ],
            'tech': [
                {'title': 'Tech tips and tricks', 'type': 'tips', 'priority': 1},
                {'title': 'New gadget reviews', 'type': 'review', 'priority': 2},
                {'title': 'Tech news summary', 'type': 'news', 'priority': 3}
            ],
            'lifestyle': [
                {'title': 'Daily routine vlog', 'type': 'routine', 'priority': 1},
                {'title': 'Mindful moments', 'type': 'reflection', 'priority': 2},
                {'title': 'Simple pleasures', 'type': 'appreciation', 'priority': 3}
            ]
        }

        base_ideas = niche_ideas.get(niche, niche_ideas['lifestyle'])

        # Discover local allocated source videos in content_dir (or SourceRegistry)
        discovered_sources: List[tuple[str, str, str]] = []
        for candidate_dir in (config.content_dir, Path("media/input") / account):
            if candidate_dir.exists() and candidate_dir.is_dir():
                for vid in sorted(candidate_dir.iterdir()):
                    if vid.is_file() and vid.suffix.lower() in {'.mp4', '.mov', '.webm', '.mkv'}:
                        prov = "ai_visual" if vid.name.startswith("ai_visual_") else (
                            "stock" if vid.name.startswith("stock_") else "local_clips"
                        )
                        discovered_sources.append((str(vid), f"local-{config.handle}-{vid.stem}", prov))
                if discovered_sources:
                    break

        if not discovered_sources:
            try:
                registry = SourceRegistry("data/source_manager.db")
                for src in registry.list_by_target(config.handle):
                    if src.local_path and Path(src.local_path).exists() and src.can_proceed_to_edit():
                        discovered_sources.append((str(src.local_path), src.uuid, "source_registry"))
            except Exception:
                pass

        # Score best hook via .claude/skills/ig-reel before acquiring/generating media
        lead_idea = base_ideas[0]
        hook_info = self.skills.select_best_hook(lead_idea.get('title', niche), niche, config.handle)

        # Auto-acquire stock or generate AI visual video when no local clip exists (live mode only)
        if not discovered_sources and not self.dry_run:
            auto_path, auto_uuid, auto_prov = self._acquire_auto_source(account, hook_info)
            if auto_path:
                discovered_sources.append((auto_path, auto_uuid, auto_prov))

        # Generate ideas enriched with hook scoring and source provenance
        for i in range(min(config.daily_post_cap * 3, len(base_ideas) * 3)):
            base_idea = base_ideas[i % len(base_ideas)]
            idea = dict(base_idea)
            idea_hook = hook_info if i == 0 else self.skills.select_best_hook(idea.get('title', niche), niche, config.handle)
            idea['account'] = account
            idea['hashtags'] = config.hashtags
            idea['niche'] = niche
            idea['hook_formula'] = idea_hook['formula']
            idea['spoken_hook'] = idea_hook['spoken_hook']
            idea['on_screen_hook'] = idea_hook['on_screen_hook']
            idea['hook_score'] = idea_hook['score']
            idea['hook_verdict'] = idea_hook['verdict']
            if discovered_sources:
                src_path, src_uuid, src_prov = discovered_sources[i % len(discovered_sources)]
                idea['source_video'] = src_path
                idea['source_uuid'] = src_uuid
                idea['source_provider'] = src_prov
            ideas.append(idea)

        return ideas

    def _acquire_auto_source(self, account: str, hook_info: Dict[str, Any]) -> tuple[Optional[str], str, str]:
        """Auto-source royalty-free stock clips (Pexels/Pixabay), consented yt-dlp, or AI visuals."""
        config = self.accounts[account]
        for mode in config.auto_source:
            mode_key = str(mode).lower().strip()
            if mode_key == "local_clips":
                continue
            if mode_key in ("pexels", "pixabay"):
                res = self.stock_sourcer.acquire_for_account(
                    handle=config.handle,
                    niche=config.niche,
                    queries=config.source_queries or None,
                    providers=[mode_key],
                    output_dir=config.content_dir,
                )
                if res.success and res.local_path:
                    logger.info(f"[{account}] Auto-acquired {res.provider} clip: {res.local_path.name}")
                    return str(res.local_path), res.source_uuid, res.provider
            elif mode_key == "ytdlp_licensed":
                try:
                    from backend.source_manager.config import Config as SMConfig
                    from backend.source_manager.yt_dlp_adapter import YTDLPAdapter

                    sm_cfg = SMConfig.load()
                    if sm_cfg.yt_dlp.enabled:
                        sm_cfg.download.ytdlp_enabled = True
                        reg = SourceRegistry("data/source_manager.db")
                        adapter = YTDLPAdapter(sm_cfg.download, reg)
                        for src in reg.list_by_target(config.handle):
                            if src.source_url and src.can_proceed_to_download() and not (src.local_path and Path(src.local_path).exists()):
                                yt_res = adapter.download(src, consent=True, output_dir=config.content_dir)
                                if yt_res.success and yt_res.local_path:
                                    logger.info(f"[{account}] Acquired licensed yt-dlp source: {yt_res.local_path.name}")
                                    return str(yt_res.local_path), src.uuid, "ytdlp_licensed"
                except Exception as exc:
                    logger.debug(f"[{account}] yt-dlp licensed acquisition skipped: {exc}")
            elif mode_key == "ai_visual":
                gen_res = self.visual_generator.generate_for_account(
                    handle=config.handle,
                    niche=config.niche,
                    hook_text=hook_info.get("on_screen_hook") or config.niche.upper(),
                    body_text=hook_info.get("spoken_hook") or "",
                    duration_seconds=min(config.target_duration, 12.0),
                    output_dir=config.content_dir,
                )
                if gen_res.success and gen_res.local_path:
                    logger.info(f"[{account}] Generated AI visual clip ({gen_res.provider}): {gen_res.local_path.name}")
                    return str(gen_res.local_path), gen_res.source_uuid, gen_res.provider
        return None, "", ""

    async def research_ideas(self, account: str) -> List[Dict]:
        """Research content ideas for an account."""
        config = self.accounts[account]

        logger.info(f"[{account}] Researching content ideas...")

        # Generate ideas
        ideas = self._get_content_ideas(account)

        return ideas

    async def create_video(self, account: str, idea: Dict) -> Optional[Dict]:
        """Create a video for an account based on an idea."""
        editor = self._get_editor(account)
        config = self.accounts[account]

        # Check if source is licensed/rights-approved
        source = idea.get('source_video')
        template_path = idea.get('template_path')

        # In dry-run mode, simulate video creation without actual processing
        if self.dry_run:
            logger.info(f"[{account}] Dry-run mode: simulating video creation")
            output_path = f"media/output/{account}/reel_{int(time.time())}.mp4"
            return {
                'output_path': output_path,
                'success': True,
                'duration': 15.0,
                'file_size_bytes': 5 * 1024 * 1024,  # 5MB placeholder
                'idea': idea
            }

        if source and not self._is_source_allowed(source, account):
            logger.warning(f"[{account}] Source not licensed: {source}")
            return None

        # Require a source video for actual processing
        if not source and not template_path:
            logger.warning(f"[{account}] No source video or template available for idea: {idea.get('title')}")
            return None

        try:
            output_path = f"media/output/{account}/reel_{int(time.time())}.mp4"
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            edit_style = self._get_edit_style(config.niche, config.edit_style)
            bg_music = config.background_music if config.background_music and Path(config.background_music).exists() else None
            overlay_title = None if str(idea.get("source_provider", "")).startswith(("ai_visual", "motion_graphics")) else (
                idea.get("on_screen_hook") or idea.get("title")
            )

            result = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: editor.create_reel(
                    video_path=source or template_path,
                    style=edit_style,
                    target_duration=config.target_duration,
                    target_resolution=(1080, 1920),
                    target_fps=30.0,
                    background_music=bg_music,
                    add_captions=config.add_captions,
                    output_path=output_path,
                    title_text=overlay_title,
                )
            )

            if result.success:
                return {
                    'output_path': result.output_path,
                    'success': True,
                    'duration_seconds': result.duration_seconds,
                    'file_size_bytes': result.file_size_bytes,
                    'idea': idea
                }
            else:
                logger.error(f"[{account}] Video creation failed: {result.error_message}")
                return None

        except Exception as e:
            logger.error(f"[{account}] Error creating video: {e}")
            return None

    def _is_source_allowed(self, source: str, account: str) -> bool:
        """Check if a content source is allowed for the account."""
        config = self.accounts[account]

        # Check against allowed sources
        for allowed in config.allowed_sources:
            if allowed in source or source.startswith(allowed):
                return True

        # Allow local files explicitly placed in this account's allocated content directory
        try:
            src_resolved = Path(source).resolve()
            for allowed_dir in (config.content_dir.resolve(), (Path("media/input") / account).resolve()):
                if src_resolved.exists() and (src_resolved == allowed_dir or allowed_dir in src_resolved.parents):
                    return True
        except Exception:
            pass

        # Check rights database via SourceRegistry
        try:
            registry = SourceRegistry("data/source_manager.db")
            for rec in registry.list_by_target(config.handle):
                if rec.local_path and str(rec.local_path) == str(source):
                    return rec.can_proceed_to_edit()
        except Exception:
            pass

        return False

    def _get_edit_style(self, niche: str, override: Optional[str] = None) -> EditStyle:
        """Get appropriate edit style based on explicit override or niche."""
        if override:
            try:
                return EditStyle(override.lower())
            except ValueError:
                pass
        styles = {
            'fitness': EditStyle.HIGH_ENERGY,
            'cooking': EditStyle.VIBRANT,
            'tech': EditStyle.CLEAN,
            'lifestyle': EditStyle.CINEMATIC,
            'creative': EditStyle.CINEMATIC,
        }
        return styles.get(niche, EditStyle.DEFAULT)

    async def generate_caption(self, account: str, video_path: str, idea: Dict) -> str:
        """Generate humanized, Instagram-linted caption using `.claude/skills` (`ig-human`, `ig-caption`)."""
        title = idea.get('on_screen_hook') or idea.get('title', 'New post')
        config = self.accounts[account]
        niche = config.niche
        hashtags = config.hashtags
        keywords = config.source_queries or [niche, "reels edit"]

        try:
            opt = self.skills.optimize_caption(
                title=title,
                niche=niche,
                hashtags=hashtags,
                keywords=keywords,
            )
            idea['human_score'] = opt['human_score']
            idea['human_verdict'] = opt['human_verdict']
            idea['caption_fails'] = opt['caption_fails']
            idea['caption_warns'] = opt['caption_warns']
            return opt['caption']
        except Exception:
            return _generate_caption_simple(title, niche, hashtags)

    async def check_compliance(self, account: str, video_path: str, caption: str, source_uuid: str) -> Any:
        """Check content compliance for an account using the ComplianceChecker.

        Args:
            account: Account handle
            video_path: Path to the video file
            caption: Post caption
            source_uuid: UUID of the source to check

        Returns:
            ComplianceCheck result object
        """
        # In dry-run mode, return a passed compliance check
        if self.dry_run:
            from backend.compliance.models import ComplianceCheck, ComplianceStatus
            return ComplianceCheck(
                source_uuid=source_uuid,
                platform="instagram",
                status=ComplianceStatus.PASSED,
                is_blocked=False,
                overall_result="Dry-run mode: compliance check passed",
                policy_config={"permit_warn_proceeding": True, "permit_identity_unknown": True}
            )

        checker = self._get_checker(account)
        return await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: checker.check_source(source_uuid, "instagram", account)
        )

    async def queue_post(self, account: str, video_path: str, caption: str,
                         idea: Dict, approval_needed: bool = True) -> bool:
        """Queue a post in memory, pending_approvals.jsonl, and PublishingDatabase."""
        scheduler = self._get_scheduler(account)
        config = self.accounts[account]
        approved = config.auto_approve or not approval_needed

        post_data = {
            'video_path': video_path,
            'caption': caption,
            'idea': idea,
            'account': account,
            'handle': config.handle,
            'timestamp': datetime.now().isoformat(),
            'approved': approved,
        }

        def _persist():
            ok = scheduler.queue_post(post_data)
            if not self.dry_run:
                import json as _json
                import uuid as _uuid
                if not approved:
                    approvals_path = Path("data/pending_approvals.jsonl")
                    approvals_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(approvals_path, "a", encoding="utf-8") as f:
                        f.write(_json.dumps(post_data, default=str) + "\n")
                activity_path = Path("data/agent_activity.jsonl")
                activity_path.parent.mkdir(parents=True, exist_ok=True)
                activity_record = {
                    "account": config.handle,
                    "niche": config.niche,
                    "edit_style": config.edit_style or "default",
                    "source_provider": idea.get("source_provider", "local_clips"),
                    "hook_formula": idea.get("hook_formula", "-"),
                    "hook_score": idea.get("hook_score"),
                    "hook_verdict": idea.get("hook_verdict"),
                    "human_score": idea.get("human_score"),
                    "human_verdict": idea.get("human_verdict"),
                    "caption_fails": idea.get("caption_fails", 0),
                    "caption_warns": idea.get("caption_warns", 0),
                    "video_path": video_path,
                    "approved": approved,
                    "timestamp": post_data["timestamp"],
                }
                with open(activity_path, "a", encoding="utf-8") as af:
                    af.write(_json.dumps(activity_record, default=str) + "\n")
                try:
                    pub_client = PublishingClient(db_path="data/publishing.db")
                    pub_job = pub_client.submit_job(PubJobConfig(
                        source_uuid=idea.get('source_uuid', f"local-{_uuid.uuid4()}"),
                        target_account=config.handle,
                        processed_path=video_path,
                        caption=caption,
                        hashtags=config.hashtags,
                        platform="instagram",
                    ))
                    if not approved and pub_job.status != JobStatus.PENDING_APPROVAL:
                        pub_job.status = JobStatus.PENDING_APPROVAL
                        pub_client.db.update(pub_job)
                except Exception as e:
                    logger.warning(f"[{account}] Could not persist publishing job: {e}")
            return ok

        return await asyncio.get_event_loop().run_in_executor(None, _persist)

    async def process_account(self, account: str) -> Dict[str, Any]:
        """Process a single account through the full pipeline."""
        config = self.accounts[account]
        metrics = self._get_metrics(account)

        result = {
            'account': account,
            'success': False,
            'post_created': False,
            'queued': False,
            'errors': []
        }

        try:
            config = self.accounts[account]
            if not config.enabled:
                logger.info(f"[{account}] Account disabled in config - skipping")
                result['skipped'] = True
                return result

            # Check daily cap
            if metrics.posts_today >= config.daily_post_cap:
                logger.info(f"[{account}] Daily post cap reached ({config.daily_post_cap})")
                return result

            # Research ideas
            ideas = await self.research_ideas(account)
            if not ideas:
                result['errors'].append("No ideas found")
                return result

            # Skip gracefully when running live without any input video in this account's folder
            if not self.dry_run and not ideas[0].get('source_video') and not ideas[0].get('template_path'):
                logger.info(f"[{account}] No input clips found in {config.content_dir} - skipping")
                result['skipped'] = True
                return result

            # Create video
            video_result = await self.create_video(account, ideas[0])
            if not video_result:
                result['errors'].append("Video creation failed")
                return result

            result['post_created'] = True

            # Generate caption
            caption = await self.generate_caption(account, video_result['output_path'], ideas[0])

            # Check compliance
            import uuid
            source_uuid = ideas[0].get('source_uuid', f"source-{uuid.uuid4()}")
            compliance = await self.check_compliance(
                account,
                video_result['output_path'],
                caption,
                source_uuid
            )

            # Check if blocked
            if compliance.is_blocked:
                result['errors'].append(f"Compliance check blocked: {compliance.blocking_reason}")
                metrics.increment_errors()
                return result

            # Check for failures requiring manual review
            if compliance.status == ComplianceStatus.FAILED or compliance.status == ComplianceStatus.NEEDS_REVIEW:
                result['errors'].append(f"Compliance check failed: {compliance.violations}")
                metrics.increment_errors()
                return result

            # Queue for publishing
            await self.queue_post(
                account,
                video_result['output_path'],
                caption,
                ideas[0],
                approval_needed=not config.auto_approve
            )
            result['queued'] = True

            # Update metrics
            metrics.increment_posts()

            result['success'] = True
            logger.info(f"[{account}] Successfully queued post: {video_result['output_path']}")

        except Exception as e:
            result['errors'].append(str(e))
            metrics.increment_errors()
            logger.error(f"[{account}] Error processing account: {e}")

        return result

    async def run_all_accounts(self, concurrent: bool = False) -> Dict[str, Any]:
        """Run processing for all accounts."""
        if self._should_stop():
            logger.info("Stop file detected, halting operations")
            return {'stopped': True}

        results = {}

        if concurrent:
            # Process accounts concurrently (with some randomness in timing)
            tasks = {acc: self.process_account(acc) for acc in self.accounts}
            for account, task in tasks.items():
                # Add random offset to stagger starts
                if self.accounts[account].handle != list(self.accounts.keys())[0]:
                    await asyncio.sleep(random.uniform(1, 5))
                results[account] = await task
                self._random_delay()
        else:
            # Process accounts sequentially
            for account in self.accounts:
                if self._should_stop():
                    logger.info("Stop file detected, halting operations")
                    results[account] = {'stopped': True}
                    break

                results[account] = await self.process_account(account)
                self._random_delay()

        return results

    def generate_daily_report(self) -> Dict[str, Any]:
        """Generate daily performance report for all accounts."""
        report = {
            'generated_at': datetime.now().isoformat(),
            'accounts': {}
        }

        for account, config in self.accounts.items():
            metrics = self._get_metrics(account)
            scheduler = self._get_scheduler(account)

            report['accounts'][account] = {
                'handle': config.handle,
                'niche': config.niche,
                'posts_today': metrics.posts_today,
                'posts_scheduled': scheduler.pending_count,
                'errors': metrics.error_count,
                'auto_approve': config.auto_approve
            }

        return report


async def main():
    """Main entry point for the Instagram Agent."""
    parser = argparse.ArgumentParser(
        description='Instagram Account Automation Agent'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Run in dry-run mode (no actual publishing)'
    )
    parser.add_argument(
        '--all',
        action='store_true',
        help='Process all accounts'
    )
    parser.add_argument(
        '--account',
        type=str,
        help='Process specific account only'
    )
    parser.add_argument(
        '--report',
        action='store_true',
        help='Generate daily report only'
    )
    parser.add_argument(
        '--config',
        type=str,
        default='config/accounts.yaml',
        help='Path to accounts configuration file'
    )
    parser.add_argument(
        '--concurrent',
        action='store_true',
        help='Process accounts concurrently'
    )

    args = parser.parse_args()

    # Create agent
    agent = InstagramAgent(args.config)
    agent.dry_run = args.dry_run

    # Handle report request
    if args.report:
        import json
        report = agent.generate_daily_report()
        print(json.dumps(report, indent=2))
        return

    # Check stop file
    if agent._should_stop():
        print("Stop file detected. Operations halted.")
        return

    # Run processing
    if args.account:
        if args.account in agent.accounts:
            results = {args.account: await agent.process_account(args.account)}
        else:
            print(f"Account '{args.account}' not found in configuration")
            return
    else:
        results = await agent.run_all_accounts(args.concurrent)

    # Print results
    import json
    print(json.dumps(results, indent=2, default=str))

    # Generate post-run report
    print("\n--- Daily Report ---")
    report = agent.generate_daily_report()
    print(json.dumps(report, indent=2, default=str))


if __name__ == '__main__':
    asyncio.run(main())