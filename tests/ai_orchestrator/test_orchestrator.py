"""Tests for AI Orchestrator main entry point."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone, timedelta

from backend.ai_orchestrator.orchestrator import AIOrchestrator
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
)
from backend.ai_orchestrator.config import AIOrchestratorConfig, AIProviderSettings, AIProviderType as ConfigAIProviderType
from backend.ai_orchestrator.interfaces import AIProviderFactory, MockAIProvider
from backend.ai_orchestrator.state_manager import StateManager


@pytest.fixture
def test_config(tmp_path):
    """Create test configuration."""
    db_path = tmp_path / "test_orchestrator.db"

    config = AIOrchestratorConfig(
        default_provider=ConfigAIProviderType.MOCK,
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
            ConfigAIProviderType.MOCK: AIProviderSettings(
                provider_type=ConfigAIProviderType.MOCK,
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
def orchestrator(test_config):
    """Create an AIOrchestrator instance."""
    AIProviderFactory.reset()
    return AIOrchestrator(test_config)


@pytest.fixture
def sample_job():
    """Create a sample job."""
    return OrchestratorJob(
        account_token_id="acc_123",
        target_account="testuser",
        content_keywords=["lifestyle", "tips"],
        content_category="lifestyle",
    )


class TestAIOrchestrator:
    """Test AIOrchestrator main class."""

    def test_init(self, orchestrator, test_config):
        """Test orchestrator initialization."""
        assert orchestrator.config == test_config
        assert orchestrator.state_manager is not None
        assert orchestrator.planner is not None
        assert orchestrator.provider is not None

    @pytest.mark.asyncio
    async def test_submit_job(self, orchestrator, sample_job):
        """Test submitting a new job."""
        job = await orchestrator.submit_job(sample_job)

        assert job is not None
        assert job.id is not None
        assert job.job_uuid == sample_job.job_uuid
        assert job.state == WorkflowState.INITIALIZED

    @pytest.mark.asyncio
    async def test_submit_job_with_schedule(self, orchestrator, sample_job):
        """Test submitting a job with scheduled time."""
        scheduled_time = datetime.now(timezone.utc) + timedelta(hours=1)
        sample_job.scheduled_time = scheduled_time

        job = await orchestrator.submit_job(sample_job)

        assert job.scheduled_time == scheduled_time
        assert job.state == WorkflowState.INITIALIZED

    @pytest.mark.asyncio
    async def test_get_job(self, orchestrator, sample_job):
        """Test getting a job."""
        created = await orchestrator.submit_job(sample_job)

        retrieved = await orchestrator.get_job(created.job_uuid)

        assert retrieved is not None
        assert retrieved.job_uuid == created.job_uuid

    @pytest.mark.asyncio
    async def test_cancel_job(self, orchestrator, sample_job):
        """Test cancelling a job."""
        created = await orchestrator.submit_job(sample_job)

        success = await orchestrator.cancel_job(created.job_uuid, "User requested")

        assert success is True

        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.CANCELLED

    @pytest.mark.asyncio
    async def test_cancel_job_not_found(self, orchestrator):
        """Test cancelling non-existent job."""
        success = await orchestrator.cancel_job("non-existent", "Test")
        assert success is False

    @pytest.mark.asyncio
    async def test_retry_job(self, orchestrator, sample_job):
        """Test retrying a failed job."""
        created = await orchestrator.submit_job(sample_job)

        # Mark as failed
        await orchestrator.state_manager.mark_failed(
            created,
            error_message="Test error",
            error_code="TEST",
            recovery_action=RecoveryAction.RETRY,
        )

        # Retry
        success = await orchestrator.retry_job(created.job_uuid)

        assert success is True

        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.RESEARCH_PENDING
        assert job.retry_count == 1

    @pytest.mark.asyncio
    async def test_retry_job_not_failed(self, orchestrator, sample_job):
        """Test retrying a non-failed job."""
        created = await orchestrator.submit_job(sample_job)

        success = await orchestrator.retry_job(created.job_uuid)

        assert success is False

    @pytest.mark.asyncio
    async def test_process_approval_approve(self, orchestrator, sample_job):
        """Test processing approval - approve."""
        created = await orchestrator.submit_job(sample_job)

        # Move to approval pending
        orchestrator.state_manager.force_transition(created, WorkflowState.APPROVAL_PENDING, reason="testing")

        # Process approval
        result = await orchestrator.process_approval(created.job_uuid, True, "user123", "Looks good")

        assert result is True

        job = await orchestrator.get_job(created.job_uuid)
        # Should advance to next gate or APPROVED
        assert job.current_gate_index >= 1

    @pytest.mark.asyncio
    async def test_process_approval_reject(self, orchestrator, sample_job):
        """Test processing approval - reject."""
        created = await orchestrator.submit_job(sample_job)

        # Move to approval pending
        orchestrator.state_manager.force_transition(created, WorkflowState.APPROVAL_PENDING, reason="testing")

        # Process rejection
        result = await orchestrator.process_approval(created.job_uuid, False, "user123", "Needs changes")

        assert result is True

        job = await orchestrator.get_job(created.job_uuid)
        # Should rollback based on gate type
        assert job.state in [WorkflowState.RESEARCH_PENDING, WorkflowState.EDIT_PENDING, WorkflowState.APPROVAL_PENDING]

    @pytest.mark.asyncio
    async def test_process_approval_job_not_found(self, orchestrator):
        """Test processing approval for non-existent job."""
        result = await orchestrator.process_approval("non-existent", True, "user123")
        assert result is False

    @pytest.mark.asyncio
    async def test_recover_job(self, orchestrator, sample_job):
        """Test job recovery."""
        created = await orchestrator.submit_job(sample_job)

        # Mark as failed
        await orchestrator.state_manager.mark_failed(
            created,
            error_message="Test error",
            error_code="TEST",
            recovery_action=RecoveryAction.RETRY,
        )

        # Recover
        success = await orchestrator.recover_job(created.job_uuid, RecoveryAction.RETRY)

        assert success is True

        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.RESEARCH_PENDING

    @pytest.mark.asyncio
    async def test_recover_job_manual(self, orchestrator, sample_job):
        """Test job recovery with manual intervention."""
        created = await orchestrator.submit_job(sample_job)

        await orchestrator.state_manager.mark_failed(
            created,
            error_message="Test error",
            error_code="TEST",
            recovery_action=RecoveryAction.MANUAL_INTERVENTION,
        )

        success = await orchestrator.recover_job(created.job_uuid, RecoveryAction.MANUAL_INTERVENTION)

        assert success is True

        job = await orchestrator.get_job(created.job_uuid)
        assert job.metadata.get("requires_manual_intervention") is True


class TestWorkflowExecution:
    """Test workflow execution."""

    @pytest.mark.asyncio
    async def test_run_workflow_full_success(self, orchestrator, sample_job):
        """Test running full workflow successfully."""
        # Mock external callbacks
        research_callback = AsyncMock(return_value=ResearchResult(
            sources_found=5,
            sources_analyzed=3,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        ))

        edit_callback = AsyncMock(return_value=EditResult(
            success=True,
            output_path="/tmp/edited.mp4",
            duration_seconds=30.0,
            file_size_bytes=1024*1024,
        ))

        publish_callback = AsyncMock(return_value=PublishResult(
            success=True,
            media_id="media_123",
            media_url="https://instagram.com/p/abc",
        ))

        # Mock approval callback to auto-approve
        approval_callback = AsyncMock(return_value=ApprovalDecision.APPROVED)

        orchestrator.register_research_callback(research_callback)
        orchestrator.register_edit_callback(edit_callback)
        orchestrator.register_publish_callback(publish_callback)
        orchestrator.register_approval_callback(approval_callback)

        # Submit and run
        created = await orchestrator.submit_job(sample_job)

        # Run workflow
        result = await orchestrator.run_workflow(created.job_uuid)

        assert result is True

        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.COMPLETED
        assert job.research_result is not None
        assert job.edit_result is not None
        assert job.publish_result is not None

    @pytest.mark.asyncio
    async def test_run_workflow_research_fails(self, orchestrator, sample_job):
        """Test workflow when research fails."""
        research_callback = AsyncMock(return_value=None)  # Failure

        orchestrator.register_research_callback(research_callback)

        created = await orchestrator.submit_job(sample_job)

        result = await orchestrator.run_workflow(created.job_uuid)

        assert result is False

        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.RESEARCH_FAILED

    @pytest.mark.asyncio
    async def test_run_workflow_edit_fails(self, orchestrator, sample_job):
        """Test workflow when edit fails."""
        research_callback = AsyncMock(return_value=ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        ))

        edit_callback = AsyncMock(return_value=EditResult(success=False, error="Edit failed"))

        orchestrator.register_research_callback(research_callback)
        orchestrator.register_edit_callback(edit_callback)

        created = await orchestrator.submit_job(sample_job)

        result = await orchestrator.run_workflow(created.job_uuid)

        assert result is False

        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.EDIT_FAILED

    @pytest.mark.asyncio
    async def test_run_workflow_publish_fails(self, orchestrator, sample_job):
        """Test workflow when publish fails."""
        research_callback = AsyncMock(return_value=ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        ))

        edit_callback = AsyncMock(return_value=EditResult(
            success=True,
            output_path="/tmp/edited.mp4",
            duration_seconds=30.0,
        ))

        publish_callback = AsyncMock(return_value=PublishResult(success=False, error_message="Publish failed"))

        approval_callback = AsyncMock(return_value=ApprovalDecision.APPROVED)
        orchestrator.register_approval_callback(approval_callback)

        orchestrator.register_research_callback(research_callback)
        orchestrator.register_edit_callback(edit_callback)
        orchestrator.register_publish_callback(publish_callback)

        created = await orchestrator.submit_job(sample_job)

        result = await orchestrator.run_workflow(created.job_uuid)

        assert result is False

        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.PUBLISH_FAILED


class TestScheduledJobs:
    """Test scheduled job processing."""

    @pytest.mark.asyncio
    async def test_process_scheduled_jobs(self, orchestrator, sample_job):
        """Test processing scheduled jobs that are due."""
        # Create a job scheduled in the past
        sample_job.scheduled_time = datetime.now(timezone.utc) - timedelta(hours=1)

        created = await orchestrator.submit_job(sample_job)

        # Process scheduled
        count = await orchestrator.process_scheduled_jobs()

        assert count >= 1

        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.RESEARCH_PENDING  # Should have started

    @pytest.mark.asyncio
    async def test_process_scheduled_jobs_future(self, orchestrator, sample_job):
        """Test processing scheduled jobs not yet due."""
        # Create a job scheduled in the future
        sample_job.scheduled_time = datetime.now(timezone.utc) + timedelta(hours=1)

        created = await orchestrator.submit_job(sample_job)

        count = await orchestrator.process_scheduled_jobs()

        # Should not process future jobs
        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.INITIALIZED

    @pytest.mark.asyncio
    async def test_process_scheduled_jobs_none(self, orchestrator):
        """Test processing when no scheduled jobs."""
        count = await orchestrator.process_scheduled_jobs()
        assert count == 0


class TestRecoveryAndStaleJobs:
    """Test recovery and stale job handling."""

    @pytest.mark.asyncio
    async def test_recover_stale_jobs(self, orchestrator, sample_job):
        """Test recovering stale jobs."""
        created = await orchestrator.submit_job(sample_job)

        # Make it look stale
        created.updated_at = datetime.now(timezone.utc) - timedelta(hours=48)
        created.state = WorkflowState.RESEARCH_PENDING
        await orchestrator.state_manager.update_job(created)

        # Recover
        count = await orchestrator.recover_stale_jobs(max_age_hours=24)

        assert count >= 1

        job = await orchestrator.get_job(created.job_uuid)
        # Should be recovered to a pending state
        assert job.state in [WorkflowState.RESEARCH_PENDING, WorkflowState.INITIALIZED]

    @pytest.mark.asyncio
    async def test_recover_failed_jobs(self, orchestrator, sample_job):
        """Test recovering failed jobs."""
        created = await orchestrator.submit_job(sample_job)

        await orchestrator.state_manager.mark_failed(
            created,
            error_message="Test error",
            error_code="TEST",
            recovery_action=RecoveryAction.RETRY,
        )

        count = await orchestrator.recover_failed_jobs()

        assert count >= 1

        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.RESEARCH_PENDING


class TestCallbacks:
    """Test callback registration."""

    def test_register_research_callback(self, orchestrator):
        """Test registering research callback."""
        callback = AsyncMock()
        orchestrator.register_research_callback(callback)

        assert orchestrator._research_callback is callback

    def test_register_edit_callback(self, orchestrator):
        """Test registering edit callback."""
        callback = AsyncMock()
        orchestrator.register_edit_callback(callback)

        assert orchestrator._edit_callback is callback

    def test_register_publish_callback(self, orchestrator):
        """Test registering publish callback."""
        callback = AsyncMock()
        orchestrator.register_publish_callback(callback)

        assert orchestrator._publish_callback is callback


class TestJobQueries:
    """Test job query methods."""

    @pytest.mark.asyncio
    async def test_list_jobs(self, orchestrator, sample_job):
        """Test listing jobs."""
        await orchestrator.submit_job(sample_job)

        # Create another
        job2 = OrchestratorJob(account_token_id="acc2", target_account="user2", content_keywords=["test"])
        await orchestrator.submit_job(job2)

        jobs = await orchestrator.list_jobs(limit=10)

        assert len(jobs) >= 2

    @pytest.mark.asyncio
    async def test_list_jobs_by_state(self, orchestrator, sample_job):
        """Test listing jobs by state."""
        await orchestrator.submit_job(sample_job)

        job2 = OrchestratorJob(account_token_id="acc2", target_account="user2", content_keywords=["test"])
        await orchestrator.submit_job(job2)
        # Move job2 to completed
        orchestrator.state_manager.transition_state(job2, WorkflowState.RESEARCH_PENDING)
        orchestrator.state_manager.transition_state(job2, WorkflowState.RESEARCH_RUNNING)
        orchestrator.state_manager.transition_state(job2, WorkflowState.RESEARCH_COMPLETED)
        orchestrator.state_manager.transition_state(job2, WorkflowState.EDIT_PENDING)
        orchestrator.state_manager.transition_state(job2, WorkflowState.EDIT_RUNNING)
        orchestrator.state_manager.transition_state(job2, WorkflowState.EDIT_COMPLETED)
        orchestrator.state_manager.transition_state(job2, WorkflowState.APPROVAL_PENDING)
        orchestrator.state_manager.transition_state(job2, WorkflowState.APPROVED)
        orchestrator.state_manager.transition_state(job2, WorkflowState.PUBLISH_PENDING)
        orchestrator.state_manager.transition_state(job2, WorkflowState.PUBLISH_RUNNING)
        orchestrator.state_manager.transition_state(job2, WorkflowState.PUBLISH_COMPLETED)
        await orchestrator.state_manager.mark_completed(job2)

        completed = await orchestrator.list_jobs(state=WorkflowState.COMPLETED)
        initialized = await orchestrator.list_jobs(state=WorkflowState.INITIALIZED)

        assert len(completed) >= 1
        assert len(initialized) >= 1

    @pytest.mark.asyncio
    async def test_get_stats(self, orchestrator, sample_job):
        """Test getting statistics."""
        await orchestrator.submit_job(sample_job)

        stats = await orchestrator.get_stats()

        assert "total_jobs" in stats
        assert "by_state" in stats
        assert stats["total_jobs"] >= 1


class TestIntegration:
    """Integration tests for complete workflow."""

    @pytest.mark.asyncio
    async def test_complete_workflow_with_approvals(self, orchestrator, sample_job):
        """Test complete workflow including approval gates."""
        # Mock callbacks
        research_callback = AsyncMock(return_value=ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        ))

        edit_callback = AsyncMock(return_value=EditResult(
            success=True,
            output_path="/tmp/edited.mp4",
            duration_seconds=30.0,
        ))

        publish_callback = AsyncMock(return_value=PublishResult(
            success=True,
            media_id="media_123",
            media_url="https://instagram.com/p/abc",
        ))

        orchestrator.register_research_callback(research_callback)
        orchestrator.register_edit_callback(edit_callback)
        orchestrator.register_publish_callback(publish_callback)

        # Submit job
        created = await orchestrator.submit_job(sample_job)

        # Run workflow (should stop at approval pending)
        result = await orchestrator.run_workflow(created.job_uuid)

        # Workflow should reach APPROVAL_PENDING
        job = await orchestrator.get_job(created.job_uuid)
        assert job.state == WorkflowState.APPROVAL_PENDING

        # Approve all gates
        while job.state == WorkflowState.APPROVAL_PENDING:
            await orchestrator.process_approval(job.job_uuid, True, "user123")
            job = await orchestrator.get_job(job.job_uuid)

        # Should now be APPROVED
        assert job.state == WorkflowState.APPROVED

        # Run workflow again to complete
        result = await orchestrator.run_workflow(job.job_uuid)

        assert result is True

        final_job = await orchestrator.get_job(job.job_uuid)
        assert final_job.state == WorkflowState.COMPLETED


if __name__ == "__main__":
    pytest.main([__file__, "-v"])