"""Production pipeline for Instagram Reel video editing.

This module implements the Phase 6 production pipeline stages layered on top
of the existing EditingPipeline:
1. PLANNER - Create editing plan from source analysis and style
2. TIMELINE_BUILDER - Build detailed timeline with clips, transitions, effects
3. QC_REPORT - Quality control report generation
4. HUMAN_REVIEW - Human review gate with content hash binding
5. APPROVAL_GATE - Approval workflow (integrates with approval_center pattern)
6. STAGING_PUBLISH - Staging-only publishing adapter (no live publishing)

All send/publish paths remain mock/stub only behind human approval
(Phase 9 exclusion respected — no live Instagram writes).
"""

import uuid
import hashlib
import json
import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .models import (
    VideoAnalysis, Scene, Clip, EditingPlan, EditOperation,
    TransformOp, ColorGrade, AudioTrack, Subtitle,
    RenderConfig, RenderPreset, EditResult, OutputValidation,
    EditStyle, AccountEditConfig, OperationType
)
from .pipeline import EditingPipeline, PipelineContext, PipelineConfig, PipelineStage
from .config import VideoEditorConfig


logger = logging.getLogger(__name__)


class ProductionStage(str, Enum):
    """Extended production pipeline stages."""
    PLANNER = "planner"
    TIMELINE_BUILDER = "timeline_builder"
    QC_REPORT = "qc_report"
    HUMAN_REVIEW = "human_review"
    APPROVAL_GATE = "approval_gate"
    STAGING_PUBLISH = "staging_publish"


class ProductionStatus(str, Enum):
    """Status of a production job."""
    PENDING = "pending"
    PLANNING = "planning"
    BUILDING_TIMELINE = "building_timeline"
    QC_GENERATING = "qc_generating"
    AWAITING_REVIEW = "awaiting_review"
    AWAITING_APPROVAL = "awaiting_approval"
    STAGING = "staging"
    COMPLETED = "completed"
    REJECTED = "rejected"
    FAILED = "failed"


@dataclass
class ProductionJob:
    """A production job tracking a video through the full pipeline."""
    job_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    account_id: str = ""
    source_video_path: str = ""
    style: EditStyle = EditStyle.INSTAGRAM_REEL
    status: ProductionStatus = ProductionStatus.PENDING
    content_hash: str = ""

    # Pipeline results
    video_analysis: Optional[VideoAnalysis] = None
    editing_plan: Optional[EditingPlan] = None
    timeline: Optional[Dict[str, Any]] = None
    qc_report: Optional[Dict[str, Any]] = None
    edit_result: Optional[EditResult] = None
    output_validation: Optional[OutputValidation] = None

    # Review/Approval
    reviewer: Optional[str] = None
    approved: bool = False
    approval_hash: str = ""
    review_notes: str = ""
    rejection_reason: str = ""

    # Staging
    staged_output_path: Optional[str] = None
    staging_metadata: Dict[str, Any] = field(default_factory=dict)

    # Timing
    created_at: datetime = field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    # Rights verification
    rights_verified: bool = False
    rights_metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class QCReport:
    """Quality control report for a video edit."""
    job_id: str
    passed: bool
    checks: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    metrics: Dict[str, float] = field(default_factory=dict)
    generated_at: datetime = field(default_factory=datetime.now)

    def add_check(self, name: str, passed: bool, details: Any = None) -> None:
        """Add a QC check result."""
        self.checks[name] = {"passed": passed, "details": details}
        if not passed:
            self.errors.append(f"QC check failed: {name}")

    def add_warning(self, message: str) -> None:
        """Add a warning."""
        self.warnings.append(message)

    def finalize(self) -> None:
        """Finalize the report."""
        self.passed = len(self.errors) == 0


