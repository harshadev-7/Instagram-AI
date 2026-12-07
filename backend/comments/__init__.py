"""Comments module for Instagram AI platform.

This module provides comment ingestion, classification, and reply generation
using the ig-reply skill for human-like interaction.
"""

from .models import (
    Comment,
    CommentStatus,
    CommentBucket,
    CommentClassification,
    ReplyDraft,
    CommentProcessingResult,
    CommentFilter,
    ApprovalRequest,
    ApprovalStatus,
    CommentBatch,
)
from .config import CommentConfig, BucketPreferences, ReplyConfig, ApprovalConfig
from .ingestion import CommentIngestion
from .classifier import CommentClassifier
from .replier import CommentReplier
from .approval_center import ApprovalCenter
from .storage import CommentStorage
from .service import CommentService

__all__ = [
    # Enums
    "CommentStatus",
    "CommentBucket",
    # Models
    "Comment",
    "CommentClassification",
    "ReplyDraft",
    "CommentProcessingResult",
    "CommentFilter",
    "ApprovalRequest",
    "ApprovalStatus",
    "CommentBatch",
    # Config
    "CommentConfig",
    "BucketPreferences",
    "ReplyConfig",
    "ApprovalConfig",
    # Services
    "CommentIngestion",
    "CommentClassifier",
    "CommentReplier",
    "ApprovalCenter",
    "CommentStorage",
    "CommentService",
]

__version__ = "1.0.0"