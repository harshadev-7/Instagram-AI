"""Tests for scheduler module models."""

import pytest
from datetime import datetime, timedelta, timezone
import zoneinfo

from backend.scheduler import (
    SchedulerJobStatus,
    SchedulerJobResult,
    RetryPolicy,
    SchedulerJob,
    SchedulerJobConfig as SchedulerConfigModel,
    SchedulerResult,
    SchedulerStats,
)


class TestSchedulerJobStatus:
    """Tests for SchedulerJobStatus enum."""

    def test_all_status_values(self):
        """Test that all expected status values exist."""
        assert SchedulerJobStatus.SCHEDULED.value == "scheduled"
        assert SchedulerJobStatus.QUEUED.value == "queued"
        assert SchedulerJobStatus.RUNNING.value == "running"
        assert SchedulerJobStatus.COMPLETED.value == "completed"
        assert SchedulerJobStatus.FAILED.value == "failed"
        assert SchedulerJobStatus.CANCELLED.value == "cancelled"


class TestSchedulerJobResult:
    """Tests for SchedulerJobResult enum."""

    def test_all_result_values(self):
        """Test that all expected result values exist."""
        assert SchedulerJobResult.SUCCESS.value == "success"
        assert SchedulerJobResult.FAILED.value == "failed"
        assert SchedulerJobResult.CANCELLED.value == "cancelled"
        assert SchedulerJobResult.TIMEOUT.value == "timeout"


class TestRetryPolicy:
    """Tests for RetryPolicy enum."""

    def test_all_policy_values(self):
        """Test that all retry policies are defined."""
        assert RetryPolicy.EXPONENTIAL.value == "exponential"
        assert RetryPolicy.FIXED.value == "fixed"
        assert RetryPolicy.LINEAR.value == "linear"
        assert RetryPolicy.NONE.value == "none"