class ProductionPlanner:
    """Stage 1: Create editing plan from source analysis and style."""

    def __init__(self, config: VideoEditorConfig):
        self.config = config

    def create_plan(
        self,
        job: ProductionJob,
        video_analysis: VideoAnalysis,
        account_config: Optional[AccountEditConfig] = None
    ) -> EditingPlan:
        """Create an editing plan based on analysis and style."""
        logger.info(f"Creating editing plan for job {job.job_id}")

        # Determine target duration based on style
        target_duration = self._get_target_duration(job.style)

        # Select best scenes based on analysis
        selected_scenes = self._select_scenes(video_analysis, target_duration)

        # Create clips from selected scenes
        clips = self._create_clips(selected_scenes, target_duration)

        # Build operations based on style
        operations = self._build_operations(job.style, account_config)

        # Create render config
        render_config = self._create_render_config(job.style)

        plan = EditingPlan(
            plan_id=str(uuid.uuid4()),
            source_video=job.source_video_path,
            clips=clips,
            operations=operations,
            render_config=render_config,
            target_duration=target_duration,
            style=job.style,
            metadata={
                "account_id": job.account_id,
                "source_analysis_id": video_analysis.source_path,
                "planner_version": "1.0"
            }
        )

        return plan

    def _get_target_duration(self, style: EditStyle) -> float:
        """Get target duration for style."""
        durations = {
            EditStyle.INSTAGRAM_REEL: 30.0,
            EditStyle.INSTAGRAM_STORY: 15.0,
            EditStyle.TIKTOK: 60.0,
            EditStyle.YOUTUBE_SHORT: 60.0,
            EditStyle.CINEMATIC: 60.0,
            EditStyle.ANIME: 30.0,
            EditStyle.MOVIE_TRAILER: 60.0,
            EditStyle.AUTOMOTIVE: 45.0,
            EditStyle.VLOG: 60.0,
            EditStyle.TUTORIAL: 90.0,
        }
        return durations.get(style, 30.0)

    def _select_scenes(self, analysis: VideoAnalysis, target_duration: float) -> List[Scene]:
        """Select best scenes for the target duration."""
        # Sort scenes by interest score (from analysis)
        scored_scenes = []
        for scene in analysis.scenes:
            score = getattr(scene, 'interest_score', 0.5)
            scored_scenes.append((score, scene))

        scored_scenes.sort(key=lambda x: x[0], reverse=True)

        # Select scenes to fill target duration
        selected = []
        total_duration = 0.0
        for score, scene in scored_scenes:
            if total_duration + scene.duration <= target_duration * 1.2:  # Allow 20% overflow
                selected.append(scene)
                total_duration += scene.duration
            if total_duration >= target_duration:
                break

        return selected

    def _create_clips(self, scenes: List[Scene], target_duration: float) -> List[Clip]:
        """Create clips from selected scenes."""
        clips = []
        current_time = 0.0

        for i, scene in enumerate(scenes):
            # Trim scene if needed to fit target
            clip_duration = min(scene.duration, target_duration - current_time)
            if clip_duration <= 0:
                break

            clip = Clip(
                clip_id=f"clip_{i}",
                source_scene_id=scene.scene_id,
                start_time=scene.start_time,
                end_time=scene.start_time + clip_duration,
                duration=clip_duration,
                timeline_position=current_time,
                operations=[]
            )
            clips.append(clip)
            current_time += clip_duration

        return clips

    def _build_operations(
        self,
        style: EditStyle,
        account_config: Optional[AccountEditConfig] = None
    ) -> List[EditOperation]:
        """Build editing operations for the style."""
        operations = []

        # Base operations for all styles
        operations.append(EditOperation(
            operation_id="transform_base",
            type=OperationType.TRANSFORM,
            params=TransformOp(
                target_resolution=(1080, 1920),
                target_fps=30,
                aspect_ratio="9:16"
            ).model_dump(),
            order=1
        ))

        # Style-specific operations
        if style == EditStyle.ANIME:
            operations.extend(self._anime_operations())
        elif style == EditStyle.MOVIE_TRAILER:
            operations.extend(self._movie_trailer_operations())
        elif style == EditStyle.AUTOMOTIVE:
            operations.extend(self._automotive_operations())
        elif style == EditStyle.CINEMATIC:
            operations.extend(self._cinematic_operations())
        elif style == EditStyle.VLOG:
            operations.extend(self._vlog_operations())

        # Account-specific customizations
        if account_config:
            operations.extend(self._account_operations(account_config))

        return operations

    def _anime_operations(self) -> List[EditOperation]:
        """Anime style operations: high contrast, speed lines, vibrant colors."""
        return [
            EditOperation(
                operation_id="color_anime",
                type=OperationType.COLOR_GRADE,
                params=ColorGrade(
                    brightness=0.1,
                    contrast=1.3,
                    saturation=1.4,
                    temperature=0.05,
                    tint=0.0,
                    vignette=0.1,
                    lut="anime_vibrant.cube"
                ).model_dump(),
                order=10
            ),
            EditOperation(
                operation_id="effects_speed_lines",
                type=OperationType.APPLY_EFFECTS,
                params={
                    "effects": ["speed_lines", "impact_frames", "glow"],
                    "intensity": 0.7
                },
                order=20
            ),
            EditOperation(
                operation_id="audio_anime",
                type=OperationType.PROCESS_AUDIO,
                params={
                    "normalize": True,
                    "compress": True,
                    "add_sound_design": True,
                    "style": "anime"
                },
                order=30
            ),
        ]

    def _movie_trailer_operations(self) -> List[EditOperation]:
        """Movie trailer style: dramatic, cinematic, epic."""
        return [
            EditOperation(
                operation_id="color_cinematic",
                type=OperationType.COLOR_GRADE,
                params=ColorGrade(
                    brightness=-0.1,
                    contrast=1.4,
                    saturation=1.1,
                    temperature=-0.1,
                    tint=0.05,
                    vignette=0.3,
                    lut="teal_orange.cube"
                ).model_dump(),
                order=10
            ),
            EditOperation(
                operation_id="effects_trailer",
                type=OperationType.APPLY_EFFECTS,
                params={
                    "effects": ["film_grain", "letterbox", "dramatic_zoom", "title_cards"],
                    "intensity": 0.8
                },
                order=20
            ),
            EditOperation(
                operation_id="subtitles_trailer",
                type=OperationType.ADD_SUBTITLES,
                params={
                    "style": "cinematic",
                    "font": "Bebas Neue",
                    "position": "bottom",
                    "animation": "fade_in"
                },
                order=30
            ),
            EditOperation(
                operation_id="audio_trailer",
                type=OperationType.PROCESS_AUDIO,
                params={
                    "normalize": True,
                    "compress": True,
                    "add_sound_design": True,
                    "style": "trailer",
                    "riser": True,
                    "impact_hits": True
                },
                order=40
            ),
        ]

    def _automotive_operations(self) -> List[EditOperation]:
        """Automotive style: clean, technical, dynamic."""
        return [
            EditOperation(
                operation_id="color_auto",
                type=OperationType.COLOR_GRADE,
                params=ColorGrade(
                    brightness=0.05,
                    contrast=1.2,
                    saturation=1.15,
                    temperature=0.0,
                    tint=0.0,
                    vignette=0.05,
                    lut="auto_clean.cube"
                ).model_dump(),
                order=10
            ),
            EditOperation(
                operation_id="effects_auto",
                type=OperationType.APPLY_EFFECTS,
                params={
                    "effects": ["motion_blur", "speed_ramp", "specs_overlay", "logo_reveal"],
                    "intensity": 0.6
                },
                order=20
            ),
            EditOperation(
                operation_id="subtitles_auto",
                type=OperationType.ADD_SUBTITLES,
                params={
                    "style": "technical",
                    "font": "Roboto Mono",
                    "position": "lower_third",
                    "animation": "slide_up"
                },
                order=30
            ),
            EditOperation(
                operation_id="audio_auto",
                type=OperationType.PROCESS_AUDIO,
                params={
                    "normalize": True,
                    "compress": True,
                    "add_sound_design": True,
                    "style": "automotive",
                    "engine_sounds": True
                },
                order=40
            ),
        ]

    def _cinematic_operations(self) -> List[EditOperation]:
        """Cinematic style: film look, letterbox, color grading."""
        return [
            EditOperation(
                operation_id="color_film",
                type=OperationType.COLOR_GRADE,
                params=ColorGrade(
                    brightness=-0.05,
                    contrast=1.25,
                    saturation=1.1,
                    temperature=-0.05,
                    tint=0.03,
                    vignette=0.2,
                    lut="film_emulation.cube"
                ).model_dump(),
                order=10
            ),
            EditOperation(
                operation_id="effects_film",
                type=OperationType.APPLY_EFFECTS,
                params={
                    "effects": ["film_grain", "letterbox_235", "halation", "bloom"],
                    "intensity": 0.5
                },
                order=20
            ),
        ]

    def _vlog_operations(self) -> List[EditOperation]:
        """Vlog style: natural, jump cuts, engaging."""
        return [
            EditOperation(
                operation_id="color_natural",
                type=OperationType.COLOR_GRADE,
                params=ColorGrade(
                    brightness=0.05,
                    contrast=1.1,
                    saturation=1.05,
                    temperature=0.05,
                    tint=0.0,
                    vignette=0.0,
                    lut=None
                ).model_dump(),
                order=10
            ),
            EditOperation(
                operation_id="effects_vlog",
                type=OperationType.APPLY_EFFECTS,
                params={
                    "effects": ["jump_cuts", "zoom_punch_in", "lower_third_name"],
                    "intensity": 0.4
                },
                order=20
            ),
            EditOperation(
                operation_id="subtitles_vlog",
                type=OperationType.ADD_SUBTITLES,
                params={
                    "style": "vlog",
                    "font": "Inter",
                    "position": "bottom",
                    "animation": "pop_in"
                },
                order=30
            ),
        ]

    def _account_operations(self, account_config: AccountEditConfig) -> List[EditOperation]:
        """Account-specific operations."""
        operations = []

        if account_config.custom_lut:
            operations.append(EditOperation(
                operation_id="custom_lut",
                type=OperationType.COLOR_GRADE,
                params=ColorGrade(lut=account_config.custom_lut).model_dump(),
                order=5
            ))

        if account_config.brand_color:
            operations.append(EditOperation(
                operation_id="brand_color",
                type=OperationType.APPLY_EFFECTS,
                params={"effects": ["brand_color_tint"], "color": account_config.brand_color},
                order=15
            ))

        if account_config.intro_path:
            operations.append(EditOperation(
                operation_id="intro",
                type=OperationType.APPLY_EFFECTS,
                params={"effects": ["prepend_intro"], "path": account_config.intro_path},
                order=0
            ))

        if account_config.outro_path:
            operations.append(EditOperation(
                operation_id="outro",
                type=OperationType.APPLY_EFFECTS,
                params={"effects": ["append_outro"], "path": account_config.outro_path},
                order=100
            ))

        return operations

    def _create_render_config(self, style: EditStyle) -> RenderConfig:
        """Create render config for style."""
        # Use Instagram Reel preset as base
        preset = RenderPreset.INSTAGRAM_REEL

        return RenderConfig(
            preset=preset,
            output_path="",  # Will be set by pipeline
            codec=preset.codec,
            crf=preset.crf,
            preset=preset.preset,
            pix_fmt=preset.pix_fmt,
            audio_codec=preset.audio_codec,
            audio_bitrate=preset.audio_bitrate,
            container=preset.container,
            metadata={
                "style": style.value,
                "created_by": "ProductionPlanner"
            }
        )


