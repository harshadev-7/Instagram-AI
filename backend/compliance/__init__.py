# Instagram AI - Compliance Module Package
"""Compliance checking module for rights-respecting video workflows.

This module provides compliance verification and tracking for video sources
before they proceed through the acquisition and publishing pipeline.

Key components:
- ComplianceRule: Define compliance policies and checks
- ComplianceCheck: Record of a compliance check result
- ComplianceRule: Database model for storing compliance rules
- ComplianceChecker: Engine for evaluating compliance
- ComplianceDatabase: SQLite persistence layer

Usage:
    from backend.compliance import ComplianceChecker, ComplianceRule, ComplianceCheck

    # Create a compliance checker
    checker = ComplianceChecker()

    # Check a source for compliance
    check = checker.check_source(source_uuid="video-123", platform="youtube")

    # List all compliance rules
    rules = checker.list_rules()

    # Add a new compliance rule
    rule = ComplianceRule(
        rule_type="copyright_attribution",
        severity="error",
        description="Videos sourced from copyrighted material require attribution"
    )
    saved_rule = checker.add_rule(rule)
"""

from .models import (
    ComplianceCheck,
    ComplianceCheckResult,
    ComplianceRule,
    ComplianceRuleSeverity,
    ComplianceRuleType,
    ComplianceStatus,
)

from .database import ComplianceDatabase

from .checker import ComplianceChecker

__all__ = [
    # Models
    "ComplianceCheck",
    "ComplianceCheckResult",
    "ComplianceRule",
    "ComplianceRuleSeverity",
    "ComplianceRuleType",
    "ComplianceStatus",
    # Database
    "ComplianceDatabase",
    # Checker
    "ComplianceChecker",
]

__version__ = "0.1.0"