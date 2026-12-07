"""Tests for the Instagram AI Compliance Module.

Tests cover the database layer, compliance checker, and model validation.
"""

import json
import os
import tempfile
import pytest

from backend.compliance.models import (
    ComplianceStatus,
    ComplianceCheckResult,
    ComplianceRule,
    ComplianceRuleSeverity,
    ComplianceRuleType,
    ComplianceRule,
    ComplianceCheck,
    ComplianceEvaluation,
    RightsConfirmation,
)
from backend.compliance.database import ComplianceDatabase
from backend.compliance.checker import ComplianceChecker


@pytest.fixture
def temp_db():
    """Create a temporary database for testing."""
    db_fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(db_fd)
    db = ComplianceDatabase(db_path)
    yield db
    # Cleanup
    try:
        os.unlink(db_path)
    except OSError:
        pass


@pytest.fixture
def compliance_checker(temp_db):
    """Create a ComplianceChecker instance with temp database."""
    from backend.compliance.checker import ComplianceChecker
    return ComplianceChecker(database=temp_db)


def test_database_init(temp_db):
    """Test database initialization creates tables."""
    # Tables should exist after init
    with temp_db._get_connection() as conn:
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = [t[0] for t in tables]
        assert "compliance_rules" in table_names
        assert "compliance_checks" in table_names
        assert "schema_migrations" in table_names


def test_add_and_get_rule(temp_db):
    """Test adding and retrieving a compliance rule."""
    rule = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        severity=ComplianceRuleSeverity.WARNING,
        name="Test Copyright Rule",
        description="Test description for copyright status",
    )

    added_rule = temp_db.add_rule(rule)
    assert added_rule.id is not None
    assert added_rule.name == "Test Copyright Rule"
    assert added_rule.rule_type == ComplianceRuleType.COPYRIGHT_STATUS

    # Retrieve the rule
    retrieved = temp_db.get_rule(added_rule.id)
    assert retrieved is not None
    assert retrieved.name == "Test Copyright Rule"
    assert retrieved.rule_type == ComplianceRuleType.COPYRIGHT_STATUS


def test_get_rules_by_type(temp_db):
    """Test getting rules by type."""
    # Add rules of different types
    rule1 = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        name="Copyright Rule 1",
        description="Test 1",
    )
    temp_db.add_rule(rule1)

    rule2 = ComplianceRule(
        rule_type=ComplianceRuleType.LICENSE_VALIDATION,
        name="License Rule 1",
        description="Test 2",
    )
    temp_db.add_rule(rule2)

    # Get rules by type
    copyright_rules = temp_db.get_rules_by_type(ComplianceRuleType.COPYRIGHT_STATUS)
    assert len(copyright_rules) == 1
    assert copyright_rules[0].name == "Copyright Rule 1"

    license_rules = temp_db.get_rules_by_type(ComplianceRuleType.LICENSE_VALIDATION)
    assert len(license_rules) == 1
    assert license_rules[0].name == "License Rule 1"


def test_get_enabled_rules(temp_db):
    """Test getting enabled rules."""
    # Add an enabled rule
    rule1 = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        name="Enabled Rule",
        description="Should be enabled",
        enabled=True,
    )
    temp_db.add_rule(rule1)

    # Add a disabled rule
    rule2 = ComplianceRule(
        rule_type=ComplianceRuleType.PLATFORM_TOS,
        name="Disabled Rule",
        description="Should be disabled",
        enabled=False,
    )
    temp_db.add_rule(rule2)

    enabled = temp_db.get_enabled_rules()
    assert len(enabled) == 1
    assert enabled[0].name == "Enabled Rule"


def test_get_all_rules(temp_db):
    """Test getting all rules."""
    rule1 = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        name="Rule 1",
        description="Test 1",
    )
    temp_db.add_rule(rule1)

    rule2 = ComplianceRule(
        rule_type=ComplianceRuleType.MEDIA_POLICY,
        name="Rule 2",
        description="Test 2",
    )
    temp_db.add_rule(rule2)

    all_rules = temp_db.get_all_rules()
    assert len(all_rules) == 2


def test_update_rule(temp_db):
    """Test updating a compliance rule."""
    rule = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        name="Original Name",
        description="Original description",
    )
    added = temp_db.add_rule(rule)

    # Update the rule
    added.name = "Updated Name"
    added.description = "Updated description"
    updated = temp_db.update_rule(added)

    assert updated.name == "Updated Name"
    assert updated.description == "Updated description"

    # Verify in database
    retrieved = temp_db.get_rule(added.id)
    assert retrieved.name == "Updated Name"


