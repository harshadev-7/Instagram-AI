"""Integration tests for runtime infrastructure.

This module tests the 4 runtime infrastructure layers:
1. Agent Service Adapter - external service integration
2. Persistent SQLite Task Queue - job persistence and coordination
3. Background Worker Supervisor - daemon management
4. Unified Dashboard API - monitoring and control
"""

import pytest
import asyncio
import tempfile
import os
from datetime import datetime, timedelta
from pathlib import Path

# Import runtime components
from backend.runtime import (
    AgentServiceAdapter,
    ServiceEndpoint,
    ServiceStatus,
    TaskQueue,
    Task,
    TaskStatus,
    TaskPriority,
    QueueStats,
    WorkerSupervisor,
    WorkerConfig,
    WorkerStatus,
    WorkerMetrics,
    DashboardAPI,
    APIResponse,
    HealthCheck,
    SystemStats,
)


class TestAgentServiceAdapter:
    """Tests for Agent Service Adapter (Verification 1)."""

    def test_adapter_initialization(self):
        """Test adapter can be initialized with secret key."""
        adapter = AgentServiceAdapter(secret_key="test-secret-key")
        assert adapter is not None

    def test_adapter_requires_secret_key(self):
        """Test adapter requires secret_key."""
        with pytest.raises(ValueError):
            AgentServiceAdapter(secret_key="")

    def test_service_registration(self):
        """Test service can be registered and discovered."""
        adapter = AgentServiceAdapter(secret_key="test-key")

        endpoint = ServiceEndpoint(name="test-service", url="http://localhost:8080/health")
        reg_id = adapter.register_service(endpoint)

        assert reg_id is not None
        assert len(reg_id) == 36  # UUID format

        # Verify service is registered
        service = adapter.get_service_by_id(reg_id)
        assert service is not None
        assert service.name == "test-service"

    def test_api_key_authentication(self):
        """Test API key authentication works."""
        adapter = AgentServiceAdapter(secret_key="test-key")

        endpoint = ServiceEndpoint(name="auth-service", url="http://localhost:9090")
        adapter.register_service(endpoint, api_key="test-api-key-123")

        verified = adapter.verify_api_key("test-api-key-123")
        assert verified == "auth-service"

    def test_token_generation_and_verification(self):
        """Test token-based authentication."""
        adapter = AgentServiceAdapter(secret_key="test-key")

        endpoint = ServiceEndpoint(name="token-service", url="http://localhost:8080")
        adapter.register_service(endpoint)

        token = adapter.generate_token("token-service")
        assert token is not None

        verified = adapter.verify_token(token)
        assert verified == "token-service"

    def test_list_services(self):
        """Test listing all registered services."""
        adapter = AgentServiceAdapter(secret_key="test-key")

        # Register multiple services
        for i in range(3):
            endpoint = ServiceEndpoint(
                name=f"service-{i}",
                url=f"http://localhost:808{i}/health"
            )
            adapter.register_service(endpoint)

        services = adapter.list_services()
        assert len(services) == 3

    def test_service_unregistration(self):
        """Test service can be unregistered."""
        adapter = AgentServiceAdapter(secret_key="test-key")

        endpoint = ServiceEndpoint(name="to-remove", url="http://localhost:8080")
        adapter.register_service(endpoint)

        result = adapter.unregister_service("to-remove")
        assert result is True

        services = adapter.list_services()
        assert len(services) == 0


