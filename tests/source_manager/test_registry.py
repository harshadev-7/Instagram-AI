"""Tests for the source registry module."""

import pytest
import uuid as uuid_mod
import tempfile
import os
from pathlib import Path
from datetime import datetime

from backend.source_manager import (
    VideoSource,
    Platform,
    AcquisitionMethod,
    AcquisitionStatus,
    TechnicalAccessibility,
    RightsStatus,
    DownloadPermission,
)
from backend.source_manager.source_registry import SourceRegistry
from backend.compliance.models import ComplianceStatus


@pytest.fixture
def temp_registry():
    """Create a temporary registry for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test_registry.db")
        registry = SourceRegistry(db_path)
        yield registry


@pytest.fixture
def temp_registry_with_compliance():
    """Create a temporary registry with compliance checker."""
    from backend.compliance.database import ComplianceDatabase
    from backend.compliance.checker import ComplianceChecker
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test_registry.db")
        compliance_db_path = os.path.join(tmpdir, "compliance.db")

        compliance_db = ComplianceDatabase(compliance_db_path)
        compliance_checker = ComplianceChecker(database=compliance_db)

        registry = SourceRegistry(db_path, compliance_checker=compliance_checker)
        yield registry


class TestSourceRegistry:
    """Tests for SourceRegistry functionality."""

    def test_add_and_retrieve_by_uuid(self, temp_registry):
        """Test adding a source and retrieving it by UUID."""
        source = VideoSource(
            uuid="test-uuid-123",
            source_url=None,
            platform=Platform.MANUAL,
            target_account="test_account",
            acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
            original_filename="test_video.mp4",
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )

        added = temp_registry.add(source)
        assert added.id is not None
        assert added.id == 1

        retrieved = temp_registry.get_by_uuid("test-uuid-123")
        assert retrieved is not None
        assert retrieved.uuid == "test-uuid-123"
        assert retrieved.original_filename == "test_video.mp4"

    def test_get_by_id(self, temp_registry):
        """Test retrieving a source by ID."""
        source = VideoSource(
            uuid="test-uuid-456",
            source_url=None,
            platform=Platform.MANUAL,
            target_account="test_account",
        )
        temp_registry.add(source)

        retrieved = temp_registry.get_by_id(1)
        assert retrieved is not None
        assert retrieved.id == 1
        assert retrieved.uuid == "test-uuid-456"

    def test_get_by_uuid_not_found(self, temp_registry):
        """Test retrieving a non-existent UUID."""
        result = temp_registry.get_by_uuid("non-existent-uuid")
        assert result is None

    def test_original_filename_persistence(self, temp_registry):
        """Test that original_filename is persisted correctly."""
        source = VideoSource(
            uuid="test-uuid-789",
            source_url=None,
            platform=Platform.MANUAL,
            target_account="test_account",
            original_filename="my_original_video.mp4",
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )

        temp_registry.add(source)

        retrieved = temp_registry.get_by_uuid("test-uuid-789")
        assert retrieved.original_filename == "my_original_video.mp4"

    def test_downloaded_at_persistence(self, temp_registry):
        """Test that downloaded_at field is persisted correctly."""
        test_datetime = datetime(2026, 12, 2, 10, 30, 0)
        source = VideoSource(
            uuid="test-uuid-download",
            source_url=None,
            platform=Platform.MANUAL,
            target_account="test_account",
            downloaded_at=test_datetime,
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )

        temp_registry.add(source)

        retrieved = temp_registry.get_by_uuid("test-uuid-download")
        assert retrieved.downloaded_at is not None
        assert retrieved.downloaded_at == test_datetime

    def test_update_source(self, temp_registry):
        """Test updating a source in the registry."""
        source = VideoSource(
            uuid="test-uuid-update",
            source_url=None,
            platform=Platform.MANUAL,
            target_account="test_account",
            acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )

        added = temp_registry.add(source)

        # Update the source
        added.acquisition_status = AcquisitionStatus.COMPLETED
        added.downloaded_at = datetime.now()
        temp_registry.update(added)

        # Retrieve and verify
        retrieved = temp_registry.get_by_uuid("test-uuid-update")
        assert retrieved.acquisition_status == AcquisitionStatus.COMPLETED
        assert retrieved.downloaded_at is not None

    def test_list_by_target(self, temp_registry):
        """Test listing sources by target account."""
        source1 = VideoSource(
            uuid="test-account1",
            source_url=None,
            platform=Platform.MANUAL,
            target_account="account_one",
            acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )
        source2 = VideoSource(
            uuid="test-account2",
            source_url=None,
            platform=Platform.MANUAL,
            target_account="account_two",
            acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )

        temp_registry.add(source1)
        temp_registry.add(source2)

        account_one_sources = temp_registry.list_by_target("account_one")
        assert len(account_one_sources) == 1
        assert account_one_sources[0].uuid == "test-account1"

    def test_delete_by_uuid(self, temp_registry):
        """Test deleting a source by UUID."""
        source = VideoSource(
            uuid="test-delete",
            source_url=None,
            platform=Platform.MANUAL,
            target_account="test_account",
            acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )
        temp_registry.add(source)

        result = temp_registry.delete("test-delete")
        assert result is True

        retrieved = temp_registry.get_by_uuid("test-delete")
        assert retrieved is None

    def test_clear_all(self, temp_registry):
        """Test clearing all sources."""
        for i in range(3):
            source = VideoSource(
                uuid=f"test-clear-{i}",
                source_url=None,
                platform=Platform.MANUAL,
                target_account="test_account",
                acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
                technical_accessibility=TechnicalAccessibility.MANUAL,
            )
            temp_registry.add(source)

        count = temp_registry.clear_all()
        assert count == 3

        all_sources = temp_registry.list_all()
        assert len(all_sources) == 0


class TestSourceRegistryCompliance:
    """Tests for SourceRegistry compliance integration."""

    def test_add_with_compliance_check_passed(self, temp_registry_with_compliance):
        """Test adding a source with compliance check that passes."""
        # Add a source with MANUAL platform (no source_url needed)
        source = VideoSource(
            uuid="compliance-test-pass",
            platform=Platform.MANUAL,
            target_account="test_account",
            acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )

        added = temp_registry_with_compliance.add(source)

        # Verify source was added
        assert added.id is not None
        assert added.compliance_check_id is not None

        # Verify compliance check was stored
        assert isinstance(added.compliance_check_id, str)
        assert len(added.compliance_check_id) > 0

    def test_add_without_compliance_checker(self, temp_registry):
        """Test that registry works without compliance checker."""
        source = VideoSource(
            uuid="no-compliance-check",
            platform=Platform.MANUAL,
            target_account="test_account",
            acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )

        added = temp_registry.add(source)
        assert added.id is not None
        # compliance_check_id should be None when no checker configured
        assert added.compliance_check_id is None

    def test_compliance_check_id_persistence(self, temp_registry_with_compliance):
        """Test that compliance_check_id is persisted and retrieved correctly."""
        source = VideoSource(
            uuid="compliance-persistence-test",
            platform=Platform.MANUAL,
            target_account="test_account",
            acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )

        added = temp_registry_with_compliance.add(source)
        check_id = added.compliance_check_id

        # Retrieve and verify
        retrieved = temp_registry_with_compliance.get_by_uuid("compliance-persistence-test")
        assert retrieved is not None
        assert retrieved.compliance_check_id == check_id

    def test_compliance_check_blocks_without_override(self):
        """Test that compliance check blocks when BLOCKED status without override."""
        from backend.compliance.database import ComplianceDatabase
        from backend.compliance.checker import ComplianceChecker
        from backend.compliance.models import (
            ComplianceRule,
            ComplianceRuleSeverity,
            ComplianceRuleType,
            ComplianceCheckResult,
            ComplianceStatus,
        )
        import tempfile

        class BlockingChecker(ComplianceChecker):
            """Checker whose copyright rule always fails (simulates a violation)."""

            def _check_copyright_status(self, platform, parameters):
                return {
                    "result": ComplianceCheckResult.FAIL.value,
                    "blocks": True,
                    "recommendations": [],
                }

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_registry.db")
            compliance_db_path = os.path.join(tmpdir, "compliance.db")

            compliance_db = ComplianceDatabase(compliance_db_path)

            # Add a blocking copyright rule
            blocking_rule = ComplianceRule(
                rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
                severity=ComplianceRuleSeverity.BLOCK,
                name="Blocking Copyright Rule",
                description="Blocks all content",
            )
            compliance_db.add_rule(blocking_rule)

            checker = BlockingChecker(database=compliance_db)
            registry = SourceRegistry(db_path, compliance_checker=checker)

            source = VideoSource(
                uuid="blocked-source-test",
                platform=Platform.MANUAL,
                target_account="test_account",
                acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
                technical_accessibility=TechnicalAccessibility.MANUAL,
            )

            # First, check the source directly to see it's BLOCKED
            check = checker.check_source(source.uuid, "manual")
            assert check.status == ComplianceStatus.BLOCKED
            assert check.is_blocked is True
            assert check.blocking_reason is not None
            assert "Blocking Copyright Rule" in check.blocking_reason

            # Now the registry add should raise ValueError
            with pytest.raises(ValueError) as exc_info:
                registry.add(source)

            assert "blocked by compliance check" in str(exc_info.value).lower()

    def test_compliance_check_allows_with_override_approved(self):
        """Test the full override flow: blocked check -> approve_override -> add succeeds."""
        from backend.compliance.database import ComplianceDatabase
        from backend.compliance.checker import ComplianceChecker
        from backend.compliance.models import (
            ComplianceRule,
            ComplianceRuleSeverity,
            ComplianceRuleType,
            ComplianceCheckResult,
            ComplianceStatus,
        )
        import tempfile

        class BlockingChecker(ComplianceChecker):
            """Checker whose copyright rule always fails (simulates a violation)."""

            def _check_copyright_status(self, platform, parameters):
                return {
                    "result": ComplianceCheckResult.FAIL.value,
                    "blocks": True,
                    "recommendations": [],
                }

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_registry.db")
            compliance_db_path = os.path.join(tmpdir, "compliance.db")

            compliance_db = ComplianceDatabase(compliance_db_path)

            # Add a blocking copyright rule
            blocking_rule = ComplianceRule(
                rule_type=ComplianceRuleType.COPYRIGHT_STATUS,
                severity=ComplianceRuleSeverity.BLOCK,
                name="Blocking Copyright Rule",
                description="Blocks all content",
            )
            compliance_db.add_rule(blocking_rule)

            checker = BlockingChecker(database=compliance_db)

            source = VideoSource(
                uuid="override-approved-test",
                platform=Platform.MANUAL,
                target_account="test_account",
                acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
                technical_accessibility=TechnicalAccessibility.MANUAL,
            )

            # First check: should be BLOCKED
            check = checker.check_source(source.uuid, "manual")
            assert check.status == ComplianceStatus.BLOCKED
            assert check.is_blocked is True

            # Approve the override through the checker's real API
            approved = checker.approve_override(check.id, approved_by="admin", notes="Test override")
            assert approved is not None
            assert approved.override_approved is True

            # Now add to a new registry with the same checker - should succeed
            # because the approved override is honored on subsequent check_source calls
            registry = SourceRegistry(db_path, compliance_checker=checker)
            added = registry.add(source)
            assert added.id is not None
            assert added.compliance_check_id == check.id

    def test_update_with_compliance_check_id(self, temp_registry_with_compliance):
        """Test that update preserves compliance_check_id."""
        source = VideoSource(
            uuid="update-compliance-test",
            platform=Platform.MANUAL,
            target_account="test_account",
            acquisition_method=AcquisitionMethod.MANUAL_UPLOAD,
            technical_accessibility=TechnicalAccessibility.MANUAL,
        )

        added = temp_registry_with_compliance.add(source)
        original_check_id = added.compliance_check_id

        # Update the source
        added.acquisition_status = AcquisitionStatus.COMPLETED
        added.downloaded_at = datetime.now()
        temp_registry_with_compliance.update(added)

        # Verify compliance_check_id is preserved
        retrieved = temp_registry_with_compliance.get_by_uuid("update-compliance-test")
        assert retrieved.compliance_check_id == original_check_id