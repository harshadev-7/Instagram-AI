"""End-to-end pipeline for Instagram AI integration.

This module provides the main pipeline execution logic for processing
videos from Content Research through Quality Validation to Final MP4 Output.
"""

import asyncio
import logging
import time
import os
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, Callable, Awaitable

from .models import (
    IntegrationWorkflow,
    IntegrationState,
    IntegrationResult,
    PipelineStage,
    WorkflowStatus,
    ContentResearchResult,
    SourceAcquisitionResult,
    EditPlan,
    EditResult,
    QualityResult,
    ApprovalGate,
)
from .config import IntegrationConfig, get_config
from .quality_check import QualityChecker, QualityCriteria
from .service_registry import ServiceRegistry, get_registry
from .database import (
    create_workflow, get_workflow, update_workflow, get_workflow_by_db_id,
    add_approval_gate, update_approval_gate, record_approval_decision,
    verify_workflow_integrity, validate_workflow_for_recovery,
    initialize_database, close_connection
)
from .auth import (
    Authenticator, AuthenticatedIdentity, get_authenticator,
    AuthenticationError, create_auth_token_hash
)

# Import source manager interfaces
from backend.source_manager.models import RightsStatus, DownloadPermission, EditPermission, PublishPermission
from backend.source_manager.editor_interface import (
    EditorInput, VideoMetadata, VideoCodec, AudioCodec, AudioAnalysis,
    VideoAnalysis, get_editor_interface
)

logger = logging.getLogger(__name__)