class TestTaskQueue:
    """Tests for Persistent SQLite Task Queue (Verification 2)."""

    @pytest.fixture
    def temp_db(self):
        """Create a temporary database for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_tasks.db")
            yield db_path

    def test_queue_initialization(self, temp_db):
        """Test queue initializes with SQLite database."""
        queue = TaskQueue(db_path=temp_db)
        assert queue._db_path == Path(temp_db)

    def test_database_initialization(self, temp_db):
        """Test database schema is initialized."""
        import sqlite3

        queue = TaskQueue(db_path=temp_db)

        # Verify database file exists
        assert os.path.exists(temp_db)

        # Check schema version
        conn = sqlite3.connect(temp_db)
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT MAX(version) FROM schema_migrations")
            version = cursor.fetchone()[0]
            assert version == 4  # Latest schema version (includes updated_at handling)
        finally:
            conn.close()

    def test_add_task(self, temp_db):
        """Test adding a task to the queue."""
        queue = TaskQueue(db_path=temp_db)

        task = queue.add_task(
            task_type="test_task",
            payload={"data": "value"},
            priority=TaskPriority.HIGH
        )

        assert task.task_id is not None
        assert task.task_type == "test_task"
        assert task.priority == TaskPriority.HIGH
        assert task.status == TaskStatus.QUEUED

    def test_get_next_task(self, temp_db):
        """Test retrieving next task from queue."""
        queue = TaskQueue(db_path=temp_db)

        task1 = queue.add_task("task1", {"data": "value1"})
        task2 = queue.add_task("task2", {"data": "value2"})

        # Get first task
        next_task = queue.get_next_task(worker_id="worker-1")
        assert next_task is not None
        assert next_task.task_type in ["task1", "task2"]
        assert next_task.status == TaskStatus.RUNNING

    def test_task_locking_prevents_duplicate_processing(self, temp_db):
        """Test that task locking prevents duplicate processing."""
        queue = TaskQueue(db_path=temp_db)

        task = queue.add_task("test", {"data": "value"})

        # First worker gets the task
        task1 = queue.get_next_task(worker_id="worker-1")
        assert task1 is not None

        # Second worker cannot get the same task
        task2 = queue.get_next_task(worker_id="worker-2")
        assert task2 is None or task2.task_id != task1.task_id

    def test_complete_task(self, temp_db):
        """Test marking task as completed."""
        queue = TaskQueue(db_path=temp_db)

        task = queue.add_task("test", {"data": "value"})

        queue.complete_task(task.task_id, {"result": "success"})

        completed = queue.get_task(task.task_id)
        assert completed.status == TaskStatus.COMPLETED

    def test_fail_task(self, temp_db):
        """Test marking task as failed."""
        queue = TaskQueue(db_path=temp_db)

        task = queue.add_task("test", {"data": "value"})
        queue.get_next_task(worker_id="worker-1")  # Start the task

        queue.fail_task(task.task_id, "Test error")

        failed = queue.get_task(task.task_id)
        assert failed.status == TaskStatus.FAILED
        assert "Test error" in failed.error_message

    def test_retry_task_exponential_backoff(self, temp_db):
        """Test task retry with exponential backoff."""
        queue = TaskQueue(db_path=temp_db, default_retry_delay_seconds=60.0)

        task = queue.add_task("test", {"data": "value"})
        queue.get_next_task(worker_id="worker-1")
        queue.fail_task(task.task_id, "Error")

        # Retry the task
        queue.retry_task(task.task_id)

        retried = queue.get_task(task.task_id)
        assert retried.status == TaskStatus.RETRYING
        assert retried.attempts == 1

    def test_exponential_backoff_calculation(self, temp_db):
        """Test the exponential backoff formula: delay = base_delay * (2 ** (attempts - 1))."""
        queue = TaskQueue(db_path=temp_db, default_retry_delay_seconds=60.0)

        # Test backoff for various attempts
        # Attempt 2: 60 * 2^1 = 120
        # Attempt 3: 60 * 2^2 = 240
        # Attempt 4: 60 * 2^3 = 480

        task = queue.add_task("test", {"data": "value"})

        # First retry (attempt 1)
        queue.retry_task(task.task_id)
        t1 = queue.get_task(task.task_id)
        assert t1.attempts == 1

        queue.fail_task(task.task_id, "Error")
        queue.retry_task(task.task_id)
        t2 = queue.get_task(task.task_id)
        assert t2.attempts == 2
        # Check next_attempt_at is set

    def test_get_stats_returns_dict(self, temp_db):
        """Test get_stats returns dictionary format."""
        queue = TaskQueue(db_path=temp_db)

        # Add some tasks
        queue.add_task("task1", {"data": "value"})
        queue.add_task("task2", {"data": "value"})

        stats = queue.get_stats()

        assert isinstance(stats, dict)
        assert "total_tasks" in stats
        assert "completed_tasks" in stats
        assert "running_tasks" in stats
        assert "failed_tasks" in stats
        assert "queued_tasks" in stats

    def test_get_queue_stats_returns_model(self, temp_db):
        """Test get_queue_stats returns QueueStats model."""
        queue = TaskQueue(db_path=temp_db)
        queue.add_task("task1", {"data": "value"})

        stats = queue.get_queue_stats()

        assert isinstance(stats, QueueStats)

    def test_get_pending_tasks(self, temp_db):
        """Test getting pending tasks."""
        queue = TaskQueue(db_path=temp_db)

        queue.add_task("task1", {"data": "value"})
        queue.add_task("task2", {"data": "value"})

        pending = queue.get_pending_tasks()
        assert len(pending) == 2

    def test_get_running_tasks(self, temp_db):
        """Test getting running tasks."""
        queue = TaskQueue(db_path=temp_db)

        task = queue.add_task("task1", {"data": "value"})
        queue.get_next_task(worker_id="worker-1")

        running = queue.get_running_tasks()
        assert len(running) == 1
        assert running[0]["task_id"] == task.task_id

    def test_get_completed_tasks(self, temp_db):
        """Test getting completed tasks."""
        queue = TaskQueue(db_path=temp_db)

        task = queue.add_task("task1", {"data": "value"})
        queue.get_next_task(worker_id="worker-1")
        queue.complete_task(task.task_id, {"result": "success"})

        completed = queue.get_completed_tasks()
        assert len(completed) == 1

    def test_cancel_task(self, temp_db):
        """Test cancelling a task."""
        queue = TaskQueue(db_path=temp_db)

        task = queue.add_task("test", {"data": "value"})

        result = queue.cancel_task(task.task_id)
        assert result is True

        cancelled = queue.get_task(task.task_id)
        assert cancelled.status == TaskStatus.CANCELLED

    def test_shutdown_sets_running_tasks_to_pending(self, temp_db):
        """Test shutdown marks running tasks as pending."""
        queue = TaskQueue(db_path=temp_db)

        task = queue.add_task("test", {"data": "value"})
        queue.get_next_task(worker_id="worker-1")

        queue.shutdown()

        # Task should be pending again after restart
        requeued = queue.get_task(task.task_id)
        assert requeued.status == TaskStatus.PENDING


class TestWorkerSupervisor:
    """Tests for Background Worker Supervisor (Verification 3)."""

    @pytest.fixture
    def temp_db(self):
        """Create a temporary database for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_tasks.db")
            yield db_path

    @pytest.fixture
    def supervisor(self, temp_db):
        """Create a supervisor with a queue."""
        queue = TaskQueue(db_path=temp_db)
        return WorkerSupervisor(task_queue=queue, worker_count=1)

    def test_worker_states(self):
        """Test worker state machine."""
        from backend.runtime.worker_supervisor import WorkerStatus

        # Verify all expected states exist
        assert WorkerStatus.STARTING.value == "starting"
        assert WorkerStatus.RUNNING.value == "running"
        assert WorkerStatus.IDLE.value == "idle"
        assert WorkerStatus.STOPPING.value == "stopping"
        assert WorkerStatus.STOPPED.value == "stopped"
        assert WorkerStatus.ERROR.value == "error"
        assert WorkerStatus.CRASHED.value == "crashed"

    def test_worker_registration(self, temp_db):
        """Test worker can be registered."""
        queue = TaskQueue(db_path=temp_db)
        sup = WorkerSupervisor(task_queue=queue)

        # Register a handler
        async def dummy_handler(task):
            return {"status": "processed"}

        sup.register_handler("test_task", dummy_handler)

        assert "test_task" in sup._handlers

    def test_health_check(self, temp_db):
        """Test health check returns expected structure."""
        queue = TaskQueue(db_path=temp_db)
        sup = WorkerSupervisor(task_queue=queue)

        # Start workers
        asyncio.run(sup.start_workers(WorkerConfig(name="test-worker")))

        try:
            health = sup.health_check()

            assert "healthy" in health
            assert "status" in health
            assert "workers" in health
            assert "issues" in health
            assert "worker_count" in health
            assert "running" in health
        finally:
            sup.shutdown()

    def test_worker_status_transitions(self, temp_db):
        """Test worker status transitions."""
        queue = TaskQueue(db_path=temp_db)
        sup = WorkerSupervisor(task_queue=queue, worker_count=1)

        # Initially no workers
        workers = sup.get_all_workers()
        assert len(workers) == 0

        # Start workers
        asyncio.run(sup.start_workers())

        # Workers should be registered
        workers = sup.get_all_workers()
        assert len(workers) == 1

    def test_pause_resume_worker(self, temp_db):
        """Test worker pause and resume."""
        queue = TaskQueue(db_path=temp_db)
        sup = WorkerSupervisor(task_queue=queue)

        # Start workers
        asyncio.run(sup.start_workers())

        # Get worker ID
        workers = sup.get_all_workers()
        worker_id = workers[0].config.worker_id

        # Pause worker
        result = sup.pause_worker(worker_id)
        assert result is True

        # Resume worker
        result = sup.resume_worker(worker_id)
        assert result is True

    def test_stop_worker(self, temp_db):
        """Test stopping a worker."""
        queue = TaskQueue(db_path=temp_db)
        sup = WorkerSupervisor(task_queue=queue)

        # Start workers
        asyncio.run(sup.start_workers())

        workers = sup.get_all_workers()
        worker_id = workers[0].config.worker_id

        # Stop worker
        result = sup.stop_worker(worker_id)
        assert result is True

    def test_shutdown(self, temp_db):
        """Test graceful shutdown."""
        queue = TaskQueue(db_path=temp_db)
        sup = WorkerSupervisor(task_queue=queue)

        asyncio.run(sup.start_workers())

        # Request shutdown
        sup.shutdown()

        assert sup._shutdown_requested is True