class TimelineBuilder:
    """Stage 2: Build detailed timeline with clips, transitions, effects."""

    def __init__(self, config: VideoEditorConfig):
        self.config = config

    def build_timeline(self, job: ProductionJob, plan: EditingPlan) -> Dict[str, Any]:
        """Build detailed timeline from editing plan."""
        logger.info(f"Building timeline for job {job.job_id}")

        timeline = {
            "job_id": job.job_id,
            "plan_id": plan.plan_id,
            "total_duration": plan.target_duration,
            "tracks": {
                "video": [],
                "audio": [],
                "subtitle": [],
                "effect": []
            },
            "transitions": [],
            "markers": []
        }

        # Build video track
        current_time = 0.0
        for clip in plan.clips:
            track_item = {
                "clip_id": clip.clip_id,
                "source_path": plan.source_video,
                "source_start": clip.start_time,
                "source_end": clip.end_time,
                "timeline_start": clip.timeline_position,
                "timeline_end": clip.timeline_position + clip.duration,
                "duration": clip.duration,
                "operations": [op.model_dump() for op in plan.operations]
            }
            timeline["tracks"]["video"].append(track_item)
            current_time = clip.timeline_position + clip.duration

        # Build audio track
        for op in plan.operations:
            if op.type == OperationType.PROCESS_AUDIO:
                timeline["tracks"]["audio"].append({
                    "operation_id": op.operation_id,
                    "params": op.params,
                    "timeline_start": 0,
                    "timeline_end": plan.target_duration
                })

        # Build subtitle track
        for op in plan.operations:
            if op.type == OperationType.ADD_SUBTITLES:
                timeline["tracks"]["subtitle"].append({
                    "operation_id": op.operation_id,
                    "params": op.params,
                    "timeline_start": 0,
                    "timeline_end": plan.target_duration
                })

        # Build effect track
        for op in plan.operations:
            if op.type in [OperationType.APPLY_EFFECTS, OperationType.COLOR_GRADE, OperationType.TRANSFORM]:
                timeline["tracks"]["effect"].append({
                    "operation_id": op.operation_id,
                    "type": op.type.value,
                    "params": op.params,
                    "timeline_start": 0,
                    "timeline_end": plan.target_duration
                })

        # Add transitions between clips
        for i in range(len(plan.clips) - 1):
            timeline["transitions"].append({
                "from_clip": plan.clips[i].clip_id,
                "to_clip": plan.clips[i + 1].clip_id,
                "type": "crossfade",
                "duration": 0.5,
                "timeline_position": plan.clips[i].timeline_position + plan.clips[i].duration - 0.5
            })

        return timeline


