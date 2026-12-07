"""Workflow state manager for AI Orchestrator.

Handles state transitions, checkpointing, recovery, and workflow execution logic.
"""

import logging
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any, Callable, Awaitable
from enum import Enum

from .models import (
    OrchestratorJob,
    WorkflowState,
    ResearchResult,
    EditPlan,
    EditResult,
    PublishResult,
    ApprovalGate,
    ApprovalGateType,
    ApprovalDecision,
    CheckpointData,
    RecoveryAction,
    LEGAL_TRANSITIONS,
    is_valid_transition,
    get_next_states,
)

from .database import (
    create_job,
    get_job,
    get_job_by_id,
    update_job,
    save_checkpoint,
    get_checkpoints,
    get_latest_checkpoint,
)
from .config import get_config


logger = logging.getLogger(__name__)


class StateTransitionError(Exception):
    """Raised when an invalid state transition is attempted."""
    pass


class StateManager:
    """Manages workflow state transitions and persistence."""

    def __init__(self, config=None):
        self.config = config or get_config()

    def create_job(self, job: OrchestratorJob) -> OrchestratorJob:
        """Create a new job and persist it."""
        return create_job(job, self.config)

    def get_job(self, job_uuid: str) -> Optional[OrchestratorJob]:
        """Get a job by UUID."""
        return get_job(job_uuid, self.config)

    def get_job_by_id(self, job_id: int) -> Optional[OrchestratorJob]:
        """Get a job by database ID."""
        return get_job_by_id(job_id, self.config)

    def _persist(self, job: OrchestratorJob) -> bool:
        """Synchronously persist a job (for use within sync transition helpers)."""
        return update_job(job, self.config)

    async def update_job(self, job: OrchestratorJob) -> bool:
        """Update a job."""
        return update_job(job, self.config)

    def transition_state(
        self,
        job: OrchestratorJob,
        new_state: WorkflowState,
        checkpoint_data: Optional[Dict[str, Any]] = None,
        step_name: Optional[str] = None,
    ) -> bool:
        """Transition job to a new state with validation."""
        if not is_valid_transition(job.state, new_state):
            legal = get_next_states(job.state)
            raise StateTransitionError(
                f"Invalid transition from {job.state.value} to {new_state.value}. "
                f"Legal transitions: {[s.value for s in legal]}"
            )

        # Store previous state
        job.previous_state = job.state
        job.state = new_state
        job.updated_at = datetime.now(timezone.utc)

        # Add checkpoint if requested
        if step_name and checkpoint_data is not None:
            checkpoint = CheckpointData(
                workflow_id=job.job_uuid,
                state=new_state,
                step_name=step_name,
                data=checkpoint_data,
            )
            job.add_checkpoint(step_name, checkpoint_data)
            if job.id:
                save_checkpoint(job.id, checkpoint, self.config)

        # Persist
        success = self._persist(job)

        if success:
            logger.info(f"Job {job.job_uuid}: {job.previous_state.value} -> {new_state.value}")
        else:
            logger.error(f"Failed to persist state transition for job {job.job_uuid}")

        return success

    def force_transition(
        self,
        job: OrchestratorJob,
        new_state: WorkflowState,
        reason: str = "forced",
    ) -> bool:
        """Force a state transition (bypass validation - use with caution)."""
        logger.warning(f"FORCED transition for job {job.job_uuid}: {job.state.value} -> {new_state.value} ({reason})")
        job.previous_state = job.state
        job.state = new_state
        job.updated_at = datetime.now(timezone.utc)
        job.metadata['forced_transitions'] = job.metadata.get('forced_transitions', []) + [{
            'from': job.previous_state.value,
            'to': new_state.value,
            'reason': reason,
            'timestamp': datetime.now(timezone.utc).isoformat(),
        }]
        return self._persist(job)

    def mark_started(self, job: OrchestratorJob) -> bool:
        """Mark job as started."""
        if not job.started_at:
            job.started_at = datetime.now(timezone.utc)
        return self.transition_state(job, WorkflowState.RESEARCH_PENDING, step_name="workflow_start")

    async def mark_completed(self, job: OrchestratorJob) -> bool:
        """Mark job as completed."""
        job.completed_at = datetime.now(timezone.utc)
        return self.transition_state(job, WorkflowState.COMPLETED, step_name="workflow_complete")

    async def mark_failed(
        self,
        job: OrchestratorJob,
        error_message: str,
        error_code: Optional[str] = None,
        error_state: Optional[WorkflowState] = None,
        recovery_action: Optional[RecoveryAction] = None,
    ) -> bool:
        """Mark job as failed with error details."""
        job.error_message = error_message
        job.error_code = error_code
        job.error_state = error_state or job.state
        job.recovery_action = recovery_action
        return self.transition_state(job, WorkflowState.FAILED, step_name="workflow_failed")

    def mark_cancelled(self, job: OrchestratorJob, reason: str = "user_cancelled") -> bool:
        """Mark job as cancelled."""
        job.metadata['cancellation_reason'] = reason
        return self.transition_state(job, WorkflowState.CANCELLED, step_name="workflow_cancelled")

    def increment_retry(self, job: OrchestratorJob) -> bool:
        """Increment retry count and update last retry time."""
        job.retry_count += 1
        job.last_retry_at = datetime.now(timezone.utc)
        return self._persist(job)

    def can_retry(self, job: OrchestratorJob) -> bool:
        """Check if job can be retried."""
        return job.retry_count < job.max_retries

    def get_recovery_options(self, job: OrchestratorJob) -> List[RecoveryAction]:
        """Get available recovery actions for a failed job."""
        options = []

        if job.state == WorkflowState.RESEARCH_FAILED:
            options.append(RecoveryAction.RETRY)
        elif job.state == WorkflowState.EDIT_FAILED:
            options.append(RecoveryAction.RETRY)
        elif job.state == WorkflowState.PUBLISH_FAILED:
            options.append(RecoveryAction.RETRY)

        if job.state in (WorkflowState.FAILED,):
            options.append(RecoveryAction.RESTART)

        if job.state in (WorkflowState.EDIT_FAILED, WorkflowState.PUBLISH_FAILED):
            options.append(RecoveryAction.ROLLBACK)

        options.append(RecoveryAction.MANUAL_INTERVENTION)

        return options

    def apply_recovery(
        self,
        job: OrchestratorJob,
        action: RecoveryAction,
    ) -> bool:
        """Apply a recovery action to a job."""
        logger.info(f"Applying recovery action {action.value} to job {job.job_uuid}")

        if action == RecoveryAction.RETRY:
            # Retry from the pending state that was being executed when it failed
            if job.error_state == WorkflowState.RESEARCH_PENDING:
                return self.transition_state(job, WorkflowState.RESEARCH_PENDING, step_name="retry_research")
            elif job.error_state == WorkflowState.EDIT_PENDING:
                return self.transition_state(job, WorkflowState.EDIT_PENDING, step_name="retry_edit")
            elif job.error_state == WorkflowState.PUBLISH_PENDING:
                return self.transition_state(job, WorkflowState.PUBLISH_PENDING, step_name="retry_publish")
            else:
                return self.transition_state(job, WorkflowState.INITIALIZED, step_name="retry_from_start")

        elif action == RecoveryAction.ROLLBACK:
            # Roll back to previous state
            if job.previous_state:
                return self.transition_state(job, job.previous_state, step_name="rollback")
            return False

        elif action == RecoveryAction.RESTART:
            # Full restart
            job.retry_count = 0
            job.error_message = None
            job.error_code = None
            job.error_state = None
            job.recovery_action = None
            return self.transition_state(job, WorkflowState.INITIALIZED, step_name="restart")

        elif action == RecoveryAction.SKIP:
            # Skip current phase (move to next phase's pending state)
            # Map failed states to the next phase's pending state
            skip_map = {
                WorkflowState.RESEARCH_FAILED: WorkflowState.EDIT_PENDING,
                WorkflowState.EDIT_FAILED: WorkflowState.APPROVAL_PENDING,
                WorkflowState.PUBLISH_FAILED: WorkflowState.COMPLETED,
            }
            target_state = skip_map.get(job.state)
            if target_state:
                return self.transition_state(job, target_state, step_name="skip_step")
            return False

        elif action == RecoveryAction.MANUAL_INTERVENTION:
            # Mark for manual review
            job.metadata['requires_manual_intervention'] = True
            job.metadata['manual_intervention_timestamp'] = datetime.now(timezone.utc).isoformat()
            return self._persist(job)

        return False

    def get_jobs_for_recovery(self) -> List[OrchestratorJob]:
        """Get jobs that need recovery (failed but retryable)."""
        from .database import get_jobs_by_state
        failed_jobs = get_jobs_by_state([WorkflowState.FAILED], self.config)
        return [job for job in failed_jobs if self.can_retry(job)]

    def get_stale_jobs(self, max_age_hours: int = 24) -> List[OrchestratorJob]:
        """Get jobs that appear stuck in a non-terminal state."""
        from .database import get_pending_jobs
        pending = get_pending_jobs(self.config)
        cutoff = datetime.now(timezone.utc).timestamp() - (max_age_hours * 3600)

        stale = []
        for job in pending:
            # Check if job hasn't been updated recently (applies to pending AND running states)
            if job.updated_at and job.updated_at.timestamp() < cutoff:
                stale.append(job)
            # Check for jobs stuck in running states (additional check based on started_at)
            elif job.state in (WorkflowState.RESEARCH_RUNNING, WorkflowState.EDIT_RUNNING, WorkflowState.PUBLISH_RUNNING):
                if job.started_at and job.started_at.timestamp() < cutoff:
                    stale.append(job)

        return stale


