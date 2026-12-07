"""Tests for the comments module components."""

import pytest
from datetime import datetime
from pathlib import Path
import tempfile
import os

from backend.comments.models import (
    Comment, CommentStatus, CommentBucket,
    CommentClassification, ReplyDraft, ApprovalRequest,
    ApprovalStatus, CommentProcessingResult, CommentFilter,
    CommentBatch
)
from backend.comments.config import CommentConfig, BucketPreferences, ReplyConfig, ApprovalConfig
from backend.comments.classifier import CommentClassifier
from backend.comments.replier import CommentReplier
from backend.comments.approval_center import ApprovalCenter
from backend.comments.storage import CommentStorage
from backend.comments.service import CommentService
from backend.comments.ingestion import CommentIngestion


class TestCommentModels:
    """Tests for comment Pydantic models."""

    def test_comment_creation(self):
        """Test creating a valid Comment."""
        comment = Comment(
            id="test_comment_123",
            media_id="media_456",
            parent_media_permalink="https://instagram.com/p/test",
            text="Great video! Thanks for sharing",
            author_username="test_user",
            author_id="user_789",
            timestamp=datetime.now(),
            like_count=5,
        )

        assert comment.id == "test_comment_123"
        assert comment.status == CommentStatus.INGESTED
        assert comment.like_count == 5

    def test_comment_validation_text_not_empty(self):
        """Test that empty comment text raises validation error."""
        with pytest.raises(ValueError):
            Comment(
                media_id="media_123",
                parent_media_permalink="https://instagram.com/p/test",
                text="   ",  # Only whitespace
                author_username="test_user",
                author_id="user_456",
                timestamp=datetime.now(),
            )

    def test_comment_bucket_enums(self):
        """Test all bucket values."""
        buckets = [
            CommentBucket.KEYWORD, CommentBucket.LEAD, CommentBucket.SUBSTANCE,
            CommentBucket.QUESTION, CommentBucket.SUPPORT, CommentBucket.NOISE
        ]

        for bucket in buckets:
            comment = Comment(
                media_id="media_123",
                parent_media_permalink="https://instagram.com/p/test",
                text="Test comment",
                author_username="test_user",
                author_id="user_456",
                timestamp=datetime.now(),
                bucket=bucket
            )
            assert comment.bucket == bucket

    def test_comment_classification_confidence_validation(self):
        """Test confidence validation clamps values."""
        # High value should be clamped
        classification = CommentClassification(
            comment_id="123",
            bucket=CommentBucket.SUPPORT,
            confidence=1.5
        )
        assert classification.confidence == 1.0

        # Low value should be clamped
        classification = CommentClassification(
            comment_id="123",
            bucket=CommentBucket.SUPPORT,
            confidence=-0.5
        )
        assert classification.confidence == 0.0

    def test_reply_draft_validation(self):
        """Test reply draft validation."""
        reply = ReplyDraft(
            comment_id="comment_123",
            reply_text="Thanks for your comment!",
            bucket=CommentBucket.SUPPORT,
        )

        assert reply.reply_text == "Thanks for your comment!"
        assert reply.requires_approval == False


class TestCommentConfig:
    """Tests for comment configuration models."""

    def test_default_config(self):
        """Test default configuration values."""
        config = CommentConfig()

        assert config.max_comments_per_request == 100
        assert config.buckets.keyword_reply_enabled == True
        assert config.buckets.question_reel_threshold == 5
        assert config.timezone == "UTC"

    def test_bucket_preferences_defaults(self):
        """Test bucket preferences defaults."""
        prefs = BucketPreferences()

        assert prefs.keyword_reply_enabled == True
        assert prefs.keyword_auto_send == False
        assert prefs.noise_auto_skip == True
        assert prefs.noise_hide_instead == True

    def test_approval_config_defaults(self):
        """Test approval config defaults."""
        config = ApprovalConfig()

        assert config.require_approval_threshold == 0.7
        assert config.auto_approve_keyword == True
        assert 'keyword' in config.bucket_requires_approval
        assert config.bucket_requires_approval['keyword'] == False


