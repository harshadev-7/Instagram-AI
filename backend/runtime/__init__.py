"""Runtime infrastructure for Instagram AI autonomous operation.

This module provides the runtime infrastructure for autonomous operation
separate from Claude Code, including:
- Agent Service Adapter for external service integration
- Persistent SQLite Task Queue for job persistence
- Background Worker Supervisor for daemon management
- Unified Dashboard API for system monitoring
"""

from .agent_service_adapter import (
    AgentServiceAdapter,
    ServiceEndpoint,
    ServiceHealth,
    ServiceMetrics,
    ServiceStatus,
)

from .task_queue import (
    TaskQueue,
    Task,
    TaskStatus,
    TaskPriority,
    QueueStats,
)

from .worker_supervisor import (
    WorkerSupervisor,
    WorkerConfig,
    WorkerStatus,
    WorkerMetrics,
)

from .dashboard_api import (
    DashboardAPI,
    APIResponse,
    HealthCheck,
    SystemStats,
)

__all__ = [
    # Agent Service Adapter
    "AgentServiceAdapter",
    "ServiceEndpoint",
    "ServiceHealth",
    "ServiceMetrics",
    "ServiceStatus",
    # Task Queue
    "TaskQueue",
    "Task",
    "TaskStatus",
    "TaskPriority",
    "QueueStats",
    # Worker Supervisor
    "WorkerSupervisor",
    "WorkerConfig",
    "WorkerStatus",
    "WorkerMetrics",
    # Dashboard API
    "DashboardAPI",
    "APIResponse",
    "HealthCheck",
    "SystemStats",
]