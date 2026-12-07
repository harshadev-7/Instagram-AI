"""Tests for AI Orchestrator state manager."""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock

from backend.ai_orchestrator.state_manager import (
    StateManager,
    WorkflowExecutor,
    StateTransitionError,
    create_approval_gates,
    get_current_gate,
    approve_gate,
    reject_gate,
    check_gate_timeouts,
)
from backend.ai_orchestrator.models import (
    OrchestratorJob,
    WorkflowState,
    ResearchResult,
    EditPlan,
    EditResult,
    PublishResult,
    ApprovalGate,
    ApprovalGateType,
    ApprovalDecision,
    RecoveryAction,
    CheckpointData,
)
from backend.ai_orchestrator.config import AIOrchestratorConfig, AIProviderType, AIProviderSettings


@pytest.fixture
def test_config(tmp_path):
    """Create test configuration."""
    db_path = tmp_path / "test_state.db"

    config = AIOrchestratorConfig(
        default_provider=AIProviderType.MOCK,
        database_path=str(db_path),
        content_research_db_path=":memory:",
        publishing_db_path=":memory:",
        accounts_db_path=":memory:",
        max_workflow_retries=3,
        approval_timeout_hours=24,
        require_rights_confirmation=True,
        require_content_approval=True,
        require_edit_approval=True,
        require_publish_approval=True,
        providers={
            AIProviderType.MOCK: AIProviderSettings(
                provider_type=AIProviderType.MOCK,
                api_key="",
                default_model="mock",
                models={},
            ),
        },
    )

    from backend.ai_orchestrator.database import initialize_database
    initialize_database(config)

    yield config

    from backend.ai_orchestrator.database import close_connection
    close_connection()


@pytest.fixture
def state_manager(test_config):
    """Create a StateManager instance."""
    return StateManager(test_config)


@pytest.fixture
def sample_job(test_config):
    """Create a sample job."""
    job = OrchestratorJob(
        account_token_id="acc_123",
        target_account="testuser",
        content_keywords=["lifestyle", "tips"],
        content_category="lifestyle",
    )
    return job


@pytest.fixture
def created_job(state_manager, sample_job):
    """Create and persist a job."""
    return state_manager.create_job(sample_job)