class TestSchedulerJob:
    """Tests for SchedulerJob model."""

    def test_create_basic_job(self):
        """Test creating a basic scheduler job."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )
        assert job.source_uuid == "source-123"
        assert job.target_account == "testaccount"
        assert job.status == SchedulerJobStatus.SCHEDULED
        assert job.attempt == 1
        assert job.job_uuid is not None

    def test_job_normalizes_account_handle(self):
        """Test that account handle is normalized (lowercase, no @)."""
        job1 = SchedulerJob(
            source_uuid="source-123",
            target_account="@TestUser",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )
        assert job1.target_account == "testuser"

        job2 = SchedulerJob(
            source_uuid="source-123",
            target_account="TestUser",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )
        assert job2.target_account == "testuser"

    def test_is_completed(self):
        """Test is_completed method."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )
        assert job.is_completed() is False

        job.status = SchedulerJobStatus.COMPLETED
        assert job.is_completed() is True

        job.status = SchedulerJobStatus.FAILED
        assert job.is_completed() is True

        job.status = SchedulerJobStatus.CANCELLED
        assert job.is_completed() is True

    def test_is_ready_to_run(self):
        """Test is_ready_to_run method."""
        future_time = datetime.now() + timedelta(hours=1)
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=future_time,
        )
        assert job.status == SchedulerJobStatus.SCHEDULED
        assert job.is_ready_to_run() is False

        past_time = datetime.now() - timedelta(minutes=5)
        job.scheduled_time = past_time
        assert job.is_ready_to_run() is True

    def test_can_retry(self):
        """Test retry logic."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
            max_retries=3,
        )
        assert job.can_retry() is True

        job.attempt = 4  # Exceeded max_retries
        assert job.can_retry() is False

        job.status = SchedulerJobStatus.FAILED
        assert job.can_retry() is False

    def test_calculate_next_retry_delay_exponential(self):
        """Test exponential backoff delay calculation."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
            retry_policy=RetryPolicy.EXPONENTIAL,
            base_retry_delay_seconds=60,
        )

        # Attempt 1: 60 * 2^0 = 60
        job.attempt = 1
        delay = job.calculate_next_retry_delay()
        assert delay == 60

        # Attempt 2: 60 * 2^1 = 120
        job.attempt = 2
        delay = job.calculate_next_retry_delay()
        assert delay == 120

        # Attempt 3: 60 * 2^2 = 240
        job.attempt = 3
        delay = job.calculate_next_retry_delay()
        assert delay == 240

    def test_calculate_next_retry_delay_fixed(self):
        """Test fixed delay calculation."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
            retry_policy=RetryPolicy.FIXED,
            max_retries=5,
            base_retry_delay_seconds=300,
        )

        job.attempt = 1
        delay = job.calculate_next_retry_delay()
        assert delay == 300

        job.attempt = 5
        delay = job.calculate_next_retry_delay()
        assert delay == 300

    def test_calculate_next_retry_delay_linear(self):
        """Test linear delay calculation."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
            retry_policy=RetryPolicy.LINEAR,
            base_retry_delay_seconds=60,
        )

        # Attempt 1: 60 * 1 = 60
        job.attempt = 1
        delay = job.calculate_next_retry_delay()
        assert delay == 60

        # Attempt 2: 60 * 2 = 120
        job.attempt = 2
        delay = job.calculate_next_retry_delay()
        assert delay == 120

    def test_calculate_next_retry_delay_none(self):
        """Test no retry delay calculation."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
            retry_policy=RetryPolicy.NONE,
        )

        job.attempt = 1
        delay = job.calculate_next_retry_delay()
        assert delay == 0

    def test_mark_queued(self):
        """Test mark_queued method."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        job.mark_queued()
        assert job.status == SchedulerJobStatus.QUEUED
        assert job.actual_start_time is not None

    def test_mark_running(self):
        """Test mark_running method."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        job.mark_running()
        assert job.status == SchedulerJobStatus.RUNNING
        assert job.actual_start_time is not None

    def test_mark_completed(self):
        """Test mark_completed method."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        job.mark_completed()
        assert job.status == SchedulerJobStatus.COMPLETED
        assert job.result == SchedulerJobResult.SUCCESS
        assert job.completed_at is not None

    def test_mark_failed(self):
        """Test mark_failed method."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        job.mark_failed(error_message="Test error", error_code="TEST_ERROR")
        assert job.status == SchedulerJobStatus.FAILED
        assert job.result == SchedulerJobResult.FAILED
        assert job.error_message == "Test error"
        assert job.error_code == "TEST_ERROR"
        assert job.completed_at is not None

    def test_mark_cancelled(self):
        """Test mark_cancelled method."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        job.mark_cancelled(reason="User cancelled")
        assert job.status == SchedulerJobStatus.CANCELLED
        assert job.result == SchedulerJobResult.CANCELLED
        assert job.error_message == "User cancelled"
        assert job.completed_at is not None

    def test_prepare_caption_with_hashtags(self):
        """Test caption preparation with hashtags."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
            caption="Check out this reel!",
            hashtags=["reel", "#instagram", "viral"],
        )
        caption = job.prepare_caption()
        assert "Check out this reel!" in caption
        assert "#reel" in caption
        assert "#instagram" in caption
        assert "#viral" in caption

    def test_prepare_caption_empty(self):
        """Test caption preparation with empty caption."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
            caption="",
        )
        caption = job.prepare_caption()
        assert caption == ""

    def test_get_next_attempt_time(self):
        """Test getting next attempt time."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
            retry_policy=RetryPolicy.EXPONENTIAL,
            base_retry_delay_seconds=60,
        )

        job.attempt = 1
        next_time = job.get_next_attempt_time()
        expected_delay = 60  # 60 * 2^0

        assert (next_time - datetime.now(timezone.utc)).total_seconds() >= expected_delay - 1


class TestSchedulerConfigModel:
    """Tests for SchedulerConfigModel (submission config) model."""

    def test_create_scheduler_config(self):
        """Test creating a SchedulerConfig submission configuration."""
        config = SchedulerConfigModel(
            source_uuid="source-123",
            target_account="testuser",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
            caption="My caption",
            hashtags=["reel", "viral"],
        )
        assert config.source_uuid == "source-123"
        assert config.target_account == "testuser"
        assert config.caption == "My caption"
        assert config.hashtags == ["reel", "viral"]


class TestSchedulerResult:
    """Tests for SchedulerResult model."""

    def test_create_success_result(self):
        """Test creating a success result."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        result = SchedulerResult(
            success=True,
            job_uuid=job.job_uuid,
            job_status=SchedulerJobStatus.COMPLETED,
            scheduled_time=job.scheduled_time,
            posted_media_url="https://instagram.com/p/media.mp4",
            media_permalink="https://instagram.com/p/abc123",
            instagram_media_id="123456789",
            job=job,
        )

        assert result.success is True
        assert result.job_status == SchedulerJobStatus.COMPLETED
        assert result.posted_media_url == "https://instagram.com/p/media.mp4"

    def test_create_failed_result(self):
        """Test creating a failed result."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        result = SchedulerResult(
            success=False,
            job_uuid=job.job_uuid,
            job_status=SchedulerJobStatus.FAILED,
            scheduled_time=job.scheduled_time,
            error_message="Publishing failed",
            job=job,
        )

        assert result.success is False
        assert result.job_status == SchedulerJobStatus.FAILED
        assert result.error_message == "Publishing failed"


class TestSchedulerStats:
    """Tests for SchedulerStats model."""

    def test_create_stats(self):
        """Test creating scheduler stats."""
        stats = SchedulerStats(
            total_jobs=100,
            scheduled_count=20,
            queued_count=5,
            running_count=3,
            completed_count=65,
            failed_count=5,
            cancelled_count=2,
            by_account={"account1": 30, "account2": 25},
        )
        assert stats.total_jobs == 100
        assert stats.scheduled_count == 20
        assert stats.queued_count == 5
        assert stats.running_count == 3
        assert stats.completed_count == 65
        assert stats.failed_count == 5
        assert stats.cancelled_count == 2
        assert stats.by_account == {"account1": 30, "account2": 25}


class TestTimezoneHandling:
    """Tests for timezone-aware scheduling at the model level."""

    def test_schedule_job_with_timezone_asia_kolkata(self):
        """Test scheduling job with Asia/Kolkata timezone conversion."""
        # 10:00 AM IST is 4:30 AM UTC (IST is UTC+5:30)
        local_time = datetime(2026, 12, 15, 10, 0, 0)  # 10 AM IST

        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time.replace(tzinfo=zoneinfo.ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc),
            scheduling_timezone="Asia/Kolkata",
            original_local_time=local_time,
        )

        # Verify timezone fields are set
        assert job.scheduling_timezone == "Asia/Kolkata"
        assert job.original_local_time == local_time

        # Verify UTC time is correct (10:00 IST = 4:30 UTC)
        expected_utc = local_time.replace(tzinfo=zoneinfo.ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)
        assert job.scheduled_time == expected_utc

    def test_utc_conversion_round_trip(self):
        """Test that converting UTC -> local -> UTC returns to same time."""
        # Start with UTC time
        original_utc = datetime(2026, 12, 15, 5, 30, 0, tzinfo=timezone.utc)

        # Create job directly with the UTC time, then set timezone for display
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=original_utc,
            scheduling_timezone="Asia/Kolkata",
            original_local_time=original_utc.astimezone(zoneinfo.ZoneInfo("Asia/Kolkata")),
        )

        # Get local time back
        local_time = job.get_local_time()

        # Convert back to UTC
        if local_time:
            back_to_utc = local_time.astimezone(timezone.utc)
            # Should match original (within a second for minute-level precision)
            assert abs((back_to_utc - original_utc).total_seconds()) < 60

    def test_schedule_job_with_timezone_america_new_york(self):
        """Test scheduling job with America/New_York timezone."""
        local_time = datetime(2026, 12, 15, 15, 0, 0)  # 3 PM EST

        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time.replace(tzinfo=zoneinfo.ZoneInfo("America/New_York")).astimezone(timezone.utc),
            scheduling_timezone="America/New_York",
            original_local_time=local_time,
        )

        assert job.scheduling_timezone == "America/New_York"
        assert job.original_local_time == local_time

        # Verify the stored time is UTC
        expected_utc = local_time.replace(tzinfo=zoneinfo.ZoneInfo("America/New_York")).astimezone(timezone.utc)
        assert job.scheduled_time == expected_utc

    def test_schedule_job_without_timezone_stores_utc(self):
        """Test that scheduling without timezone stores time as-is (assumed UTC)."""
        utc_time = datetime.now() + timedelta(hours=1)
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=utc_time,
        )

        # No timezone should be set
        assert job.scheduling_timezone is None
        assert job.original_local_time is None

    def test_invalid_timezone_rejected(self):
        """Test that invalid timezone names are rejected in validation."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        # Invalid timezones should return False
        assert job.validate_timezone("Invalid/Timezone") is False
        assert job.validate_timezone("Not/A/Timezone") is False

    def test_timezone_validation_method(self):
        """Test validate_timezone method on SchedulerJob."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        # Valid timezones
        assert job.validate_timezone("Asia/Kolkata") is True
        assert job.validate_timezone("America/New_York") is True
        assert job.validate_timezone("Europe/London") is True
        assert job.validate_timezone("UTC") is True

        # Invalid timezones
        assert job.validate_timezone("Invalid/Timezone") is False
        assert job.validate_timezone("Not/A/Timezone") is False

    def test_scheduler_config_validate_timezone(self):
        """Test timezone validation on SchedulerJobConfig."""
        # Valid timezone
        config = SchedulerConfigModel(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
            timezone="Asia/Kolkata",
        )
        assert config.timezone == "Asia/Kolkata"

        # Invalid timezone
        with pytest.raises(ValueError) as exc_info:
            SchedulerConfigModel(
                source_uuid="source-123",
                target_account="testaccount",
                processed_path="/path/to/video.mp4",
                scheduled_time=datetime.now() + timedelta(hours=1),
                timezone="Invalid/Timezone",
            )
        assert "Invalid timezone" in str(exc_info.value)

    def test_convert_to_utc_no_timezone(self):
        """Test convert_to_utc when no timezone is specified."""
        local_time = datetime(2026, 12, 15, 10, 0, 0)
        config = SchedulerConfigModel(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
        )

        # Without timezone, should return time as-is
        assert config.convert_to_utc() == local_time

    def test_convert_to_utc_with_timezone(self):
        """Test convert_to_utc with timezone conversion."""
        local_time = datetime(2026, 12, 15, 10, 0, 0)  # 10 AM local
        config = SchedulerConfigModel(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="Asia/Kolkata",
        )

        utc_time = config.convert_to_utc()

        # Expected: 10:00 IST = 4:30 UTC
        expected = local_time.replace(tzinfo=zoneinfo.ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)
        assert utc_time == expected
        assert utc_time.tzinfo is None or utc_time.tzinfo == timezone.utc


class TestDSTTransitionHandling:
    """Tests for DST transition handling during scheduling."""

    def test_get_local_time_with_timezone(self):
        """Test get_local_time returns correct local time."""
        local_time = datetime(2026, 12, 15, 10, 0, 0)
        expected_utc = local_time.replace(tzinfo=zoneinfo.ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)

        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=expected_utc,
            scheduling_timezone="Asia/Kolkata",
            original_local_time=local_time,
        )

        retrieved_local = job.get_local_time()
        # get_local_time returns a timezone-aware datetime; compare values without tzinfo
        assert retrieved_local.replace(tzinfo=None) == local_time

    def test_is_dst_transition_time_valid(self):
        """Test is_dst_transition_time for valid time."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        # Normal time should be valid
        result = job.is_dst_transition_time(
            datetime(2026, 6, 15, 12, 0, 0),  # Noon in summer
            "America/New_York",
        )
        assert result == "valid"

    def test_scheduler_config_converts_correctly(self):
        """Test SchedulerJobConfig converts timezone correctly."""
        # 9:00 AM Pacific Time on a summer day (PDT, UTC-7)
        # Use a future date to pass validation
        local_time = datetime(2027, 7, 15, 9, 0, 0)
        config = SchedulerConfigModel(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="America/Los_Angeles",
        )

        utc_time = config.convert_to_utc()
        # 9 AM PDT = 16:00 UTC
        expected = local_time.replace(tzinfo=zoneinfo.ZoneInfo("America/Los_Angeles")).astimezone(timezone.utc)
        assert utc_time == expected

    # =========================================================================
    # DST Transition Tests - Nonexistent Times (Spring-Forward Gap)
    # =========================================================================

    def test_is_dst_transition_time_nonexistent(self):
        """Test is_dst_transition_time correctly identifies nonexistent times."""
        # 2027 DST spring-forward: Mar 14, 2:00 AM -> 3:00 AM in America/New_York
        # 2:30 AM on Mar 14, 2027 does not exist
        nonexistent_time = datetime(2027, 3, 14, 2, 30, 0)

        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        result = job.is_dst_transition_time(nonexistent_time, "America/New_York")
        assert result == "nonexistent"

    def test_is_dst_transition_time_ambiguous(self):
        """Test is_dst_transition_time correctly identifies ambiguous times."""
        # 2027 DST fall-back: Nov 7, 2:00 AM -> 1:00 AM in America/New_York
        # 1:30 AM on Nov 7, 2027 exists twice
        ambiguous_time = datetime(2027, 11, 7, 1, 30, 0)

        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        result = job.is_dst_transition_time(ambiguous_time, "America/New_York")
        assert result == "ambiguous"

    def test_is_dst_transition_time_valid(self):
        """Test is_dst_transition_time for valid time."""
        job = SchedulerJob(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime.now() + timedelta(hours=1),
        )

        # Normal time should be valid
        result = job.is_dst_transition_time(
            datetime(2027, 6, 15, 12, 0, 0),  # Noon in summer 2027
            "America/New_York",
        )
        assert result == "valid"

    # =========================================================================
    # DST Transition Tests - convert_to_utc for Nonexistent Times
    # =========================================================================

    def test_convert_to_utc_rejects_nonexistent_time(self):
        """Test that convert_to_utc rejects nonexistent times during spring-forward."""
        # 2027 DST spring-forward: Mar 14, 2:00 AM -> 3:00 AM in America/New_York
        # 2:30 AM on Mar 14, 2027 does not exist (the gap is between 2:00 and 3:00)
        config = SchedulerConfigModel(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime(2027, 3, 14, 2, 30, 0),
            timezone="America/New_York",
        )

        with pytest.raises(ValueError) as exc_info:
            config.convert_to_utc()
        assert "Nonexistent" in str(exc_info.value)
        assert "spring-forward" in str(exc_info.value).lower()

    # =========================================================================
    # DST Transition Tests - convert_to_utc for Ambiguous Times
    # =========================================================================

    def test_convert_to_utc_rejects_ambiguous_time(self):
        """Test that convert_to_utc rejects ambiguous times during fall-back."""
        # 2027 DST fall-back: Nov 7, 2:00 AM -> 1:00 AM in America/New_York
        # 1:30 AM on Nov 7, 2027 exists twice (ambiguous)
        config = SchedulerConfigModel(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=datetime(2027, 11, 7, 1, 30, 0),
            timezone="America/New_York",
        )

        with pytest.raises(ValueError) as exc_info:
            config.convert_to_utc()
        assert "Ambiguous" in str(exc_info.value)

    # =========================================================================
    # DST Transition Tests - convert_to_utc for Valid Times
    # =========================================================================

    def test_convert_to_utc_handles_valid_dst_time(self):
        """Test that convert_to_utc correctly converts valid times that are in DST."""
        # Summer time in DST (EDT, UTC-4) - use a date in summer 2027
        local_time = datetime(2027, 7, 15, 14, 0, 0)  # 2:00 PM in EDT
        config = SchedulerConfigModel(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="America/New_York",
        )

        utc_time = config.convert_to_utc()
        # 2:00 PM EDT = 18:00 UTC
        expected = local_time.replace(tzinfo=zoneinfo.ZoneInfo("America/New_York")).astimezone(timezone.utc)
        assert utc_time == expected

    def test_convert_to_utc_handles_valid_standard_time(self):
        """Test that convert_to_utc correctly converts valid times in standard time."""
        # Standard time (EST, UTC-5) - use a date in winter 2027
        local_time = datetime(2027, 1, 15, 14, 0, 0)  # 2:00 PM in EST
        config = SchedulerConfigModel(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="America/New_York",
        )

        utc_time = config.convert_to_utc()
        # 2:00 PM EST = 19:00 UTC
        expected = local_time.replace(tzinfo=zoneinfo.ZoneInfo("America/New_York")).astimezone(timezone.utc)
        assert utc_time == expected

    # =========================================================================
    # DST Transition Tests - Edge cases
    # =========================================================================

    def test_convert_to_utc_handles_non_dst_timezone(self):
        """Test that convert_to_utc works correctly for timezones without DST."""
        # Asia/Kolkata has no DST transitions
        local_time = datetime(2027, 6, 15, 14, 0, 0)  # 2:00 PM IST
        config = SchedulerConfigModel(
            source_uuid="source-123",
            target_account="testaccount",
            processed_path="/path/to/video.mp4",
            scheduled_time=local_time,
            timezone="Asia/Kolkata",
        )

        utc_time = config.convert_to_utc()
        # 2:00 PM IST = 8:30 AM UTC
        expected = local_time.replace(tzinfo=zoneinfo.ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)
        assert utc_time == expected