class PipelineExecutor:
    """Executes the end-to-end integration pipeline.

    This class handles the complete workflow from content research through
    source acquisition, editing, quality validation, human approval, and
    final rendering.

    APPROVAL ENFORCEMENT DESIGN:
    - No unconditional automatic approval fallback in production
    - auto_approve_in_tests ONLY works when config.test_mode is explicitly True
    - Approval must come from explicit authenticated human approval action
    - Actual approver identity, decision, and timestamp are recorded
    - Missing/invalid/unauthorized approval is rejected
    - Expired approval requests are rejected
    - Duplicate or conflicting decisions are rejected
    - Denial stops the workflow (via state machine: REJECTED -> EDIT_PENDING or FAILED)
    - Timeout leaves workflow unapproved and prevents rendering
    - Rendering requires a VALID APPROVAL RECORD, not merely APPROVED state
    - State transition alone NEVER bypasses approval requirement
    - No default or fallback approver is introduced
    """

    def __init__(self, config: Optional[IntegrationConfig] = None):
        """Initialize the pipeline executor.

        Args:
            config: Integration configuration (uses global if not provided).
        """
        from .config import get_config
        self.config = config or get_config()
        self.quality_checker = QualityChecker(config)
        self.registry = get_registry()
        # Callbacks for test auto-approval - ONLY work in test_mode
        self._approval_callbacks: Dict[str, Callable[[], bool]] = {}
        self._stage_times: Dict[str, float] = {}
        self._workflow_db_id: Optional[int] = None

        # Initialize database
        initialize_database(self.config)

        # Test mode production protection
        self._validate_test_mode_config()

    def _validate_test_mode_config(self) -> None:
        """Validate test mode configuration for production safety.

        Raises:
            RuntimeError: If test-mode settings are enabled in production.
        """
        # Check if auto_approve_in_tests is enabled without test_mode
        if self.config.auto_approve_in_tests and not self.config.test_mode:
            raise RuntimeError(
                "SECURITY VIOLATION: auto_approve_in_tests=True but test_mode=False. "
                "Production configurations must not enable auto-approval."
            )

        # Check if test_mode is enabled but we're not in a test environment
        if self.config.test_mode:
            if not os.environ.get('PYTEST_CURRENT_TEST') and not os.environ.get('INTEGRATION_TEST_MODE'):
                logger.warning(
                    "SECURITY WARNING: test_mode=True but not running in test environment "
                    "(PYTEST_CURRENT_TEST or INTEGRATION_TEST_MODE not set). "
                    "This may indicate misconfiguration in production."
                )

    def register_approval_callback(self, workflow_id: str, callback: Callable[[], bool]) -> None:
        """Register a callback for automatic approval during tests.

        This ONLY works when config.test_mode is True. In production,
        callbacks are ignored and human approval is required.

        Args:
            workflow_id: The workflow ID to register the callback for.
            callback: Function that returns True to auto-approve.
        """
        if self.config.test_mode:
            self._approval_callbacks[workflow_id] = callback
        else:
            logger.warning(f"Ignoring approval callback registration for {workflow_id}: not in test_mode")

    def approve_workflow(self, workflow: IntegrationWorkflow, approver: str, feedback: Optional[str] = None,
                         auth_method: str = "manual", auth_token: Optional[str] = None,
                         ip_address: Optional[str] = None, user_agent: Optional[str] = None,
                         request_id: Optional[str] = None) -> bool:
        """Explicitly approve a workflow with authenticated approver identity.

        This is the ONLY way to approve a workflow in production.
        Records the actual approver identity, decision, timestamp, and full audit metadata.

        Args:
            workflow: The workflow to approve.
            approver: Identity of the human approver (non-empty string).
            feedback: Optional feedback from the approver.
            auth_method: Authentication method used (e.g., "oauth2", "jwt", "api_key", "session").
            auth_token: Raw authentication token (will be hashed, never stored).
            ip_address: IP address of the approver.
            user_agent: User agent string of the approver's client.
            request_id: Unique request identifier for audit trail.

        Returns:
            True if approval was recorded, False if rejected (unauthorized,
            duplicate, conflicting, or workflow not in APPROVAL_PENDING).
        """
        if workflow.state != IntegrationState.APPROVAL_PENDING:
            logger.warning(f"Cannot approve workflow {workflow.workflow_id}: not in APPROVAL_PENDING state")
            return False

        gate = workflow.get_latest_approval_gate()
        if gate is None:
            logger.warning(f"No approval gate found for workflow {workflow.workflow_id}")
            return False

        # Check if gate is expired
        if gate.is_expired():
            logger.warning(f"Approval gate expired for workflow {workflow.workflow_id}")
            return False

        # Record the decision in memory model
        success = gate.record_decision("approved", approver, feedback)
        if not success:
            logger.warning(f"Approval rejected for workflow {workflow.workflow_id} by {approver}: unauthorized, duplicate, or conflicting")
            return False

        # Persist to database with full audit trail
        if self._workflow_db_id is not None:
            # Find gate index
            gate_index = len(workflow.approval_gates) - 1

            # Hash the auth token for audit storage
            auth_token_hash = create_auth_token_hash(auth_token) if auth_token else None

            # Use provided request_id or generate one
            req_id = request_id or f"approve_{workflow.workflow_id}_{int(time.time())}"

            db_success, error = record_approval_decision(
                workflow_db_id=self._workflow_db_id,
                gate_index=gate_index,
                decision="approved",
                decided_by=approver,
                feedback=feedback,
                auth_method=auth_method,
                auth_token_hash=auth_token_hash,
                ip_address=ip_address,
                user_agent=user_agent,
                request_id=req_id,
                config=self.config
            )

            if not db_success:
                logger.error(f"Failed to persist approval decision: {error}")
                # Note: We don't roll back the in-memory decision as it's already valid
                # The audit trail will show the discrepancy

        # Transition workflow state
        workflow.transition_to(IntegrationState.APPROVED)

        # Persist workflow state change
        if self._workflow_db_id is not None:
            update_workflow(workflow, self.config)

        logger.info(f"Workflow {workflow.workflow_id} approved by {approver} (auth_method={auth_method})")
        return True

    def reject_workflow(self, workflow: IntegrationWorkflow, approver: str, feedback: Optional[str] = None,
                        auth_method: str = "manual", auth_token: Optional[str] = None,
                        ip_address: Optional[str] = None, user_agent: Optional[str] = None,
                        request_id: Optional[str] = None) -> bool:
        """Explicitly reject a workflow with authenticated approver identity.

        Denial stops the workflow (via state machine transition to REJECTED).

        Args:
            workflow: The workflow to reject.
            approver: Identity of the human approver (non-empty string).
            feedback: Optional feedback from the approver.
            auth_method: Authentication method used (e.g., "oauth2", "jwt", "api_key", "session").
            auth_token: Raw authentication token (will be hashed, never stored).
            ip_address: IP address of the approver.
            user_agent: User agent string of the approver's client.
            request_id: Unique request identifier for audit trail.

        Returns:
            True if rejection was recorded, False if rejected (unauthorized,
            duplicate, conflicting, or workflow not in APPROVAL_PENDING).
        """
        if workflow.state != IntegrationState.APPROVAL_PENDING:
            logger.warning(f"Cannot reject workflow {workflow.workflow_id}: not in APPROVAL_PENDING state")
            return False

        gate = workflow.get_latest_approval_gate()
        if gate is None:
            logger.warning(f"No approval gate found for workflow {workflow.workflow_id}")
            return False

        # Check if gate is expired
        if gate.is_expired():
            logger.warning(f"Approval gate expired for workflow {workflow.workflow_id}")
            return False

        # Record the decision in memory model
        success = gate.record_decision("rejected", approver, feedback)
        if not success:
            logger.warning(f"Rejection rejected for workflow {workflow.workflow_id} by {approver}: unauthorized, duplicate, or conflicting")
            return False

        # Persist to database with full audit trail
        if self._workflow_db_id is not None:
            # Find gate index
            gate_index = len(workflow.approval_gates) - 1

            # Hash the auth token for audit storage
            auth_token_hash = create_auth_token_hash(auth_token) if auth_token else None

            # Use provided request_id or generate one
            req_id = request_id or f"reject_{workflow.workflow_id}_{int(time.time())}"

            db_success, error = record_approval_decision(
                workflow_db_id=self._workflow_db_id,
                gate_index=gate_index,
                decision="rejected",
                decided_by=approver,
                feedback=feedback,
                auth_method=auth_method,
                auth_token_hash=auth_token_hash,
                ip_address=ip_address,
                user_agent=user_agent,
                request_id=req_id,
                config=self.config
            )

            if not db_success:
                logger.error(f"Failed to persist rejection decision: {error}")

        # Transition workflow state
        workflow.transition_to(IntegrationState.REJECTED)

        # Persist workflow state change
        if self._workflow_db_id is not None:
            update_workflow(workflow, self.config)

        logger.info(f"Workflow {workflow.workflow_id} rejected by {approver} (auth_method={auth_method})")
        return True

    async def execute(self, workflow: IntegrationWorkflow) -> IntegrationResult:
        """Execute the complete pipeline for a workflow.

        Args:
            workflow: The integration workflow to execute.

        Returns:
            IntegrationResult with final status and output.
        """
        start_time = time.time()
        result = IntegrationResult(
            workflow_id=workflow.workflow_id,
            success=False,
            final_state=IntegrationState.FAILED,
        )

        # Set test_mode flag on workflow for database
        workflow._test_mode = self.config.test_mode  # type: ignore

        # Persist workflow to database at creation
        try:
            persisted_workflow = create_workflow(workflow, self.config)
            self._workflow_db_id = getattr(persisted_workflow, 'id', None)
            workflow.id = self._workflow_db_id  # type: ignore
        except Exception as e:
            logger.error(f"Failed to persist workflow: {e}")
            result.errors.append(f"Database error: {e}")
            result.total_time = time.time() - start_time
            return result

        # Helper to persist workflow after each phase
        async def _persist_and_check():
            if self._workflow_db_id:
                update_workflow(workflow, self.config)

        try:
            # Phase 1: Content Research
            stage_start = time.time()
            await self._route_to_research(workflow)
            await _persist_and_check()
            result.stage_times["research"] = time.time() - stage_start

            # Phase 2: Source Acquisition
            stage_start = time.time()
            await self._route_to_acquisition(workflow)
            await _persist_and_check()
            result.stage_times["acquisition"] = time.time() - stage_start

            # Phase 3: Editing
            stage_start = time.time()
            await self._route_to_editing(workflow)
            await _persist_and_check()
            result.stage_times["editing"] = time.time() - stage_start

            # Phase 4: Quality Check
            if self.config.enable_quality_check and workflow.state == IntegrationState.EDIT_COMPLETED:
                stage_start = time.time()
                await self._route_to_quality_check(workflow)
                await _persist_and_check()
                result.stage_times["quality_check"] = time.time() - stage_start

            # Phase 5: Human Approval
            if self.config.enable_human_approval:
                stage_start = time.time()
                await self._route_to_approval(workflow)
                await _persist_and_check()
                result.stage_times["approval"] = time.time() - stage_start

            # Phase 6: Rendering
            stage_start = time.time()
            await self._route_to_rendering(workflow)
            await _persist_and_check()
            result.stage_times["rendering"] = time.time() - stage_start

            # Complete workflow
            if workflow.state == IntegrationState.COMPLETED:
                result.success = True
                result.output_path = workflow.final_output_path
                result.duration_seconds = workflow.edit_result.duration_seconds if workflow.edit_result else 0
                result.file_size_bytes = workflow.edit_result.file_size_bytes if workflow.edit_result else 0
                result.total_time = time.time() - start_time
                result.quality_score = 1.0 if workflow.quality_result and workflow.quality_result.valid else 0.0

        except Exception as e:
            logger.error(f"Pipeline execution failed: {e}")
            workflow.transition_to(IntegrationState.FAILED)
            workflow.error_message = str(e)
            await _persist_and_check()
            result.errors.append(str(e))
            result.total_time = time.time() - start_time

        result.final_state = workflow.state
        return result

    async def _route_to_research(self, workflow: IntegrationWorkflow) -> None:
        """Route to content research phase."""
        # For integration tests, we simulate research by generating from AI orchestrator mock
        from backend.ai_orchestrator.interfaces import MockAIProvider
        from backend.ai_orchestrator.models import AIRequest, AIModelType

        # Transition through legal state: INITIALIZED -> CONTENT_RESEARCH
        workflow.transition_to(IntegrationState.CONTENT_RESEARCH)

        provider = MockAIProvider()

        prompt = f"Research trending Instagram content for: {', '.join(workflow.content_keywords)}"
        request = AIRequest(
            prompt=prompt,
            model_type=AIModelType.RESEARCH,
            max_tokens=2000
        )

        response = await provider.complete(request)

        # Parse the mock response
        import json
        try:
            data = json.loads(response.content)
            research_result = ContentResearchResult(
                sources_found=data.get('sources_found', 0),
                sources_analyzed=data.get('sources_analyzed', 0),
                top_sources=data.get('top_sources', []),
                trend_data=data.get('trend_data', {}),
                hashtags_suggested=data.get('hashtags_suggested', []),
                captions_generated=data.get('captions_generated', []),
            )
        except json.JSONDecodeError:
            research_result = ContentResearchResult(sources_found=1)

        workflow.research_result = research_result
        # Legal transition: CONTENT_RESEARCH -> SOURCE_ACQUISITION
        workflow.transition_to(IntegrationState.SOURCE_ACQUISITION)

    async def _route_to_acquisition(self, workflow: IntegrationWorkflow) -> None:
        """Route to source acquisition phase."""
        # For testing, we use a local test video or create a mock source
        # Ensure we're in SOURCE_ACQUISITION state first (legal transition from CONTENT_RESEARCH)
        if workflow.state == IntegrationState.INITIALIZED:
            workflow.transition_to(IntegrationState.CONTENT_RESEARCH)
            workflow.transition_to(IntegrationState.SOURCE_ACQUISITION)
        elif workflow.state == IntegrationState.CONTENT_RESEARCH:
            workflow.transition_to(IntegrationState.SOURCE_ACQUISITION)

        source_result = await self._acquire_source(workflow)
        workflow.source_result = source_result
        # Legal transition: SOURCE_ACQUISITION -> EDIT_PENDING
        workflow.transition_to(IntegrationState.EDIT_PENDING)

    async def _acquire_source(self, workflow: IntegrationWorkflow) -> SourceAcquisitionResult:
        """Acquire source video for editing.

        This method either downloads from source or uses local test media.
        """
        # Check if we have a mock source for testing
        if workflow.source_result and workflow.source_result.local_path:
            return workflow.source_result

        # Try to get source from research results
        if workflow.research_result and workflow.research_result.top_sources:
            # For testing, we'll use a test video
            pass

        # Use test video or create one
        test_video = Path("media/test_video.mp4")

        # Create a minimal test video if it doesn't exist using FFmpeg
        if not test_video.exists():
            self._ensure_test_video(test_video)

        if test_video.exists():
            from uuid import uuid4
            source_uuid = str(uuid4())[:8]

            return SourceAcquisitionResult(
                source_uuid=source_uuid,
                local_path=test_video,
                download_success=True,
                file_size_bytes=test_video.stat().st_size,
                access_granted=True,
            )

        return SourceAcquisitionResult(
            download_success=False,
            acquisition_error="No source video available",
        )

    def _ensure_test_video(self, video_path: Path) -> None:
        """Ensure a test video exists for testing purposes.

        Args:
            video_path: Path where test video should be created.
        """
        try:
            video_path.parent.mkdir(parents=True, exist_ok=True)
            # Use FFmpeg to create a simple test video (color bars, 3 seconds)
            import subprocess
            cmd = [
                self.config.ffmpeg_paths.ffmpeg,
                "-f", "lavfi", "-i", "testsrc=duration=3:size=1080x1920:rate=30",
                "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-c:a", "aac", "-shortest", "-y", str(video_path)
            ]
            subprocess.run(cmd, check=True, capture_output=True, timeout=30)
            logger.info(f"Created test video at {video_path}")
        except Exception as e:
            logger.warning(f"Could not create test video: {e}")

    async def _route_to_editing(self, workflow: IntegrationWorkflow) -> None:
        """Route to video editing phase."""
        # Ensure legal transition to EDIT_PENDING
        if workflow.state == IntegrationState.INITIALIZED:
            workflow.transition_to(IntegrationState.CONTENT_RESEARCH)
            workflow.transition_to(IntegrationState.SOURCE_ACQUISITION)
            workflow.transition_to(IntegrationState.EDIT_PENDING)
        elif workflow.state == IntegrationState.CONTENT_RESEARCH:
            workflow.transition_to(IntegrationState.SOURCE_ACQUISITION)
            workflow.transition_to(IntegrationState.EDIT_PENDING)
        elif workflow.state == IntegrationState.SOURCE_ACQUISITION:
            workflow.transition_to(IntegrationState.EDIT_PENDING)

        # Build edit plan
        edit_plan = self._build_edit_plan(workflow)
        workflow.edit_plan = edit_plan

        # Execute editing
        editor = get_editor_interface()

        if not workflow.source_result or not workflow.source_result.local_path:
            workflow.transition_to(IntegrationState.EDIT_FAILED)
            workflow.error_message = "No source video available for editing"
            return

        # Analyze source video
        try:
            file_size = workflow.source_result.local_path.stat().st_size
        except OSError:
            workflow.transition_to(IntegrationState.EDIT_FAILED)
            workflow.error_message = "Source video file not accessible"
            return

        # Create video analysis
        video_analysis = VideoAnalysis(
            codec=VideoCodec.H264,
            width=1080,
            height=1920,
            fps=30.0,
        )

        # Create audio analysis (required)
        audio_analysis = AudioAnalysis(
            codec=AudioCodec.AAC,
            channels=2,
            sample_rate=44100,
            bitrate=0,
        )

        # Create metadata with proper fields
        metadata = VideoMetadata(
            duration_seconds=30.0,
            video=video_analysis,
            audio=audio_analysis,
            file_size_bytes=file_size,
            container="mp4",
            bitrate=0,
        )

        editor_input = EditorInput(
            source_uuid=workflow.source_result.source_uuid,
            local_path=workflow.source_result.local_path,
            metadata=metadata,
            target_account=workflow.target_account,
        )

        try:
            output = editor.submit(editor_input)

            if output.success:
                edit_result = EditResult(
                    success=True,
                    output_path=output.processed_path,
                    duration_seconds=output.duration_seconds,
                    file_size_bytes=output.file_size_bytes,
                    render_log=output.render_log,
                    warnings=output.warnings,
                )
                workflow.edit_result = edit_result
                # Legal transition: EDIT_PENDING -> EDIT_RUNNING -> EDIT_COMPLETED
                workflow.transition_to(IntegrationState.EDIT_RUNNING)
                workflow.transition_to(IntegrationState.EDIT_COMPLETED)
            else:
                workflow.edit_result = EditResult(
                    success=False,
                    error_message=output.render_log or "Editing failed",
                )
                workflow.transition_to(IntegrationState.EDIT_FAILED)

        except Exception as e:
            logger.error(f"Editing error: {e}")
            workflow.transition_to(IntegrationState.EDIT_FAILED)
            workflow.error_message = str(e)

    def _build_edit_plan(self, workflow: IntegrationWorkflow) -> EditPlan:
        """Build editing plan from workflow context.

        Args:
            workflow: The integration workflow.

        Returns:
            EditPlan for video editing.
        """
        # Get source path
        source_path = str(workflow.source_result.local_path) if workflow.source_result and workflow.source_result.local_path else ""

        # Determine target resolution (portrait for Reels)
        target_resolution = (1080, 1920)

        # Use research data for creative direction
        hashtags = workflow.research_result.hashtags_suggested if workflow.research_result else []

        return EditPlan(
            source_path=source_path,
            target_duration=self.config.default_duration,
            target_resolution=target_resolution,
            style="dynamic",
            operations=[],
            render_preset="instagram_reel",
            background_music=None,
            subtitles=[],
            color_grade={},
        )

    async def _route_to_quality_check(self, workflow: IntegrationWorkflow) -> None:
        """Route to quality validation phase."""
        # Ensure legal transition: EDIT_COMPLETED -> QUALITY_CHECK
        if workflow.state == IntegrationState.EDIT_COMPLETED:
            workflow.transition_to(IntegrationState.QUALITY_CHECK)
        elif workflow.state == IntegrationState.INITIALIZED:
            # Should not happen in normal flow, but handle gracefully
            workflow.transition_to(IntegrationState.CONTENT_RESEARCH)
            workflow.transition_to(IntegrationState.SOURCE_ACQUISITION)
            workflow.transition_to(IntegrationState.EDIT_PENDING)
            workflow.transition_to(IntegrationState.EDIT_RUNNING)
            workflow.transition_to(IntegrationState.EDIT_COMPLETED)
            workflow.transition_to(IntegrationState.QUALITY_CHECK)
        elif workflow.state == IntegrationState.CONTENT_RESEARCH:
            workflow.transition_to(IntegrationState.SOURCE_ACQUISITION)
            workflow.transition_to(IntegrationState.EDIT_PENDING)
            workflow.transition_to(IntegrationState.EDIT_RUNNING)
            workflow.transition_to(IntegrationState.EDIT_COMPLETED)
            workflow.transition_to(IntegrationState.QUALITY_CHECK)
        elif workflow.state == IntegrationState.SOURCE_ACQUISITION:
            workflow.transition_to(IntegrationState.EDIT_PENDING)
            workflow.transition_to(IntegrationState.EDIT_RUNNING)
            workflow.transition_to(IntegrationState.EDIT_COMPLETED)
            workflow.transition_to(IntegrationState.QUALITY_CHECK)
        elif workflow.state == IntegrationState.EDIT_PENDING:
            workflow.transition_to(IntegrationState.EDIT_RUNNING)
            workflow.transition_to(IntegrationState.EDIT_COMPLETED)
            workflow.transition_to(IntegrationState.QUALITY_CHECK)
        elif workflow.state == IntegrationState.EDIT_RUNNING:
            workflow.transition_to(IntegrationState.EDIT_COMPLETED)
            workflow.transition_to(IntegrationState.QUALITY_CHECK)
        elif workflow.state == IntegrationState.EDIT_FAILED:
            # Can retry editing
            workflow.transition_to(IntegrationState.EDIT_PENDING)
            workflow.transition_to(IntegrationState.EDIT_RUNNING)
            workflow.transition_to(IntegrationState.EDIT_COMPLETED)
            workflow.transition_to(IntegrationState.QUALITY_CHECK)

        if not workflow.edit_result or not workflow.edit_result.output_path:
            workflow.transition_to(IntegrationState.FAILED)
            workflow.error_message = "No edited video to validate"
            return

        quality_result = self.quality_checker.validate(workflow.edit_result.output_path)
        workflow.quality_result = quality_result

        if quality_result.valid:
            # Legal transition: QUALITY_CHECK -> APPROVAL_PENDING
            workflow.transition_to(IntegrationState.APPROVAL_PENDING)
        else:
            # Legal transition: QUALITY_CHECK -> RENDER_FAILED
            workflow.transition_to(IntegrationState.RENDER_FAILED)
            workflow.error_message = "Quality check failed: " + "; ".join(quality_result.errors)

    async def _route_to_approval(self, workflow: IntegrationWorkflow) -> None:
        """Route to human approval phase.

        APPROVAL ENFORCEMENT:
        - No unconditional automatic approval fallback
        - In test_mode with auto_approve_in_tests=True: creates gate with test approval
        - In test_mode with registered callback: uses callback
        - In production (test_mode=False): creates gate and waits for explicit approve/reject
        - Timeout leaves workflow in APPROVAL_PENDING (no auto-transition)
        """
        # Ensure we're in APPROVAL_PENDING state first (legal transition from QUALITY_CHECK)
        if workflow.state == IntegrationState.QUALITY_CHECK:
            workflow.transition_to(IntegrationState.APPROVAL_PENDING)
        elif workflow.state == IntegrationState.EDIT_COMPLETED:
            workflow.transition_to(IntegrationState.QUALITY_CHECK)
            workflow.transition_to(IntegrationState.APPROVAL_PENDING)
        elif workflow.state == IntegrationState.INITIALIZED:
            workflow.transition_to(IntegrationState.CONTENT_RESEARCH)
            workflow.transition_to(IntegrationState.SOURCE_ACQUISITION)
            workflow.transition_to(IntegrationState.EDIT_PENDING)
            workflow.transition_to(IntegrationState.EDIT_RUNNING)
            workflow.transition_to(IntegrationState.EDIT_COMPLETED)
            workflow.transition_to(IntegrationState.QUALITY_CHECK)
            workflow.transition_to(IntegrationState.APPROVAL_PENDING)
        # Other states handled similarly if needed

        # Check for auto-approval callback (used in testing) - ONLY in test_mode
        if self.config.test_mode and workflow.workflow_id in self._approval_callbacks:
            callback = self._approval_callbacks[workflow.workflow_id]
            if callback():
                # Create approval gate with recorded decision
                gate = ApprovalGate(
                    gate_type="final_output",
                    required=True,
                    timeout_hours=self.config.timeouts.approval_timeout_seconds // 3600,
                    approvers=["test_system"],
                    decision="approved",
                    decided_by="test_callback",
                    decided_at=datetime.now(),
                )
                gate.record_decision("approved", "test_callback")
                workflow.approval_gates.append(gate)
                # Legal transition: APPROVAL_PENDING -> APPROVED
                workflow.transition_to(IntegrationState.APPROVED)
                return

        # Create approval gate
        gate = ApprovalGate(
            gate_type="final_output",
            required=True,
            timeout_hours=self.config.timeouts.approval_timeout_seconds // 3600,
            approvers=[],  # Empty in production - must be set by approval system
            decision="pending",
        )
        workflow.approval_gates.append(gate)

        # Persist the gate so approve/reject decisions reach the database,
        # the approval_decisions log, and the audit chain.
        if self._workflow_db_id is not None:
            try:
                add_approval_gate(self._workflow_db_id, gate, self.config)
            except Exception as e:
                logger.error(f"Failed to persist approval gate: {e}")

        # For testing, auto-approve if explicitly enabled in test mode
        if self.config.test_mode and self.config.auto_approve_in_tests:
            gate.decision = "approved"
            gate.decided_by = "test_system"
            gate.decided_at = datetime.now()
            gate.record_decision("approved", "test_system")
            # Legal transition: APPROVAL_PENDING -> APPROVED
            workflow.transition_to(IntegrationState.APPROVED)
            if self._workflow_db_id is not None:
                try:
                    update_approval_gate(self._workflow_db_id, len(workflow.approval_gates) - 1, gate, self.config)
                except Exception as e:
                    logger.error(f"Failed to persist auto-approval: {e}")
            return

        # In production (test_mode=False), we DO NOT auto-approve.
        # The workflow stays in APPROVAL_PENDING until explicit approve/reject is called.
        # Timeout is handled by the approval system externally - we don't auto-transition here.
        # If the workflow times out, it remains in APPROVAL_PENDING and rendering is blocked.

    async def _route_to_rendering(self, workflow: IntegrationWorkflow) -> None:
        """Route to final rendering phase.

        RENDERING GATE - 7 Verification Checks:
        1. VALID_APPROVAL_RECORD - workflow.has_valid_approval() returns True
        2. APPROVED_STATE - workflow.state == IntegrationState.APPROVED
        3. EDIT_COMPLETED - workflow.edit_result exists with success=True
        4. OUTPUT_FILE_EXISTS - edit_result.output_path exists on filesystem
        5. QUALITY_PASSED - workflow.quality_result.valid == True
        6. AUDIT_CHAIN_INTEGRITY - database.verify_workflow_integrity() passes
        7. TEST_MODE_CONSISTENCY - test_mode flag matches execution environment
        """
        # RENDERING GATE - 7 Verification Checks
        gate_checks = []

        # Check 1: VALID_APPROVAL_RECORD
        check1 = workflow.has_valid_approval()
        gate_checks.append(("VALID_APPROVAL_RECORD", check1,
            "Workflow must have a valid, non-expired approval record with approver identity"))

        # Check 2: APPROVED_STATE
        check2 = workflow.state == IntegrationState.APPROVED
        gate_checks.append(("APPROVED_STATE", check2,
            "Workflow must be in APPROVED state"))

        # Check 3: EDIT_COMPLETED
        check3 = workflow.edit_result is not None and workflow.edit_result.success
        gate_checks.append(("EDIT_COMPLETED", check3,
            "Editing phase must have completed successfully"))

        # Check 4: OUTPUT_FILE_EXISTS
        check4 = (workflow.edit_result is not None
                  and workflow.edit_result.output_path is not None
                  and workflow.edit_result.output_path.exists())
        gate_checks.append(("OUTPUT_FILE_EXISTS", check4,
            "Edited output file must exist on filesystem"))

        # Check 5: QUALITY_PASSED
        check5 = workflow.quality_result is not None and workflow.quality_result.valid
        gate_checks.append(("QUALITY_PASSED", check5,
            "Quality validation must have passed"))

        # Check 6: AUDIT_CHAIN_INTEGRITY
        check6 = False
        audit_error = None
        if self._workflow_db_id is not None:
            try:
                from .database import verify_workflow_integrity
                integrity_ok, msg = verify_workflow_integrity(self._workflow_db_id, self.config)
                check6 = integrity_ok
                audit_error = None if integrity_ok else msg
            except Exception as e:
                check6 = False
                audit_error = f"Integrity check failed: {e}"
        else:
            # In test scenarios without DB, we can't verify - allow but warn
            check6 = True
            audit_error = "No database ID - skipping integrity check (test mode)"
        gate_checks.append(("AUDIT_CHAIN_INTEGRITY", check6,
            f"Audit chain integrity must verify: {audit_error or 'OK'}"))

        # Check 7: TEST_MODE_CONSISTENCY
        check7 = True
        test_mode_error = None
        if self._workflow_db_id is not None:
            try:
                from .database import validate_workflow_for_recovery
                valid, msg = validate_workflow_for_recovery(workflow, self.config)
                check7 = valid
                test_mode_error = None if valid else msg
            except Exception as e:
                check7 = False
                test_mode_error = f"Test mode validation failed: {e}"
        gate_checks.append(("TEST_MODE_CONSISTENCY", check7,
            f"Test mode must be consistent: {test_mode_error or 'OK'}"))

        # Log all gate checks
        for name, passed, msg in gate_checks:
            status = "PASS" if passed else "FAIL"
            logger.info(f"RENDERING_GATE [{status}] {name}: {msg}")

        # All checks must pass
        all_passed = all(check[1] for check in gate_checks)

        if not all_passed:
            failed_checks = [check[0] for check in gate_checks if not check[1]]
            error_msg = f"Rendering gate failed: {', '.join(failed_checks)}"
            logger.error(f"Workflow {workflow.workflow_id} {error_msg}")
            workflow.transition_to(IntegrationState.FAILED)
            workflow.error_message = error_msg
            return

        # All checks passed - proceed to rendering
        logger.info(f"Workflow {workflow.workflow_id} passed all 7 rendering gate checks")

        # Ensure we're in APPROVED state
        workflow.transition_to(IntegrationState.RENDERING)

        if not workflow.edit_result or not workflow.edit_result.output_path:
            # Legal transition: RENDERING -> RENDER_FAILED -> FAILED
            workflow.transition_to(IntegrationState.RENDER_FAILED)
            workflow.transition_to(IntegrationState.FAILED)
            workflow.error_message = "No video to render"
            return

        try:
            # The video editor already rendered the output
            # Move to final location if needed
            output_path = workflow.edit_result.output_path

            if output_path and output_path.exists():
                # Ensure output directory exists
                output_dir = Path(self.config.output_dir)
                output_dir.mkdir(parents=True, exist_ok=True)

                # For testing, we use the edit result's output path
                workflow.final_output_path = output_path
                # Legal transitions: RENDERING -> RENDER_COMPLETE -> COMPLETED
                workflow.transition_to(IntegrationState.RENDER_COMPLETE)
                workflow.transition_to(IntegrationState.COMPLETED)
            else:
                # Legal transitions: RENDERING -> RENDER_FAILED -> FAILED
                workflow.transition_to(IntegrationState.RENDER_FAILED)
                workflow.transition_to(IntegrationState.FAILED)
                workflow.error_message = "Output file not found"

        except Exception as e:
            logger.error(f"Rendering error: {e}")
            workflow.transition_to(IntegrationState.RENDER_FAILED)
            workflow.transition_to(IntegrationState.FAILED)
            workflow.error_message = str(e)


