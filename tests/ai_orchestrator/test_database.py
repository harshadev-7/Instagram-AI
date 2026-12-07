"""Tests for AI Orchestrator database module."""

import pytest
import json
from datetime import datetime, timezone
from pathlib import Path

from backend.ai_orchestrator.database import (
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
from backend.ai_orchestrator.models import (
    OrchestratorJob,
    OrchestratorJobConfig,
    WorkflowState,
    ResearchResult,
    EditPlan,
    EditResult,
    PublishResult,
    ApprovalGate,
    ApprovalGateType,
    ApprovalDecision,
    CheckpointData,
    AIModelType,
)
from backend.ai_orchestrator.config import AIOrchestratorConfig, AIProviderType, AIProviderSettings


@pytest.fixture
def test_config(tmp_path):
    """Create test configuration with temporary database."""
    db_path = tmp_path / "test_orchestrator.db"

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

    # Initialize database
    initialize_database(config)

    yield config

    # Cleanup
    close_connection()


@pytest.fixture
def sample_job(test_config):
    """Create a sample job."""
    job_config = OrchestratorJobConfig(
        account_token_id="acc_123",
        target_account="testuser",
        content_keywords=["lifestyle", "tips"],
        content_category="lifestyle",
        metadata={"test": True},
    )

    job = OrchestratorJob(
        account_token_id=job_config.account_token_id,
        target_account=job_config.target_account,
        content_keywords=job_config.content_keywords,
        content_category=job_config.content_category,
        metadata=job_config.metadata,
    )

    return job


@pytest.fixture
def created_job(test_config, sample_job):
    """Create and persist a job."""
    job = create_job(sample_job, test_config)
    return job


class TestDatabaseInitialization:
    """Test database initialization."""

    def test_initialize_database_creates_tables(self, test_config):
        """Test that database tables are created."""
        # Tables should be created by initialize_database
        # We can verify by creating a job
        job = OrchestratorJob(
            account_token_id="test",
            target_account="test",
            content_keywords=["test"],
        )

        created = create_job(job, test_config)
        assert created.id is not None
        assert created.job_uuid == job.job_uuid

    def test_wal_mode_enabled(self, test_config):
        """Test that WAL mode is enabled."""
        import sqlite3

        conn = sqlite3.connect(test_config.database_path)
        cursor = conn.cursor()
        cursor.execute("PRAGMA journal_mode")
        mode = cursor.fetchone()[0]
        conn.close()

        assert mode.lower() == "wal"

    def test_schema_version(self, test_config):
        """Test schema version tracking."""
        import sqlite3

        conn = sqlite3.connect(test_config.database_path)
        cursor = conn.cursor()
        cursor.execute("SELECT version FROM schema_version ORDER BY version DESC LIMIT 1")
        version = cursor.fetchone()
        conn.close()

        assert version is not None
        assert version[0] == 1


class TestJobCRUD:
    """Test job CRUD operations."""

    def test_create_job(self, test_config, sample_job):
        """Test creating a job."""
        created = create_job(sample_job, test_config)

        assert created.id is not None
        assert created.job_uuid == sample_job.job_uuid
        assert created.account_token_id == "acc_123"
        assert created.target_account == "testuser"
        assert created.content_keywords == ["lifestyle", "tips"]
        assert created.state == WorkflowState.INITIALIZED
        assert created.created_at is not None

    def test_get_job(self, test_config, created_job):
        """Test getting a job by UUID."""
        job = get_job(created_job.job_uuid, test_config)

        assert job is not None
        assert job.job_uuid == created_job.job_uuid
        assert job.id == created_job.id
        assert job.account_token_id == "acc_123"
        assert job.target_account == "testuser"

    def test_get_job_not_found(self, test_config):
        """Test getting non-existent job."""
        job = get_job("non-existent-uuid", test_config)
        assert job is None

    def test_get_job_by_id(self, test_config, created_job):
        """Test getting a job by database ID."""
        job = get_job_by_id(created_job.id, test_config)

        assert job is not None
        assert job.id == created_job.id
        assert job.job_uuid == created_job.job_uuid

    def test_update_job(self, test_config, created_job):
        """Test updating a job."""
        created_job.state = WorkflowState.RESEARCH_PENDING
        created_job.content_keywords = ["updated"]
        created_job.metadata["updated"] = True

        success = update_job(created_job, test_config)
        assert success is True

        # Verify update
        updated = get_job(created_job.job_uuid, test_config)
        assert updated.state == WorkflowState.RESEARCH_PENDING
        assert updated.content_keywords == ["updated"]
        assert updated.metadata.get("updated") is True

    def test_update_job_not_found(self, test_config):
        """Test updating non-existent job."""
        job = OrchestratorJob(
            account_token_id="test",
            target_account="test",
            content_keywords=["test"],
        )
        job.id = 99999  # Non-existent ID

        success = update_job(job, test_config)
        assert success is False

    def test_delete_job(self, test_config, created_job):
        """Test deleting a job."""
        success = delete_job(created_job.job_uuid, test_config)
        assert success is True

        # Verify deletion
        job = get_job(created_job.job_uuid, test_config)
        assert job is None

    def test_delete_job_not_found(self, test_config):
        """Test deleting non-existent job."""
        success = delete_job("non-existent-uuid", test_config)
        assert success is False


class TestJobQueries:
    """Test job query operations."""

    def test_list_jobs(self, test_config, created_job):
        """Test listing jobs."""
        jobs = list_jobs(config=test_config)

        assert len(jobs) >= 1
        assert any(j.job_uuid == created_job.job_uuid for j in jobs)

    def test_list_jobs_with_limit(self, test_config):
        """Test listing jobs with limit."""
        # Create multiple jobs
        for i in range(5):
            job = OrchestratorJob(
                account_token_id=f"acc_{i}",
                target_account=f"user{i}",
                content_keywords=["test"],
            )
            create_job(job, test_config)

        jobs = list_jobs(config=test_config, limit=3)
        assert len(jobs) == 3

    def test_list_jobs_with_offset(self, test_config):
        """Test listing jobs with offset."""
        # Create multiple jobs
        for i in range(5):
            job = OrchestratorJob(
                account_token_id=f"acc_{i}",
                target_account=f"user{i}",
                content_keywords=["test"],
            )
            create_job(job, test_config)

        jobs_page1 = list_jobs(config=test_config, limit=2, offset=0)
        jobs_page2 = list_jobs(config=test_config, limit=2, offset=2)

        assert len(jobs_page1) == 2
        assert len(jobs_page2) == 2
        assert jobs_page1[0].job_uuid != jobs_page2[0].job_uuid

    def test_get_jobs_by_state(self, test_config):
        """Test getting jobs by state."""
        # Create jobs in different states
        job1 = OrchestratorJob(account_token_id="a1", target_account="u1", content_keywords=["t"])
        job1.state = WorkflowState.INITIALIZED
        create_job(job1, test_config)

        job2 = OrchestratorJob(account_token_id="a2", target_account="u2", content_keywords=["t"])
        job2.state = WorkflowState.RESEARCH_PENDING
        create_job(job2, test_config)

        job3 = OrchestratorJob(account_token_id="a3", target_account="u3", content_keywords=["t"])
        job3.state = WorkflowState.COMPLETED
        create_job(job3, test_config)

        initialized = get_jobs_by_state([WorkflowState.INITIALIZED], test_config)
        pending = get_jobs_by_state([WorkflowState.RESEARCH_PENDING], test_config)
        completed = get_jobs_by_state([WorkflowState.COMPLETED], test_config)
        multi = get_jobs_by_state([WorkflowState.INITIALIZED, WorkflowState.COMPLETED], test_config)

        assert len(initialized) >= 1
        assert len(pending) >= 1
        assert len(completed) >= 1
        assert len(multi) >= 2

    def test_get_pending_jobs(self, test_config):
        """Test getting pending (non-terminal) jobs."""
        # Create terminal job
        job1 = OrchestratorJob(account_token_id="a1", target_account="u1", content_keywords=["t"])
        job1.state = WorkflowState.COMPLETED
        create_job(job1, test_config)

        # Create non-terminal job
        job2 = OrchestratorJob(account_token_id="a2", target_account="u2", content_keywords=["t"])
        job2.state = WorkflowState.RESEARCH_PENDING
        create_job(job2, test_config)

        pending = get_pending_jobs(test_config)

        assert len(pending) >= 1
        assert all(not j.is_terminal() for j in pending)

    def test_get_scheduled_jobs(self, test_config):
        """Test getting scheduled jobs."""
        from datetime import datetime, timedelta

        # Create past scheduled job (due)
        job1 = OrchestratorJob(account_token_id="a1", target_account="u1", content_keywords=["t"])
        job1.scheduled_time = datetime.now(timezone.utc) - timedelta(hours=1)
        job1.state = WorkflowState.INITIALIZED
        create_job(job1, test_config)

        # Create future scheduled job (not due)
        job2 = OrchestratorJob(account_token_id="a2", target_account="u2", content_keywords=["t"])
        job2.scheduled_time = datetime.now(timezone.utc) + timedelta(hours=1)
        job2.state = WorkflowState.INITIALIZED
        create_job(job2, test_config)

        # Create unscheduled job
        job3 = OrchestratorJob(account_token_id="a3", target_account="u3", content_keywords=["t"])
        job3.state = WorkflowState.INITIALIZED
        create_job(job3, test_config)

        due_jobs = get_scheduled_jobs(test_config)

        # Should only get past-due jobs
        assert len(due_jobs) >= 1
        assert all(j.scheduled_time and j.scheduled_time <= datetime.now(timezone.utc) for j in due_jobs)


class TestJobWithResults:
    """Test jobs with phase results."""

    def test_job_with_research_result(self, test_config):
        """Test job with research result."""
        job = OrchestratorJob(
            account_token_id="acc",
            target_account="user",
            content_keywords=["test"],
        )
        job.research_result = ResearchResult(
            sources_found=5,
            sources_analyzed=3,
            top_sources=[{"url": "http://example.com", "title": "Test", "score": 0.9}],
            hashtags_suggested=["#test"],
            captions_generated=["Caption"],
        )

        created = create_job(job, test_config)
        retrieved = get_job(created.job_uuid, test_config)

        assert retrieved.research_result is not None
        assert retrieved.research_result.sources_found == 5
        assert len(retrieved.research_result.top_sources) == 1

    def test_job_with_edit_plan(self, test_config):
        """Test job with edit plan."""
        job = OrchestratorJob(
            account_token_id="acc",
            target_account="user",
            content_keywords=["test"],
        )
        job.edit_plan = EditPlan(
            source_path="/tmp/video.mp4",
            target_duration=30.0,
            operations=[{"type": "trim", "parameters": {"start": 0, "end": 30}}],
        )

        created = create_job(job, test_config)
        retrieved = get_job(created.job_uuid, test_config)

        assert retrieved.edit_plan is not None
        assert retrieved.edit_plan.source_path == "/tmp/video.mp4"
        assert len(retrieved.edit_plan.operations) == 1

    def test_job_with_edit_result(self, test_config):
        """Test job with edit result."""
        job = OrchestratorJob(
            account_token_id="acc",
            target_account="user",
            content_keywords=["test"],
        )
        job.edit_result = EditResult(
            success=True,
            output_path="/tmp/edited.mp4",
            duration_seconds=30.0,
            file_size_bytes=1024*1024,
        )

        created = create_job(job, test_config)
        retrieved = get_job(created.job_uuid, test_config)

        assert retrieved.edit_result is not None
        assert retrieved.edit_result.success is True
        assert retrieved.edit_result.output_path == "/tmp/edited.mp4"

    def test_job_with_publish_result(self, test_config):
        """Test job with publish result."""
        job = OrchestratorJob(
            account_token_id="acc",
            target_account="user",
            content_keywords=["test"],
        )
        job.publish_result = PublishResult(
            success=True,
            media_id="media_123",
            media_url="https://instagram.com/p/abc",
        )

        created = create_job(job, test_config)
        retrieved = get_job(created.job_uuid, test_config)

        assert retrieved.publish_result is not None
        assert retrieved.publish_result.success is True
        assert retrieved.publish_result.media_id == "media_123"

    def test_job_with_approval_gates(self, test_config):
        """Test job with approval gates."""
        job = OrchestratorJob(
            account_token_id="acc",
            target_account="user",
            content_keywords=["test"],
        )
        job.approval_gates = [
            ApprovalGate(gate_type=ApprovalGateType.CONTENT_REVIEW, required=True),
            ApprovalGate(gate_type=ApprovalGateType.EDIT_REVIEW, required=True),
        ]

        created = create_job(job, test_config)
        retrieved = get_job(created.job_uuid, test_config)

        assert len(retrieved.approval_gates) == 2
        assert retrieved.approval_gates[0].gate_type == ApprovalGateType.CONTENT_REVIEW
        assert retrieved.approval_gates[1].gate_type == ApprovalGateType.EDIT_REVIEW


class TestCheckpoints:
    """Test checkpoint operations."""

    def test_save_checkpoint(self, test_config, created_job):
        """Test saving a checkpoint."""
        checkpoint = CheckpointData(
            workflow_id=created_job.job_uuid,
            state=WorkflowState.RESEARCH_COMPLETED,
            step_name="research_complete",
            data={"sources_found": 5, "top_source": "example.com"},
        )

        save_checkpoint(created_job.id, checkpoint, test_config)

        # Retrieve checkpoints
        checkpoints = get_checkpoints(created_job.id, test_config)
        assert len(checkpoints) == 1
        assert checkpoints[0].step_name == "research_complete"
        assert checkpoints[0].data["sources_found"] == 5

    def test_get_checkpoints(self, test_config, created_job):
        """Test getting all checkpoints for a job."""
        # Save multiple checkpoints
        for i, step in enumerate(["research", "edit", "publish"]):
            checkpoint = CheckpointData(
                workflow_id=created_job.job_uuid,
                state=WorkflowState.RESEARCH_COMPLETED,
                step_name=f"{step}_complete",
                data={"step": i},
            )
            save_checkpoint(created_job.id, checkpoint, test_config)

        checkpoints = get_checkpoints(created_job.id, test_config)
        assert len(checkpoints) == 3

    def test_get_latest_checkpoint(self, test_config, created_job):
        """Test getting the latest checkpoint."""
        for step in ["research", "edit"]:
            checkpoint = CheckpointData(
                workflow_id=created_job.job_uuid,
                state=WorkflowState.RESEARCH_COMPLETED,
                step_name=f"{step}_complete",
                data={"step": step},
            )
            save_checkpoint(created_job.id, checkpoint, test_config)

        latest = get_latest_checkpoint(created_job.id, test_config)

        assert latest is not None
        assert latest.step_name == "edit_complete"

    def test_get_latest_checkpoint_none(self, test_config, created_job):
        """Test getting latest checkpoint when none exist."""
        latest = get_latest_checkpoint(created_job.id, test_config)
        assert latest is None


class TestStatistics:
    """Test statistics functions."""

    def test_get_stats(self, test_config, created_job):
        """Test getting statistics."""
        # Add a few more jobs in different states
        for state in [WorkflowState.RESEARCH_PENDING, WorkflowState.COMPLETED, WorkflowState.FAILED]:
            job = OrchestratorJob(account_token_id=f"acc_{state.value}", target_account="u", content_keywords=["t"])
            job.state = state
            create_job(job, test_config)

        stats = get_stats(test_config)

        assert "total_jobs" in stats
        assert "by_state" in stats
        assert stats["total_jobs"] >= 4
        assert WorkflowState.INITIALIZED.value in stats["by_state"]
        assert WorkflowState.COMPLETED.value in stats["by_state"]

    def test_cleanup_old_jobs(self, test_config):
        """Test cleaning up old jobs."""
        from datetime import datetime, timedelta

        # Create old completed job
        old_job = OrchestratorJob(account_token_id="old", target_account="user", content_keywords=["t"])
        old_job.state = WorkflowState.COMPLETED
        old_job.completed_at = datetime.now(timezone.utc) - timedelta(days=40)
        create_job(old_job, test_config)

        # Create recent completed job
        recent_job = OrchestratorJob(account_token_id="recent", target_account="user", content_keywords=["t"])
        recent_job.state = WorkflowState.COMPLETED
        recent_job.completed_at = datetime.now(timezone.utc) - timedelta(days=5)
        create_job(recent_job, test_config)

        # Create old failed job
        old_failed = OrchestratorJob(account_token_id="oldfail", target_account="user", content_keywords=["t"])
        old_failed.state = WorkflowState.FAILED
        old_failed.completed_at = datetime.now(timezone.utc) - timedelta(days=40)
        create_job(old_failed, test_config)

        # Cleanup jobs older than 30 days
        deleted = cleanup_old_jobs(30, test_config)

        assert deleted >= 2  # old_job and old_failed

        # Verify recent job still exists
        assert get_job(recent_job.job_uuid, test_config) is not None

        # Verify old jobs are gone
        assert get_job(old_job.job_uuid, test_config) is None
        assert get_job(old_failed.job_uuid, test_config) is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])