def test_delete_rule(temp_db):
    """Test deleting a compliance rule."""
    rule = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        name="To Be Deleted",
        description="Will be removed",
    )
    added = temp_db.add_rule(rule)

    # Delete the rule
    deleted = temp_db.delete_rule(added.id)
    assert deleted is True

    # Verify it's gone
    retrieved = temp_db.get_rule(added.id)
    assert retrieved is None


def test_add_and_get_check(temp_db):
    """Test adding and retrieving a compliance check."""
    # First add a rule
    rule = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        name="Test Rule",
        description="Test description",
    )
    temp_db.add_rule(rule)

    # Add a check
    check = ComplianceCheck(
        source_uuid="test-source-123",
        platform="youtube",
        status=ComplianceStatus.PENDING,
    )
    added_check = temp_db.add_check(check)
    assert added_check.id is not None
    assert added_check.source_uuid == "test-source-123"
    assert added_check.platform == "youtube"
    assert added_check.status == ComplianceStatus.PENDING

    # Retrieve the check
    retrieved = temp_db.get_check_by_id(added_check.id)
    assert retrieved is not None
    assert retrieved.source_uuid == "test-source-123"


def test_get_check_by_source(temp_db):
    """Test getting check by source UUID."""
    # Add a rule
    rule = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        name="Test Rule",
        description="Test description",
    )
    temp_db.add_rule(rule)

    # Add checks for different sources
    check1 = ComplianceCheck(
        source_uuid="source-1",
        platform="youtube",
        status=ComplianceStatus.PENDING,
    )
    temp_db.add_check(check1)

    check2 = ComplianceCheck(
        source_uuid="source-2",
        platform="instagram",
        status=ComplianceStatus.PENDING,
    )
    temp_db.add_check(check2)

    # Get check by source
    retrieved = temp_db.get_check_by_source("source-1")
    assert retrieved is not None
    assert retrieved.source_uuid == "source-1"
    assert retrieved.platform == "youtube"

    # Get non-existent source
    none_retrieved = temp_db.get_check_by_source("nonexistent")
    assert none_retrieved is None


def test_get_checks_by_platform(temp_db):
    """Test getting checks by platform."""
    # Add rules
    rule = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        name="Test Rule",
        description="Test description",
    )
    temp_db.add_rule(rule)

    # Add checks for different platforms
    check1 = ComplianceCheck(
        source_uuid="source-1",
        platform="youtube",
        status=ComplianceStatus.PENDING,
    )
    temp_db.add_check(check1)

    check2 = ComplianceCheck(
        source_uuid="source-2",
        platform="instagram",
        status=ComplianceStatus.PENDING,
    )
    temp_db.add_check(check2)

    check3 = ComplianceCheck(
        source_uuid="source-3",
        platform="youtube",
        status=ComplianceStatus.PENDING,
    )
    temp_db.add_check(check3)

    # Get checks by platform
    youtube_checks = temp_db.get_checks_by_platform("youtube")
    assert len(youtube_checks) == 2

    instagram_checks = temp_db.get_checks_by_platform("instagram")
    assert len(instagram_checks) == 1


def test_get_blocked_checks(temp_db):
    """Test getting blocked checks."""
    # Add a rule that would block
    rule = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        severity=ComplianceRuleSeverity.BLOCK,
        name="Blocking Rule",
        description="This rule blocks",
    )
    temp_db.add_rule(rule)

    # Add a non-blocking rule
    rule2 = ComplianceRule(
        rule_type=ComplianceRuleType.PLATFORM_TOS,
        severity=ComplianceRuleSeverity.WARNING,
        name="Warning Rule",
        description="This is a warning",
    )
    temp_db.add_rule(rule2)

    # Add blocked check
    check1 = ComplianceCheck(
        source_uuid="blocked-source",
        platform="youtube",
        status=ComplianceStatus.PENDING,
        is_blocked=True,
        blocking_reason="Blocking rule failed",
    )
    temp_db.add_check(check1)

    # Add non-blocked check
    check2 = ComplianceCheck(
        source_uuid="allowed-source",
        platform="youtube",
        status=ComplianceStatus.PENDING,
        is_blocked=False,
        blocking_reason="",
    )
    temp_db.add_check(check2)

    blocked = temp_db.get_blocked_checks()
    assert len(blocked) == 1
    assert blocked[0].source_uuid == "blocked-source"


