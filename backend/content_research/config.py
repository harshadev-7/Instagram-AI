"""Configuration for content research module.

This module provides configuration settings for:
- Database paths and settings
- Research depth and scope limits
- AI provider configuration
- Rights management preferences
"""

from pydantic import BaseModel, Field, field_validator
from typing import Optional, List
import os
from pathlib import Path


class ContentResearchConfig(BaseModel):
    """Configuration for content research operations.

    Provides settings for database, research parameters, AI integration,
    and rights management.
    """

    # Database configuration
    database_path: str = Field(
        default="data/content_research.db",
        description="Path to the content research database"
    )
    database_pool_size: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Maximum database connections in pool"
    )

    # Research scope limits
    max_sources_per_account: int = Field(
        default=100,
        ge=1,
        le=1000,
        description="Maximum sources to track per account"
    )
    max_sources_per_session: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum sources to research per session"
    )
    max_job_age_days: int = Field(
        default=30,
        ge=1,
        le=365,
        description="Maximum age of completed jobs to keep"
    )

    # Research depth settings
    default_research_depth: str = "medium"  # "low", "medium", "high"
    research_timeout_seconds: int = Field(
        default=300,
        ge=30,
        le=1800,
        description="Maximum time for a research session"
    )

    # Trend sensitivity
    trend_awareness_enabled: bool = True
    trend_velocity_threshold: float = Field(
        default=0.5,
        ge=0,
        le=1,
        description="Minimum trend velocity to consider content trendy"
    )

    # AI research configuration
    ai_default_provider: Optional[str] = None
    ai_default_model: Optional[str] = None
    ai_max_tokens: int = Field(
        default=4000,
        ge=500,
        le=8000,
        description="Maximum tokens for AI analysis"
    )
    ai_temperature: float = Field(
        default=0.7,
        ge=0,
        le=1,
        description="Temperature for AI responses"
    )
    ai_request_timeout_seconds: int = Field(
        default=120,
        ge=30,
        le=600,
        description="Maximum time to wait for AI response"
    )

    # Rights management
    rights_verification_required: bool = True
    prefer_user_generated_content: bool = True
    exclude_competitor_content: bool = True
    max_source_age_days: int = Field(
        default=365,
        ge=1,
        le=1825,
        description="Maximum age of source content to consider"
    )

    # Source platform preferences (in order of preference)
    preferred_sources: List[str] = Field(
        default=["youtube", "tiktok", "reddit", "rss"],
        description="Preferred content source platforms"
    )

    # Rate limiting
    max_requests_per_minute: int = Field(
        default=30,
        ge=1,
        le=240,
        description="Maximum API requests per minute"
    )
    max_concurrent_research: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Maximum concurrent research operations"
    )

    # Content filtering
    exclude_duplicates: bool = True
    min_relevance_score: float = Field(
        default=0.3,
        ge=0,
        le=1,
        description="Minimum relevance score for sources"
    )
    min_research_score: float = Field(
        default=0.4,
        ge=0,
        le=1,
        description="Minimum research score for sources"
    )

    # Notification settings
    notify_on_completion: bool = True
    notify_on_error: bool = True
    notify_on_new_trends: bool = True

    @field_validator('database_path')
    @classmethod
    def validate_database_path(cls, v: str) -> str:
        """Validate database path is not empty."""
        if not v or not v.strip():
            raise ValueError('database_path cannot be empty')
        return v

    @field_validator('default_research_depth')
    @classmethod
    def validate_research_depth(cls, v: str) -> str:
        """Validate research depth value."""
        valid_values = ['low', 'medium', 'high']
        if v not in valid_values:
            raise ValueError(f'default_research_depth must be one of {valid_values}')
        return v

    @field_validator('preferred_sources')
    @classmethod
    def validate_preferred_sources(cls, v: List[str]) -> List[str]:
        """Validate preferred sources."""
        valid_sources = ['youtube', 'tiktok', 'instagram', 'reddit', 'rss', 'manual', 'user_url']
        for source in v:
            if source not in valid_sources:
                raise ValueError(f'Invalid preferred source: {source}. Valid sources: {valid_sources}')
        return v

    def get_database_path(self) -> Path:
        """Get the full database path.

        Returns:
            Path object for the database file.
        """
        return Path(self.database_path)

    def ensure_directories(self) -> None:
        """Ensure all required directories exist."""
        database_path = self.get_database_path()
        database_path.parent.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls, env_prefix: str = "CR_") -> "ContentResearchConfig":
        """Create config from environment variables.

        Args:
            env_prefix: Prefix for environment variables.

        Returns:
            ContentResearchConfig instance.
        """
        config_dict = {}

        # Map common environment variables
        env_mappings = {
            f'{env_prefix}DATABASE_PATH': 'database_path',
            f'{env_prefix}MAX_SOURCES_PER_ACCOUNT': 'max_sources_per_account',
            f'{env_prefix}RESEARCH_TIMEOUT': 'research_timeout_seconds',
            f'{env_prefix}AI_PROVIDER': 'ai_default_provider',
            f'{env_prefix}AI_MODEL': 'ai_default_model',
            f'{env_prefix}AI_MAX_TOKENS': 'ai_max_tokens',
            f'{env_prefix}AI_TEMPERATURE': 'ai_temperature',
            f'{env_prefix}MAX_REQUESTS_PER_MINUTE': 'max_requests_per_minute',
            f'{env_prefix}RESEARCH_DEPTH': 'default_research_depth',
        }

        for env_var, config_key in env_mappings.items():
            value = os.environ.get(env_var)
            if value is not None:
                config_dict[config_key] = value

        return cls(**config_dict)


# Default configuration instance
def get_default_config() -> ContentResearchConfig:
    """Get the default configuration.

    Returns:
        ContentResearchConfig instance with defaults.
    """
    return ContentResearchConfig()


# Load configuration from environment if available
_config = None


def get_config() -> ContentResearchConfig:
    """Get the configuration instance.

    Uses a singleton pattern to ensure consistent configuration
    across the application.

    Returns:
        ContentResearchConfig instance.
    """
    global _config
    if _config is None:
        # Try to load from environment first
        try:
            _config = ContentResearchConfig.from_env()
        except Exception:
            # Fall back to defaults
            _config = ContentResearchConfig()
    return _config


def reset_config() -> None:
    """Reset the configuration instance.

    Useful for testing or when reconfiguration is needed.
    """
    global _config
    _config = None