class QCReportGenerator:
    """Stage 3: Quality control report generation."""

    def __init__(self, config: VideoEditorConfig):
        self.config = config

    def generate_report(
        self,
        job: ProductionJob,
        edit_result: EditResult,
        output_validation: OutputValidation
    ) -> QCReport:
        """Generate QC report for an edit result."""
        logger.info(f"Generating QC report for job {job.job_id}")

        report = QCReport(job_id=job.job_id, passed=False)

        # Check 1: Output file exists
        report.add_check("file_exists", output_validation.file_exists, {
            "path": edit_result.output_path
        })

        # Check 2: Resolution matches 1080x1920
        expected_res = (1080, 1920)
        actual_res = (output_validation.resolution_width, output_validation.resolution_height)
        report.add_check("resolution", actual_res == expected_res, {
            "expected": expected_res,
            "actual": actual_res
        })

        # Check 3: Aspect ratio is 9:16
        aspect_ratio = output_validation.resolution_width / output_validation.resolution_height
        expected_aspect = 9/16
        report.add_check("aspect_ratio", abs(aspect_ratio - expected_aspect) < 0.01, {
            "expected": f"{9}:{16}",
            "actual": f"{output_validation.resolution_width}:{output_validation.resolution_height}"
        })

        # Check 4: Frame rate is 30fps
        report.add_check("frame_rate", abs(output_validation.frame_rate - 30.0) < 0.1, {
            "expected": 30.0,
            "actual": output_validation.frame_rate
        })

        # Check 5: Codec is H.264 (libx264)
        report.add_check("codec", output_validation.codec == "libx264", {
            "expected": "libx264",
            "actual": output_validation.codec
        })

        # Check 6: Duration within tolerance
        duration_diff = abs(output_validation.duration - job.editing_plan.target_duration)
        report.add_check("duration", duration_diff <= 2.0, {
            "target": job.editing_plan.target_duration,
            "actual": output_validation.duration,
            "diff": duration_diff
        })

        # Check 7: File size reasonable (< 100MB for Reel)
        max_size_mb = 100
        report.add_check("file_size", output_validation.file_size_mb <= max_size_mb, {
            "max_mb": max_size_mb,
            "actual_mb": output_validation.file_size_mb
        })

        # Check 8: Audio present and valid
        report.add_check("audio_valid", output_validation.audio_valid, {
            "audio_codec": output_validation.audio_codec,
            "audio_bitrate": output_validation.audio_bitrate
        })

        # Check 9: No encoding errors
        report.add_check("no_encoding_errors", len(output_validation.encoding_errors) == 0, {
            "errors": output_validation.encoding_errors
        })

        # Check 10: Rights verified
        report.add_check("rights_verified", job.rights_verified, {
            "rights_metadata": job.rights_metadata
        })

        # Add metrics
        report.metrics = {
            "duration_seconds": output_validation.duration,
            "file_size_mb": output_validation.file_size_mb,
            "bitrate_kbps": (output_validation.file_size_mb * 8 * 1024) / output_validation.duration if output_validation.duration > 0 else 0,
            "resolution": f"{output_validation.resolution_width}x{output_validation.resolution_height}",
            "frame_rate": output_validation.frame_rate,
        }

        report.finalize()
        return report


