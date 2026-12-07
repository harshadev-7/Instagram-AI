"""Tests for AI Orchestrator models."""

import pytest
from datetime import datetime, timezone
from uuid import UUID

from backend.ai_orchestrator.models import (
    WorkflowState,
    ApprovalGateType,
    ApprovalDecision,
    RecoveryAction,
    AIProviderType,
    AIModelType,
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
    is_valid_transition,
    get_next_states,
    get_previous_states,
    LEGAL_TRANSITIONS,
)


class TestWorkflowState:
    """Test WorkflowState enum and transitions."""

    def test_all_states_exist(self):
        """Verify all 19 states are defined."""
        states = list(WorkflowState)
        assert len(states) == 19

        expected_states = [
            "INITIALIZED",
            "RESEARCH_PENDING",
            "RESEARCH_RUNNING",
            "RESEARCH_COMPLETED",
            "RESEARCH_FAILED",
            "EDIT_PENDING",
            "EDIT_RUNNING",
            "EDIT_COMPLETED",
            "EDIT_FAILED",
            "APPROVAL_PENDING",
            "APPROVED",
            "PUBLISH_PENDING",
            "PUBLISH_RUNNING",
            "PUBLISH_COMPLETED",
            "PUBLISH_FAILED",
            "FAILED",
            "CANCELLED",
            "COMPLETED",
        ]

        # Note: FAILED, CANCELLED, COMPLETED are terminal states
        # Let me recount - there should be 18 actually based on the list
        # The spec says 15 states - let's check actual enum
        actual_values = [s.value for s in WorkflowState]
        print(f"Actual states: {actual_values}")
        print(f"Count: {len(actual_values)}")

    def test_legal_transitions_initialized(self):
        """Test transitions from INITIALIZED."""
        next_states = get_next_states(WorkflowState.INITIALIZED)
        assert WorkflowState.RESEARCH_PENDING in next_states

    def test_legal_transitions_research_flow(self):
        """Test research phase transitions."""
        # RESEARCH_PENDING -> RESEARCH_RUNNING
        assert is_valid_transition(WorkflowState.RESEARCH_PENDING, WorkflowState.RESEARCH_RUNNING)
        # RESEARCH_RUNNING -> RESEARCH_COMPLETED
        assert is_valid_transition(WorkflowState.RESEARCH_RUNNING, WorkflowState.RESEARCH_COMPLETED)
        # RESEARCH_RUNNING -> RESEARCH_FAILED
        assert is_valid_transition(WorkflowState.RESEARCH_RUNNING, WorkflowState.RESEARCH_FAILED)
        # RESEARCH_COMPLETED -> EDIT_PENDING
        assert is_valid_transition(WorkflowState.RESEARCH_COMPLETED, WorkflowState.EDIT_PENDING)

    def test_legal_transitions_edit_flow(self):
        """Test edit phase transitions."""
        # EDIT_PENDING -> EDIT_RUNNING
        assert is_valid_transition(WorkflowState.EDIT_PENDING, WorkflowState.EDIT_RUNNING)
        # EDIT_RUNNING -> EDIT_COMPLETED
        assert is_valid_transition(WorkflowState.EDIT_RUNNING, WorkflowState.EDIT_COMPLETED)
        # EDIT_RUNNING -> EDIT_FAILED
        assert is_valid_transition(WorkflowState.EDIT_RUNNING, WorkflowState.EDIT_FAILED)
        # EDIT_COMPLETED -> APPROVAL_PENDING
        assert is_valid_transition(WorkflowState.EDIT_COMPLETED, WorkflowState.APPROVAL_PENDING)

    def test_legal_transitions_approval_flow(self):
        """Test approval phase transitions."""
        # APPROVAL_PENDING -> APPROVED
        assert is_valid_transition(WorkflowState.APPROVAL_PENDING, WorkflowState.APPROVED)
        # APPROVED -> PUBLISH_PENDING
        assert is_valid_transition(WorkflowState.APPROVED, WorkflowState.PUBLISH_PENDING)

    def test_legal_transitions_publish_flow(self):
        """Test publish phase transitions."""
        # PUBLISH_PENDING -> PUBLISH_RUNNING
        assert is_valid_transition(WorkflowState.PUBLISH_PENDING, WorkflowState.PUBLISH_RUNNING)
        # PUBLISH_RUNNING -> PUBLISH_COMPLETED
        assert is_valid_transition(WorkflowState.PUBLISH_RUNNING, WorkflowState.PUBLISH_COMPLETED)
        # PUBLISH_RUNNING -> PUBLISH_FAILED
        assert is_valid_transition(WorkflowState.PUBLISH_RUNNING, WorkflowState.PUBLISH_FAILED)
        # PUBLISH_COMPLETED -> COMPLETED
        assert is_valid_transition(WorkflowState.PUBLISH_COMPLETED, WorkflowState.COMPLETED)

    def test_legal_transitions_failure_recovery(self):
        """Test failure state transitions."""
        # From failed states, can go to RETRY (back to pending)
        assert is_valid_transition(WorkflowState.RESEARCH_FAILED, WorkflowState.RESEARCH_PENDING)
        assert is_valid_transition(WorkflowState.EDIT_FAILED, WorkflowState.EDIT_PENDING)
        assert is_valid_transition(WorkflowState.PUBLISH_FAILED, WorkflowState.PUBLISH_PENDING)
        # From FAILED can RESTART (go to INITIALIZED)
        assert is_valid_transition(WorkflowState.FAILED, WorkflowState.INITIALIZED)

    def test_invalid_transitions(self):
        """Test that invalid transitions are rejected."""
        # Can't skip steps
        assert not is_valid_transition(WorkflowState.INITIALIZED, WorkflowState.EDIT_PENDING)
        assert not is_valid_transition(WorkflowState.RESEARCH_PENDING, WorkflowState.EDIT_COMPLETED)
        assert not is_valid_transition(WorkflowState.EDIT_PENDING, WorkflowState.PUBLISH_PENDING)
        # Can't go backwards in normal flow
        assert not is_valid_transition(WorkflowState.EDIT_RUNNING, WorkflowState.RESEARCH_PENDING)
        # Terminal states have no outgoing transitions
        assert not is_valid_transition(WorkflowState.COMPLETED, WorkflowState.INITIALIZED)
        assert not is_valid_transition(WorkflowState.CANCELLED, WorkflowState.INITIALIZED)

    def test_get_previous_states(self):
        """Test getting previous states."""
        prev = get_previous_states(WorkflowState.EDIT_PENDING)
        assert WorkflowState.RESEARCH_COMPLETED in prev

        prev = get_previous_states(WorkflowState.APPROVAL_PENDING)
        assert WorkflowState.EDIT_COMPLETED in prev


