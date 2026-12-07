"""
AI Orchestrator Module

End-to-end workflow orchestration for Instagram Reel automation.
Coordinates research, editing, approval, and publishing phases with
persistent state management, AI-powered planning, and safety guardrails.
"""

from .models import (
    # Core enums
    WorkflowState,
    ApprovalGateType,
    ApprovalDecision,
    RecoveryAction,
    AIProviderType,
    AIModelType,
    # Data models
    OrchestratorJob,
    OrchestratorJobConfig,
    ResearchResult,
    EditPlan,
    EditResult,
    PublishResult,
    ApprovalGate,
    CheckpointData,
    AIProviderConfig,
    AIRequest,
    AIResponse,
    # Helper functions
    is_valid_transition,
    get_next_states,
    get_previous_states,
)

from .config import (
    AIOrchestratorConfig,
    AIProviderSettings,
    get_config,
    set_config,
    ensure_data_dir,
)

from .interfaces import (
    AIProvider,
    AIProviderFactory,
    MockAIProvider,
    AnthropicProvider,
    OpenAIProvider,
    ProviderCapabilities,
    complete_with_provider,
    stream_with_provider,
)

from .database import (
    initialize_database,
    create_job,
    get_job,
    get_job_by_id,
    update_job,
    delete_job,
    list_jobs,
    get_jobs_by_state,
    get_pending_jobs,
    get_scheduled_jobs,
    get_stats,
    save_checkpoint,
    get_checkpoints,
    get_latest_checkpoint,
    cleanup_old_jobs,
    close_connection,
)

from .state_manager import (
    StateManager,
    WorkflowExecutor,
    StateTransitionError,
    create_approval_gates,
    get_current_gate,
    approve_gate,
    reject_gate,
    check_gate_timeouts,
)

from .planner import (
    WorkflowPlanner,
    ContentPlanner,
)

from .orchestrator import (
    AIOrchestrator,
    get_orchestrator,
    set_orchestrator,
)

__version__ = "1.0.0"

__all__ = [
    # Models
    "WorkflowState",
    "ApprovalGateType",
    "ApprovalDecision",
    "RecoveryAction",
    "AIProviderType",
    "AIModelType",
    "OrchestratorJob",
    "OrchestratorJobConfig",
    "ResearchResult",
    "EditPlan",
    "EditResult",
    "PublishResult",
    "ApprovalGate",
    "CheckpointData",
    "AIProviderConfig",
    "AIRequest",
    "AIResponse",
    "is_valid_transition",
    "get_next_states",
    "get_previous_states",
    # Config
    "AIOrchestratorConfig",
    "AIProviderSettings",
    "get_config",
    "set_config",
    "ensure_data_dir",
    # Interfaces
    "AIProvider",
    "AIProviderFactory",
    "MockAIProvider",
    "AnthropicProvider",
    "OpenAIProvider",
    "ProviderCapabilities",
    "complete_with_provider",
    "stream_with_provider",
    # Database
    "initialize_database",
    "create_job",
    "get_job",
    "get_job_by_id",
    "update_job",
    "delete_job",
    "list_jobs",
    "get_jobs_by_state",
    "get_pending_jobs",
    "get_scheduled_jobs",
    "get_stats",
    "save_checkpoint",
    "get_checkpoints",
    "get_latest_checkpoint",
    "cleanup_old_jobs",
    "close_connection",
    # State Manager
    "StateManager",
    "WorkflowExecutor",
    "StateTransitionError",
    "create_approval_gates",
    "get_current_gate",
    "approve_gate",
    "reject_gate",
    "check_gate_timeouts",
    # Planner
    "WorkflowPlanner",
    "ContentPlanner",
    # Orchestrator
    "AIOrchestrator",
    "get_orchestrator",
    "set_orchestrator",
]