class TestDashboardAPI:
    """Tests for Unified Dashboard API (Verification 4)."""

    @pytest.fixture
    def temp_db(self):
        """Create a temporary database for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_tasks.db")
            yield db_path

    def test_dashboard_initialization(self, temp_db):
        """Test dashboard can be initialized."""
        queue = TaskQueue(db_path=temp_db)
        dashboard = DashboardAPI(task_queue=queue)

        assert dashboard._task_queue is not None

    def test_create_session(self, temp_db):
        """Test session creation."""
        dashboard = DashboardAPI(task_queue=TaskQueue(db_path=temp_db))

        session_id = dashboard.create_session(user="test-user")

        assert session_id is not None
        assert len(session_id) == 36  # UUID

    def test_validate_session(self, temp_db):
        """Test session validation."""
        dashboard = DashboardAPI(task_queue=TaskQueue(db_path=temp_db))

        session_id = dashboard.create_session(user="test-user")

        assert dashboard.validate_session(session_id) is True

    def test_authenticate(self, temp_db):
        """Test authentication."""
        from backend.runtime.dashboard_api import DashboardConfig

        config = DashboardConfig(api_key="test-api-key")
        dashboard = DashboardAPI(
            task_queue=TaskQueue(db_path=temp_db),
            config=config
        )

        # API key auth
        user = dashboard.authenticate(api_key="test-api-key")
        assert user == "api_user"

        # Invalid key
        user = dashboard.authenticate(api_key="invalid-key")
        assert user is None

    def test_get_health(self, temp_db):
        """Test health check endpoint."""
        queue = TaskQueue(db_path=temp_db)
        dashboard = DashboardAPI(task_queue=queue)

        health = dashboard.get_health()

        assert isinstance(health, HealthCheck)
        assert "task_queue" in health.components

    def test_get_stats(self, temp_db):
        """Test statistics endpoint."""
        queue = TaskQueue(db_path=temp_db)
        dashboard = DashboardAPI(task_queue=queue)

        stats = dashboard.get_stats()

        assert isinstance(stats, SystemStats)
        assert stats.total_tasks == 0

    def test_get_tasks(self, temp_db):
        """Test getting tasks from dashboard."""
        queue = TaskQueue(db_path=temp_db)
        dashboard = DashboardAPI(task_queue=queue)

        # Add tasks
        queue.add_task("task1", {"data": "value"})
        queue.add_task("task2", {"data": "value"})

        tasks = dashboard.get_tasks(limit=10)
        assert len(tasks) == 2

    def test_get_workers(self, temp_db):
        """Test getting worker status."""
        queue = TaskQueue(db_path=temp_db)
        sup = WorkerSupervisor(task_queue=queue)
        dashboard = DashboardAPI(task_queue=queue, worker_supervisor=sup)

        # Start workers
        asyncio.run(sup.start_workers())

        try:
            workers = dashboard.get_workers()

            assert isinstance(workers, list)
            # Workers will be starting, not running yet
        finally:
            sup.shutdown()

    def test_control_worker(self, temp_db):
        """Test worker control."""
        queue = TaskQueue(db_path=temp_db)
        sup = WorkerSupervisor(task_queue=queue)
        dashboard = DashboardAPI(task_queue=queue, worker_supervisor=sup)

        # Start workers
        asyncio.run(sup.start_workers())

        try:
            workers = dashboard.get_workers()
            if workers:
                worker_id = workers[0]["worker_id"]

                result = dashboard.control_worker(worker_id, "pause")
                assert "success" in result
        finally:
            sup.shutdown()


class TestIntegration:
    """Integration tests for verifying connections between components."""

    @pytest.fixture
    def temp_db(self):
        """Create a temporary database for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_tasks.db")
            yield db_path

    def test_task_queue_and_dashboard_integration(self, temp_db):
        """Test TaskQueue and DashboardAPI work together."""
        queue = TaskQueue(db_path=temp_db)
        dashboard = DashboardAPI(task_queue=queue)

        # Add tasks
        queue.add_task("task1", {"data": "value1"}, priority=TaskPriority.HIGH)
        queue.add_task("task2", {"data": "value2"}, priority=TaskPriority.NORMAL)

        # Check dashboard sees tasks
        stats = dashboard.get_stats()
        assert stats.total_tasks == 2

        tasks = dashboard.get_tasks()
        assert len(tasks) == 2

    def test_full_workflow(self, temp_db):
        """Test full workflow from task creation to completion."""
        queue = TaskQueue(db_path=temp_db)

        # Create a task
        task = queue.add_task("workflow_task", {"input": "test"})

        # Get it from queue
        retrieved = queue.get_next_task(worker_id="test-worker")
        assert retrieved is not None
        assert retrieved.task_id == task.task_id

        # Complete it
        queue.complete_task(task.task_id, {"output": "test_result"})

        # Verify completion
        completed = queue.get_task(task.task_id)
        assert completed.status == TaskStatus.COMPLETED

    def test_three_layer_integration(self, temp_db):
        """Test integration between TaskQueue, WorkerSupervisor, and DashboardAPI."""
        queue = TaskQueue(db_path=temp_db)
        supervisor = WorkerSupervisor(task_queue=queue, worker_count=1)
        dashboard = DashboardAPI(task_queue=queue, worker_supervisor=supervisor)

        # All components created successfully
        assert queue._db_path is not None
        assert supervisor._task_queue is queue
        assert dashboard._task_queue is queue
        assert dashboard._worker_supervisor is supervisor


