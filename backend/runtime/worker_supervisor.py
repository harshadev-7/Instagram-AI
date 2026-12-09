"""Background Worker Supervisor for daemon management.

This module provides the Background Worker Supervisor that manages daemon processes
for autonomous task processing. It handles worker lifecycle, process monitoring,
health checks, and graceful shutdown with multi-worker coordination.

The supervisor preserves rights verification, SSRF protection, and explicit
human approval workflows through the task queue integration.
"""

from enum import Enum
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Callable, Awaitable, Union
import json
import logging
import uuid
import asyncio
import signal
import os
import sys
from pathlib import Path

from pydantic import BaseModel, Field

from .task_queue import TaskQueue, Task, TaskStatus, TaskPriority

logger = logging.getLogger(__name__)


class WorkerStatus(str, Enum):
    """Status of a worker process."""
    STARTING = "starting"
    RUNNING = "running"
    IDLE = "idle"
    STOPPING = "stopping"
    STOPPED = "stopped"
    ERROR = "error"
    CRASHED = "crashed"


class WorkerMetrics(BaseModel):
    """Metrics for a worker process."""
    tasks_processed: int = 0
    tasks_success: int = 0
    tasks_failed: int = 0
    uptime_seconds: float = 0.0
    last_heartbeat: Optional[datetime] = None
    processing_rate_per_minute: float = 0.0
    error_rate: float = 0.0


@dataclass
class WorkerConfig:
    """Configuration for a worker process."""
    worker_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = "default-worker"
    max_concurrent_tasks: int = 1
    max_wait_time_seconds: float = 60.0
    idle_timeout_seconds: float = 300.0
    heartbeat_interval_seconds: float = 30.0
    task_timeout_seconds: float = 3600.0
    max_errors_before_restart: int = 3
    restart_delay_seconds: float = 5.0


@dataclass
class WorkerRegistration:
    """Registration record for a worker."""
    config: WorkerConfig
    status: WorkerStatus = WorkerStatus.STOPPED
    metrics: WorkerMetrics = field(default_factory=WorkerMetrics)
    started_at: Optional[datetime] = None
    last_activity: Optional[datetime] = None
    error_count: int = 0


@dataclass
class WorkerTaskHandler:
    """Handler function type for processing tasks."""
    handler: Callable[[Task], Awaitable[Dict[str, Any]]]
    task_type: str


class GracefulShutdownError(Exception):
    """Raised when graceful shutdown is requested."""
    pass