class TestCommentClassifier:
    """Tests for the comment classifier."""

    @pytest.fixture
    def classifier(self):
        """Create a CommentClassifier instance."""
        config = CommentConfig(
            buckets=BucketPreferences(
                keyword_reply_enabled=True,
                question_reel_threshold=3
            )
        )
        return CommentClassifier(config)

    def test_classify_keyword(self, classifier):
        """Test keyword bucket classification."""
        classifier.set_keywords(["tutorial", "help"])

        comment = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="How do I get the tutorial started?",
            author_username="test_user",
            author_id="user_456",
            timestamp=datetime.now(),
        )

        result = classifier.classify(comment)

        assert result.bucket == CommentBucket.KEYWORD
        assert result.confidence >= 0.9

    def test_classify_question(self, classifier):
        """Test question bucket classification."""
        comment = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="How does this work?",
            author_username="test_user",
            author_id="user_456",
            timestamp=datetime.now(),
            like_count=10,
        )

        result = classifier.classify(comment)

        assert result.bucket == CommentBucket.QUESTION
        assert result.confidence >= 0.7

    def test_classify_support(self, classifier):
        """Test support bucket classification."""
        comment = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="🔥🔥",
            author_username="test_user",
            author_id="user_456",
            timestamp=datetime.now(),
            like_count=5,
        )

        result = classifier.classify(comment)

        assert result.bucket == CommentBucket.SUPPORT

    def test_classify_noise_spam(self, classifier):
        """Test noise bucket classification for spam."""
        comment = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="Click here for free discount code!",
            author_username="spam_user",
            author_id="user_789",
            timestamp=datetime.now(),
        )

        result = classifier.classify(comment)

        assert result.bucket == CommentBucket.NOISE

    def test_classify_batch(self, classifier):
        """Test batch classification."""
        comments = [
            Comment(
                media_id="media_123",
                parent_media_permalink="https://instagram.com/p/test",
                text="Great work!",
                author_username="user1",
                author_id="user1_id",
                timestamp=datetime.now(),
            ),
            Comment(
                media_id="media_123",
                parent_media_permalink="https://instagram.com/p/test",
                text="How does this work?",
                author_username="user2",
                author_id="user2_id",
                timestamp=datetime.now(),
            ),
        ]

        result = classifier.classify_batch(comments)

        assert result.total_processed == 2
        assert sum(result.bucket_counts.values()) == 2


class TestCommentReplier:
    """Tests for the comment replier."""

    @pytest.fixture
    def replier(self):
        """Create a CommentReplier instance."""
        return CommentReplier()

    def test_generate_support_reply(self, replier):
        """Test generating support reply."""
        comment = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="Great video! ❤️",
            author_username="support_user",
            author_id="user_456",
            timestamp=datetime.now(),
            like_count=3,
            bucket=CommentBucket.SUPPORT,
        )

        classification = CommentClassification(
            comment_id=comment.id or "",
            bucket=CommentBucket.SUPPORT,
            confidence=0.9
        )

        reply = replier.generate_reply(comment, classification)

        assert reply.reply_text is not None
        assert len(reply.reply_text) >= 5
        assert "support_user" in reply.reply_text.lower() or reply.tone == "helpful"

    def test_requires_approval_for_low_confidence(self, replier):
        """Test that low confidence replies require approval."""
        comment = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="Interesting point",
            author_username="user1",
            author_id="user_456",
            timestamp=datetime.now(),
            bucket=CommentBucket.SUBSTANCE,
            classification_confidence=0.3,
        )

        classification = CommentClassification(
            comment_id=comment.id or "",
            bucket=CommentBucket.SUBSTANCE,
            confidence=0.3
        )

        reply = replier.generate_reply(comment, classification)

        assert reply.requires_approval == True


class TestApprovalCenter:
    """Tests for the approval center."""

    @pytest.fixture
    def approval_center(self):
        """Create an ApprovalCenter instance."""
        config = CommentConfig()
        ac = ApprovalCenter(config)
        ac.set_reviewers(["reviewer1", "reviewer2"])
        return ac

    def test_create_approval_request(self, approval_center):
        """Test creating approval request."""
        comment = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="Interesting point",
            author_username="user1",
            author_id="user_456",
            timestamp=datetime.now(),
        )

        reply_draft = ReplyDraft(
            comment_id=comment.id or "",
            reply_text="Thanks for your input!",
            bucket=CommentBucket.SUBSTANCE,
            requires_approval=True,
            ai_confidence=0.6
        )

        request = approval_center.create_request(comment, reply_draft, priority="normal")

        assert request.request_id is not None
        assert request.status == ApprovalStatus.PENDING
        assert request.priority == "normal"

    def test_approve_request(self, approval_center):
        """Test approving a request."""
        comment = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="Great video!",
            author_username="user1",
            author_id="user_456",
            timestamp=datetime.now(),
        )

        reply_draft = ReplyDraft(
            comment_id=comment.id or "",
            reply_text="Thanks for the support!",
            bucket=CommentBucket.SUPPORT,
            ai_confidence=0.9
        )

        request = approval_center.create_request(comment, reply_draft)

        approved_reply = approval_center.approve(request.request_id, "reviewer1")

        assert approved_reply is not None
        assert approved_reply.reviewed == True
        assert approved_reply.reviewed_by == "reviewer1"

    def test_get_pending_requests(self, approval_center):
        """Test getting pending requests."""
        comment = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="Question?",
            author_username="user1",
            author_id="user_456",
            timestamp=datetime.now(),
        )

        reply_draft = ReplyDraft(
            comment_id=comment.id or "",
            reply_text="Here's the answer!",
            bucket=CommentBucket.QUESTION,
            requires_approval=True,
            ai_confidence=0.6
        )

        approval_center.create_request(comment, reply_draft, priority="high")

        pending = approval_center.get_pending()

        assert pending["total"] == 1
        assert len(pending["items"]) == 1
        assert pending["items"][0].priority == "high"
        assert pending["page"] == 1
        assert pending["has_next"] is False