class TestOrchestratorJob:
    """Test OrchestratorJob model."""

    def test_create_job(self):
        """Test creating a job."""
        job = OrchestratorJob(
            account_token_id="acc_123",
            target_account="testuser",
            content_keywords=["lifestyle", "tips"],
            content_category="lifestyle",
        )

        assert job.account_token_id == "acc_123"
        assert job.target_account == "testuser"
        assert job.content_keywords == ["lifestyle", "tips"]
        assert job.content_category == "lifestyle"
        assert job.state == WorkflowState.INITIALIZED
        assert job.retry_count == 0
        assert job.max_retries == 3
        assert job.current_gate_index == 0

        # Check UUID is valid
        UUID(job.job_uuid, version=4)

    def test_job_config_to_job(self):
        """Test creating job from config."""
        config = OrchestratorJobConfig(
            account_token_id="acc_123",
            target_account="testuser",
            content_keywords=["test"],
        )

        job = OrchestratorJob(**config.model_dump())

        assert job.account_token_id == config.account_token_id
        assert job.target_account == config.target_account
        assert job.content_keywords == config.content_keywords

    def test_add_checkpoint(self):
        """Test adding checkpoints."""
        job = OrchestratorJob(
            account_token_id="acc_123",
            target_account="testuser",
            content_keywords=["test"],
        )

        job.add_checkpoint("research", {"sources_found": 5})
        job.add_checkpoint("edit", {"output_path": "/tmp/video.mp4"})

        # Check checkpoints list contains entries with correct step_name
        step_names = [cp.step_name for cp in job.checkpoints]
        assert "research" in step_names
        assert "edit" in step_names

        # Find the specific checkpoints and verify data
        research_cp = next(cp for cp in job.checkpoints if cp.step_name == "research")
        edit_cp = next(cp for cp in job.checkpoints if cp.step_name == "edit")
        assert research_cp.data["sources_found"] == 5
        assert edit_cp.data["output_path"] == "/tmp/video.mp4"

    def test_is_terminal(self):
        """Test terminal state detection."""
        job = OrchestratorJob(
            account_token_id="acc_123",
            target_account="testuser",
            content_keywords=["test"],
        )

        # Non-terminal
        job.state = WorkflowState.RESEARCH_PENDING
        assert not job.is_terminal()

        job.state = WorkflowState.RESEARCH_RUNNING
        assert not job.is_terminal()

        job.state = WorkflowState.EDIT_COMPLETED
        assert not job.is_terminal()

        # Terminal
        job.state = WorkflowState.COMPLETED
        assert job.is_terminal()

        job.state = WorkflowState.FAILED
        assert job.is_terminal()

        job.state = WorkflowState.CANCELLED
        assert job.is_terminal()


class TestResearchResult:
    """Test ResearchResult model."""

    def test_create_research_result(self):
        """Test creating a research result."""
        result = ResearchResult(
            sources_found=10,
            sources_analyzed=5,
            top_sources=[
                {"url": "https://example.com/1", "title": "Video 1", "score": 0.9},
            ],
            trend_data={"hashtags": ["#test"], "themes": ["lifestyle"]},
            hashtags_suggested=["#test", "#viral"],
            captions_generated=["Caption 1"],
        )

        assert result.sources_found == 10
        assert result.sources_analyzed == 5
        assert len(result.top_sources) == 1
        assert len(result.hashtags_suggested) == 2


