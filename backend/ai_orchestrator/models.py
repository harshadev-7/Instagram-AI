"""Pydantic models for AI Orchestrator workflow management.

This module defines data models for:
- Workflow states and transitions
- AI provider abstraction
- Job tracking and execution
- Human approval gates
- Recovery and checkpointing
"""

from enum import Enum
from datetime import datetime, timedelta, timezone
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional, Dict, Any, List, Literal
import uuid
import json


class WorkflowState(str, Enum):
    """Workflow execution states with legal transitions.

    Legal transitions:
    INITIALIZED -> RESEARCH_PENDING
    RESEARCH_PENDING -> RESEARCH_RUNNING
    RESEARCH_RUNNING -> RESEARCH_COMPLETED | RESEARCH_FAILED
    RESEARCH_COMPLETED -> EDIT_PENDING
    EDIT_PENDING -> EDIT_RUNNING
    EDIT_RUNNING -> EDIT_COMPLETED | EDIT_FAILED
    EDIT_COMPLETED -> APPROVAL_PENDING
    APPROVAL_PENDING -> APPROVED | REJECTED
    APPROVED -> PUBLISH_PENDING
    PUBLISH_PENDING -> PUBLISH_RUNNING
    PUBLISH_RUNNING -> PUBLISH_COMPLETED | PUBLISH_FAILED
    PUBLISH_COMPLETED -> COMPLETED
    Any state -> FAILED (on error)
    Any state -> CANCELLED (on user cancel)
    """
    INITIALIZED = "initialized"
    RESEARCH_PENDING = "research_pending"
    RESEARCH_RUNNING = "research_running"
    RESEARCH_COMPLETED = "research_completed"
    RESEARCH_FAILED = "research_failed"
    EDIT_PENDING = "edit_pending"
    EDIT_RUNNING = "edit_running"
    EDIT_COMPLETED = "edit_completed"
    EDIT_FAILED = "edit_failed"
    APPROVAL_PENDING = "approval_pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    PUBLISH_PENDING = "publish_pending"
    PUBLISH_RUNNING = "publish_running"
    PUBLISH_COMPLETED = "publish_completed"
    PUBLISH_FAILED = "publish_failed"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# Legal state transitions
LEGAL_TRANSITIONS: Dict[WorkflowState, List[WorkflowState]] = {
    WorkflowState.INITIALIZED: [WorkflowState.RESEARCH_PENDING, WorkflowState.CANCELLED, WorkflowState.FAILED],
    WorkflowState.RESEARCH_PENDING: [WorkflowState.RESEARCH_RUNNING, WorkflowState.CANCELLED],
    WorkflowState.RESEARCH_RUNNING: [WorkflowState.RESEARCH_COMPLETED, WorkflowState.RESEARCH_FAILED, WorkflowState.CANCELLED],
    WorkflowState.RESEARCH_COMPLETED: [WorkflowState.EDIT_PENDING, WorkflowState.CANCELLED],
    WorkflowState.RESEARCH_FAILED: [WorkflowState.RESEARCH_PENDING, WorkflowState.CANCELLED, WorkflowState.INITIALIZED],  # Retry allowed + full restart
    WorkflowState.EDIT_PENDING: [WorkflowState.EDIT_RUNNING, WorkflowState.CANCELLED],
    WorkflowState.EDIT_RUNNING: [WorkflowState.EDIT_COMPLETED, WorkflowState.EDIT_FAILED, WorkflowState.CANCELLED],
    WorkflowState.EDIT_COMPLETED: [WorkflowState.APPROVAL_PENDING, WorkflowState.CANCELLED],
    WorkflowState.EDIT_FAILED: [WorkflowState.EDIT_PENDING, WorkflowState.CANCELLED, WorkflowState.RESEARCH_COMPLETED, WorkflowState.APPROVAL_PENDING, WorkflowState.INITIALIZED],  # Retry + rollback + skip + full restart
    WorkflowState.APPROVAL_PENDING: [WorkflowState.APPROVED, WorkflowState.REJECTED, WorkflowState.CANCELLED],
    WorkflowState.APPROVED: [WorkflowState.PUBLISH_PENDING, WorkflowState.CANCELLED],
    WorkflowState.REJECTED: [WorkflowState.EDIT_PENDING, WorkflowState.CANCELLED],  # Re-edit allowed
    WorkflowState.PUBLISH_PENDING: [WorkflowState.PUBLISH_RUNNING, WorkflowState.CANCELLED],
    WorkflowState.PUBLISH_RUNNING: [WorkflowState.PUBLISH_COMPLETED, WorkflowState.PUBLISH_FAILED, WorkflowState.CANCELLED],
    WorkflowState.PUBLISH_COMPLETED: [WorkflowState.COMPLETED, WorkflowState.CANCELLED],
    WorkflowState.PUBLISH_FAILED: [WorkflowState.PUBLISH_PENDING, WorkflowState.CANCELLED, WorkflowState.EDIT_COMPLETED, WorkflowState.INITIALIZED],  # Retry + rollback + full restart
    WorkflowState.COMPLETED: [],  # Terminal state
    WorkflowState.FAILED: [WorkflowState.INITIALIZED, WorkflowState.CANCELLED],  # Full restart
    WorkflowState.CANCELLED: [],  # Terminal state
}