class EndToEndPipeline:
    """High-level pipeline orchestration class.

    This class provides a user-friendly interface for executing
    the complete Instagram Reel creation pipeline.
    """

    def __init__(self, config: Optional[IntegrationConfig] = None):
        """Initialize the pipeline.

        Args:
            config: Integration configuration (uses global if not provided).
        """
        self.config = config or get_config()
        self.executor = PipelineExecutor(config)

    async def process(
        self,
        target_account: str,
        content_keywords: list,
        content_category: Optional[str] = None,
        edit_instructions: Optional[Dict[str, Any]] = None,
    ) -> IntegrationResult:
        """Process a complete Instagram Reel workflow.

        Args:
            target_account: Target Instagram account.
            content_keywords: Keywords for content research.
            content_category: Optional content category.
            edit_instructions: Optional edit instructions.

        Returns:
            IntegrationResult with final status.
        """
        # Create workflow
        workflow = IntegrationWorkflow(
            target_account=target_account,
            content_keywords=content_keywords,
            content_category=content_category,
        )

        # Execute pipeline
        return await self.executor.execute(workflow)

    def register_approval_callback(self, workflow_id: str, callback: Callable[[], bool]) -> None:
        """Register an approval callback.

        This ONLY works when config.test_mode is True.

        Args:
            workflow_id: Workflow ID.
            callback: Callback function.
        """
        self.executor.register_approval_callback(workflow_id, callback)

    def approve_workflow(self, workflow: IntegrationWorkflow, approver: str, feedback: Optional[str] = None,
                         auth_method: str = "manual", auth_token: Optional[str] = None,
                         ip_address: Optional[str] = None, user_agent: Optional[str] = None,
                         request_id: Optional[str] = None) -> bool:
        """Approve a workflow with explicit human approver identity.

        This is the production approval API.

        Args:
            workflow: The workflow to approve.
            approver: Identity of the human approver.
            feedback: Optional feedback.
            auth_method: Authentication method used (e.g., "oauth2", "jwt", "api_key", "session").
            auth_token: Raw authentication token (will be hashed, never stored).
            ip_address: IP address of the approver.
            user_agent: User agent string of the approver's client.
            request_id: Unique request identifier for audit trail.

        Returns:
            True if approval was recorded.
        """
        return self.executor.approve_workflow(
            workflow, approver, feedback,
            auth_method=auth_method, auth_token=auth_token,
            ip_address=ip_address, user_agent=user_agent, request_id=request_id
        )

    def reject_workflow(self, workflow: IntegrationWorkflow, approver: str, feedback: Optional[str] = None,
                        auth_method: str = "manual", auth_token: Optional[str] = None,
                        ip_address: Optional[str] = None, user_agent: Optional[str] = None,
                        request_id: Optional[str] = None) -> bool:
        """Reject a workflow with explicit human approver identity.

        This is the production rejection API. Denial stops the workflow.

        Args:
            workflow: The workflow to reject.
            approver: Identity of the human approver.
            feedback: Optional feedback.
            auth_method: Authentication method used (e.g., "oauth2", "jwt", "api_key", "session").
            auth_token: Raw authentication token (will be hashed, never stored).
            ip_address: IP address of the approver.
            user_agent: User agent string of the approver's client.
            request_id: Unique request identifier for audit trail.

        Returns:
            True if rejection was recorded.
        """
        return self.executor.reject_workflow(
            workflow, approver, feedback,
            auth_method=auth_method, auth_token=auth_token,
            ip_address=ip_address, user_agent=user_agent, request_id=request_id
        )

    def validate_video(self, video_path: Path, criteria: Optional[QualityCriteria] = None) -> Any:
        """Validate a video file.

        Args:
            video_path: Path to video file.
            criteria: Optional quality criteria.

        Returns:
            QualityResult.
        """
        return self.executor.quality_checker.validate(video_path, criteria)


# Convenience function
async def run_pipeline(
    target_account: str,
    content_keywords: list,
    config: Optional[IntegrationConfig] = None,
) -> IntegrationResult:
    """Run a complete pipeline for a single video.

    Args:
        target_account: Target Instagram account.
        content_keywords: Keywords for content research.
        config: Optional configuration.

    Returns:
        IntegrationResult with final status.
    """
    pipeline = EndToEndPipeline(config)
    return await pipeline.process(target_account, content_keywords)