def test_get_checks_by_status(temp_db):
    """Test getting checks by status."""
    # Add checks with different statuses
    check1 = ComplianceCheck(
        source_uuid="source-1",
        platform="youtube",
        status=ComplianceStatus.PASSED,
    )
    temp_db.add_check(check1)

    check2 = ComplianceCheck(
        source_uuid="source-2",
        platform="youtube",
        status=ComplianceStatus.FAILED,
    )
    temp_db.add_check(check2)

    check3 = ComplianceCheck(
        source_uuid="source-3",
        platform="youtube",
        status=ComplianceStatus.PENDING,
    )
    temp_db.add_check(check3)

    passed = temp_db.get_checks_by_status(ComplianceStatus.PASSED)
    assert len(passed) == 1
    assert passed[0].status == ComplianceStatus.PASSED

    failed = temp_db.get_checks_by_status(ComplianceStatus.FAILED)
    assert len(failed) == 1
    assert failed[0].status == ComplianceStatus.FAILED


def test_get_all_checks(temp_db):
    """Test getting all checks."""
    # Add a few checks
    for i in range(3):
        check = ComplianceCheck(
            source_uuid=f"source-{i}",
            platform="youtube",
            status=ComplianceStatus.PENDING,
        )
        temp_db.add_check(check)

    all_checks = temp_db.get_all_checks()
    assert len(all_checks) == 3


def test_clear_all_checks(temp_db):
    """Test clearing all checks."""
    # Add a few checks
    for i in range(3):
        check = ComplianceCheck(
            source_uuid=f"source-{i}",
            platform="youtube",
            status=ComplianceStatus.PENDING,
        )
        temp_db.add_check(check)

    # Clear all
    count = temp_db.clear_all_checks()
    assert count == 3

    # Verify they're gone
    all_checks = temp_db.get_all_checks()
    assert len(all_checks) == 0


def test_get_rule_stats(temp_db):
    """Test getting rule statistics."""
    # Add rules of different types and severities
    rule1 = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        severity=ComplianceRuleSeverity.WARNING,
        name="Copyright Warning",
        description="Copyright warning",
    )
    temp_db.add_rule(rule1)

    rule2 = ComplianceRule(
        rule_type=ComplianceRuleType.LICENSE_VALIDATION,
        severity=ComplianceRuleSeverity.ERROR,
        name="License Error",
        description="License error",
    )
    temp_db.add_rule(rule2)

    rule3 = ComplianceRule(
        rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
        severity=ComplianceRuleSeverity.ERROR,
        name="Another Copyright Error",
        description="Another copyright error",
    )
    temp_db.add_rule(rule3)

    stats = temp_db.get_rule_stats()
    assert "copyright_status:warning" in stats
    assert "copyright_status:error" in stats
    assert "license_validation:error" in stats
    assert stats["copyright_status:warning"] == 1  # rule1
    assert stats["copyright_status:error"] == 1  # rule3
    assert stats["license_validation:error"] == 1  # rule2


def test_get_check_stats(temp_db):
    """Test getting check statistics."""
    # Add checks with different statuses
    for i in range(2):
        check = ComplianceCheck(
            source_uuid=f"source-{i}",
            platform="youtube",
            status=ComplianceStatus.PASSED,
        )
        temp_db.add_check(check)

    check2 = ComplianceCheck(
        source_uuid="source-2",
        platform="youtube",
        status=ComplianceStatus.FAILED,
    )
    temp_db.add_check(check2)

    stats = temp_db.get_check_stats()
    assert stats.get("passed", 0) == 2
    assert stats.get("failed", 0) == 1


def test_compliance_check_model_validation():
    """Test ComplianceCheck model validation."""
    # Valid check
    check = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.PENDING,
    )
    assert check.id is not None
    assert check.source_uuid == "test-source"
    assert check.platform == "youtube"
    assert check.status == ComplianceStatus.PENDING

    # Check with blocking
    check_blocked = ComplianceCheck(
        source_uuid="blocked-source",
        platform="youtube",
        status=ComplianceStatus.BLOCKED,
        is_blocked=True,
        blocking_reason="Copyright violation",
    )
    assert check_blocked.is_blocked is True
    assert check_blocked.blocking_reason == "Copyright violation"


def test_compliance_evaluation_model():
    """Test ComplianceEvaluation model."""
    evaluation = ComplianceEvaluation(
        source_uuid="test-source",
        platform="youtube",
        can_proceed=True,
        status=ComplianceStatus.PASSED,
        violations=[],
        warnings=[],
        recommendations=[],
        requires_rights_confirmation=False,
        requires_manual_review=False,
        requires_attribution=False,
        overall_message="All checks passed",
    )
    assert evaluation.can_proceed is True
    assert evaluation.status == ComplianceStatus.PASSED
    assert evaluation.overall_message == "All checks passed"