class AIProviderType(str, Enum):
    """Supported AI provider types."""
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    MOCK = "mock"


class AIModelType(str, Enum):
    """AI model types for different tasks."""
    RESEARCH = "research"      # Content research and analysis
    PLANNING = "planning"      # Workflow planning and strategy
    CREATIVE = "creative"      # Caption generation, creative tasks
    REVIEW = "review"          # Content review and quality checks
    GENERAL = "general"        # General purpose


class ApprovalGateType(str, Enum):
    """Types of approval gates in the workflow."""
    CONTENT_REVIEW = "content_review"      # Review generated content
    EDIT_REVIEW = "edit_review"            # Review edited video
    PUBLISH_APPROVAL = "publish_approval"  # Final publish approval
    RIGHTS_CONFIRMATION = "rights_confirmation"  # Rights verification


class ApprovalDecision(str, Enum):
    """Approval decision outcomes."""
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class RecoveryAction(str, Enum):
    """Recovery actions for failed states."""
    RETRY = "retry"
    ROLLBACK = "rollback"
    SKIP = "skip"
    MANUAL_INTERVENTION = "manual_intervention"
    RESTART = "restart"


class AIProviderConfig(BaseModel):
    """Configuration for an AI provider."""
    provider_type: AIProviderType
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    default_model: str = "claude-3-5-sonnet-latest"
    models: Dict[AIModelType, str] = Field(default_factory=dict)
    timeout_seconds: int = 60
    max_retries: int = 3
    rate_limit_rpm: int = 60
    extra_params: Dict[str, Any] = Field(default_factory=dict)


class AIRequest(BaseModel):
    """Request to an AI provider."""
    prompt: str
    system_prompt: Optional[str] = None
    model_type: AIModelType = AIModelType.GENERAL
    temperature: float = 0.7
    max_tokens: int = 4096
    response_format: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AIResponse(BaseModel):
    """Response from an AI provider."""
    content: str
    model_used: str
    provider: AIProviderType
    tokens_used: int = 0
    latency_ms: int = 0
    success: bool = True
    error: Optional[str] = None
    raw_response: Optional[Dict[str, Any]] = None


class ResearchResult(BaseModel):
    """Result from content research phase."""
    sources_found: int
    sources_analyzed: int
    top_sources: List[Dict[str, Any]] = Field(default_factory=list)
    trend_data: Optional[Dict[str, Any]] = None
    hashtags_suggested: List[str] = Field(default_factory=list)
    captions_generated: List[str] = Field(default_factory=list)