class WorkflowExecutor:
    """Executes workflow steps with state management."""

    def __init__(self, state_manager: StateManager):
        self.state_manager = state_manager
        self._step_handlers: Dict[WorkflowState, Callable[[OrchestratorJob], Awaitable[bool]]] = {}

    def register_handler(self, state: WorkflowState, handler: Callable[[OrchestratorJob], Awaitable[bool]]) -> None:
        """Register a handler for a workflow state."""
        self._step_handlers[state] = handler

    async def execute_step(self, job: OrchestratorJob, step_state: WorkflowState) -> bool:
        """Execute a single workflow step."""
        # Ensure job is in the correct pending state first
        if job.state != step_state:
            # Transition to the pending state if we're in a valid previous state
            if step_state == WorkflowState.RESEARCH_PENDING and job.state == WorkflowState.INITIALIZED:
                self.state_manager.transition_state(job, WorkflowState.RESEARCH_PENDING, step_name="start_research_phase")
            elif step_state == WorkflowState.EDIT_PENDING and job.state == WorkflowState.RESEARCH_COMPLETED:
                self.state_manager.transition_state(job, WorkflowState.EDIT_PENDING, step_name="start_edit_phase")
            elif step_state == WorkflowState.PUBLISH_PENDING and job.state == WorkflowState.APPROVED:
                self.state_manager.transition_state(job, WorkflowState.PUBLISH_PENDING, step_name="start_publish_phase")
            else:
                # Invalid state for this step
                logger.error(f"Job {job.job_uuid} in invalid state {job.state.value} for step {step_state.value}")
                return False

        # Now transition to running state
        running_state = self._get_running_state(step_state)
        if running_state:
            self.state_manager.transition_state(job, running_state, step_name=f"start_{step_state.value}")

        # Execute handler
        handler = self._step_handlers.get(step_state)
        if not handler:
            logger.warning(f"No handler registered for state {step_state.value}")
            return False

        try:
            success = await handler(job)

            if success:
                # Transition to completed state
                completed_state = self._get_completed_state(step_state)
                if completed_state:
                    self.state_manager.transition_state(job, completed_state, step_name=f"complete_{step_state.value}")
            else:
                # Transition to failed state
                failed_state = self._get_failed_state(step_state)
                if failed_state:
                    self.state_manager.transition_state(
                        job, failed_state,
                        checkpoint_data={'error': 'Handler returned False'},
                        step_name=f"fail_{step_state.value}"
                    )

            return success

        except Exception as e:
            logger.error(f"Error executing step {step_state.value}: {e}")
            failed_state = self._get_failed_state(step_state)
            if failed_state:
                # Transition to the specific failed state (e.g., RESEARCH_FAILED), not FAILED
                self.state_manager.transition_state(
                    job, failed_state,
                    checkpoint_data={'error': str(e)},
                    step_name=f"fail_{step_state.value}"
                )
                # Record error details for recovery
                job.error_message = str(e)
                job.error_code = type(e).__name__
                job.error_state = step_state
                job.recovery_action = RecoveryAction.RETRY
                await self.state_manager.update_job(job)
            return False

    def _get_running_state(self, step_state: WorkflowState) -> Optional[WorkflowState]:
        """Get the running state for a step."""
        mapping = {
            WorkflowState.RESEARCH_PENDING: WorkflowState.RESEARCH_RUNNING,
            WorkflowState.EDIT_PENDING: WorkflowState.EDIT_RUNNING,
            WorkflowState.PUBLISH_PENDING: WorkflowState.PUBLISH_RUNNING,
        }
        return mapping.get(step_state)

    def _get_completed_state(self, step_state: WorkflowState) -> Optional[WorkflowState]:
        """Get the completed state for a step."""
        mapping = {
            WorkflowState.RESEARCH_PENDING: WorkflowState.RESEARCH_COMPLETED,
            WorkflowState.EDIT_PENDING: WorkflowState.EDIT_COMPLETED,
            WorkflowState.PUBLISH_PENDING: WorkflowState.PUBLISH_COMPLETED,
        }
        return mapping.get(step_state)

    def _get_failed_state(self, step_state: WorkflowState) -> Optional[WorkflowState]:
        """Get the failed state for a step."""
        mapping = {
            WorkflowState.RESEARCH_PENDING: WorkflowState.RESEARCH_FAILED,
            WorkflowState.EDIT_PENDING: WorkflowState.EDIT_FAILED,
            WorkflowState.PUBLISH_PENDING: WorkflowState.PUBLISH_FAILED,
        }
        return mapping.get(step_state)

    async def run_workflow(self, job: OrchestratorJob, approval_callback: Optional[Callable[[OrchestratorJob], Awaitable[bool]]] = None) -> bool:
        """Run (or resume) the complete workflow for a job.

        Supports resumption: each phase is guarded by an exact-state check, so a
        second call from a later state (e.g. APPROVED) skips completed phases.
        """
        # Mark as started (only from INITIALIZED - resumption skips this)
        if job.state == WorkflowState.INITIALIZED:
            self.state_manager.mark_started(job)

        # Research phase (only when pending)
        if job.state == WorkflowState.RESEARCH_PENDING:
            success = await self.execute_step(job, WorkflowState.RESEARCH_PENDING)
            if not success:
                return False

        # Transition research completion to edit phase
        if job.state == WorkflowState.RESEARCH_COMPLETED:
            self.state_manager.transition_state(job, WorkflowState.EDIT_PENDING, step_name="start_edit_phase")

        # Edit phase (only when pending)
        if job.state == WorkflowState.EDIT_PENDING:
            success = await self.execute_step(job, WorkflowState.EDIT_PENDING)
            if not success:
                return False

        # After edit, transition to approval pending (always required by workflow)
        if job.state == WorkflowState.EDIT_COMPLETED:
            self.state_manager.transition_state(job, WorkflowState.APPROVAL_PENDING, step_name="await_approval")

        # Approval phase
        if job.state == WorkflowState.APPROVAL_PENDING:
            has_required_gates = any(g.required for g in job.approval_gates)
            if has_required_gates and approval_callback is not None:
                # Process gates through the callback
                while job.state == WorkflowState.APPROVAL_PENDING:
                    decision = await approval_callback(job)
                    if decision is ApprovalDecision.APPROVED or decision is True:
                        approve_gate(job, approver="auto", feedback=None)
                    elif decision is ApprovalDecision.REJECTED or decision is False:
                        reject_gate(job, approver="auto", feedback="Rejected via callback")
                        return False
                    else:
                        # PENDING/EXPIRED or None - stop and wait for external approval
                        return False
            else:
                # No callback or no required gates - stop and wait for external approval
                # (unless auto-approved because there are no gates at all)
                if not job.approval_gates:
                    self.state_manager.transition_state(job, WorkflowState.APPROVED, step_name="auto_approve")
                else:
                    return False

        # If approved, proceed to publish
        if job.state == WorkflowState.APPROVED:
            self.state_manager.transition_state(job, WorkflowState.PUBLISH_PENDING, step_name="start_publish_phase")

        # Publish phase (only when pending)
        if job.state == WorkflowState.PUBLISH_PENDING:
            success = await self.execute_step(job, WorkflowState.PUBLISH_PENDING)
            if not success:
                return False

        # Final completion
        if job.state == WorkflowState.PUBLISH_COMPLETED:
            await self.state_manager.mark_completed(job)
            return True

        return False