class TestStateManager:
    """Test StateManager class."""

    def test_create_job(self, state_manager, sample_job):
        """Test creating a job."""
        created = state_manager.create_job(sample_job)

        assert created.id is not None
        assert created.job_uuid == sample_job.job_uuid
        assert created.state == WorkflowState.INITIALIZED

    def test_get_job(self, state_manager, created_job):
        """Test getting a job."""
        job = state_manager.get_job(created_job.job_uuid)

        assert job is not None
        assert job.job_uuid == created_job.job_uuid

    @pytest.mark.asyncio
    async def test_update_job(self, state_manager, created_job):
        """Test updating a job."""
        created_job.content_keywords = ["updated"]
        success = await state_manager.update_job(created_job)

        assert success is True

        updated = state_manager.get_job(created_job.job_uuid)
        assert updated.content_keywords == ["updated"]

    def test_transition_state_valid(self, state_manager, created_job):
        """Test valid state transition."""
        success = state_manager.transition_state(
            created_job,
            WorkflowState.RESEARCH_PENDING,
            step_name="start_research",
        )

        assert success is True
        assert created_job.state == WorkflowState.RESEARCH_PENDING
        assert created_job.previous_state == WorkflowState.INITIALIZED

    def test_transition_state_invalid(self, state_manager, created_job):
        """Test invalid state transition raises error."""
        with pytest.raises(StateTransitionError):
            state_manager.transition_state(created_job, WorkflowState.EDIT_PENDING)

    def test_transition_state_with_checkpoint(self, state_manager, created_job):
        """Test state transition with checkpoint data."""
        # Transition through valid states: INITIALIZED -> RESEARCH_PENDING -> RESEARCH_RUNNING -> RESEARCH_COMPLETED
        state_manager.transition_state(created_job, WorkflowState.RESEARCH_PENDING, step_name="start_research")
        state_manager.transition_state(created_job, WorkflowState.RESEARCH_RUNNING, step_name="running_research")
        success = state_manager.transition_state(
            created_job,
            WorkflowState.RESEARCH_COMPLETED,
            checkpoint_data={"sources_found": 5},
            step_name="research_complete",
        )

        assert success is True
        assert created_job.state == WorkflowState.RESEARCH_COMPLETED
        # Checkpoints is a list, find by step_name
        research_cp = next(cp for cp in created_job.checkpoints if cp.step_name == "research_complete")
        assert research_cp.data["sources_found"] == 5

    def test_force_transition(self, state_manager, created_job):
        """Test forced state transition."""
        success = state_manager.force_transition(
            created_job,
            WorkflowState.EDIT_PENDING,
            reason="testing",
        )

        assert success is True
        assert created_job.state == WorkflowState.EDIT_PENDING
        assert "forced_transitions" in created_job.metadata
        assert len(created_job.metadata["forced_transitions"]) == 1

    def test_mark_started(self, state_manager, created_job):
        """Test marking job as started."""
        success = state_manager.mark_started(created_job)

        assert success is True
        assert created_job.state == WorkflowState.RESEARCH_PENDING
        assert created_job.started_at is not None

    @pytest.mark.asyncio
    async def test_mark_completed(self, state_manager, created_job):
        """Test marking job as completed."""
        created_job.state = WorkflowState.PUBLISH_COMPLETED

        success = await state_manager.mark_completed(created_job)

        assert success is True
        assert created_job.state == WorkflowState.COMPLETED
        assert created_job.completed_at is not None

    @pytest.mark.asyncio
    async def test_mark_failed(self, state_manager, created_job):
        """Test marking job as failed."""
        success = await state_manager.mark_failed(
            created_job,
            error_message="Test error",
            error_code="TEST_ERROR",
            error_state=WorkflowState.RESEARCH_PENDING,
            recovery_action=RecoveryAction.RETRY,
        )

        assert success is True
        assert created_job.state == WorkflowState.FAILED
        assert created_job.error_message == "Test error"
        assert created_job.error_code == "TEST_ERROR"
        assert created_job.error_state == WorkflowState.RESEARCH_PENDING
        assert created_job.recovery_action == RecoveryAction.RETRY

    def test_mark_cancelled(self, state_manager, created_job):
        """Test marking job as cancelled."""
        success = state_manager.mark_cancelled(created_job, reason="user_cancelled")

        assert success is True
        assert created_job.state == WorkflowState.CANCELLED
        assert created_job.metadata.get("cancellation_reason") == "user_cancelled"

    def test_increment_retry(self, state_manager, created_job):
        """Test incrementing retry count."""
        assert created_job.retry_count == 0

        success = state_manager.increment_retry(created_job)

        assert success is True
        assert created_job.retry_count == 1
        assert created_job.last_retry_at is not None

    def test_can_retry(self, state_manager, created_job):
        """Test retry eligibility."""
        created_job.max_retries = 3

        # Can retry
        assert state_manager.can_retry(created_job) is True

        # Exhaust retries
        created_job.retry_count = 3
        assert state_manager.can_retry(created_job) is False

    def test_get_recovery_options_research_failed(self, state_manager, created_job):
        """Test recovery options for research failed."""
        created_job.state = WorkflowState.RESEARCH_FAILED

        options = state_manager.get_recovery_options(created_job)

        assert RecoveryAction.RETRY in options
        assert RecoveryAction.MANUAL_INTERVENTION in options

    def test_get_recovery_options_edit_failed(self, state_manager, created_job):
        """Test recovery options for edit failed."""
        created_job.state = WorkflowState.EDIT_FAILED

        options = state_manager.get_recovery_options(created_job)

        assert RecoveryAction.RETRY in options
        assert RecoveryAction.ROLLBACK in options
        assert RecoveryAction.MANUAL_INTERVENTION in options

    def test_get_recovery_options_failed(self, state_manager, created_job):
        """Test recovery options for general failed."""
        created_job.state = WorkflowState.FAILED

        options = state_manager.get_recovery_options(created_job)

        assert RecoveryAction.RESTART in options
        assert RecoveryAction.MANUAL_INTERVENTION in options

    def test_apply_recovery_retry(self, state_manager, created_job):
        """Test applying RETRY recovery."""
        created_job.state = WorkflowState.RESEARCH_FAILED
        created_job.error_state = WorkflowState.RESEARCH_PENDING

        success = state_manager.apply_recovery(created_job, RecoveryAction.RETRY)

        assert success is True
        assert created_job.state == WorkflowState.RESEARCH_PENDING

    def test_apply_recovery_rollback(self, state_manager, created_job):
        """Test applying ROLLBACK recovery."""
        created_job.state = WorkflowState.EDIT_FAILED
        created_job.previous_state = WorkflowState.RESEARCH_COMPLETED

        success = state_manager.apply_recovery(created_job, RecoveryAction.ROLLBACK)

        assert success is True
        assert created_job.state == WorkflowState.RESEARCH_COMPLETED

    def test_apply_recovery_restart(self, state_manager, created_job):
        """Test applying RESTART recovery."""
        created_job.state = WorkflowState.FAILED
        created_job.retry_count = 2
        created_job.error_message = "Error"

        success = state_manager.apply_recovery(created_job, RecoveryAction.RESTART)

        assert success is True
        assert created_job.state == WorkflowState.INITIALIZED
        assert created_job.retry_count == 0
        assert created_job.error_message is None

    def test_apply_recovery_skip(self, state_manager, created_job):
        """Test applying SKIP recovery."""
        created_job.state = WorkflowState.EDIT_FAILED
        created_job.previous_state = WorkflowState.RESEARCH_COMPLETED

        success = state_manager.apply_recovery(created_job, RecoveryAction.SKIP)

        # Should skip to next non-failed state (APPROVAL_PENDING)
        assert success is True
        assert created_job.state == WorkflowState.APPROVAL_PENDING

    def test_apply_recovery_manual_intervention(self, state_manager, created_job):
        """Test applying MANUAL_INTERVENTION recovery."""
        created_job.state = WorkflowState.FAILED

        success = state_manager.apply_recovery(created_job, RecoveryAction.MANUAL_INTERVENTION)

        assert success is True
        assert created_job.metadata.get("requires_manual_intervention") is True