class HumanReviewGate:
    """Stage 4: Human review gate with content hash binding."""

    def __init__(self, config: VideoEditorConfig):
        self.config = config
        self._pending_reviews: Dict[str, ProductionJob] = {}
        self._reviewers: List[str] = []
        self._review_callbacks: List[Callable[[ProductionJob], None]] = []

    def set_reviewers(self, reviewers: List[str]) -> None:
        """Set available reviewers."""
        self._reviewers = reviewers

    def add_review_callback(self, callback: Callable[[ProductionJob], None]) -> None:
        """Add callback for review events."""
        self._review_callbacks.append(callback)

    def submit_for_review(
        self,
        job: ProductionJob,
        reviewer: Optional[str] = None
    ) -> str:
        """Submit job for human review."""
        # Compute content hash for binding
        job.content_hash = self._compute_content_hash(job)
        job.status = ProductionStatus.AWAITING_REVIEW
        job.reviewer = reviewer or (self._reviewers[0] if self._reviewers else "default_reviewer")

        self._pending_reviews[job.job_id] = job

        # Notify callbacks
        for callback in self._review_callbacks:
            try:
                callback(job)
            except Exception as e:
                logger.error(f"Error in review callback: {e}")

        logger.info(f"Job {job.job_id} submitted for review by {job.reviewer}")
        return job.job_id

    def _compute_content_hash(self, job: ProductionJob) -> str:
        """Compute content hash for approval binding."""
        content = f"{job.account_id}|{job.source_video_path}|{job.style.value}|{job.editing_plan.plan_id if job.editing_plan else ''}"
        return hashlib.sha256(content.encode()).hexdigest()

    def verify_content_hash(self, job: ProductionJob) -> bool:
        """Verify content hash matches current job state."""
        current_hash = self._compute_content_hash(job)
        return current_hash == job.content_hash

    def approve_review(
        self,
        job_id: str,
        reviewer: str,
        notes: str = ""
    ) -> bool:
        """Approve a job after review."""
        if job_id not in self._pending_reviews:
            return False

        job = self._pending_reviews[job_id]

        # Verify hash hasn't changed
        if not self.verify_content_hash(job):
            job.status = ProductionStatus.REJECTED
            job.rejection_reason = "Content hash mismatch - job was modified after review submission"
            logger.warning(f"Job {job_id} rejected: content hash mismatch")
            return False

        if job.reviewer != reviewer:
            logger.warning(f"Reviewer mismatch: expected {job.reviewer}, got {reviewer}")

        job.approved = True
        job.approval_hash = job.content_hash
        job.review_notes = notes
        job.status = ProductionStatus.AWAITING_APPROVAL

        logger.info(f"Job {job_id} approved by {reviewer}")
        return True

    def reject_review(
        self,
        job_id: str,
        reviewer: str,
        reason: str
    ) -> bool:
        """Reject a job after review."""
        if job_id not in self._pending_reviews:
            return False

        job = self._pending_reviews[job_id]
        job.status = ProductionStatus.REJECTED
        job.rejection_reason = reason
        job.reviewer = reviewer

        logger.info(f"Job {job_id} rejected by {reviewer}: {reason}")
        return True

    def request_changes(
        self,
        job_id: str,
        reviewer: str,
        notes: str
    ) -> bool:
        """Request changes to a job (moves back to planning)."""
        if job_id not in self._pending_reviews:
            return False

        job = self._pending_reviews[job_id]
        job.status = ProductionStatus.PENDING
        job.review_notes = notes
        job.reviewer = reviewer

        logger.info(f"Job {job_id} changes requested by {reviewer}")
        return True

    def get_pending_reviews(self) -> List[ProductionJob]:
        """Get all jobs pending review."""
        return [j for j in self._pending_reviews.values() if j.status == ProductionStatus.AWAITING_REVIEW]