# Approval gate management

def create_approval_gates(job: OrchestratorJob, config) -> List[ApprovalGate]:
    """Create approval gates based on configuration."""
    gates = []

    if config.require_rights_confirmation:
        gates.append(ApprovalGate(
            gate_type=ApprovalGateType.RIGHTS_CONFIRMATION,
            required=True,
            timeout_hours=config.approval_timeout_hours,
        ))

    if config.require_content_approval:
        gates.append(ApprovalGate(
            gate_type=ApprovalGateType.CONTENT_REVIEW,
            required=True,
            timeout_hours=config.approval_timeout_hours,
        ))

    if config.require_edit_approval:
        gates.append(ApprovalGate(
            gate_type=ApprovalGateType.EDIT_REVIEW,
            required=True,
            timeout_hours=config.approval_timeout_hours,
        ))

    if config.require_publish_approval:
        gates.append(ApprovalGate(
            gate_type=ApprovalGateType.PUBLISH_APPROVAL,
            required=True,
            timeout_hours=config.approval_timeout_hours,
        ))

    job.approval_gates = gates
    return gates


def get_current_gate(job: OrchestratorJob) -> Optional[ApprovalGate]:
    """Get the current pending approval gate."""
    if job.current_gate_index < len(job.approval_gates):
        return job.approval_gates[job.current_gate_index]
    return None


