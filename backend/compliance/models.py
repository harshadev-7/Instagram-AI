"""Data models for the Instagram AI Compliance Module.

This module defines Pydantic models for compliance checking with
proper tracking of checks, results, and policy rules.
"""

from enum import Enum
from datetime import datetime
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional, Dict, Any, List
import uuid


class ComplianceStatus(str, Enum):
    """Status of a compliance check result."""
    PENDING = "pending"  # Check not yet completed
    PASSED = "passed"  # All checks passed
    FAILED = "failed"  # One or more checks failed
    NEEDS_REVIEW = "needs_review"  # Requires manual review
    WARN = "warn"  # Proceed with caution - issues identified
    REQUIRE_APPROVAL = "require_approval"  # Requires explicit approval before proceeding
    BLOCKED = "blocked"  # Blocked from proceeding
    IDENTITY_UNKNOWN = "identity_unknown"  # Source identity/ownership cannot be verified


class ComplianceCheckResult(str, Enum):
    """Individual check result within a compliance evaluation."""
    PASS = "pass"
    FAIL = "fail"
    WARNING = "warning"
    NOT_CHECKED = "not_checked"
    ERROR = "error"


class ComplianceRuleSeverity(str, Enum):
    """Severity level of a compliance rule."""
    INFO = "info"  # Informational, no blocking
    WARNING = "warning"  # Warning but allow proceeding
    ERROR = "error"  # Blocks progression unless overridden
    BLOCK = "block"  # Hard block from proceeding


class ComplianceRuleType(str, Enum):
    """Type/category of compliance rule."""
    # Copyright and licensing
    COPYRIGHT_STATUS = "copyright_status"
    LICENSE_VALIDATION = "license_validation"
    ATTRIBUTION_REQUIRED = "attribution_required"

    # Platform policies
    PLATFORM_TOS = "platform_tos"
    MEDIA_POLICY = "media_policy"
    CONTENT_POLICY = "content_policy"

    # Rights management
    RIGHTS_CONFIRMATION = "rights_confirmation"
    DERIVATIVE_WORK = "derivative_work"

    # Metadata requirements
    METADATA_COMPLETENESS = "metadata_completeness"
    SOURCE_ATTRIBUTION = "source_attribution"

    # Regional/legal
    REGIONAL_COMPLIANCE = "regional_compliance"
    EXPORT_CONTROLS = "export_controls"

    # Custom rules
    CUSTOM = "custom"


class ComplianceRule(BaseModel):
    """A compliance rule that defines what to check for."""
    id: Optional[str] = Field(default_factory=lambda: str(uuid.uuid4()))

    rule_type: ComplianceRuleType
    severity: ComplianceRuleSeverity = ComplianceRuleSeverity.WARNING

    # Rule metadata
    name: str = ""  # Human-readable name
    description: str = ""  # Detailed description
    version: str = "1.0"

    # Check configuration
    check_parameters: Dict[str, Any] = Field(default_factory=dict)
    platforms: List[str] = Field(default_factory=lambda: ["*"])  # "*" means all platforms

    # Enforcement
    enabled: bool = True
    requires_override: bool = False  # Can be overridden with approval
    audit_only: bool = False  # If True, never blocks (audit mode)

    # Metadata
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    created_by: Optional[str] = None

    @field_validator('name')
    @classmethod
    def validate_name(cls, v):
        if not v:
            raise ValueError('name is required')
        return v.strip()