class ApprovalGate:
    """Stage 5: Approval workflow (mirrors approval_center pattern)."""

    def __init__(self, config: VideoEditorConfig):
        self.config = config
        self._pending_approvals: Dict[str, ProductionJob] = {}
        self._approvers: List[str] = []
        self._approval_callbacks: List[Callable[[ProductionJob], None]] = []
        self._deadline_hours = 24

    def set_approvers(self, approvers: List[str]) -> None:
        """Set available approvers."""
        self._approvers = approvers

    def set_deadline_hours(self, hours: int) -> None:
        """Set approval deadline in hours."""
        self._deadline_hours = hours

    def add_approval_callback(self, callback: Callable[[ProductionJob], None]) -> None:
        """Add callback for approval events."""
        self._approval_callbacks.append(callback)

    def submit_for_approval(self, job: ProductionJob) -> str:
        """Submit job for approval."""
        # Verify hash from review stage
        if job.approval_hash != job.content_hash:
            job.status = ProductionStatus.REJECTED
            job.rejection_reason = "Content hash mismatch between review and approval"
            return job.job_id

        job.status = ProductionStatus.AWAITING_APPROVAL
        self._pending_approvals[job.job_id] = job

        # Notify callbacks
        for callback in self._approval_callbacks:
            try:
                callback(job)
            except Exception as e:
                logger.error(f"Error in approval callback: {e}")

        logger.info(f"Job {job.job_id} submitted for approval")
        return job.job_id

    def approve(
        self,
        job_id: str,
        approver: str,
        notes: str = ""
    ) -> bool:
        """Approve a job for staging/publishing."""
        if job_id not in self._pending_approvals:
            return False

        job = self._pending_approvals[job_id]

        # Final hash verification
        if job.approval_hash != job.content_hash:
            job.status = ProductionStatus.REJECTED
            job.rejection_reason = "Content hash changed during approval process"
            logger.warning(f"Job {job_id} rejected at approval: content hash changed")
            return False

        job.approved = True
        job.review_notes = notes
        job.status = ProductionStatus.STAGING

        logger.info(f"Job {job_id} approved by {approver}")
        return True

    def reject(
        self,
        job_id: str,
        approver: str,
        reason: str
    ) -> bool:
        """Reject a job at approval stage."""
        if job_id not in self._pending_approvals:
            return False

        job = self._pending_approvals[job_id]
        job.status = ProductionStatus.REJECTED
        job.rejection_reason = reason

        logger.info(f"Job {job_id} rejected at approval by {approver}: {reason}")
        return True

    def get_pending_approvals(self) -> List[ProductionJob]:
        """Get all jobs pending approval."""
        return [j for j in self._pending_approvals.values() if j.status == ProductionStatus.AWAITING_APPROVAL]