class TestWorkflowExecutor:
    """Test WorkflowExecutor class."""

    @pytest.fixture
    def executor(self, state_manager):
        """Create a WorkflowExecutor."""
        return WorkflowExecutor(state_manager)

    @pytest.mark.asyncio
    async def test_register_handler(self, executor):
        """Test registering a step handler."""
        async def dummy_handler(job):
            return True

        executor.register_handler(WorkflowState.RESEARCH_PENDING, dummy_handler)

        assert WorkflowState.RESEARCH_PENDING in executor._step_handlers

    @pytest.mark.asyncio
    async def test_execute_step_success(self, executor, state_manager, created_job):
        """Test executing a step successfully."""
        async def success_handler(job):
            return True

        executor.register_handler(WorkflowState.RESEARCH_PENDING, success_handler)

        success = await executor.execute_step(created_job, WorkflowState.RESEARCH_PENDING)

        assert success is True
        assert created_job.state == WorkflowState.RESEARCH_COMPLETED

    @pytest.mark.asyncio
    async def test_execute_step_failure(self, executor, state_manager, created_job):
        """Test executing a step that fails."""
        async def fail_handler(job):
            return False

        executor.register_handler(WorkflowState.RESEARCH_PENDING, fail_handler)

        success = await executor.execute_step(created_job, WorkflowState.RESEARCH_PENDING)

        assert success is False
        assert created_job.state == WorkflowState.RESEARCH_FAILED

    @pytest.mark.asyncio
    async def test_execute_step_exception(self, executor, state_manager, created_job):
        """Test executing a step that raises exception."""
        async def error_handler(job):
            raise ValueError("Test error")

        executor.register_handler(WorkflowState.RESEARCH_PENDING, error_handler)

        success = await executor.execute_step(created_job, WorkflowState.RESEARCH_PENDING)

        assert success is False
        assert created_job.state == WorkflowState.RESEARCH_FAILED
        assert "Test error" in created_job.error_message

    @pytest.mark.asyncio
    async def test_execute_step_no_handler(self, executor, state_manager, created_job):
        """Test executing a step with no handler."""
        success = await executor.execute_step(created_job, WorkflowState.RESEARCH_PENDING)

        assert success is False

    @pytest.mark.asyncio
    async def test_run_workflow_complete(self, executor, state_manager, created_job):
        """Test running complete workflow."""
        async def success_handler(job):
            return True

        for state in [WorkflowState.RESEARCH_PENDING, WorkflowState.EDIT_PENDING, WorkflowState.PUBLISH_PENDING]:
            executor.register_handler(state, success_handler)

        success = await executor.run_workflow(created_job)

        assert success is True
        assert created_job.state == WorkflowState.COMPLETED

    @pytest.mark.asyncio
    async def test_run_workflow_fails_at_step(self, executor, state_manager, created_job):
        """Test workflow that fails at a step."""
        async def success_handler(job):
            return True

        async def fail_handler(job):
            return False

        executor.register_handler(WorkflowState.RESEARCH_PENDING, success_handler)
        executor.register_handler(WorkflowState.EDIT_PENDING, fail_handler)
        executor.register_handler(WorkflowState.PUBLISH_PENDING, success_handler)

        success = await executor.run_workflow(created_job)

        assert success is False
        assert created_job.state == WorkflowState.EDIT_FAILED