def approve_gate(job: OrchestratorJob, approver: str, feedback: Optional[str] = None) -> bool:
    """Approve the current gate."""
    gate = get_current_gate(job)
    if not gate:
        return False

    gate.decision = ApprovalDecision.APPROVED
    gate.decided_by = approver
    gate.decided_at = datetime.now(timezone.utc)
    gate.feedback = feedback

    # Move to next gate or continue workflow
    job.current_gate_index += 1

    if job.current_gate_index >= len(job.approval_gates):
        # All gates approved, continue workflow
        if job.state == WorkflowState.APPROVAL_PENDING:
            job.state = WorkflowState.APPROVED
            job.updated_at = datetime.now(timezone.utc)

    return True


def reject_gate(job: OrchestratorJob, approver: str, feedback: str) -> bool:
    """Reject the current gate."""
    gate = get_current_gate(job)
    if not gate:
        return False

    gate.decision = ApprovalDecision.REJECTED
    gate.decided_by = approver
    gate.decided_at = datetime.now(timezone.utc)
    gate.feedback = feedback

    # Handle rejection based on gate type - use force_transition since these may not be valid transitions
    if gate.gate_type == ApprovalGateType.CONTENT_REVIEW:
        # Go back to research pending
        from .models import is_valid_transition
        if not is_valid_transition(job.state, WorkflowState.RESEARCH_PENDING):
            from .state_manager import StateManager
            sm = StateManager()
            sm.force_transition(job, WorkflowState.RESEARCH_PENDING, reason=f"rejected_{gate.gate_type.value}")
        else:
            job.state = WorkflowState.RESEARCH_PENDING
            job.updated_at = datetime.now(timezone.utc)
    elif gate.gate_type == ApprovalGateType.EDIT_REVIEW:
        # Go back to edit pending
        from .models import is_valid_transition
        if not is_valid_transition(job.state, WorkflowState.EDIT_PENDING):
            from .state_manager import StateManager
            sm = StateManager()
            sm.force_transition(job, WorkflowState.EDIT_PENDING, reason=f"rejected_{gate.gate_type.value}")
        else:
            job.state = WorkflowState.EDIT_PENDING
            job.updated_at = datetime.now(timezone.utc)
    elif gate.gate_type == ApprovalGateType.PUBLISH_APPROVAL:
        # Go back to approval pending (re-review)
        from .models import is_valid_transition
        if not is_valid_transition(job.state, WorkflowState.APPROVAL_PENDING):
            from .state_manager import StateManager
            sm = StateManager()
            sm.force_transition(job, WorkflowState.APPROVAL_PENDING, reason=f"rejected_{gate.gate_type.value}")
        else:
            job.state = WorkflowState.APPROVAL_PENDING
            job.updated_at = datetime.now(timezone.utc)
    elif gate.gate_type == ApprovalGateType.RIGHTS_CONFIRMATION:
        # Cannot proceed without rights confirmation - go to research pending
        from .models import is_valid_transition
        if not is_valid_transition(job.state, WorkflowState.RESEARCH_PENDING):
            from .state_manager import StateManager
            sm = StateManager()
            sm.force_transition(job, WorkflowState.RESEARCH_PENDING, reason=f"rejected_{gate.gate_type.value}")
        else:
            job.state = WorkflowState.RESEARCH_PENDING
            job.updated_at = datetime.now(timezone.utc)

    # Persist the state change
    from .database import update_job
    from .config import get_config
    return update_job(job, get_config())


def check_gate_timeouts(job: OrchestratorJob) -> List[ApprovalGate]:
    """Check for expired approval gates."""
    expired = []
    now = datetime.now(timezone.utc)

    for gate in job.approval_gates:
        if gate.decision == ApprovalDecision.PENDING and gate.decided_at is None:
            # Check if gate was created more than timeout_hours ago
            # We'll use job.updated_at as a proxy for gate creation time
            if job.updated_at:
                elapsed_hours = (now - job.updated_at).total_seconds() / 3600
                if elapsed_hours > gate.timeout_hours:
                    gate.decision = ApprovalDecision.EXPIRED
                    expired.append(gate)

    return expired