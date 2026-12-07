"""Tests for the publishing database module."""

import os
import tempfile
import pytest

from backend.publishing import (
    PublishingJob,
    PublishingStatus,
    JobStatus,
    JobResult,
)
from backend.publishing.database import PublishingDatabase
from backend.compliance.models import ComplianceCheck, ComplianceStatus
from backend.compliance.database import ComplianceDatabase
from backend.compliance.checker import ComplianceChecker


@pytest.fixture
def temp_publishing_db():
    """Create a temporary publishing database for testing."""
    db_fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(db_fd)
    compliance_db = ComplianceDatabase(db_path.replace(".db", "_compliance.db"))
    pub_db = PublishingDatabase(db_path, compliance_checker=None)
    yield pub_db, compliance_db
    # Cleanup
    try:
        os.unlink(db_path)
    except OSError:
        pass
    try:
        os.unlink(db_path.replace(".db", "_compliance.db"))
    except OSError:
        pass


@pytest.fixture
def compliance_checker_with_db(temp_publishing_db):
    """Create a ComplianceChecker connected to the publishing database."""
    pub_db, compliance_db = temp_publishing_db
    checker = ComplianceChecker(database=compliance_db)
    return pub_db, compliance_db, checker


class TestPublishingDatabaseComplianceIntegration:
    """Tests for compliance integration in PublishingDatabase."""

    def test_job_added_without_compliance_checker_succeeds(self, temp_publishing_db):
        """Test that jobs can be added without a compliance checker."""
        pub_db, _ = temp_publishing_db
        job = PublishingJob(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
        )
        added_job = pub_db.add(job)
        assert added_job.id is not None
        assert added_job.job_uuid == job.job_uuid

    def test_job_with_blocked_status_raises_value_error(self, compliance_checker_with_db):
        """Test that BLOCKED compliance status raises ValueError."""
        pub_db, compliance_db, _ = compliance_checker_with_db

        # Add a blocked compliance check
        check = ComplianceCheck(
            source_uuid="blocked-source",
            platform="youtube",
            status=ComplianceStatus.BLOCKED,
            is_blocked=True,
            blocking_reason="Copyright violation",
        )
        added_check = compliance_db.add_check(check)

        # Create a job that will trigger the blocked check
        job = PublishingJob(
            source_uuid="blocked-source",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            platform="youtube",
        )

        # Create a mock compliance checker that returns blocked check
        from unittest.mock import MagicMock
        mock_checker = MagicMock()
        mock_checker.check_source.return_value = added_check
        pub_db.compliance_checker = mock_checker

        with pytest.raises(ValueError) as exc_info:
            pub_db.add(job)
        assert "blocked" in str(exc_info.value).lower()

    def test_job_with_require_approval_creates_pending_approval_job(
        self, compliance_checker_with_db
    ):
        """Test that REQUIRE_APPROVAL status creates job with PENDING_APPROVAL status."""
        pub_db, compliance_db, _ = compliance_checker_with_db

        # Add a compliance check with REQUIRE_APPROVAL status
        check = ComplianceCheck(
            source_uuid="approval-source",
            platform="youtube",
            status=ComplianceStatus.REQUIRE_APPROVAL,
            approval_reason="Needs manual review",
        )
        added_check = compliance_db.add_check(check)

        # Create a job
        job = PublishingJob(
            source_uuid="approval-source",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            platform="youtube",
        )

        from unittest.mock import MagicMock
        mock_checker = MagicMock()
        mock_checker.check_source.return_value = added_check
        pub_db.compliance_checker = mock_checker

        # Add the job
        result_job = pub_db.add(job)

        # Job should have PENDING_APPROVAL status
        assert result_job.status == JobStatus.PENDING_APPROVAL
        assert result_job.compliance_check_id == added_check.id
        assert result_job.is_ready_to_run() is False

    def test_identity_unknown_defaults_to_pending_approval(
        self, compliance_checker_with_db
    ):
        """Test IDENTITY_UNKNOWN defaults to PENDING_APPROVAL when permit is False."""
        pub_db, compliance_db, _ = compliance_checker_with_db

        # Add a compliance check with IDENTITY_UNKNOWN status and no permit policy
        check = ComplianceCheck(
            source_uuid="unknown-source",
            platform="youtube",
            status=ComplianceStatus.IDENTITY_UNKNOWN,
        )
        added_check = compliance_db.add_check(check)

        # Create a job
        job = PublishingJob(
            source_uuid="unknown-source",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            platform="youtube",
        )

        from unittest.mock import MagicMock
        mock_checker = MagicMock()
        mock_checker.check_source.return_value = added_check
        pub_db.compliance_checker = mock_checker

        # Add the job
        result_job = pub_db.add(job)

        # Job should have PENDING_APPROVAL status because permit_identity_unknown defaults to False
        assert result_job.status == JobStatus.PENDING_APPROVAL
        assert result_job.is_ready_to_run() is False

    def test_identity_unknown_with_permit_proceeds_normally(
        self, compliance_checker_with_db
    ):
        """Test IDENTITY_UNKNOWN with permit_identity_unknown=True proceeds normally."""
        pub_db, compliance_db, _ = compliance_checker_with_db

        # Add a compliance check with IDENTITY_UNKNOWN status and permit policy
        check = ComplianceCheck(
            source_uuid="unknown-source-permitted",
            platform="youtube",
            status=ComplianceStatus.IDENTITY_UNKNOWN,
            policy_config={"permit_identity_unknown": True},
        )
        added_check = compliance_db.add_check(check)

        # Create a job
        job = PublishingJob(
            source_uuid="unknown-source-permitted",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            platform="youtube",
        )

        from unittest.mock import MagicMock
        mock_checker = MagicMock()
        mock_checker.check_source.return_value = added_check
        pub_db.compliance_checker = mock_checker

        # Add the job
        result_job = pub_db.add(job)

        # Job should remain PENDING (default) because permit_identity_unknown is True
        assert result_job.status == JobStatus.PENDING
        assert result_job.is_ready_to_run() is True

    def test_warn_defaults_to_pending_approval(
        self, compliance_checker_with_db
    ):
        """Test WARN defaults to PENDING_APPROVAL when permit_warn_proceeding is False."""
        pub_db, compliance_db, _ = compliance_checker_with_db

        # Add a compliance check with WARN status and no permit policy
        check = ComplianceCheck(
            source_uuid="warn-source",
            platform="youtube",
            status=ComplianceStatus.WARN,
        )
        added_check = compliance_db.add_check(check)

        # Create a job
        job = PublishingJob(
            source_uuid="warn-source",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            platform="youtube",
        )

        from unittest.mock import MagicMock
        mock_checker = MagicMock()
        mock_checker.check_source.return_value = added_check
        pub_db.compliance_checker = mock_checker

        # Add the job
        result_job = pub_db.add(job)

        # Job should have PENDING_APPROVAL status because permit_warn_proceeding defaults to False
        assert result_job.status == JobStatus.PENDING_APPROVAL
        assert result_job.is_ready_to_run() is False

    def test_warn_with_permit_proceeds_normally(
        self, compliance_checker_with_db
    ):
        """Test WARN with permit_warn_proceeding=True proceeds normally."""
        pub_db, compliance_db, _ = compliance_checker_with_db

        # Add a compliance check with WARN status and permit policy
        check = ComplianceCheck(
            source_uuid="warn-source-permitted",
            platform="youtube",
            status=ComplianceStatus.WARN,
            policy_config={"permit_warn_proceeding": True},
        )
        added_check = compliance_db.add_check(check)

        # Create a job
        job = PublishingJob(
            source_uuid="warn-source-permitted",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            platform="youtube",
        )

        from unittest.mock import MagicMock
        mock_checker = MagicMock()
        mock_checker.check_source.return_value = added_check
        pub_db.compliance_checker = mock_checker

        # Add the job
        result_job = pub_db.add(job)

        # Job should remain PENDING (default) because permit_warn_proceeding is True
        assert result_job.status == JobStatus.PENDING
        assert result_job.is_ready_to_run() is True

    def test_passed_status_proceeds_normally(
        self, compliance_checker_with_db
    ):
        """Test PASSED status allows job to proceed normally."""
        pub_db, compliance_db, _ = compliance_checker_with_db

        # Add a compliance check with PASSED status
        check = ComplianceCheck(
            source_uuid="passed-source",
            platform="youtube",
            status=ComplianceStatus.PASSED,
        )
        added_check = compliance_db.add_check(check)

        # Create a job
        job = PublishingJob(
            source_uuid="passed-source",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            platform="youtube",
        )

        from unittest.mock import MagicMock
        mock_checker = MagicMock()
        mock_checker.check_source.return_value = added_check
        pub_db.compliance_checker = mock_checker

        # Add the job
        result_job = pub_db.add(job)

        # Job should have normal PENDING status
        assert result_job.status == JobStatus.PENDING
        assert result_job.is_ready_to_run() is True