class TestApprovalGates:
    """Test approval gate management."""

    def test_create_approval_gates(self, test_config, created_job):
        """Test creating approval gates."""
        gates = create_approval_gates(created_job, test_config)

        assert len(gates) == 4  # All four gates enabled by default
        gate_types = [g.gate_type for g in gates]
        assert ApprovalGateType.RIGHTS_CONFIRMATION in gate_types
        assert ApprovalGateType.CONTENT_REVIEW in gate_types
        assert ApprovalGateType.EDIT_REVIEW in gate_types
        assert ApprovalGateType.PUBLISH_APPROVAL in gate_types
        assert all(g.required for g in gates)
        assert all(g.timeout_hours == 24 for g in gates)

    def test_create_approval_gates_disabled(self, test_config, created_job):
        """Test creating approval gates with some disabled."""
        test_config.require_content_approval = False
        test_config.require_edit_approval = False

        gates = create_approval_gates(created_job, test_config)

        assert len(gates) == 2
        gate_types = [g.gate_type for g in gates]
        assert ApprovalGateType.RIGHTS_CONFIRMATION in gate_types
        assert ApprovalGateType.PUBLISH_APPROVAL in gate_types

    def test_get_current_gate(self, test_config, created_job):
        """Test getting current gate."""
        create_approval_gates(created_job, test_config)

        gate = get_current_gate(created_job)

        assert gate is not None
        assert gate.gate_type == ApprovalGateType.RIGHTS_CONFIRMATION
        assert gate.decision == ApprovalDecision.PENDING

    def test_get_current_gate_none(self, created_job):
        """Test getting current gate when none exist."""
        gate = get_current_gate(created_job)
        assert gate is None

    def test_approve_gate(self, test_config, created_job):
        """Test approving a gate."""
        create_approval_gates(created_job, test_config)

        result = approve_gate(created_job, "user123", "Looks good")

        assert result is True
        assert created_job.approval_gates[0].decision == ApprovalDecision.APPROVED
        assert created_job.approval_gates[0].decided_by == "user123"
        assert created_job.approval_gates[0].feedback == "Looks good"
        assert created_job.current_gate_index == 1

    def test_approve_all_gates(self, test_config, created_job):
        """Test approving all gates transitions to APPROVED."""
        create_approval_gates(created_job, test_config)
        created_job.state = WorkflowState.APPROVAL_PENDING

        # Approve all gates
        for _ in range(len(created_job.approval_gates)):
            approve_gate(created_job, "user123")

        assert created_job.state == WorkflowState.APPROVED
        assert created_job.current_gate_index == len(created_job.approval_gates)

    def test_reject_gate_content_review(self, test_config, created_job):
        """Test rejecting content review gate."""
        create_approval_gates(created_job, test_config)

        reject_gate(created_job, "user123", "Needs changes")

        assert created_job.approval_gates[0].decision == ApprovalDecision.REJECTED
        assert created_job.state == WorkflowState.RESEARCH_PENDING

    def test_reject_gate_edit_review(self, test_config, created_job):
        """Test rejecting edit review gate."""
        create_approval_gates(created_job, test_config)
        created_job.current_gate_index = 2  # Skip to edit review (index 2 = EDIT_REVIEW)

        reject_gate(created_job, "user123", "Edit needs changes")

        assert created_job.state == WorkflowState.EDIT_PENDING

    def test_reject_gate_publish_approval(self, test_config, created_job):
        """Test rejecting publish approval gate."""
        create_approval_gates(created_job, test_config)
        created_job.current_gate_index = 3  # Skip to publish approval

        reject_gate(created_job, "user123", "Don't publish")

        assert created_job.state == WorkflowState.APPROVAL_PENDING

    def test_reject_gate_rights_confirmation(self, test_config, created_job):
        """Test rejecting rights confirmation gate."""
        create_approval_gates(created_job, test_config)

        reject_gate(created_job, "user123", "No rights")

        assert created_job.state == WorkflowState.RESEARCH_PENDING

    def test_check_gate_timeouts(self, test_config, created_job):
        """Test checking gate timeouts."""
        create_approval_gates(created_job, test_config)

        # Set updated_at to be old
        created_job.updated_at = datetime.now(timezone.utc) - timedelta(hours=48)

        expired = check_gate_timeouts(created_job)

        assert len(expired) == 4  # All gates should be expired
        assert all(g.decision == ApprovalDecision.EXPIRED for g in expired)

    def test_check_gate_timeouts_not_expired(self, test_config, created_job):
        """Test checking gate timeouts when not expired."""
        create_approval_gates(created_job, test_config)

        # updated_at is recent (just created)
        expired = check_gate_timeouts(created_job)

        assert len(expired) == 0