class EditPlan(BaseModel):
    """Editing plan for video processing."""
    source_path: str
    target_duration: float = 30.0
    target_resolution: tuple = (1080, 1920)
    style: str = "dynamic"
    operations: List[Dict[str, Any]] = Field(default_factory=list)
    render_preset: str = "instagram_reel"
    background_music: Optional[str] = None
    subtitles: List[Dict[str, Any]] = Field(default_factory=list)
    color_grade: Dict[str, Any] = Field(default_factory=dict)


class EditResult(BaseModel):
    """Result from video editing phase."""
    success: bool
    output_path: Optional[str] = None
    duration_seconds: float = 0.0
    file_size_bytes: int = 0
    render_log: str = ""
    warnings: List[str] = Field(default_factory=list)
    operations_applied: List[str] = Field(default_factory=list)


class PublishResult(BaseModel):
    """Result from publishing phase."""
    success: bool
    media_id: Optional[str] = None
    media_url: Optional[str] = None
    permalink: Optional[str] = None
    error_message: Optional[str] = None


class ApprovalGate(BaseModel):
    """Human approval gate configuration."""
    gate_type: ApprovalGateType
    required: bool = True
    timeout_hours: int = 24
    approvers: List[str] = Field(default_factory=list)  # List of approver identifiers
    decision: ApprovalDecision = ApprovalDecision.PENDING
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None
    feedback: Optional[str] = None


