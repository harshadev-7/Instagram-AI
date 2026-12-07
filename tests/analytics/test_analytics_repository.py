"""Tests for analytics analytics_repository module."""

import pytest
import sqlite3
from datetime import datetime, timedelta
import zoneinfo
import json
import os
import tempfile

from backend.analytics.analytics_repository import AnalyticsRepository, MigrationVersion
from backend.analytics.models import (
    VideoMetrics,
    AccountMetrics,
    ContentType,
    MetricType,
    AnalyticsJob,
    AnalyticsJobStatus,
)


class TestAnalyticsRepository:
    """Tests for AnalyticsRepository class."""

    @pytest.fixture
    def temp_db_path(self):
        """Create a temporary database path for testing."""
        with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as f:
            path = f.name
        yield path
        # Cleanup
        if os.path.exists(path):
            os.unlink(path)

    @pytest.fixture
    def repo(self, temp_db_path):
        """Create a test repository with temp database."""
        return AnalyticsRepository(db_path=temp_db_path)

    @pytest.fixture
    def sample_video_metrics(self):
        """Create sample video metrics for testing."""
        return VideoMetrics(
            metric_type=MetricType.IMPRESSIONS,
            value=10000,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
            normalized_value=0.5,
            raw_data={"key": "value"},
        )

    @pytest.fixture
    def sample_account_metrics(self):
        """Create sample account metrics for testing."""
        return AccountMetrics(
            account_id="account_123",
            username="test_user",
            follower_count=10000,
            following_count=500,
            media_count=100,
            profile_views=5000,
            website_clicks=100,
            email_contacts=10,
            phone_contacts=5,
            insights={
                MetricType.IMPRESSIONS: 100000,
                MetricType.REACH: 50000,
                MetricType.ENGAGEMENT: 10000,
            },
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) - timedelta(days=7),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")),
            timezone="UTC",
        )

    @pytest.fixture
    def sample_analytics_job(self):
        """Create sample analytics job for testing."""
        return AnalyticsJob(
            job_id="job_123",
            account_id="account_123",
            content_id="media_123",
            metric_types=[MetricType.IMPRESSIONS, MetricType.REACH],
            status=AnalyticsJobStatus.PENDING,
            priority=5,
        )

    def test_repository_initialization(self, repo, temp_db_path):
        """Test repository initializes correctly."""
        assert repo.db_path == temp_db_path
        assert os.path.exists(temp_db_path)

    def test_schema_migrations_applied(self, repo):
        """Test all schema migrations are applied."""
        conn = sqlite3.connect(repo.db_path)
        conn.row_factory = sqlite3.Row
        try:
            cursor = conn.execute("SELECT version FROM schema_migrations ORDER BY version")
            versions = [row["version"] for row in cursor.fetchall()]

            assert "v1" in versions
            assert "v2" in versions
            assert "v3" in versions
        finally:
            conn.close()

    def test_tables_exist(self, repo):
        """Test all required tables exist."""
        conn = sqlite3.connect(repo.db_path)
        try:
            cursor = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
            tables = [row[0] for row in cursor.fetchall()]

            assert "video_metrics" in tables
            assert "account_metrics" in tables
            assert "analytics_jobs" in tables
            assert "schema_migrations" in tables
        finally:
            conn.close()

    def test_indexes_exist(self, repo):
        """Test indexes are created."""
        conn = sqlite3.connect(repo.db_path)
        try:
            cursor = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            )
            indexes = [row[0] for row in cursor.fetchall()]

            assert "idx_video_metrics_content_id" in indexes
            assert "idx_video_metrics_account_id" in indexes
            assert "idx_video_metrics_metric_type" in indexes
            assert "idx_account_metrics_account_id" in indexes
            assert "idx_analytics_jobs_status" in indexes
            assert "idx_analytics_jobs_account_id" in indexes
        finally:
            conn.close()

    # Video Metrics Tests

    def test_add_video_metrics(self, repo, sample_video_metrics):
        """Test adding video metrics."""
        insert_id = repo.add_video_metrics(sample_video_metrics)

        assert insert_id is not None
        assert insert_id > 0

    def test_add_video_metrics_batch(self, repo, sample_video_metrics):
        """Test adding multiple video metrics in batch."""
        metrics_list = [
            VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000 + i * 1000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(hours=i),
                content_id=f"media_{i}",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
            for i in range(5)
        ]

        ids = repo.add_video_metrics_batch(metrics_list)

        assert len(ids) == 5
        assert all(id > 0 for id in ids)

    def test_get_video_metrics(self, repo, sample_video_metrics):
        """Test retrieving video metrics."""
        repo.add_video_metrics(sample_video_metrics)

        results = repo.get_video_metrics(content_id="media_123")

        assert len(results) == 1
        result = results[0]
        assert result.content_id == "media_123"
        assert result.metric_type == MetricType.IMPRESSIONS
        assert result.value == 10000
        assert result.normalized_value == 0.5
        assert result.raw_data == {"key": "value"}

    def test_get_video_metrics_with_metric_type_filter(self, repo):
        """Test retrieving video metrics with metric type filter."""
        for i, metric_type in enumerate([MetricType.IMPRESSIONS, MetricType.REACH, MetricType.LIKE_COUNT]):
            metrics = VideoMetrics(
                metric_type=metric_type,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
            repo.add_video_metrics(metrics)

        # Filter by IMPRESSIONS
        results = repo.get_video_metrics(
            content_id="media_123",
            metric_type=MetricType.IMPRESSIONS,
        )

        assert len(results) == 1
        assert results[0].metric_type == MetricType.IMPRESSIONS

    def test_get_video_metrics_limit(self, repo):
        """Test limit parameter for video metrics."""
        for i in range(10):
            metrics = VideoMetrics(
                metric_type=MetricType.IMPRESSIONS,
                value=10000,
                timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(hours=i),
                content_id="media_123",
                content_type=ContentType.REEL,
                account_id="account_123",
            )
            repo.add_video_metrics(metrics)

        results = repo.get_video_metrics(content_id="media_123", limit=5)
        assert len(results) == 5

    def test_update_video_metrics(self, repo, sample_video_metrics):
        """Test updating normalized value."""
        repo.add_video_metrics(sample_video_metrics)

        updated = repo.update_video_metrics(
            content_id="media_123",
            metric_type=MetricType.IMPRESSIONS,
            normalized_value=0.8,
        )

        assert updated == 1

        # Verify update
        results = repo.get_video_metrics(content_id="media_123")
        assert results[0].normalized_value == 0.8

    def test_update_video_metrics_not_found(self, repo):
        """Test updating non-existent metrics returns 0."""
        updated = repo.update_video_metrics(
            content_id="nonexistent",
            metric_type=MetricType.IMPRESSIONS,
            normalized_value=0.8,
        )
        assert updated == 0

    # Account Metrics Tests

    def test_add_account_metrics(self, repo, sample_account_metrics):
        """Test adding account metrics."""
        insert_id = repo.add_account_metrics(sample_account_metrics)

        assert insert_id is not None
        assert insert_id > 0

    def test_get_account_metrics(self, repo, sample_account_metrics):
        """Test retrieving account metrics."""
        repo.add_account_metrics(sample_account_metrics)

        result = repo.get_account_metrics(account_id="account_123")

        assert result is not None
        assert result.account_id == "account_123"
        assert result.username == "test_user"
        assert result.follower_count == 10000
        assert result.following_count == 500
        assert result.media_count == 100
        assert result.profile_views == 5000
        assert result.website_clicks == 100
        assert result.email_contacts == 10
        assert result.phone_contacts == 5
        assert MetricType.IMPRESSIONS in result.insights
        assert MetricType.REACH in result.insights
        assert MetricType.ENGAGEMENT in result.insights
        assert result.timezone == "UTC"

    def test_get_account_metrics_not_found(self, repo):
        """Test retrieving non-existent account metrics returns None."""
        result = repo.get_account_metrics(account_id="nonexistent")
        assert result is None

    def test_get_account_metrics_with_period_filter(self, repo, sample_account_metrics):
        """Test retrieving account metrics with period filters."""
        repo.add_account_metrics(sample_account_metrics)

        # Matching period
        result = repo.get_account_metrics(
            account_id="account_123",
            period_start=sample_account_metrics.period_start - timedelta(days=1),
            period_end=sample_account_metrics.period_end + timedelta(days=1),
        )
        assert result is not None

        # Non-matching period
        result = repo.get_account_metrics(
            account_id="account_123",
            period_start=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(days=1),
            period_end=datetime.now(zoneinfo.ZoneInfo("UTC")) + timedelta(days=2),
        )
        assert result is None

    # Analytics Job Tests

    def test_add_job(self, repo, sample_analytics_job):
        """Test adding analytics job."""
        repo.add_job(sample_analytics_job)

        result = repo.get_job("job_123")
        assert result is not None
        assert result.job_id == "job_123"
        assert result.account_id == "account_123"
        assert result.content_id == "media_123"
        assert result.metric_types == [MetricType.IMPRESSIONS, MetricType.REACH]
        assert result.status == AnalyticsJobStatus.PENDING
        assert result.priority == 5

    def test_get_job_not_found(self, repo):
        """Test getting non-existent job returns None."""
        result = repo.get_job("nonexistent")
        assert result is None

    def test_update_job(self, repo, sample_analytics_job):
        """Test updating analytics job."""
        repo.add_job(sample_analytics_job)

        job = repo.get_job("job_123")
        job.status = AnalyticsJobStatus.COMPLETED
        job.completed_at = datetime.now(zoneinfo.ZoneInfo("UTC"))
        job.error_message = None
        repo.update_job(job)

        updated = repo.get_job("job_123")
        assert updated.status == AnalyticsJobStatus.COMPLETED
        assert updated.completed_at is not None

    def test_delete_job(self, repo, sample_analytics_job):
        """Test deleting analytics job."""
        repo.add_job(sample_analytics_job)

        deleted = repo.delete_job("job_123")
        assert deleted is True

        result = repo.get_job("job_123")
        assert result is None

    def test_delete_job_not_found(self, repo):
        """Test deleting non-existent job returns False."""
        deleted = repo.delete_job("nonexistent")
        assert deleted is False

    def test_query_jobs_by_account(self, repo):
        """Test querying jobs by account ID."""
        job1 = AnalyticsJob(
            job_id="job_1",
            account_id="account_1",
            metric_types=[MetricType.IMPRESSIONS],
        )
        job2 = AnalyticsJob(
            job_id="job_2",
            account_id="account_2",
            metric_types=[MetricType.REACH],
        )
        repo.add_job(job1)
        repo.add_job(job2)

        results = repo.query_jobs(account_id="account_1")
        assert len(results) == 1
        assert results[0].job_id == "job_1"

    def test_query_jobs_by_status(self, repo):
        """Test querying jobs by status."""
        job1 = AnalyticsJob(
            job_id="job_1",
            account_id="account_1",
            metric_types=[MetricType.IMPRESSIONS],
            status=AnalyticsJobStatus.PENDING,
        )
        job2 = AnalyticsJob(
            job_id="job_2",
            account_id="account_1",
            metric_types=[MetricType.REACH],
            status=AnalyticsJobStatus.COMPLETED,
        )
        repo.add_job(job1)
        repo.add_job(job2)

        results = repo.query_jobs(status=AnalyticsJobStatus.COMPLETED)
        assert len(results) == 1
        assert results[0].job_id == "job_2"

    def test_query_jobs_limit(self, repo):
        """Test querying jobs with limit."""
        for i in range(5):
            job = AnalyticsJob(
                job_id=f"job_{i}",
                account_id="account_1",
                metric_types=[MetricType.IMPRESSIONS],
            )
            repo.add_job(job)

        results = repo.query_jobs(limit=3)
        assert len(results) == 3

    def test_query_jobs_ordered_by_created_at(self, repo):
        """Test jobs are ordered by created_at descending."""
        now = datetime.now(zoneinfo.ZoneInfo("UTC"))
        job1 = AnalyticsJob(
            job_id="job_1",
            account_id="account_1",
            metric_types=[MetricType.IMPRESSIONS],
            created_at=now - timedelta(hours=2),
        )
        job2 = AnalyticsJob(
            job_id="job_2",
            account_id="account_1",
            metric_types=[MetricType.REACH],
            created_at=now - timedelta(hours=1),
        )
        repo.add_job(job1)
        repo.add_job(job2)

        results = repo.query_jobs()
        assert results[0].job_id == "job_2"  # Most recent first
        assert results[1].job_id == "job_1"

    # Row-to-Model Conversion Tests

    def test_row_to_model_video_metrics(self, repo, sample_video_metrics):
        """Test row to VideoMetrics conversion."""
        repo.add_video_metrics(sample_video_metrics)

        conn = repo._get_connection()
        try:
            cursor = conn.execute(
                "SELECT * FROM video_metrics WHERE content_id = ?",
                ("media_123",)
            )
            row = cursor.fetchone()
            model = repo._row_to_model(row)

            assert model.content_id == "media_123"
            assert model.metric_type == MetricType.IMPRESSIONS
            assert model.value == 10000
            assert model.normalized_value == 0.5
            assert model.raw_data == {"key": "value"}
        finally:
            conn.close()

    def test_row_to_account_model(self, repo, sample_account_metrics):
        """Test row to AccountMetrics conversion."""
        repo.add_account_metrics(sample_account_metrics)

        conn = repo._get_connection()
        try:
            cursor = conn.execute(
                "SELECT * FROM account_metrics WHERE account_id = ?",
                ("account_123",)
            )
            row = cursor.fetchone()
            model = repo._row_to_account_model(row)

            assert model.account_id == "account_123"
            assert model.username == "test_user"
            assert model.follower_count == 10000
            assert MetricType.IMPRESSIONS in model.insights
            assert MetricType.REACH in model.insights
        finally:
            conn.close()

    def test_row_to_job(self, repo, sample_analytics_job):
        """Test row to AnalyticsJob conversion."""
        repo.add_job(sample_analytics_job)

        conn = repo._get_connection()
        try:
            cursor = conn.execute(
                "SELECT * FROM analytics_jobs WHERE job_id = ?",
                ("job_123",)
            )
            row = cursor.fetchone()
            model = repo._row_to_job(row)

            assert model.job_id == "job_123"
            assert model.account_id == "account_123"
            assert model.content_id == "media_123"
            assert model.metric_types == [MetricType.IMPRESSIONS, MetricType.REACH]
            assert model.status == AnalyticsJobStatus.PENDING
        finally:
            conn.close()

    # Model-to-Row Conversion Tests

    def test_model_to_row_video_metrics(self, repo, sample_video_metrics):
        """Test VideoMetrics to row conversion."""
        row = repo._model_to_row(sample_video_metrics)

        assert isinstance(row, tuple)
        assert len(row) == 8
        assert row[0] == "impressions"  # metric_type
        assert row[1] == 10000  # value
        assert row[2] == 0.5  # normalized_value
        assert row[4] == "media_123"  # content_id
        assert row[5] == "reel"  # content_type
        assert row[6] == "account_123"  # account_id
        assert json.loads(row[7]) == {"key": "value"}  # raw_data

    def test_model_to_row_video_metrics_none_raw_data(self, repo):
        """Test VideoMetrics to row with None raw_data."""
        metrics = VideoMetrics(
            metric_type=MetricType.IMPRESSIONS,
            value=10000,
            timestamp=datetime.now(zoneinfo.ZoneInfo("UTC")),
            content_id="media_123",
            content_type=ContentType.REEL,
            account_id="account_123",
            raw_data=None,
        )

        row = repo._model_to_row(metrics)
        assert row[7] is None

    def test_job_to_row(self, repo, sample_analytics_job):
        """Test AnalyticsJob to row conversion."""
        row = repo._job_to_row(sample_analytics_job)

        assert isinstance(row, tuple)
        assert len(row) == 11
        assert row[0] == "job_123"  # job_id
        assert row[1] == "account_123"  # account_id
        assert row[2] == "media_123"  # content_id
        assert json.loads(row[3]) == ["impressions", "reach"]  # metric_types
        assert row[4] == "PENDING"  # status

    # Clear Data Test

    def test_clear_all_data(self, repo, sample_video_metrics, sample_account_metrics, sample_analytics_job):
        """Test clearing all data."""
        repo.add_video_metrics(sample_video_metrics)
        repo.add_account_metrics(sample_account_metrics)
        repo.add_job(sample_analytics_job)

        repo.clear_all_data()

        conn = repo._get_connection()
        try:
            cursor = conn.execute("SELECT COUNT(*) FROM video_metrics")
            assert cursor.fetchone()[0] == 0

            cursor = conn.execute("SELECT COUNT(*) FROM account_metrics")
            assert cursor.fetchone()[0] == 0

            cursor = conn.execute("SELECT COUNT(*) FROM analytics_jobs")
            assert cursor.fetchone()[0] == 0
        finally:
            conn.close()


class TestMigrationVersion:
    """Tests for MigrationVersion enum."""

    def test_enum_values(self):
        """Test enum has expected values."""
        assert MigrationVersion.V1_INITIAL.value == "v1"
        assert MigrationVersion.V2_INDEXES.value == "v2"
        assert MigrationVersion.V3_JOBS.value == "v3"