class TestStaleJobs:
    """Test stale job detection."""

    def test_get_jobs_for_recovery(self, state_manager):
        """Test getting jobs that need recovery."""
        # Create failed but retryable job
        job1 = OrchestratorJob(account_token_id="a1", target_account="u1", content_keywords=["t"])
        job1.state = WorkflowState.FAILED
        job1.retry_count = 1
        job1.max_retries = 3
        state_manager.create_job(job1)

        # Create failed but max retries exceeded
        job2 = OrchestratorJob(account_token_id="a2", target_account="u2", content_keywords=["t"])
        job2.state = WorkflowState.FAILED
        job2.retry_count = 3
        job2.max_retries = 3
        state_manager.create_job(job2)

        # Create completed job (not for recovery)
        job3 = OrchestratorJob(account_token_id="a3", target_account="u3", content_keywords=["t"])
        job3.state = WorkflowState.COMPLETED
        state_manager.create_job(job3)

        recovery_jobs = state_manager.get_jobs_for_recovery()

        assert len(recovery_jobs) == 1
        assert recovery_jobs[0].job_uuid == job1.job_uuid

    def test_get_stale_jobs(self, state_manager):
        """Test getting stale jobs."""
        # Create old pending job
        job1 = OrchestratorJob(account_token_id="a1", target_account="u1", content_keywords=["t"])
        job1.state = WorkflowState.RESEARCH_PENDING
        job1.updated_at = datetime.now(timezone.utc) - timedelta(hours=48)
        state_manager.create_job(job1)

        # Create recent pending job
        job2 = OrchestratorJob(account_token_id="a2", target_account="u2", content_keywords=["t"])
        job2.state = WorkflowState.RESEARCH_PENDING
        job2.updated_at = datetime.now(timezone.utc)
        state_manager.create_job(job2)

        # Create running job that started long ago
        job3 = OrchestratorJob(account_token_id="a3", target_account="u3", content_keywords=["t"])
        job3.state = WorkflowState.RESEARCH_RUNNING
        job3.started_at = datetime.now(timezone.utc) - timedelta(hours=48)
        state_manager.create_job(job3)

        stale = state_manager.get_stale_jobs(max_age_hours=24)

        assert len(stale) >= 2
        assert job1.job_uuid in [j.job_uuid for j in stale]
        assert job3.job_uuid in [j.job_uuid for j in stale]
        assert job2.job_uuid not in [j.job_uuid for j in stale]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])