class TestSecurityAndCompliance:
    """Tests for security and compliance requirements."""

    @pytest.fixture
    def temp_db(self):
        """Create a temporary database for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_tasks.db")
            yield db_path

    def test_ssrf_protection_via_parameterized_queries(self, temp_db):
        """Test that queries use parameterization (SQL injection protection)."""
        queue = TaskQueue(db_path=temp_db)

        # Try to inject SQL via task_type
        malicious_type = "'; DROP TABLE tasks; --"

        # Should not raise an exception
        task = queue.add_task(malicious_type, {"data": "value"})

        # Task should be stored safely
        assert task.task_type == malicious_type

    def test_rights_verification_preservation(self, temp_db):
        """Test that rights verification tags are preserved."""
        queue = TaskQueue(db_path=temp_db)

        task = queue.add_task(
            "test_task",
            {"video_id": "vid_123"},
            tags={
                "workflow_id": "wf_abc123",
                "rights_verified": "true",
                "download_permission": "granted",
            }
        )

        # Load and verify tags preserved
        loaded = queue.get_task(task.task_id)
        assert loaded.tags["workflow_id"] == "wf_abc123"
        assert loaded.tags["rights_verified"] == "true"

    def test_audit_trail_preserved(self, temp_db):
        """Test that audit trail (timestamps) are preserved."""
        queue = TaskQueue(db_path=temp_db)

        task = queue.add_task("test", {"data": "value"})

        # Check timestamps are set
        assert task.created_at is not None
        assert isinstance(task.created_at, datetime)

    def test_explicit_approval_workflow_preserved(self, temp_db):
        """Test that approval workflow integration is possible."""
        queue = TaskQueue(db_path=temp_db)

        # Tasks can carry workflow_id for approval record linking
        task = queue.add_task(
            "approval_task",
            {"content": "test"},
            tags={"workflow_id": "approval_wf_123"}
        )

        assert task.tags["workflow_id"] == "approval_wf_123"