class ComplianceCheck(BaseModel):
    """Record of a compliance evaluation for a video source."""
    id: Optional[str] = Field(default_factory=lambda: str(uuid.uuid4()))

    # Source identification
    source_uuid: str
    platform: str  # Platform enum value

    # Check results
    status: ComplianceStatus = ComplianceStatus.PENDING
    overall_result: str = ""  # Summary message

    # Individual check results
    checks: List[Dict[str, Any]] = Field(default_factory=list)
    violations: List[Dict[str, Any]] = Field(default_factory=list)
    warnings: List[Dict[str, Any]] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)

    # Blocking decisions
    is_blocked: bool = False
    blocking_reason: Optional[str] = None

    # Override tracking
    override_approved: bool = False
    override_approved_by: Optional[str] = None
    override_approved_at: Optional[datetime] = None
    override_notes: Optional[str] = None
    approval_reason: Optional[str] = None  # Business justification for approval

    # Policy configuration - controls default behavior for compliance statuses
    policy_config: Optional[Dict[str, Any]] = Field(default_factory=dict)
    # permit_identity_unknown: When True, WARN status allows proceeding instead of PENDING_APPROVAL
    # permit_warn_proceeding: When True, WARN allows proceeding; when False, sets PENDING_APPROVAL
    # Default: Both True for backward compatibility, can be configured per-policy

    # Metadata
    checked_at: datetime = Field(default_factory=datetime.now)
    checked_by: Optional[str] = None

    model_config = {"validate_assignment": True}

    def get_policy(self, key: str, default: Any = None) -> Any:
        """Get a policy configuration value.

        Args:
            key: Policy key to retrieve.
            default: Default value if key not found.

        Returns:
            The policy value or default.
        """
        if self.policy_config is None:
            return default
        return self.policy_config.get(key, default)

    def should_permit_identity_unknown(self) -> bool:
        """Check if IDENTITY_UNKNOWN status should permit proceeding.

        Returns:
            True if identity_unknown should allow proceeding (default: False).
        """
        return self.get_policy("permit_identity_unknown", False)

    def should_permit_warn_proceeding(self) -> bool:
        """Check if WARN status should permit proceeding.

        Returns:
            True if warn should allow proceeding (default: False).
        """
        return self.get_policy("permit_warn_proceeding", False)

    @model_validator(mode='after')
    def validate_status_consistency(self):
        """Ensure blocked status is consistent with is_blocked."""
        if self.is_blocked and self.blocking_reason is None:
            raise ValueError('blocking_reason required when is_blocked is True')
        return self

    def check_passed(self) -> bool:
        """Check if all required checks passed."""
        return self.status == ComplianceStatus.PASSED

    def has_warnings(self) -> bool:
        """Check if any checks produced warnings."""
        return any(
            check.get('result') == ComplianceCheckResult.WARNING.value
            for check in self.checks
        )

    def get_failed_checks(self) -> List[Dict[str, Any]]:
        """Get list of failed checks."""
        return [
            check for check in self.checks
            if check.get('result') == ComplianceCheckResult.FAIL.value
        ]

    def get_blocking_checks(self) -> List[Dict[str, Any]]:
        """Get list of checks that would block progression."""
        return [
            check for check in self.checks
            if check.get('blocks', False) is True
        ]


class ComplianceEvaluation(BaseModel):
    """Result of evaluating a source against compliance rules."""
    source_uuid: str
    platform: str

    # Overall decision
    can_proceed: bool
    status: ComplianceStatus

    # Rule violations
    violations: List[Dict[str, Any]] = Field(default_factory=list)
    warnings: List[Dict[str, Any]] = Field(default_factory=list)

    # Recommendations
    recommendations: List[str] = Field(default_factory=list)

    # Required actions
    requires_rights_confirmation: bool = False
    requires_manual_review: bool = False
    requires_attribution: bool = False

    overall_message: str = ""


class RightsConfirmation(BaseModel):
    """Record of rights confirmation for a source."""
    source_uuid: str
    rights_status: str  # RightsStatus enum value

    confirmation_type: str  # own, licensed, fair_use, etc.
    confirmed_by: str  # User who confirmed
    confirmed_at: datetime = Field(default_factory=datetime.now)

    # Rights details
    rights_notes: str = ""
    license_type: Optional[str] = None
    attribution_required: bool = False
    attribution_text: Optional[str] = None

    # Attachments
    documentation_path: Optional[str] = None

    model_config = {"validate_assignment": True}

    @field_validator('confirmation_type')
    @classmethod
    def validate_confirmation_type(cls, v):
        valid_types = ['own', 'licensed', 'fair_use', 'public_domain', 'other']
        if v not in valid_types:
            raise ValueError(f'confirmation_type must be one of {valid_types}')
        return v