class WorkerSupervisor:
    """Supervisor for managing background worker processes.

    This supervisor provides:
    1. Multi-worker daemon management
    2. Process monitoring and health checks
    3. Graceful shutdown with signal handling
    4. Automatic worker restart on failure
    5. Task queue integration

    The supervisor preserves rights verification and approval workflows
    by ensuring all task processing goes through the secure queue.
    """

    def __init__(
        self,
        task_queue: TaskQueue,
        worker_count: int = 1,
        heartbeat_timeout_seconds: float = 120.0,
        auto_restart: bool = True,
    ):
        """Initialize the worker supervisor.

        Args:
            task_queue: Task queue instance for task management.
            worker_count: Number of worker processes.
            heartbeat_timeout_seconds: Timeout for worker heartbeat.
            auto_restart: Whether to automatically restart failed workers.
        """
        self._task_queue = task_queue
        self._worker_count = worker_count
        self._heartbeat_timeout = heartbeat_timeout_seconds
        self._auto_restart = auto_restart

        # Registered workers
        self._workers: Dict[str, WorkerRegistration] = {}

        # Task handlers
        self._handlers: Dict[str, WorkerTaskHandler] = {}

        # Shutdown state
        self._shutdown_requested = False
        self._shutdown_event = asyncio.Event()

        # Running flag
        self._running = False

        # Signal handling
        self._signal_handlers_installed = False

        logger.info(f"WorkerSupervisor initialized with {worker_count} workers")

    def register_handler(
        self,
        task_type: str,
        handler: Callable[[Task], Awaitable[Dict[str, Any]]],
    ) -> None:
        """Register a task type handler.

        Args:
            task_type: Type of task to handle.
            handler: Async function that processes the task.
        """
        self._handlers[task_type] = WorkerTaskHandler(
            handler=handler,
            task_type=task_type,
        )
        logger.debug(f"Registered handler for task type: {task_type}")

    def unregister_handler(self, task_type: str) -> bool:
        """Unregister a task type handler.

        Args:
            task_type: Type of task to unresolve.

        Returns:
            True if handler was found and removed.
        """
        if task_type in self._handlers:
            del self._handlers[task_type]
            return True
        return False

    async def start_workers(self, config: Optional[WorkerConfig] = None) -> None:
        """Start the specified number of worker processes.

        Args:
            config: Worker configuration.
        """
        config = config or WorkerConfig()

        self._running = True
        self._shutdown_event.clear()

        # Install signal handlers
        self._install_signal_handlers()

        # Start workers
        for i in range(self._worker_count):
            worker_id = f"{config.name}-{i+1}"
            config.worker_id = worker_id

            registration = WorkerRegistration(
                config=config,
                status=WorkerStatus.STARTING,
                started_at=datetime.now(),
            )

            self._workers[worker_id] = registration

            # Start worker coroutine
            asyncio.create_task(self._worker_loop(worker_id))

            logger.info(f"Started worker: {worker_id}")

    def _install_signal_handlers(self) -> None:
        """Install signal handlers for graceful shutdown."""
        if self._signal_handlers_installed:
            return

        try:
            # Handle SIGTERM and SIGINT for graceful shutdown
            signal.signal(signal.SIGTERM, self._signal_handler)
            signal.signal(signal.SIGINT, self._signal_handler)
            self._signal_handlers_installed = True
        except (ValueError, OSError) as e:
            logger.warning(f"Could not install signal handlers: {e}")

    def _signal_handler(self, signum, frame) -> None:
        """Handle shutdown signals."""
        signal_name = signal.Signals(signum).name
        logger.info(f"Received signal {signal_name}, initiating graceful shutdown")
        self.request_shutdown()

    def request_shutdown(self) -> None:
        """Request graceful shutdown."""
        self._shutdown_requested = True
        self._shutdown_event.set()

    async def _worker_loop(self, worker_id: str) -> None:
        """Main worker loop for processing tasks.

        Args:
            worker_id: ID of the worker process.
        """
        registration = self._workers.get(worker_id)
        if not registration:
            return

        config = registration.config
        last_task_time = datetime.now()

        while self._running and not self._shutdown_requested:
            try:
                # Update heartbeat
                registration.metrics.last_heartbeat = datetime.now()

                # Check for shutdown (use asyncio.sleep in loop for Python 3.14+ compatibility)
                if self._shutdown_event.is_set():
                    break
                await asyncio.sleep(0.1)

                # Get next task
                task = await self._get_next_task_with_timeout(config)

                if task is None:
                    # No task available, check idle
                    idle_time = (datetime.now() - last_task_time).total_seconds()
                    if idle_time >= config.idle_timeout_seconds:
                        registration.status = WorkerStatus.IDLE
                    continue

                # Process task
                registration.status = WorkerStatus.RUNNING
                last_task_time = datetime.now()

                await self._process_task(worker_id, task)

            except GracefulShutdownError:
                logger.info(f"Worker {worker_id} shutting down gracefully")
                break
            except Exception as e:
                registration.error_count += 1
                logger.error(f"Worker {worker_id} error: {e}")

                if self._auto_restart and registration.error_count >= config.max_errors_before_restart:
                    logger.warning(f"Worker {worker_id} exceeded max errors, restarting...")
                    await asyncio.sleep(config.restart_delay_seconds)
                    registration.error_count = 0
                    registration.status = WorkerStatus.STARTING

        # Mark worker as stopped
        registration.status = WorkerStatus.STOPPED
        registration.metrics.last_heartbeat = datetime.now()
        logger.info(f"Worker {worker_id} stopped")

    async def _get_next_task_with_timeout(self, config: WorkerConfig) -> Optional[Task]:
        """Get next task with timeout.

        Args:
            config: Worker configuration.

        Returns:
            Next task or None.
        """
        try:
            # Use asyncio with timeout
            task = await asyncio.wait_for(
                self._get_next_task(config.worker_id),
                timeout=config.max_wait_time_seconds,
            )
            return task
        except asyncio.TimeoutError:
            return None

    async def _get_next_task(self, worker_id: str) -> Optional[Task]:
        """Get next task from queue.

        Args:
            worker_id: ID of the requesting worker.

        Returns:
            Next task or None.
        """
        return self._task_queue.get_next_task(worker_id=worker_id)

    async def _process_task(self, worker_id: str, task: Task) -> None:
        """Process a single task.

        Args:
            worker_id: ID of the worker.
            task: Task to process.
        """
        registration = self._workers.get(worker_id)
        if not registration:
            return

        start_time = datetime.now()
        metrics = registration.metrics

        try:
            # Get handler for task type
            handler = self._handlers.get(task.task_type)
            if not handler:
                raise ValueError(f"No handler registered for task type: {task.task_type}")

            # Execute task with timeout
            timeout = registration.config.task_timeout_seconds

            try:
                result = await asyncio.wait_for(
                    handler.handler(task),
                    timeout=timeout,
                )
            except asyncio.TimeoutError:
                task.status = TaskStatus.FAILED
                task.completed_at = datetime.now()
                task.error_message = f"Task timed out after {timeout}s"
                self._task_queue.fail_task(task.task_id, task.error_message)
                metrics.tasks_failed += 1
                logger.warning(f"Task {task.task_id} timed out")
                return

            # Mark task as completed
            self._task_queue.complete_task(task.task_id, result)
            metrics.tasks_processed += 1
            metrics.tasks_success += 1

            logger.debug(f"Worker {worker_id} completed task {task.task_id}")

        except Exception as e:
            metrics.tasks_processed += 1
            metrics.tasks_failed += 1

            error_msg = str(e)
            task.error_message = error_msg

            # Determine if task should be retried
            if task.attempts < task.max_attempts:
                self._task_queue.retry_task(task.task_id)
                logger.debug(f"Worker {worker_id} retrying task {task.task_id}: {error_msg}")
            else:
                self._task_queue.fail_task(task.task_id, error_msg)
                logger.warning(f"Worker {worker_id} failed task {task.task_id}: {error_msg}")

    def pause_worker(self, worker_id: str) -> bool:
        """Pause a worker.

        Args:
            worker_id: ID of the worker to pause.

        Returns:
            True if worker was found and paused.
        """
        registration = self._workers.get(worker_id)
        if registration and registration.status in (WorkerStatus.STARTING, WorkerStatus.RUNNING):
            registration.status = WorkerStatus.STOPPING
            return True
        return False

    def resume_worker(self, worker_id: str) -> bool:
        """Resume a paused worker.

        Args:
            worker_id: ID of the worker to resume.

        Returns:
            True if worker was found and resumed.
        """
        registration = self._workers.get(worker_id)
        if registration and registration.status == WorkerStatus.STOPPING:
            registration.status = WorkerStatus.RUNNING
            registration.error_count = 0
            return True
        return False

    def stop_worker(self, worker_id: str) -> bool:
        """Stop a worker.

        Args:
            worker_id: ID of the worker to stop.

        Returns:
            True if worker was found and stopped.
        """
        registration = self._workers.get(worker_id)
        if registration:
            registration.status = WorkerStatus.STOPPED
            return True
        return False

    def shutdown(self, timeout_seconds: float = 30.0) -> None:
        """Initiate graceful shutdown.

        Args:
            timeout_seconds: Maximum time to wait for workers to stop.
        """
        logger.info("Shutdown requested, stopping all workers...")
        self._running = False
        self._shutdown_requested = True
        self._shutdown_event.set()

    def get_worker_status(self, worker_id: str) -> Optional[WorkerRegistration]:
        """Get status of a specific worker."""
        return self._workers.get(worker_id)

    def get_all_workers(self) -> List[WorkerRegistration]:
        """Get status of all workers."""
        return list(self._workers.values())

    def get_healthy_workers(self) -> List[str]:
        """Get IDs of healthy (running) workers."""
        return [
            wid for wid, reg in self._workers.items()
            if reg.status == WorkerStatus.RUNNING or reg.status == WorkerStatus.IDLE
        ]

    def get_all_metrics(self) -> Dict[str, WorkerMetrics]:
        """Get metrics for all workers."""
        return {
            wid: reg.metrics
            for wid, reg in self._workers.items()
        }

    def get_overall_stats(self) -> Dict[str, Any]:
        """Get overall statistics across all workers."""
        total_processed = 0
        total_success = 0
        total_failed = 0
        total_uptime = 0.0
        running_count = 0

        for reg in self._workers.values():
            metrics = reg.metrics
            total_processed += metrics.tasks_processed
            total_success += metrics.tasks_success
            total_failed += metrics.tasks_failed

            if metrics.last_heartbeat:
                total_uptime += metrics.uptime_seconds

            if reg.status == WorkerStatus.RUNNING:
                running_count += 1

        return {
            "total_workers": len(self._workers),
            "running_workers": running_count,
            "total_tasks_processed": total_processed,
            "total_success": total_success,
            "total_failed": total_failed,
            "success_rate": total_success / total_processed if total_processed > 0 else 0.0,
            "avg_uptime": total_uptime / len(self._workers) if self._workers else 0.0,
        }

    def validate_system_integrity(self) -> Dict[str, Any]:
        """Validate system integrity and detect issues.

        Returns:
            Dictionary with integrity check results.
        """
        issues = []

        # Check for workers that appear stuck
        now = datetime.now()
        for wid, reg in self._workers.items():
            if reg.metrics.last_heartbeat:
                stale_seconds = (now - reg.metrics.last_heartbeat).total_seconds()
                if stale_seconds > self._heartbeat_timeout:
                    issues.append({
                        "worker_id": wid,
                        "issue": "stale_heartbeat",
                        "stale_seconds": stale_seconds,
                    })

        # Check for workers with too many errors
        for wid, reg in self._workers.items():
            if reg.error_count >= reg.config.max_errors_before_restart:
                issues.append({
                    "worker_id": wid,
                    "issue": "high_error_count",
                    "error_count": reg.error_count,
                })

        return {
            "healthy": len(issues) == 0,
            "issues": issues,
            "checked_at": datetime.now().isoformat(),
        }

    async def run(
        self,
        worker_count: int = 1,
        config: Optional[WorkerConfig] = None,
    ) -> None:
        """Run the supervisor with configurable worker count.

        This is the main entry point for running the supervisor.

        Args:
            worker_count: Number of worker processes.
            config: Worker configuration.
        """
        self._worker_count = worker_count
        await self.start_workers(config)

        # Wait for shutdown signal
        while not self._shutdown_event.is_set():
            await asyncio.sleep(0.1)

        # Wait for workers to finish
        await self._wait_for_workers(timeout=30.0)

    async def _wait_for_workers(self, timeout: float = 30.0) -> None:
        """Wait for all workers to stop.

        Args:
            timeout: Maximum time to wait.
        """
        start_time = datetime.now()

        while True:
            running = [
                wid for wid, reg in self._workers.items()
                if reg.status == WorkerStatus.RUNNING
            ]

            if not running:
                break

            elapsed = (datetime.now() - start_time).total_seconds()
            if elapsed >= timeout:
                logger.warning(f"Timeout waiting for {len(running)} workers to stop")
                break

            await asyncio.sleep(0.5)

    def health_check(self) -> Dict[str, Any]:
        """Perform health check on supervisor and all workers.

        Returns:
            Health status dictionary.
        """
        now = datetime.now()

        worker_healthy = {}
        worker_issues = {}

        for wid, reg in self._workers.items():
            metrics = reg.metrics

            # Check status
            if reg.status not in (WorkerStatus.RUNNING, WorkerStatus.IDLE):
                worker_healthy[wid] = False
                worker_issues[wid] = f"Status: {reg.status.value}"
                continue

            # Check heartbeat freshness
            if metrics.last_heartbeat:
                stale_seconds = (now - metrics.last_heartbeat).total_seconds()
                if stale_seconds > self._heartbeat_timeout:
                    worker_healthy[wid] = False
                    worker_issues[wid] = f"Stale heartbeat: {stale_seconds:.0f}s"
                    continue

            worker_healthy[wid] = True

        all_healthy = all(worker_healthy.values())

        return {
            "healthy": all_healthy and not self._shutdown_requested,
            "status": "shutdown_requested" if self._shutdown_requested else ("healthy" if all_healthy else "degraded"),
            "workers": worker_healthy,
            "issues": worker_issues,
            "worker_count": len(self._workers),
            "running": self._running,
        }