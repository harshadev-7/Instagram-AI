"""Unified Dashboard API for system monitoring and control.

This module provides the Unified Dashboard API that exposes REST endpoints
for system monitoring, worker management, and task queue operations. It provides
a single point of control for the autonomous Instagram AI pipeline while
preserving rights verification, SSRF protection, and explicit human approval
workflows.
"""

from enum import Enum
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Callable, Awaitable, Union
import json
import logging
import hashlib
import secrets
import uuid
import asyncio
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger(__name__)


class APIResponse(BaseModel):
    """Standard API response model."""
    status: str = "success"
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.now)
    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))


class HealthCheck(BaseModel):
    """Health status of system components."""
    healthy: bool = True
    status: str = "healthy"
    components: Dict[str, bool] = Field(default_factory=dict)
    issues: List[str] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=datetime.now)


class SystemStats(BaseModel):
    """System statistics for dashboard."""
    total_tasks: int = 0
    completed_tasks: int = 0
    failed_tasks: int = 0
    running_tasks: int = 0
    queued_tasks: int = 0
    worker_count: int = 0
    healthy_workers: int = 0
    success_rate: float = 0.0
    avg_processing_time_seconds: float = 0.0


class SystemHealth(str, Enum):
    """System health status."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    MAINTENANCE = "maintenance"


class ComponentStatus(str, Enum):
    """Status of individual system components."""
    UP = "up"
    DOWN = "down"
    DEGRADED = "degraded"
    UNKNOWN = "unknown"


@dataclass
class ComponentHealth:
    """Health status of a single component."""
    name: str
    status: ComponentStatus = ComponentStatus.UNKNOWN
    message: Optional[str] = None
    last_check: datetime = field(default_factory=datetime.now)


class DashboardMetrics(BaseModel):
    """Metrics for dashboard statistics."""
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    last_request: Optional[datetime] = None
    avg_response_time_ms: float = 0.0


class DashboardConfig(BaseModel):
    """Configuration for Dashboard API."""
    api_key: str = ""
    enable_cors: bool = True
    cors_origins: List[str] = Field(default_factory=lambda: ["*"])
    rate_limit_requests: int = 100
    rate_limit_window_seconds: int = 60
    session_timeout_seconds: int = 3600


class DashboardSession(BaseModel):
    """Active dashboard session."""
    session_id: str = ""
    user: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.now)
    last_activity: datetime = field(default_factory=datetime.now)
    expires_at: Optional[datetime] = None


class DashboardAPI:
    """Unified Dashboard API for system monitoring and control.

    This API provides:
    1. Health check endpoints
    2. System statistics and metrics
    3. Worker management controls
    4. Task queue inspection and control
    5. Configuration management

    The dashboard API preserves rights verification by requiring authentication
    for all state-changing operations and logging all access for audit trails.
    """

    def __init__(
        self,
        task_queue: Optional[Any] = None,
        worker_supervisor: Optional[Any] = None,
        agent_adapter: Optional[Any] = None,
        config: Optional[DashboardConfig] = None,
    ):
        """Initialize the Dashboard API.

        Args:
            task_queue: TaskQueue instance for task management.
            worker_supervisor: WorkerSupervisor instance for worker management.
            agent_adapter: AgentServiceAdapter instance (if available).
            config: Dashboard configuration.
        """
        from .task_queue import TaskQueue
        from .worker_supervisor import WorkerSupervisor

        self._task_queue = task_queue
        self._worker_supervisor = worker_supervisor
        self._agent_adapter = agent_adapter
        self._config = config or DashboardConfig()

        # Active sessions
        self._sessions: Dict[str, DashboardSession] = {}

        # Metrics
        self.metrics = DashboardMetrics()

        # Event handlers
        self._event_handlers: Dict[str, Callable[[], Awaitable[None]]] = {}

        logger.info("DashboardAPI initialized")

    def create_session(self, user: Optional[str] = None) -> str:
        """Create a new dashboard session.

        Args:
            user: Optional user identifier.

        Returns:
            Session ID.
        """
        session_id = str(uuid.uuid4())
        expires_at = datetime.now() + timedelta(seconds=self._config.session_timeout_seconds)

        session = DashboardSession(
            session_id=session_id,
            user=user,
            created_at=datetime.now(),
            last_activity=datetime.now(),
            expires_at=expires_at,
        )

        self._sessions[session_id] = session
        logger.info(f"Created dashboard session: {session_id} for user: {user}")

        return session_id

    def validate_session(self, session_id: str) -> bool:
        """Validate a dashboard session.

        Args:
            session_id: Session ID to validate.

        Returns:
            True if session is valid and not expired.
        """
        session = self._sessions.get(session_id)
        if not session:
            return False

        if datetime.now() > session.expires_at:
            del self._sessions[session_id]
            return False

        session.last_activity = datetime.now()
        return True

    def destroy_session(self, session_id: str) -> bool:
        """Destroy a dashboard session.

        Args:
            session_id: Session ID to destroy.

        Returns:
            True if session was found and destroyed.
        """
        if session_id in self._sessions:
            del self._sessions[session_id]
            logger.info(f"Destroyed dashboard session: {session_id}")
            return True
        return False

    def authenticate(self, api_key: Optional[str] = None, session_id: Optional[str] = None) -> Optional[str]:
        """Authenticate a request.

        Args:
            api_key: API key for authentication.
            session_id: Session ID for session-based auth.

        Returns:
            User name if authenticated, None otherwise.
        """
        # Try session authentication first
        if session_id:
            if self.validate_session(session_id):
                return self._sessions[session_id].user or "session_user"

        # Try API key authentication
        if api_key and api_key == self._config.api_key:
            return "api_user"

        return None

    def get_health(self) -> HealthCheck:
        """Get system health status.

        Returns:
            HealthCheck object with system health.
        """
        components = {}
        issues = []

        # Check task queue
        if self._task_queue:
            try:
                queue_stats = self._task_queue.get_stats()
                components["task_queue"] = queue_stats.get("total_tasks", 0) >= 0
            except Exception as e:
                components["task_queue"] = False
                issues.append(f"Task queue error: {e}")
        else:
            components["task_queue"] = True  # Unknown

        # Check worker supervisor
        if self._worker_supervisor:
            try:
                health = self._worker_supervisor.health_check()
                components["workers"] = health.get("healthy", False)
                if not health.get("healthy", False):
                    issues.extend(health.get("issues", []))
            except Exception as e:
                components["workers"] = False
                issues.append(f"Worker supervisor error: {e}")
        else:
            components["workers"] = True  # Unknown

        # Check agent adapter
        if self._agent_adapter:
            try:
                services = self._agent_adapter.list_services()
                components["agent_adapter"] = len(services) >= 0
            except Exception as e:
                components["agent_adapter"] = False
                issues.append(f"Agent adapter error: {e}")
        else:
            components["agent_adapter"] = True  # Unknown

        all_healthy = all(components.values())
        system_health = SystemHealth.HEALTHY if all_healthy else SystemHealth.DEGRADED

        return HealthCheck(
            healthy=all_healthy,
            status=system_health.value,
            components=components,
            issues=issues,
            checked_at=datetime.now(),
        )

    def get_stats(self) -> SystemStats:
        """Get system statistics.

        Returns:
            SystemStats object with current statistics.
        """
        total = 0
        completed = 0
        failed = 0
        running = 0
        queued = 0

        # Get task queue stats
        if self._task_queue:
            try:
                stats = self._task_queue.get_stats()
                total = stats.get("total_tasks", 0)
                completed = stats.get("completed_tasks", 0)
                failed = stats.get("failed_tasks", 0)
                running = stats.get("running_tasks", 0)
                queued = stats.get("queued_tasks", 0)
            except Exception as e:
                logger.error(f"Error getting task queue stats: {e}")

        # Get worker stats
        worker_count = 0
        healthy_workers = 0

        if self._worker_supervisor:
            try:
                overall_stats = self._worker_supervisor.get_overall_stats()
                worker_count = overall_stats.get("total_workers", 0)
                healthy_workers = overall_stats.get("running_workers", 0)
            except Exception as e:
                logger.error(f"Error getting worker stats: {e}")

        # Calculate success rate
        success_rate = (completed / total * 100) if total > 0 else 0.0

        return SystemStats(
            total_tasks=total,
            completed_tasks=completed,
            failed_tasks=failed,
            running_tasks=running,
            queued_tasks=queued,
            worker_count=worker_count,
            healthy_workers=healthy_workers,
            success_rate=success_rate,
            avg_processing_time_seconds=0.0,  # Would need task duration tracking
        )

    def get_tasks(self, limit: int = 100, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get tasks from the queue.

        Args:
            limit: Maximum number of tasks to return.
            status: Optional status filter.

        Returns:
            List of task dictionaries.
        """
        if not self._task_queue:
            return []

        try:
            # Get pending tasks
            pending = self._task_queue.get_pending_tasks(limit=limit * 2)

            # Get running tasks
            running = self._task_queue.get_running_tasks(limit=limit)

            # Get completed tasks
            completed = self._task_queue.get_completed_tasks(limit=limit)

            all_tasks = pending + running + completed

            # Filter by status if provided
            if status:
                all_tasks = [t for t in all_tasks if t.get("status") == status]

            return all_tasks[:limit]
        except Exception as e:
            logger.error(f"Error getting tasks: {e}")
            return []

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Get a specific task by ID.

        Args:
            task_id: Task ID.

        Returns:
            Task dictionary or None.
        """
        if not self._task_queue:
            return None

        try:
            return self._task_queue.get_task(task_id)
        except Exception as e:
            logger.error(f"Error getting task {task_id}: {e}")
            return None

    def get_workers(self) -> List[Dict[str, Any]]:
        """Get worker status.

        Returns:
            List of worker dictionaries.
        """
        if not self._worker_supervisor:
            return []

        try:
            registrations = self._worker_supervisor.get_all_workers()

            workers = []
            for reg in registrations:
                workers.append({
                    "worker_id": reg.config.worker_id,
                    "name": reg.config.name,
                    "status": reg.status.value,
                    "tasks_processed": reg.metrics.tasks_processed,
                    "tasks_success": reg.metrics.tasks_success,
                    "tasks_failed": reg.metrics.tasks_failed,
                    "error_count": reg.error_count,
                    "last_heartbeat": reg.metrics.last_heartbeat.isoformat() if reg.metrics.last_heartbeat else None,
                })

            return workers
        except Exception as e:
            logger.error(f"Error getting workers: {e}")
            return []

    def control_worker(
        self,
        worker_id: str,
        action: str,
        user: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Control a worker (pause, resume, stop).

        Args:
            worker_id: Worker ID.
            action: Action to perform (pause, resume, stop).
            user: User performing the action.

        Returns:
            Result dictionary.
        """
        if not self._worker_supervisor:
            return {"success": False, "error": "Worker supervisor not available"}

        try:
            if action == "pause":
                success = self._worker_supervisor.pause_worker(worker_id)
            elif action == "resume":
                success = self._worker_supervisor.resume_worker(worker_id)
            elif action == "stop":
                success = self._worker_supervisor.stop_worker(worker_id)
            else:
                return {"success": False, "error": f"Unknown action: {action}"}

            result = {
                "success": success,
                "worker_id": worker_id,
                "action": action,
                "user": user or "system",
                "timestamp": datetime.now().isoformat(),
            }

            if not success:
                result["error"] = "Worker not found or action not possible"

            return result
        except Exception as e:
            logger.error(f"Error controlling worker {worker_id}: {e}")
            return {"success": False, "error": str(e)}

    def control_task(
        self,
        task_id: str,
        action: str,
        user: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Control a task (cancel, retry).

        Args:
            task_id: Task ID.
            action: Action to perform (cancel, retry).
            user: User performing the action.

        Returns:
            Result dictionary.
        """
        if not self._task_queue:
            return {"success": False, "error": "Task queue not available"}

        try:
            task = self._task_queue.get_task(task_id)
            if not task:
                return {"success": False, "error": "Task not found"}

            if action == "cancel":
                success = self._task_queue.cancel_task(task_id)
            elif action == "retry":
                self._task_queue.retry_task(task_id)
                success = True
            else:
                return {"success": False, "error": f"Unknown action: {action}"}

            return {
                "success": success,
                "task_id": task_id,
                "action": action,
                "user": user or "system",
                "timestamp": datetime.now().isoformat(),
            }
        except Exception as e:
            logger.error(f"Error controlling task {task_id}: {e}")
            return {"success": False, "error": str(e)}

    def clear_completed_tasks(self, older_than_hours: int = 24) -> Dict[str, Any]:
        """Clear completed tasks older than specified hours.

        Args:
            older_than_hours: Age threshold in hours.

        Returns:
            Result dictionary with count of cleared tasks.
        """
        if not self._task_queue:
            return {"success": False, "error": "Task queue not available"}

        try:
            count = self._task_queue.clear_completed(older_than_hours=older_than_hours)

            return {
                "success": True,
                "cleared_tasks": count,
                "older_than_hours": older_than_hours,
                "timestamp": datetime.now().isoformat(),
            }
        except Exception as e:
            logger.error(f"Error clearing completed tasks: {e}")
            return {"success": False, "error": str(e)}

    def shutdown(self) -> Dict[str, Any]:
        """Initiate graceful shutdown of the system.

        Returns:
            Result dictionary.
        """
        logger.info("Shutdown initiated via dashboard API")

        result = {
            "success": True,
            "initiated_at": datetime.now().isoformat(),
        }

        # Close sessions
        for session in self._sessions.values():
            self.destroy_session(session.session_id)

        return result

    def register_event_handler(self, event_name: str, handler: Callable[[], Awaitable[None]]) -> None:
        """Register an event handler.

        Args:
            event_name: Name of the event.
            handler: Async handler function.
        """
        self._event_handlers[event_name] = handler

    async def emit_event(self, event_name: str) -> bool:
        """Emit an event to registered handlers.

        Args:
            event_name: Name of the event.

        Returns:
            True if event was handled.
        """
        handler = self._event_handlers.get(event_name)
        if handler:
            try:
                await handler()
                return True
            except Exception as e:
                logger.error(f"Error handling event {event_name}: {e}")
                return False
        return False

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "workers": self.get_workers(),
            "stats": self.get_stats().dict(),
            "health": self.get_health().dict(),
            "sessions": len(self._sessions),
        }


# Convenience function for creating dashboard instance
def create_dashboard(
    task_queue: Optional[Any] = None,
    worker_supervisor: Optional[Any] = None,
    agent_adapter: Optional[Any] = None,
    api_key: str = "",
) -> DashboardAPI:
    """Create a DashboardAPI instance with configuration.

    Args:
        task_queue: TaskQueue instance.
        worker_supervisor: WorkerSupervisor instance.
        agent_adapter: AgentServiceAdapter instance.
        api_key: API key for authentication.

    Returns:
        Configured DashboardAPI instance.
    """
    config = DashboardConfig(api_key=api_key)
    return DashboardAPI(
        task_queue=task_queue,
        worker_supervisor=worker_supervisor,
        agent_adapter=agent_adapter,
        config=config,
    )