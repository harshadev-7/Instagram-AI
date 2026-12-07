"""Compliance checker engine for evaluating video sources against compliance rules.

This module provides the ComplianceChecker class that evaluates video sources
against registered compliance rules and produces compliance check results.
"""

import uuid
from datetime import datetime
from typing import Dict, Any, List, Optional

from backend.compliance.models import (
    ComplianceStatus,
    ComplianceCheck,
    ComplianceCheckResult,
    ComplianceRule,
    ComplianceRuleSeverity,
    ComplianceRuleType,
    ComplianceEvaluation,
    RightsConfirmation,
)
from backend.compliance.database import ComplianceDatabase


class ComplianceChecker:
    """Engine for evaluating video sources against compliance rules.

    The checker loads compliance rules from the database and evaluates
    video sources through those rules, producing compliance check results
    that track violations, warnings, and blocking decisions.
    """

    def __init__(self, database: Optional[ComplianceDatabase] = None):
        """Initialize the compliance checker.

        Args:
            database: ComplianceDatabase instance. If None, creates a default one.
        """
        self.db = database or ComplianceDatabase()
        self._rules_cache: Optional[List[ComplianceRule]] = None

    @property
    def rules(self) -> List[ComplianceRule]:
        """Get all enabled compliance rules from the database.

        Returns:
            List of enabled ComplianceRule instances.
        """
        if self._rules_cache is None:
            self._rules_cache = self.db.get_enabled_rules()
        return self._rules_cache

    def check_source(
        self,
        source_uuid: str,
        platform: str,
        checked_by: Optional[str] = None,
    ) -> ComplianceCheck:
        """Check a video source against all enabled compliance rules.

        Args:
            source_uuid: UUID of the video source to check.
            platform: Platform name (e.g., "youtube", "instagram").
            checked_by: Who performed the check (user, system, etc.).

        Returns:
            ComplianceCheck record with the evaluation results.
        """
        # Check if a check already exists for this source
        existing_check = self.db.get_check_by_source(source_uuid)
        if existing_check:
            # Reuse the existing check if it is still PENDING (not yet evaluated)
            # or if an override has been approved, so approved overrides are
            # honored on subsequent checks instead of re-blocking the source.
            if (
                existing_check.status == ComplianceStatus.PENDING
                or existing_check.override_approved
            ):
                return existing_check

        # Create a new compliance check record
        check = ComplianceCheck(
            source_uuid=source_uuid,
            platform=platform,
            status=ComplianceStatus.PENDING,
            checked_by=checked_by,
        )

        # Evaluate against all enabled rules
        evaluation = self._evaluate_rules(platform, source_uuid)
        check.overall_result = evaluation["overall_result"]
        check.checks = evaluation["checks"]
        check.violations = evaluation["violations"]
        check.warnings = evaluation["warnings"]
        check.recommendations = evaluation["recommendations"]

        # Determine blocking status
        check = self._determine_blocking_status(check)

        # Set final status
        check.status = evaluation["status"]

        # Persist the check
        check = self.db.add_check(check)

        # Refresh cache since rules may have changed
        self._rules_cache = None

        return check

    def _evaluate_rules(self, platform: str, source_uuid: str) -> Dict[str, Any]:
        """Evaluate all enabled rules against a source.

        Args:
            platform: Platform name.
            source_uuid: Source video UUID.

        Returns:
            Dictionary with evaluation results.
        """
        checks: List[Dict[str, Any]] = []
        violations: List[Dict[str, Any]] = []
        warnings: List[Dict[str, Any]] = []
        recommendations: List[str] = []

        for rule in self.rules:
            # Skip rules that don't apply to this platform
            if platform not in rule.platforms and "*" not in rule.platforms:
                continue

            # Skip disabled rules (shouldn't happen as we only get enabled rules)
            if not rule.enabled:
                continue

            # Run the rule check
            rule_result = self._apply_rule(rule, platform, source_uuid)

            check_entry = {
                "rule_id": rule.id,
                "rule_type": rule.rule_type.value,
                "severity": rule.severity.value,
                "name": rule.name,
                "description": rule.description,
                "result": rule_result["result"],
                "blocks": rule_result["blocks"],
                "requires_override": rule.requires_override,
                "audit_only": rule.audit_only,
                "parameters": rule.check_parameters,
            }
            checks.append(check_entry)

            # Collect violations and warnings
            if rule_result["result"] == ComplianceCheckResult.FAIL.value:
                violations.append({
                    "rule_id": rule.id,
                    "rule_type": rule.rule_type.value,
                    "severity": rule.severity.value,
                    "name": rule.name,
                    "description": rule.description,
                })

            if rule_result["result"] == ComplianceCheckResult.WARNING.value:
                warnings.append({
                    "rule_id": rule.id,
                    "rule_type": rule.rule_type.value,
                    "severity": rule.severity.value,
                    "name": rule.name,
                    "description": rule.description,
                })

            # Collect recommendations
            if rule_result.get("recommendations"):
                recommendations.extend(rule_result["recommendations"])

        return {
            "checks": checks,
            "violations": violations,
            "warnings": warnings,
            "recommendations": recommendations,
            "overall_result": self._compute_overall_result(violations, warnings),
            "status": self._compute_status(violations, warnings, len(checks)),
        }

    def _apply_rule(
        self, rule: ComplianceRule, platform: str, source_uuid: str
    ) -> Dict[str, Any]:
        """Apply a single compliance rule to a source.

        Args:
            rule: ComplianceRule to apply.
            platform: Platform name.
            source_uuid: Source video UUID.

        Returns:
            Dictionary with result, blocks flag, and optional recommendations.
        """
        # Default implementation - subclasses or rule-specific logic
        # should override this with actual compliance checking logic
        check_parameters = rule.check_parameters or {}

        # Basic rule evaluation based on rule type
        result = self._evaluate_by_rule_type(rule.rule_type, platform, check_parameters)

        return result

    def _evaluate_by_rule_type(
        self, rule_type: ComplianceRuleType, platform: str, parameters: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Evaluate a rule based on its type.

        Args:
            rule_type: Type of compliance rule.
            platform: Platform name.
            parameters: Rule check parameters.

        Returns:
            Dictionary with result, blocks flag, and optional recommendations.
        """
        # Default: pass for unknown rule types
        # Specific rule types should be handled by specific implementations
        result_map = {
            ComplianceRuleType.COPYRIGHT_STATUS: self._check_copyright_status,
            ComplianceRuleType.LICENSE_VALIDATION: self._check_license_validation,
            ComplianceRuleType.ATTRIBUTION_REQUIRED: self._check_attribution_required,
            ComplianceRuleType.PLATFORM_TOS: self._check_platform_tos,
            ComplianceRuleType.MEDIA_POLICY: self._check_media_policy,
            ComplianceRuleType.CONTENT_POLICY: self._check_content_policy,
            ComplianceRuleType.RIGHTS_CONFIRMATION: self._check_rights_confirmation,
            ComplianceRuleType.DERIVATIVE_WORK: self._check_derivative_work,
            ComplianceRuleType.METADATA_COMPLETENESS: self._check_metadata_completeness,
            ComplianceRuleType.SOURCE_ATTRIBUTION: self._check_source_attribution,
            ComplianceRuleType.REGIONAL_COMPLIANCE: self._check_regional_compliance,
            ComplianceRuleType.EXPORT_CONTROLS: self._check_export_controls,
        }

        checker = result_map.get(rule_type)
        if checker:
            return checker(platform, parameters)
        else:
            # Default: pass for unknown rule types
            return {
                "result": ComplianceCheckResult.PASS.value,
                "blocks": False,
                "recommendations": [],
            }

    # Individual rule check implementations

    def _check_copyright_status(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check copyright status of the media.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        # In a full implementation, this would inspect the media content
        # or check source metadata for copyright information
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_license_validation(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Validate licensing of the media.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_attribution_required(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check if attribution is required and present.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_platform_tos(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check platform Terms of Service compliance.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_media_policy(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check media policy compliance.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_content_policy(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check content policy compliance.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_rights_confirmation(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check rights confirmation for the source.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_derivative_work(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check if the work is a derivative and properly authorized.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_metadata_completeness(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check that required metadata is complete.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_source_attribution(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check source attribution requirements.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_regional_compliance(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check regional compliance requirements.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _check_export_controls(self, platform: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Check export control compliance.

        Args:
            platform: Platform name.
            parameters: Rule parameters.

        Returns:
            Check result dictionary.
        """
        # Placeholder implementation
        return {
            "result": ComplianceCheckResult.PASS.value,
            "blocks": False,
            "recommendations": [],
        }

    def _determine_blocking_status(self, check: ComplianceCheck) -> ComplianceCheck:
        """Determine if the check is blocked based on violations and rules.

        Args:
            check: ComplianceCheck to evaluate.

        Returns:
            Updated ComplianceCheck with blocking status set.
        """
        if not check.checks:
            check.is_blocked = False
            check.blocking_reason = ""
            return check

        # Find blocking violations (rules with severity BLOCK or ERROR that are not overridden)
        blocking_violations = []
        for violation in check.violations:
            # Look up the rule to check its severity
            rule_id = violation.get("rule_id", "")
            rule = None
            for r in self.db.get_all_rules():
                if r.id == rule_id:
                    rule = r
                    break

            if rule:
                # A rule blocks if severity is BLOCK or (ERROR and not overridden)
                severity = rule.severity
                if severity in (ComplianceRuleSeverity.BLOCK, ComplianceRuleSeverity.ERROR):
                    if not violation.get("overridden", False):
                        blocking_violations.append(violation)

        if blocking_violations:
            # Build blocking reason FIRST, then set is_blocked
            # (Pydantic validator requires blocking_reason when is_blocked is True)
            reasons = [v.get("name", "Unknown rule") for v in blocking_violations]
            check.blocking_reason = "; ".join(reasons)
            check.is_blocked = True
        else:
            check.is_blocked = False
            check.blocking_reason = ""

        return check

    def _compute_overall_result(self, violations: List[Dict[str, Any]], warnings: List[Dict[str, Any]]) -> str:
        """Compute the overall result string.

        Args:
            violations: List of violation dictionaries.
            warnings: List of warning dictionaries.

        Returns:
            Overall result string.
        """
        if violations:
            return ComplianceCheckResult.FAIL.value
        if warnings:
            return ComplianceCheckResult.WARNING.value
        return ComplianceCheckResult.PASS.value

    def _compute_status(
        self,
        violations: List[Dict[str, Any]],
        warnings: List[Dict[str, Any]],
        total_checks: int,
    ) -> ComplianceStatus:
        """Compute the ComplianceStatus based on evaluation results.

        Args:
            violations: List of violation dictionaries.
            warnings: List of warning dictionaries.
            total_checks: Total number of rules evaluated.

        Returns:
            ComplianceStatus value.
        """
        if violations:
            # Check if any violation is block-level and not overridden
            from backend.compliance.models import ComplianceRuleSeverity
            block_or_error = any(
                v.get("severity") in (ComplianceRuleSeverity.BLOCK.value, ComplianceRuleSeverity.ERROR.value)
                for v in violations
            )
            if block_or_error and not self._is_any_overridden(violations):
                return ComplianceStatus.BLOCKED
            return ComplianceStatus.FAILED
        if warnings:
            return ComplianceStatus.NEEDS_REVIEW
        return ComplianceStatus.PASSED

    def _is_any_overridden(self, violations: List[Dict[str, Any]]) -> bool:
        """Check if any violations have been overridden.

        Args:
            violations: List of violation dictionaries.

        Returns:
            True if any violation has been overridden.
        """
        # In a full implementation, this would check override status
        # from the compliance check record
        return False

    def approve_override(
        self,
        check_id: str,
        approved_by: str,
        notes: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> Optional[ComplianceCheck]:
        """Approve an override for a blocked compliance check.

        Args:
            check_id: ID of the compliance check to approve.
            approved_by: Who is approving the override.
            notes: Optional notes about the override.
            reason: Optional business justification for the override.

        Returns:
            Updated ComplianceCheck if found, None otherwise.
        """
        check = self.db.get_check_by_id(check_id)
        if check is None:
            return None

        check.override_approved = True
        check.override_approved_by = approved_by
        check.override_approved_at = datetime.now()
        if notes:
            check.override_notes = notes
        if reason:
            check.approval_reason = reason

        # Re-evaluate blocking status
        check = self._determine_blocking_status(check)

        # Update in database
        return self.db.update_check(check)

    def list_rules_summary(self) -> Dict[str, Any]:
        """Get a summary of all compliance rules.

        Returns:
            Dictionary with rule counts by type and severity.
        """
        rules = self.db.get_all_rules()
        stats = {
            "total": len(rules),
            "by_type": {},
            "by_severity": {},
            "enabled": sum(1 for r in rules if r.enabled),
            "requires_override": sum(1 for r in rules if r.requires_override),
            "audit_only": sum(1 for r in rules if r.audit_only),
        }

        for rule in rules:
            # By type
            rtype = rule.rule_type.value
            if rtype not in stats["by_type"]:
                stats["by_type"][rtype] = 0
            stats["by_type"][rtype] += 1

            # By severity
            sev = rule.severity.value
            if sev not in stats["by_severity"]:
                stats["by_severity"][sev] = 0
            stats["by_severity"][sev] += 1

        return stats