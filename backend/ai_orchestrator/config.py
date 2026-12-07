"""Configuration for AI Orchestrator module."""

import os
from pathlib import Path
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
from .models import AIProviderType, AIModelType, AIProviderConfig, OrchestratorConfig

# Alias for backward compatibility
AIOrchestratorConfig = OrchestratorConfig


def get_default_config() -> OrchestratorConfig:
    """Get default orchestrator configuration with environment variable overrides."""

    # Database path
    db_path = os.getenv("AI_ORCHESTRATOR_DB_PATH", "data/ai_orchestrator.db")

    # AI Provider
    default_provider = AIProviderType(os.getenv("AI_ORCHESTRATOR_PROVIDER", "mock"))
    default_model = os.getenv("AI_ORCHESTRATOR_MODEL", "mock")

    # Timeouts
    research_timeout = int(os.getenv("AI_ORCHESTRATOR_RESEARCH_TIMEOUT", "300"))
    edit_timeout = int(os.getenv("AI_ORCHESTRATOR_EDIT_TIMEOUT", "600"))
    publish_timeout = int(os.getenv("AI_ORCHESTRATOR_PUBLISH_TIMEOUT", "600"))
    approval_timeout = int(os.getenv("AI_ORCHESTRATOR_APPROVAL_TIMEOUT", "24"))

    # Retry
    max_retries = int(os.getenv("AI_ORCHESTRATOR_MAX_RETRIES", "3"))
    retry_base_delay = int(os.getenv("AI_ORCHESTRATOR_RETRY_BASE_DELAY", "60"))
    retry_max_delay = int(os.getenv("AI_ORCHESTRATOR_RETRY_MAX_DELAY", "3600"))

    # Checkpointing
    checkpoint_interval = int(os.getenv("AI_ORCHESTRATOR_CHECKPOINT_INTERVAL", "1"))
    max_checkpoints = int(os.getenv("AI_ORCHESTRATOR_MAX_CHECKPOINTS", "10"))

    # Approval
    require_content_approval = os.getenv("AI_ORCHESTRATOR_REQUIRE_CONTENT_APPROVAL", "true").lower() == "true"
    require_edit_approval = os.getenv("AI_ORCHESTRATOR_REQUIRE_EDIT_APPROVAL", "true").lower() == "true"
    require_publish_approval = os.getenv("AI_ORCHESTRATOR_REQUIRE_PUBLISH_APPROVAL", "false").lower() == "true"
    require_rights_confirmation = os.getenv("AI_ORCHESTRATOR_REQUIRE_RIGHTS_CONFIRMATION", "true").lower() == "true"

    # Integration DB paths
    content_research_db = os.getenv("CONTENT_RESEARCH_DB_PATH", "data/content_research.db")
    source_manager_db = os.getenv("SOURCE_MANAGER_DB_PATH", "data/sources.db")
    publishing_db = os.getenv("PUBLISHING_DB_PATH", "data/publishing.db")
    scheduler_db = os.getenv("SCHEDULER_DB_PATH", "data/scheduler.db")
    accounts_db = os.getenv("ACCOUNTS_DB_PATH", "data/accounts.db")

    return OrchestratorConfig(
        database_path=db_path,
        default_provider=default_provider,
        default_model=default_model,
        research_timeout_seconds=research_timeout,
        edit_timeout_seconds=edit_timeout,
        publish_timeout_seconds=publish_timeout,
        approval_timeout_hours=approval_timeout,
        max_workflow_retries=max_retries,
        retry_base_delay_seconds=retry_base_delay,
        retry_max_delay_seconds=retry_max_delay,
        checkpoint_interval_steps=checkpoint_interval,
        max_checkpoints=max_checkpoints,
        require_content_approval=require_content_approval,
        require_edit_approval=require_edit_approval,
        require_publish_approval=require_publish_approval,
        require_rights_confirmation=require_rights_confirmation,
        content_research_db_path=content_research_db,
        source_manager_db_path=source_manager_db,
        publishing_db_path=publishing_db,
        scheduler_db_path=scheduler_db,
        accounts_db_path=accounts_db,
    )


class AIProviderSettings(BaseModel):
    """Settings for a specific AI provider."""
    anthropic: AIProviderConfig = Field(default_factory=lambda: AIProviderConfig(
        provider_type=AIProviderType.ANTHROPIC,
        api_key=os.getenv("ANTHROPIC_API_KEY"),
        default_model="claude-3-5-sonnet-latest",
        models={
            AIModelType.RESEARCH: "claude-3-5-sonnet-latest",
            AIModelType.PLANNING: "claude-3-5-sonnet-latest",
            AIModelType.CREATIVE: "claude-3-5-sonnet-latest",
            AIModelType.REVIEW: "claude-3-5-sonnet-latest",
            AIModelType.GENERAL: "claude-3-5-sonnet-latest",
        },
        timeout_seconds=60,
        max_retries=3,
        rate_limit_rpm=60,
    ))

    openai: AIProviderConfig = Field(default_factory=lambda: AIProviderConfig(
        provider_type=AIProviderType.OPENAI,
        api_key=os.getenv("OPENAI_API_KEY"),
        default_model="gpt-4o",
        models={
            AIModelType.RESEARCH: "gpt-4o",
            AIModelType.PLANNING: "gpt-4o",
            AIModelType.CREATIVE: "gpt-4o",
            AIModelType.REVIEW: "gpt-4o",
            AIModelType.GENERAL: "gpt-4o",
        },
        timeout_seconds=60,
        max_retries=3,
        rate_limit_rpm=60,
    ))

    mock: AIProviderConfig = Field(default_factory=lambda: AIProviderConfig(
        provider_type=AIProviderType.MOCK,
        default_model="mock",
        models={},
        timeout_seconds=1,
        max_retries=0,
        rate_limit_rpm=1000,
    ))


def get_provider_config(provider_type: AIProviderType) -> AIProviderConfig:
    """Get configuration for a specific provider."""
    settings = AIProviderSettings()
    return getattr(settings, provider_type.value)


# Global config instance
_config: Optional[OrchestratorConfig] = None


def get_config() -> OrchestratorConfig:
    """Get the global orchestrator configuration."""
    global _config
    if _config is None:
        _config = get_default_config()
    return _config


def set_config(config: OrchestratorConfig) -> None:
    """Set the global orchestrator configuration."""
    global _config
    _config = config


def ensure_data_dir() -> Path:
    """Ensure the data directory exists."""
    data_dir = Path("data")
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir