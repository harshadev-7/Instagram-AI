"""Data models for the integration package.

This module defines the core data structures for end-to-end workflow
coordination in the Instagram AI pipeline.
"""

from enum import Enum
from datetime import datetime
from typing import Optional, Dict, Any, List, Callable
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
import uuid


class IntegrationState(str, Enum):
    """States of an integration workflow."""
    INITIALIZED = "initialized"
    CONTENT_RESEARCH = "content_research"
    SOURCE_ACQUISITION = "source_acquisition"
    EDIT_PENDING = "edit_pending"
    EDIT_RUNNING = "edit_running"
    EDIT_COMPLETED = "edit_completed"
    EDIT_FAILED = "edit_failed"
    QUALITY_CHECK = "quality_check"
    APPROVAL_PENDING = "approval_pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    RENDERING = "rendering"
    RENDER_COMPLETE = "render_complete"
    RENDER_FAILED = "render_failed"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowStatus(str, Enum):
    """Overall workflow status."""
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PipelineStage(str, Enum):
    """Pipeline stages for end-to-end processing."""
    ANALYZE = "analyze"
    DETECT_SCENES = "detect_scenes"
    SELECT_CLIPS = "select_clips"
    TRANSFORM = "transform"
    APPLY_EFFECTS = "apply_effects"
    COLOR_GRADE = "color_grade"
    ADD_SUBTITLES = "add_subtitles"
    PROCESS_AUDIO = "process_audio"
    RENDER = "render"
    VALIDATE = "validate"


class ContentResearchResult(BaseModel):
    """Result from content research phase."""
    sources_found: int = 0
    sources_analyzed: int = 0
    top_sources: List[Dict[str, Any]] = Field(default_factory=list)
    trend_data: Dict[str, Any] = Field(default_factory=dict)
    hashtags_suggested: List[str] = Field(default_factory=list)
    captions_generated: List[str] = Field(default_factory=list)


class SourceAcquisitionResult(BaseModel):
    """Result from source acquisition phase."""
    source_id: Optional[int] = None
    source_uuid: str = ""
    local_path: Optional[Path] = None
    download_success: bool = False
    file_size_bytes: int = 0
    acquisition_error: Optional[str] = None
    access_granted: bool = False


class EditPlan(BaseModel):
    """Editing plan generated from research."""
    source_path: str
    target_duration: float = 30.0
    target_resolution: tuple = (1080, 1920)
    style: str = "default"
    operations: List[Dict[str, Any]] = Field(default_factory=list)
    render_preset: str = "instagram_reel"
    background_music: Optional[str] = None
    subtitles: List[Dict[str, Any]] = Field(default_factory=list)
    color_grade: Dict[str, Any] = Field(default_factory=dict)


class EditResult(BaseModel):
    """Result from editing phase."""
    success: bool
    output_path: Optional[Path] = None
    duration_seconds: float = 0.0
    file_size_bytes: int = 0
    render_log: str = ""
    warnings: List[str] = Field(default_factory=list)
    operations_applied: List[str] = Field(default_factory=list)


class QualityResult(BaseModel):
    """Result from quality validation."""
    valid: bool = True
    output_path: Optional[Path] = None
    is_playable: bool = True
    has_audio: bool = True
    correct_aspect_ratio: bool = True
    correct_duration: bool = True
    correct_resolution: bool = True
    file_size_bytes: int = 0
    actual_duration: float = 0.0
    actual_resolution: tuple = (0, 0)
    actual_fps: float = 0.0
    actual_codec: str = ""
    actual_audio_codec: str = ""
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    issues: List[str] = Field(default_factory=list)
    validation_time: float = 0.0


class ApprovalGate(BaseModel):
    """Human approval gate configuration.

    This model enforces strict approval requirements:
    - Must have a valid approver identity (non-empty string)
    - Decision must be explicit: "approved" or "rejected"
    - Timestamp of decision is recorded
    - Expiry is enforced based on timeout_hours
    - Duplicate decisions for the same gate are rejected
    - Conflicting decisions (approve then reject) are rejected
    """
    gate_type: str
    required: bool = True
    timeout_hours: int = 24
    approvers: List[str] = Field(default_factory=list)
    decision: str = "pending"
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None
    feedback: Optional[str] = None

    # Track decision history for duplicate/conflict detection
    decision_history: List[Dict[str, Any]] = Field(default_factory=list)

    model_config = ConfigDict(arbitrary_types_allowed=True)

    def is_expired(self) -> bool:
        """Check if the approval gate has expired."""
        if self.decided_at is None:
            # Not yet decided - check if still within timeout from creation
            # Note: creation time would need to be tracked; for now, we rely on workflow-level timeout
            return False
        elapsed = datetime.now() - self.decided_at
        return elapsed.total_seconds() > (self.timeout_hours * 3600)

    def is_valid_approval(self) -> bool:
        """Check if this gate represents a valid, non-expired approval."""
        if self.decision != "approved":
            return False
        if not self.decided_by or not self.decided_by.strip():
            return False
        if self.is_expired():
            return False
        return True

    def is_valid_rejection(self) -> bool:
        """Check if this gate represents a valid rejection."""
        if self.decision != "rejected":
            return False
        if not self.decided_by or not self.decided_by.strip():
            return False
        return True

    def record_decision(self, decision: str, decided_by: str, feedback: Optional[str] = None) -> bool:
        """Record a decision for this approval gate.

        Returns:
            True if decision was recorded, False if rejected (duplicate/conflict/invalid).
        """
        # Validate decision value
        if decision not in ("approved", "rejected"):
            return False

        # Validate approver identity
        if not decided_by or not decided_by.strip():
            return False

        # Check if approver is authorized
        if self.approvers and decided_by not in self.approvers:
            return False

        # Check for duplicate decision (same decision by same approver)
        for entry in self.decision_history:
            if entry.get("decided_by") == decided_by and entry.get("decision") == decision:
                return False  # Duplicate decision

        # Check for conflicting decision (different decision by same approver)
        for entry in self.decision_history:
            if entry.get("decided_by") == decided_by and entry.get("decision") != decision:
                return False  # Conflicting decision

        # Check for any existing final decision (once decided, cannot change)
        if self.decision in ("approved", "rejected"):
            return False

        # Record the decision
        now = datetime.now()
        self.decision = decision
        self.decided_by = decided_by
        self.decided_at = now
        self.feedback = feedback

        self.decision_history.append({
            "decision": decision,
            "decided_by": decided_by,
            "decided_at": now.isoformat(),
            "feedback": feedback,
        })

        return True


class IntegrationWorkflow(BaseModel):
    """Main workflow model for end-to-end processing."""

    workflow_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    state: IntegrationState = IntegrationState.INITIALIZED
    status: WorkflowStatus = WorkflowStatus.PENDING
    target_account: str = ""
    content_keywords: List[str] = Field(default_factory=list)
    content_category: Optional[str] = None

    # Phase results
    research_result: Optional[ContentResearchResult] = None
    source_result: Optional[SourceAcquisitionResult] = None
    edit_plan: Optional[EditPlan] = None
    edit_result: Optional[EditResult] = None
    quality_result: Optional[QualityResult] = None
    approval_gates: List[ApprovalGate] = Field(default_factory=list)

    # Output
    final_output_path: Optional[Path] = None

    # Metadata
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None

    @field_validator('target_account')
    @classmethod
    def validate_account(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("target_account cannot be empty")
        return v.lstrip('@').lower()

    @model_validator(mode='after')
    def update_timestamp(self) -> 'IntegrationWorkflow':
        self.updated_at = datetime.now()
        return self

    def is_completed(self) -> bool:
        """Check if workflow is in a completed state."""
        return self.state in (IntegrationState.COMPLETED, IntegrationState.FAILED,
                             IntegrationState.REJECTED, IntegrationState.CANCELLED)

    def can_transition_to(self, new_state: IntegrationState) -> bool:
        """Check if transition to new_state is legal."""
        transition_map = {
            IntegrationState.INITIALIZED: [IntegrationState.CONTENT_RESEARCH,
                                            IntegrationState.FAILED,
                                            IntegrationState.CANCELLED],
            IntegrationState.CONTENT_RESEARCH: [IntegrationState.SOURCE_ACQUISITION,
                                                 IntegrationState.FAILED],
            IntegrationState.SOURCE_ACQUISITION: [IntegrationState.EDIT_PENDING,
                                                   IntegrationState.FAILED],
            IntegrationState.EDIT_PENDING: [IntegrationState.EDIT_RUNNING,
                                               IntegrationState.FAILED],
            IntegrationState.EDIT_RUNNING: [IntegrationState.EDIT_COMPLETED,
                                            IntegrationState.EDIT_FAILED],
            IntegrationState.EDIT_COMPLETED: [IntegrationState.QUALITY_CHECK,
                                              IntegrationState.FAILED],
            IntegrationState.EDIT_FAILED: [IntegrationState.EDIT_PENDING,
                                            IntegrationState.FAILED],
            IntegrationState.QUALITY_CHECK: [IntegrationState.APPROVAL_PENDING,
                                            IntegrationState.RENDER_FAILED],
            IntegrationState.APPROVAL_PENDING: [IntegrationState.APPROVED,
                                                 IntegrationState.REJECTED,
                                                 IntegrationState.FAILED],
            IntegrationState.APPROVED: [IntegrationState.RENDERING,
                                 IntegrationState.FAILED],
            IntegrationState.REJECTED: [IntegrationState.EDIT_PENDING,
                                         IntegrationState.FAILED],
            IntegrationState.RENDERING: [IntegrationState.RENDER_COMPLETE,
                                        IntegrationState.RENDER_FAILED],
            IntegrationState.RENDER_COMPLETE: [IntegrationState.COMPLETED],
            IntegrationState.RENDER_FAILED: [IntegrationState.FAILED],
            IntegrationState.FAILED: [],
            IntegrationState.CANCELLED: [],
            IntegrationState.COMPLETED: [],
        }
        legal_states = transition_map.get(self.state, [])
        return new_state in legal_states

    def transition_to(self, new_state: IntegrationState) -> bool:
        """Attempt to transition to new state."""
        if not self.can_transition_to(new_state):
            return False
        self.state = new_state
        self.updated_at = datetime.now()
        if new_state in (IntegrationState.COMPLETED, IntegrationState.FAILED,
                        IntegrationState.REJECTED, IntegrationState.CANCELLED):
            self.completed_at = datetime.now()
        return True

    def get_latest_approval_gate(self) -> Optional[ApprovalGate]:
        """Get the most recent approval gate (if any)."""
        if not self.approval_gates:
            return None
        return self.approval_gates[-1]

    def has_valid_approval(self) -> bool:
        """Check if workflow has a valid, non-expired approval record."""
        gate = self.get_latest_approval_gate()
        if gate is None:
            return False
        return gate.is_valid_approval()


class IntegrationResult(BaseModel):
    """Result of an end-to-end integration workflow."""

    workflow_id: str
    success: bool
    output_path: Optional[Path] = None
    duration_seconds: float = 0.0
    file_size_bytes: int = 0
    stage_completed: Optional[PipelineStage] = None
    final_state: IntegrationState = IntegrationState.FAILED

    # Quality metrics
    quality_score: float = 0.0
    aspect_ratio_correct: bool = True
    resolution_correct: bool = True
    audio_present: bool = True

    # Errors and warnings
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)

    # Timing
    total_time: float = 0.0
    stage_times: Dict[str, float] = Field(default_factory=dict)