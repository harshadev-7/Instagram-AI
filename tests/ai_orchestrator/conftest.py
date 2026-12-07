"""Pytest configuration for AI Orchestrator tests."""

import pytest
import tempfile
import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

# Set up test environment
os.environ['AI_ORCHESTRATOR_DB_PATH'] = ':memory:'
os.environ['AI_ORCHESTRATOR_DEFAULT_PROVIDER'] = 'mock'
os.environ['AI_ORCHESTRATOR_CONTENT_RESEARCH_DB_PATH'] = ':memory:'
os.environ['AI_ORCHESTRATOR_PUBLISHING_DB_PATH'] = ':memory:'
os.environ['AI_ORCHESTRATOR_ACCOUNTS_DB_PATH'] = ':memory:'


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    import asyncio
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def mock_config():
    """Create a mock configuration for testing."""
    from backend.ai_orchestrator.config import AIOrchestratorConfig, AIProviderSettings, AIProviderType

    config = AIOrchestratorConfig(
        default_provider=AIProviderType.MOCK,
        database_path=":memory:",
        content_research_db_path=":memory:",
        publishing_db_path=":memory:",
        accounts_db_path=":memory:",
        max_workflow_retries=3,
        approval_timeout_hours=24,
        require_rights_confirmation=True,
        require_content_approval=True,
        require_edit_approval=True,
        require_publish_approval=True,
        providers={
            AIProviderType.MOCK: AIProviderSettings(
                provider_type=AIProviderType.MOCK,
                api_key="",
                default_model="mock",
                models={},
            ),
        },
    )
    return config


@pytest.fixture
def sample_job(mock_config):
    """Create a sample orchestrator job for testing."""
    from backend.ai_orchestrator.models import OrchestratorJob, OrchestratorJobConfig

    job_config = OrchestratorJobConfig(
        account_token_id="test_account_123",
        target_account="testuser",
        content_keywords=["lifestyle", "tips", "productivity"],
        content_category="lifestyle",
        metadata={"test": True},
    )

    job = OrchestratorJob(
        account_token_id=job_config.account_token_id,
        target_account=job_config.target_account,
        content_keywords=job_config.content_keywords,
        content_category=job_config.content_category,
        metadata=job_config.metadata,
    )

    return job


@pytest.fixture
def sample_research_result():
    """Create a sample research result."""
    from backend.ai_orchestrator.models import ResearchResult

    return ResearchResult(
        sources_found=5,
        sources_analyzed=3,
        top_sources=[
            {"url": "https://example.com/video1", "title": "Test Video 1", "score": 0.95},
            {"url": "https://example.com/video2", "title": "Test Video 2", "score": 0.88},
        ],
        trend_data={"hashtags": ["#trending", "#viral"], "themes": ["lifestyle"]},
        hashtags_suggested=["#trending", "#viral", "#lifestyle"],
        captions_generated=["Test caption 1", "Test caption 2"],
    )


@pytest.fixture
def sample_edit_plan():
    """Create a sample edit plan."""
    from backend.ai_orchestrator.models import EditPlan

    return EditPlan(
        source_path="/tmp/test_video.mp4",
        target_duration=30.0,
        target_resolution=(1080, 1920),
        style="dynamic",
        operations=[
            {"type": "trim", "parameters": {"start": 0, "end": 30}},
            {"type": "resize", "parameters": {"target_resolution": [1080, 1920]}},
        ],
        render_preset="instagram_reel",
    )


@pytest.fixture
def mock_ai_provider():
    """Create a mock AI provider for testing."""
    from backend.ai_orchestrator.interfaces import MockAIProvider, AIProviderConfig, AIProviderType

    config = AIProviderConfig(
        provider_type=AIProviderType.MOCK,
        api_key="",
        default_model="mock",
        models={},
    )

    provider = MockAIProvider(config)
    return provider


@pytest.fixture(autouse=True)
def reset_factory():
    """Reset the AI provider factory before each test."""
    from backend.ai_orchestrator.interfaces import AIProviderFactory
    AIProviderFactory.reset()
    yield
    AIProviderFactory.reset()


@pytest.fixture
def temp_db():
    """Create a temporary database file for testing."""
    with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as f:
        db_path = f.name
    yield db_path
    try:
        os.unlink(db_path)
    except:
        pass