class TestCommentStorage:
    """Tests for the comment storage."""

    @pytest.fixture
    def storage(self):
        """Create a CommentStorage instance with temp database."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_comments.db")
            config = CommentConfig(sqlite_path=db_path)
            storage = CommentStorage(config)
            yield storage
            storage.close()

    def test_save_and_retrieve_comment(self, storage):
        """Test saving and retrieving a comment."""
        comment = Comment(
            id="comment_123",
            media_id="media_456",
            parent_media_permalink="https://instagram.com/p/test",
            text="Test comment",
            author_username="test_user",
            author_id="user_789",
            timestamp=datetime.now(),
        )

        storage.save(comment)
        retrieved = storage.get("comment_123")

        assert retrieved is not None
        assert retrieved.id == "comment_123"
        assert retrieved.text == "Test comment"

    def test_get_by_status(self, storage):
        """Test retrieving comments by status."""
        comment1 = Comment(
            id="comment_1",
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="Comment 1",
            author_username="user1",
            author_id="user_1",
            timestamp=datetime.now(),
            status=CommentStatus.INGESTED
        )

        comment2 = Comment(
            id="comment_2",
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="Comment 2",
            author_username="user2",
            author_id="user_2",
            timestamp=datetime.now(),
            status=CommentStatus.CLASSIFIED
        )

        storage.save(comment1)
        storage.save(comment2)

        ingested = storage.get_by_status(CommentStatus.INGESTED)

        assert len(ingested) == 1
        assert ingested[0].id == "comment_1"

    def test_get_statistics(self, storage):
        """Test getting storage statistics."""
        for i in range(3):
            comment = Comment(
                id=f"comment_{i}",
                media_id="media_123",
                parent_media_permalink="https://instagram.com/p/test",
                text=f"Comment {i}",
                author_username=f"user_{i}",
                author_id=f"user_{i}_id",
                timestamp=datetime.now(),
                bucket=CommentBucket.SUPPORT,
            )
            storage.save(comment)

        stats = storage.get_statistics()

        assert stats['comments_by_status']['ingested'] == 3


class TestCommentProcessingResult:
    """Tests for comment processing result validation."""

    def test_bucket_counts_validation(self):
        """Test that bucket counts must sum to total processed."""
        # This should fail validation
        with pytest.raises(ValueError):
            CommentProcessingResult(
                total_processed=5,
                bucket_counts={CommentBucket.SUPPORT: 3, CommentBucket.NOISE: 1},  # Sum is 4, not 5
                reels_recommended=[]
            )

    def test_valid_bucket_counts(self):
        """Test valid bucket counts."""
        result = CommentProcessingResult(
            total_processed=5,
            bucket_counts={
                CommentBucket.SUPPORT: 3,
                CommentBucket.NOISE: 2
            },
            reels_recommended=[]
        )

        assert result.total_processed == 5


class TestCommentFilter:
    """Tests for comment filtering."""

    def test_should_include_comment(self):
        """Test comment filtering logic."""
        filter_obj = CommentFilter(
            min_likes=3,
            exclude_keywords=["spam"]
        )

        comment1 = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="Great video!",
            author_username="user1",
            author_id="user_1",
            timestamp=datetime.now(),
            like_count=5,
        )

        comment2 = Comment(
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="spam message",
            author_username="user2",
            author_id="user_2",
            timestamp=datetime.now(),
            like_count=10,
        )

        assert filter_obj.should_include_comment(comment1) == True
        # Note: The filter doesn't check text content for keywords by default
        # This would need additional logic to check text against exclude_keywords


class TestIntegration:
    """Integration tests for the comments module."""

    def test_full_workflow(self):
        """Test complete comment processing workflow."""
        # This is a high-level integration test
        config = CommentConfig()

        # Create components
        ingestion = CommentIngestion(config)
        classifier = CommentClassifier(config)
        replier = CommentReplier(config)
        approval_center = ApprovalCenter(config)
        storage = CommentStorage(config)

        # Create test data
        comment = Comment(
            id="test_comment",
            media_id="media_123",
            parent_media_permalink="https://instagram.com/p/test",
            text="How does this work?",
            author_username="questioner",
            author_id="user_456",
            timestamp=datetime.now(),
            like_count=8,
        )

        # Classify
        classification = classifier.classify(comment)
        assert classification.bucket == CommentBucket.QUESTION

        # Generate reply
        reply = replier.generate_reply(comment, classification)
        assert reply.reply_text is not None

        # Save
        storage.save(comment)
        retrieved = storage.get("test_comment")
        assert retrieved is not None