class StagingPublishAdapter:
    """Stage 6: Staging-only publishing adapter (no live publishing)."""

    def __init__(self, config: VideoEditorConfig):
        self.config = config
        self._staging_dir = Path(config.storage.output_dir) / "staging"
        self._staging_dir.mkdir(parents=True, exist_ok=True)
        self._publish_callbacks: List[Callable[[ProductionJob], None]] = []

    def add_publish_callback(self, callback: Callable[[ProductionJob], None]) -> None:
        """Add callback for publish events."""
        self._publish_callbacks.append(callback)

    def stage_for_publish(
        self,
        job: ProductionJob,
        edit_result: EditResult,
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """Stage the final output for publishing (mock only)."""
        logger.info(f"Staging job {job.job_id} for publish")

        if job.status != ProductionStatus.STAGING:
            raise ValueError(f"Job not in staging status: {job.status}")

        if not job.approved:
            raise ValueError("Job not approved for staging")

        # Copy/move to staging area
        staging_path = self._staging_dir / f"{job.job_id}_{Path(job.source_video_path).stem}_final.mp4"

        # In production, this would copy the file
        # For now, record the staging path
        job.staged_output_path = str(staging_path)
        job.staging_metadata = {
            "staged_at": datetime.now().isoformat(),
            "edit_result_id": edit_result.edit_id if edit_result else None,
            "output_path": edit_result.output_path if edit_result else None,
            "metadata": metadata or {}
        }

        job.status = ProductionStatus.COMPLETED
        job.completed_at = datetime.now()

        # Notify callbacks
        for callback in self._publish_callbacks:
            try:
                callback(job)
            except Exception as e:
                logger.error(f"Error in publish callback: {e}")

        logger.info(f"Job {job.job_id} staged at {staging_path}")
        return str(staging_path)

    def get_staged_jobs(self) -> List[ProductionJob]:
        """Get all staged jobs."""
        # In production, this would scan the staging directory
        return []


class ProductionPipeline:
    """Main production pipeline orchestrating all stages."""

    def __init__(self, config: Optional[VideoEditorConfig] = None):
        self.config = config or VideoEditorConfig()

        # Core editing pipeline
        self.editing_pipeline = EditingPipeline(
            PipelineConfig(
                target_resolution=(1080, 1920),
                target_fps=30,
                preset=RenderPreset.INSTAGRAM_REEL,
                enable_gpu=self.config.performance.gpu_acceleration
            )
        )

        # Production stages
        self.planner = ProductionPlanner(self.config)
        self.timeline_builder = TimelineBuilder(self.config)
        self.qc_generator = QCReportGenerator(self.config)
        self.human_review = HumanReviewGate(self.config)
        self.approval_gate = ApprovalGate(self.config)
        self.staging_adapter = StagingPublishAdapter(self.config)

        # Job tracking
        self._jobs: Dict[str, ProductionJob] = {}

        # Notification service
        self._notification_service = None
        try:
            from backend.notifications.notification_service import NotificationService
            self._notification_service = NotificationService.get_instance()
        except ImportError:
            pass

    def create_job(
        self,
        account_id: str,
        source_video_path: str,
        style: EditStyle = EditStyle.INSTAGRAM_REEL,
        account_config: Optional[AccountEditConfig] = None
    ) -> ProductionJob:
        """Create a new production job."""
        job = ProductionJob(
            account_id=account_id,
            source_video_path=source_video_path,
            style=style
        )

        # Verify rights before proceeding
        job.rights_verified = self._verify_rights(job)
        job.rights_metadata = self._get_rights_metadata(job)

        if not job.rights_verified:
            logger.warning(f"Rights not verified for job {job.job_id}")

        self._jobs[job.job_id] = job
        logger.info(f"Created production job {job.job_id}")
        return job

    def _verify_rights(self, job: ProductionJob) -> bool:
        """Verify rights for the source video."""
        # In production, this would check against source_manager rights
        # For now, return True (mock)
        return True

    def _get_rights_metadata(self, job: ProductionJob) -> Dict[str, Any]:
        """Get rights metadata for the job."""
        return {
            "source_verified": True,
            "copyright_cleared": True,
            "edit_permission": True,
            "publish_permission": False,  # Staging only
            "checked_at": datetime.now().isoformat()
        }

    def run_full_pipeline(
        self,
        job: ProductionJob,
        account_config: Optional[AccountEditConfig] = None,
        reviewer: Optional[str] = None,
        approver: Optional[str] = None,
        auto_approve: bool = False
    ) -> ProductionJob:
        """Run the complete production pipeline."""
        job.started_at = datetime.now()
        job.status = ProductionStatus.PLANNING

        # Send notification: video editing started
        self._send_notification(
            "send_video_editing_started",
            content_id=job.job_id,
            account_id=job.account_id,
            video_path=job.source_video_path,
            style=job.style.value
        )

        try:
            # Stage 1: Analyze source video
            logger.info(f"Analyzing source video for job {job.job_id}")
            context = PipelineContext(
                source_path=job.source_video_path,
                config=self.editing_pipeline.config
            )
            # Run analysis stages
            self.editing_pipeline._run_analysis(context)
            job.video_analysis = context.analysis

            # Stage 1: Planning
            job.status = ProductionStatus.PLANNING
            job.editing_plan = self.planner.create_plan(job, job.video_analysis, account_config)

            # Stage 2: Timeline Building
            job.status = ProductionStatus.BUILDING_TIMELINE
            job.timeline = self.timeline_builder.build_timeline(job, job.editing_plan)

            # Stage 3: Execute editing pipeline
            logger.info(f"Executing editing pipeline for job {job.job_id}")
            edit_result = self.editing_pipeline.execute(job.editing_plan)
            job.edit_result = edit_result

            # Stage 3: QC Report
            job.status = ProductionStatus.QC_GENERATING
            job.output_validation = edit_result.validation
            job.qc_report = self.qc_generator.generate_report(job, edit_result, edit_result.validation)

            if not job.qc_report.passed:
                job.status = ProductionStatus.FAILED
                logger.error(f"QC failed for job {job.job_id}: {job.qc_report.errors}")
                return job

            # Stage 4: Human Review
            job.status = ProductionStatus.AWAITING_REVIEW
            self.human_review.submit_for_review(job, reviewer)

            if auto_approve:
                # Auto-approve for testing
                self.human_review.approve_review(job.job_id, reviewer or "auto", "Auto-approved")
                self.approval_gate.submit_for_approval(job)
                self.approval_gate.approve(job.job_id, approver or "auto", "Auto-approved")

                # Stage 6: Staging
                self.staging_adapter.stage_for_publish(job, edit_result)

                # Send notification: video rendering completed
                self._send_notification(
                    "send_video_rending_completed",
                    content_id=job.job_id,
                    account_id=job.account_id,
                    output_path=job.staged_output_path or edit_result.output_path,
                    file_size_mb=edit_result.validation.file_size_mb,
                    duration_seconds=edit_result.validation.duration,
                    quality_preset=job.editing_plan.render_config.preset
                )

                # Send notification: content reviewed
                self._send_notification(
                    "send_content_reviewed",
                    content_id=job.job_id,
                    account_id=job.account_id,
                    review_status="approved",
                    violations=None
                )
            else:
                # Wait for human review/approval (would be async in production)
                logger.info(f"Job {job.job_id} awaiting human review/approval")

            job.completed_at = datetime.now()
            return job

        except Exception as e:
            job.status = ProductionStatus.FAILED
            job.rejection_reason = str(e)
            logger.error(f"Pipeline failed for job {job.job_id}: {e}")
            return job

    def _send_notification(
        self,
        method_name: str,
        **kwargs
    ) -> None:
        """Send notification via NotificationService if available."""
        if self._notification_service and hasattr(self._notification_service, method_name):
            try:
                method = getattr(self._notification_service, method_name)
                method(**kwargs)
            except Exception as e:
                logger.warning(f"Failed to send notification {method_name}: {e}")

    def get_job(self, job_id: str) -> Optional[ProductionJob]:
        """Get job by ID."""
        return self._jobs.get(job_id)

    def get_jobs_by_status(self, status: ProductionStatus) -> List[ProductionJob]:
        """Get all jobs with a given status."""
        return [j for j in self._jobs.values() if j.status == status]

    def get_jobs_by_account(self, account_id: str) -> List[ProductionJob]:
        """Get all jobs for an account."""
        return [j for j in self._jobs.values() if j.account_id == account_id]


# Convenience function for direct use
def create_production_job(
    account_id: str,
    source_video_path: str,
    style: EditStyle = EditStyle.INSTAGRAM_REEL,
    config: Optional[VideoEditorConfig] = None
) -> ProductionJob:
    """Create a production job with default pipeline."""
    pipeline = ProductionPipeline(config)
    return pipeline.create_job(account_id, source_video_path, style)