class CheckpointData(BaseModel):
    """Checkpoint data for recovery."""
    workflow_id: str
    state: WorkflowState
    step_name: str
    data: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class OrchestratorJob(BaseModel):
    """Main orchestrator job tracking model."""
    id: Optional[int] = None  # Database ID
    job_uuid: str = Field(default_factory=lambda: str(uuid.uuid4()))

    # Account and target info
    account_token_id: str
    target_account: str
    content_keywords: List[str] = Field(default_factory=list)
    content_category: Optional[str] = None

    # Workflow state
    state: WorkflowState = WorkflowState.INITIALIZED
    previous_state: Optional[WorkflowState] = None

    # Phase results
    research_result: Optional[ResearchResult] = None
    edit_plan: Optional[EditPlan] = None
    edit_result: Optional[EditResult] = None
    publish_result: Optional[PublishResult] = None

    # Approval gates
    approval_gates: List[ApprovalGate] = Field(default_factory=list)
    current_gate_index: int = 0

    # Scheduling
    scheduled_time: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    # Retry configuration
    max_retries: int = 3
    retry_count: int = 0
    last_retry_at: Optional[datetime] = None

    # Error tracking
    error_message: Optional[str] = None
    error_code: Optional[str] = None
    error_state: Optional[WorkflowState] = None

    # Recovery
    checkpoints: List[CheckpointData] = Field(default_factory=list)
    recovery_action: Optional[RecoveryAction] = None

    # AI provider configuration
    ai_provider_config: Optional[AIProviderConfig] = None
    ai_model_overrides: Dict[AIModelType, str] = Field(default_factory=dict)

    # Metadata
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @field_validator('target_account')
    @classmethod
    def validate_account(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("target_account cannot be empty")
        return v.lstrip('@').lower()

    @field_validator('state', mode='before')
    @classmethod
    def validate_state(cls, v: Any) -> WorkflowState:
        if isinstance(v, str):
            try:
                return WorkflowState(v)
            except ValueError:
                raise ValueError(f"Invalid workflow state: {v}")
        return v

    @model_validator(mode='after')
    def validate_transitions(self) -> 'OrchestratorJob':
        # This validates state transitions when updating
        return self

    def can_transition_to(self, new_state: WorkflowState) -> bool:
        """Check if transition to new_state is legal."""
        legal = LEGAL_TRANSITIONS.get(self.state, [])
        return new_state in legal

    def transition_to(self, new_state: WorkflowState) -> bool:
        """Attempt to transition to new state."""
        if self.can_transition_to(new_state):
            self.previous_state = self.state
            self.state = new_state
            self.updated_at = datetime.now(timezone.utc)
            return True
        return False

    def add_checkpoint(self, step_name: str, data: Dict[str, Any]) -> None:
        """Add a checkpoint for recovery."""
        checkpoint = CheckpointData(
            workflow_id=self.job_uuid,
            state=self.state,
            step_name=step_name,
            data=data
        )
        self.checkpoints.append(checkpoint)
        self.updated_at = datetime.now(timezone.utc)

    def get_latest_checkpoint(self) -> Optional[CheckpointData]:
        """Get the most recent checkpoint."""
        if not self.checkpoints:
            return None
        return max(self.checkpoints, key=lambda c: c.created_at)

    def is_terminal(self) -> bool:
        """Check if job is in a terminal state."""
        return self.state in (WorkflowState.COMPLETED, WorkflowState.FAILED, WorkflowState.CANCELLED)

    def is_active(self) -> bool:
        """Check if job is actively running."""
        return self.state not in (WorkflowState.COMPLETED, WorkflowState.FAILED, WorkflowState.CANCELLED, WorkflowState.INITIALIZED)


class OrchestratorConfig(BaseModel):
    """Configuration for the orchestrator."""
    database_path: str = "data/ai_orchestrator.db"

    # Default AI provider
    default_provider: AIProviderType = AIProviderType.MOCK
    default_model: str = "mock"

    # Workflow timeouts
    research_timeout_seconds: int = 300
    edit_timeout_seconds: int = 600
    publish_timeout_seconds: int = 600
    approval_timeout_hours: int = 24

    # Retry policies
    max_workflow_retries: int = 3
    retry_base_delay_seconds: int = 60
    retry_max_delay_seconds: int = 3600

    # Checkpointing
    checkpoint_interval_steps: int = 1
    max_checkpoints: int = 10

    # Approval settings
    require_content_approval: bool = True
    require_edit_approval: bool = True
    require_publish_approval: bool = False
    require_rights_confirmation: bool = True

    # Integration settings
    content_research_db_path: str = "data/content_research.db"
    source_manager_db_path: str = "data/sources.db"
    publishing_db_path: str = "data/publishing.db"
    scheduler_db_path: str = "data/scheduler.db"
    accounts_db_path: str = "data/accounts.db"


class OrchestratorStats(BaseModel):
    """Orchestrator statistics."""
    total_jobs: int = 0
    by_state: Dict[str, int] = Field(default_factory=dict)
    by_account: Dict[str, int] = Field(default_factory=dict)
    completed_today: int = 0
    failed_today: int = 0
    avg_completion_time_seconds: float = 0.0


# Job submission config (for API/CLI)
class OrchestratorJobConfig(BaseModel):
    """Configuration for submitting a new orchestrator job."""
    account_token_id: str
    target_account: str
    content_keywords: List[str] = Field(default_factory=list)
    content_category: Optional[str] = None
    scheduled_time: Optional[datetime] = None

    # AI configuration
    ai_provider: Optional[AIProviderType] = None
    ai_model_overrides: Dict[str, str] = Field(default_factory=dict)

    # Workflow options
    require_content_approval: bool = True
    require_edit_approval: bool = True
    require_publish_approval: bool = False
    require_rights_confirmation: bool = True

    # Editing preferences
    target_duration: float = 30.0
    target_resolution: tuple = (1080, 1920)
    style: str = "default"
    render_preset: str = "instagram_reel"
    background_music: Optional[str] = None

    # Metadata
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @field_validator('target_account')
    @classmethod
    def validate_account(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("target_account cannot be empty")
        return v.lstrip('@').lower()


def is_valid_transition(from_state: WorkflowState, to_state: WorkflowState) -> bool:
    """Check if a state transition is valid."""
    return to_state in LEGAL_TRANSITIONS.get(from_state, [])


def get_next_states(state: WorkflowState) -> List[WorkflowState]:
    """Get all legal next states from current state."""
    return LEGAL_TRANSITIONS.get(state, [])


def get_previous_states(state: WorkflowState) -> List[WorkflowState]:
    """Get all states that can legally transition to this state."""
    result = []
    for from_state, to_states in LEGAL_TRANSITIONS.items():
        if state in to_states:
            result.append(from_state)
    return result