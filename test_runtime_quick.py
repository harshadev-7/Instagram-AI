#!/usr/bin/env python
"""Quick test for runtime infrastructure verification."""
import sys
sys.path.insert(0, '.')

print("Testing runtime imports...")

# Test 1: TaskQueue imports
try:
    from backend.runtime.task_queue import TaskQueue, TaskStatus, TaskPriority
    print("✓ TaskQueue imports successful")
except Exception as e:
    print(f"✗ TaskQueue import failed: {e}")
    sys.exit(1)

# Test 2: WorkerSupervisor imports
try:
    from backend.runtime.worker_supervisor import WorkerSupervisor, WorkerConfig, WorkerStatus
    print("✓ WorkerSupervisor imports successful")
except Exception as e:
    print(f"✗ WorkerSupervisor import failed: {e}")
    sys.exit(1)

# Test 3: DashboardAPI imports
try:
    from backend.runtime.dashboard_api import DashboardAPI, DashboardConfig
    print("✓ DashboardAPI imports successful")
except Exception as e:
    print(f"✗ DashboardAPI import failed: {e}")
    sys.exit(1)

# Test 4: AgentServiceAdapter imports
try:
    from backend.runtime.agent_service_adapter import AgentServiceAdapter, ServiceEndpoint, ServiceStatus
    print("✓ AgentServiceAdapter imports successful")
except Exception as e:
    print(f"✗ AgentServiceAdapter import failed: {e}")
    sys.exit(1)

# Test 5: Enum values
try:
    assert TaskStatus.PENDING.value == "pending"
    assert TaskStatus.RUNNING.value == "running"
    assert TaskPriority.NORMAL.value == 1
    assert TaskPriority.HIGH.value == 2
    assert TaskPriority.CRITICAL.value == 3
    print("✓ Enum values correct")
except Exception as e:
    print(f"✗ Enum values test failed: {e}")
    sys.exit(1)

# Test 6: Enum parsing (case-insensitive)
try:
    status = TaskStatus("PENDING")
    print(f"✓ TaskStatus('PENDING') = {status}")

    status2 = TaskStatus("pending")
    print(f"✓ TaskStatus('pending') = {status2}")
except Exception as e:
    print(f"✗ Enum parsing failed: {e}")
    sys.exit(1)

# Test 7: WorkerStatus enums
try:
    assert WorkerStatus.STARTING.value == "starting"
    assert WorkerStatus.RUNNING.value == "running"
    assert WorkerStatus.STOPPED.value == "stopped"
    assert WorkerStatus.ERROR.value == "error"
    assert WorkerStatus.CRASHED.value == "crashed"
    print("✓ WorkerStatus enums correct")
except Exception as e:
    print(f"✗ WorkerStatus enums test failed: {e}")
    sys.exit(1)

# Test 8: TaskQueue with in-memory database
try:
    import asyncio
    queue = TaskQueue(db_path=":memory:")
    task = queue.add_task("test_task", {"test": "data"}, priority=TaskPriority.HIGH)
    print(f"✓ TaskQueue add_task successful: {task.task_id}")

    stats = queue.get_stats()
    print(f"✓ TaskQueue get_stats: {stats}")
except Exception as e:
    print(f"✗ TaskQueue operations failed: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

print("\n" + "="*50)
print("ALL TESTS PASSED!")
print("="*50)