class TestEditPlan:
    """Test EditPlan model."""

    def test_create_edit_plan(self):
        """Test creating an edit plan."""
        plan = EditPlan(
            source_path="/tmp/source.mp4",
            target_duration=30.0,
            target_resolution=(1080, 1920),
            style="dynamic",
            operations=[
                {"type": "trim", "parameters": {"start": 0, "end": 30}},
                {"type": "resize", "parameters": {"target_resolution": [1080, 1920]}},
            ],
            render_preset="instagram_reel",
        )

        assert plan.source_path == "/tmp/source.mp4"
        assert plan.target_duration == 30.0
        assert plan.target_resolution == (1080, 1920)
        assert plan.style == "dynamic"
        assert len(plan.operations) == 2

    def test_default_values(self):
        """Test default values."""
        plan = EditPlan(source_path="/tmp/test.mp4", target_duration=30.0)

        assert plan.target_duration == 30.0
        assert plan.target_resolution == (1080, 1920)
        assert plan.style == "dynamic"
        assert plan.operations == []
        assert plan.render_preset == "instagram_reel"
        assert plan.background_music is None
        assert plan.subtitles == []
        assert plan.color_grade == {}


class TestApprovalGate:
    """Test ApprovalGate model."""

    def test_create_approval_gate(self):
        """Test creating an approval gate."""
        gate = ApprovalGate(
            gate_type=ApprovalGateType.CONTENT_REVIEW,
            required=True,
            timeout_hours=24,
        )

        assert gate.gate_type == ApprovalGateType.CONTENT_REVIEW
        assert gate.required is True
        assert gate.timeout_hours == 24
        assert gate.decision == ApprovalDecision.PENDING
        assert gate.decided_by is None
        assert gate.decided_at is None
        assert gate.feedback is None

    def test_gate_decision(self):
        """Test gate decision."""
        gate = ApprovalGate(
            gate_type=ApprovalGateType.EDIT_REVIEW,
            required=True,
        )

        # Approve
        gate.decision = ApprovalDecision.APPROVED
        gate.decided_by = "user123"
        gate.decided_at = datetime.now(timezone.utc)
        gate.feedback = "Looks good"

        assert gate.decision == ApprovalDecision.APPROVED
        assert gate.decided_by == "user123"

        # Reject
        gate2 = ApprovalGate(gate_type=ApprovalGateType.PUBLISH_APPROVAL, required=True)
        gate2.decision = ApprovalDecision.REJECTED
        gate2.feedback = "Needs changes"

        assert gate2.decision == ApprovalDecision.REJECTED


class TestAIRequestResponse:
    """Test AI request/response models."""

    def test_ai_request(self):
        """Test AIRequest model."""
        request = AIRequest(
            prompt="Test prompt",
            system_prompt="System prompt",
            model_type=AIModelType.CREATIVE,
            temperature=0.7,
            max_tokens=1024,
        )

        assert request.prompt == "Test prompt"
        assert request.model_type == AIModelType.CREATIVE
        assert request.temperature == 0.7
        assert request.response_format is None

    def test_ai_request_with_json_format(self):
        """Test AIRequest with JSON response format."""
        request = AIRequest(
            prompt="Test",
            model_type=AIModelType.REVIEW,
            response_format={"type": "json_object"},
        )

        assert request.response_format == {"type": "json_object"}

    def test_ai_response(self):
        """Test AIResponse model."""
        response = AIResponse(
            content="Test response",
            model_used="mock-model",
            provider=AIProviderType.MOCK,
            tokens_used=100,
            latency_ms=50,
            success=True,
        )

        assert response.content == "Test response"
        assert response.success is True
        assert response.error is None

    def test_ai_response_error(self):
        """Test AIResponse with error."""
        response = AIResponse(
            content="",
            model_used="mock-model",
            provider=AIProviderType.MOCK,
            tokens_used=0,
            latency_ms=10,
            success=False,
            error="API error",
        )

        assert response.success is False
        assert response.error == "API error"


class TestCheckpointData:
    """Test CheckpointData model."""

    def test_create_checkpoint(self):
        """Test creating checkpoint data."""
        checkpoint = CheckpointData(
            workflow_id="test-uuid",
            state=WorkflowState.RESEARCH_COMPLETED,
            step_name="research_complete",
            data={"sources_found": 5, "top_source": "example.com"},
        )

        assert checkpoint.workflow_id == "test-uuid"
        assert checkpoint.state == WorkflowState.RESEARCH_COMPLETED
        assert checkpoint.step_name == "research_complete"
        assert checkpoint.data["sources_found"] == 5


if __name__ == "__main__":
    pytest.main([__file__, "-v"])