def test_rights_confirmation_model():
    """Test RightsConfirmation model."""
    rc = RightsConfirmation(
        source_uuid="test-source",
        rights_status="own",
        confirmation_type="own",
        confirmed_by="test-user",
        rights_notes="User owns the content",
        license_type="standard",
        attribution_required=False,
        attribution_text=None,
        documentation_path="/path/to/docs",
    )
    assert rc.source_uuid == "test-source"
    assert rc.rights_status == "own"
    assert rc.confirmation_type == "own"
    assert rc.license_type == "standard"
    assert rc.documentation_path == "/path/to/docs"


def test_rights_confirmation_validation():
    """Test RightsConfirmation model validation."""
    # Valid type
    rc = RightsConfirmation(
        source_uuid="test-source",
        rights_status="licensed",
        confirmation_type="licensed",
        confirmed_by="test-user",
    )
    assert rc.confirmation_type == "licensed"

    # Invalid type should raise error
    try:
        RightsConfirmation(
            source_uuid="test-source",
            rights_status="own",
            confirmation_type="invalid_type",
            confirmed_by="test-user",
        )
        assert False, "Should have raised ValueError"
    except ValueError as e:
        assert "confirmation_type" in str(e).lower()


def test_compliance_check_methods():
    """Test ComplianceCheck utility methods."""
    check = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.PASSED,
        checks=[],
    )

    # check_passed - PASSED status should return True
    assert check.check_passed() is True

    # check_passed - FAILED status should return False
    check_failed = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.FAILED,
        checks=[],
    )
    assert check_failed.check_passed() is False

    # has_warnings - with no warnings
    assert check.has_warnings() is False

    # has_warnings - with a warning
    check_with_warning = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.NEEDS_REVIEW,
        checks=[
            {"result": "warning", "blocks": False},
        ],
    )
    assert check_with_warning.has_warnings() is True

    # get_failed_checks - with no failures
    assert check.get_failed_checks() == []

    # get_failed_checks - with a failure
    check_with_failure = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.FAILED,
        checks=[
            {"result": "fail", "blocks": True},
        ],
    )
    assert len(check_with_failure.get_failed_checks()) == 1

    # get_blocking_checks - with no blocking checks
    assert check.get_blocking_checks() == []

    # get_blocking_checks - with a blocking check
    check_with_block = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.BLOCKED,
        checks=[
            {"result": "fail", "blocks": True},
        ],
    )
    assert len(check_with_block.get_blocking_checks()) == 1


def test_compliance_status_policy_methods():
    """Test policy configuration methods for WARN and IDENTITY_UNKNOWN statuses."""

    # Test should_permit_identity_unknown defaults to False
    check_unknown = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.IDENTITY_UNKNOWN,
    )
    assert check_unknown.should_permit_identity_unknown() is False

    # Test should_permit_identity_unknown returns True when configured
    check_unknown_permit = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.IDENTITY_UNKNOWN,
        policy_config={"permit_identity_unknown": True},
    )
    assert check_unknown_permit.should_permit_identity_unknown() is True

    # Test should_permit_warn_proceeding defaults to False
    check_warn = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.WARN,
    )
    assert check_warn.should_permit_warn_proceeding() is False

    # Test should_permit_warn_proceeding returns True when configured
    check_warn_permit = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.WARN,
        policy_config={"permit_warn_proceeding": True},
    )
    assert check_warn_permit.should_permit_warn_proceeding() is True


def test_get_policy_methods():
    """Test ComplianceCheck.get_policy() method."""
    check = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.PASSED,
    )

    # Test default values
    assert check.get_policy("nonexistent_key", "default") == "default"
    assert check.get_policy("permit_identity_unknown", False) is False
    assert check.get_policy("permit_warn_proceeding", False) is False

    # Test with policy_config set
    check_with_policy = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.PASSED,
        policy_config={
            "permit_identity_unknown": True,
            "permit_warn_proceeding": True,
            "custom_policy": "value",
        },
    )
    assert check_with_policy.get_policy("permit_identity_unknown") is True
    assert check_with_policy.get_policy("permit_warn_proceeding") is True
    assert check_with_policy.get_policy("custom_policy") == "value"


def test_get_policy_none_policy_config():
    """Test get_policy returns default when policy_config is None."""
    check = ComplianceCheck(
        source_uuid="test-source",
        platform="youtube",
        status=ComplianceStatus.PASSED,
        policy_config=None,
    )
    assert check.get_policy("any_key", "default_value") == "default_value"
    assert check.get_policy("permit_identity_unknown", False) is False
    assert check.get_policy("permit_warn_proceeding", False) is False