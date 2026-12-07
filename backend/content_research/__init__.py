# Instagram AI - Content Research Package
"""Content research module for Instagram content opportunity discovery.

This module provides tools for researching content opportunities across
multiple Instagram accounts with rights-respecting workflows.
"""

from .models import (
    AccountResearchProfile,
    ContentResearchSource,
    ContentResearchJob,
    ResearchStatus,
    ContentCategory,
)

from .database import ContentResearchDatabase

from .config import ContentResearchConfig

from .researcher import ContentResearcher

from .ai_interface import (
    AIResearchProvider,
    AIResearchResult,
    ResearchProviderInfo,
)

__all__ = [
    # Models
    "AccountResearchProfile",
    "ContentResearchSource",
    "ContentResearchJob",
    "ResearchStatus",
    "ContentCategory",
    # Database
    "ContentResearchDatabase",
    # Configuration
    "ContentResearchConfig",
    # Researcher
    "ContentResearcher",
    # AI Interface
    "AIResearchProvider",
    "AIResearchResult",
    "ResearchProviderInfo",
]