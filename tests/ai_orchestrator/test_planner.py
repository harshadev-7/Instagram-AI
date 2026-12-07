"""Tests for AI Orchestrator planner module."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from backend.ai_orchestrator.planner import (
    WorkflowPlanner,
    ContentPlanner,
)
from backend.ai_orchestrator.models import (
    OrchestratorJob,
    WorkflowState,
    ResearchResult,
    EditPlan,
    EditResult,
    AIRequest,
    AIResponse,
    AIProviderType,
    AIModelType,
)
from backend.ai_orchestrator.interfaces import MockAIProvider, AIProviderFactory
from backend.ai_orchestrator.config import AIOrchestratorConfig, AIProviderSettings, AIProviderType as ConfigAIProviderType


@pytest.fixture
def test_config():
    """Create test configuration."""
    config = AIOrchestratorConfig(
        default_provider=ConfigAIProviderType.MOCK,
        database_path=":memory:",
        content_research_db_path=":memory:",
        publishing_db_path=":memory:",
        accounts_db_path=":memory:",
        providers={
            ConfigAIProviderType.MOCK: AIProviderSettings(
                provider_type=ConfigAIProviderType.MOCK,
                api_key="",
                default_model="mock",
                models={},
            ),
        },
    )
    return config


@pytest.fixture
def sample_job():
    """Create a sample job."""
    return OrchestratorJob(
        account_token_id="acc_123",
        target_account="testuser",
        content_keywords=["lifestyle", "tips"],
        content_category="lifestyle",
    )


@pytest.fixture
def mock_provider():
    """Create a mock AI provider."""
    AIProviderFactory.reset()
    provider = AIProviderFactory.get(AIProviderType.MOCK)
    return provider


class TestWorkflowPlanner:
    """Test WorkflowPlanner class."""

    @pytest.fixture
    def planner(self, test_config, mock_provider):
        """Create a WorkflowPlanner instance."""
        return WorkflowPlanner(test_config, mock_provider)

    @pytest.mark.asyncio
    async def test_plan_research(self, planner, sample_job, mock_provider):
        """Test research planning."""
        # Set up mock response
        mock_provider.set_mock_response(
            "research",
            '{"sources_to_find": ["source1.com", "source2.com"], "hashtags": ["#lifestyle"], "themes": ["wellness"]}'
        )

        result = await planner.plan_research(sample_job)

        assert result is not None
        assert "sources_to_find" in result
        assert "hashtags" in result

    @pytest.mark.asyncio
    async def test_plan_editing(self, planner, sample_job, mock_provider):
        """Test editing planning."""
        sample_job.research_result = ResearchResult(
            sources_found=5,
            sources_analyzed=3,
            top_sources=[
                {"url": "https://example.com/1", "title": "Video 1", "score": 0.9},
                {"url": "https://example.com/2", "title": "Video 2", "score": 0.8},
            ],
            hashtags_suggested=["#lifestyle", "#tips"],
            captions_generated=["Caption 1"],
        )

        mock_provider.set_mock_response(
            "editing",
            '{"source_path": "/tmp/video.mp4", "target_duration": 30, "target_resolution": [1080, 1920], "style": "dynamic", "operations": [{"type": "trim", "parameters": {"start": 0, "end": 30}}], "render_preset": "instagram_reel", "subtitles": []}'
        )

        result = await planner.plan_editing(sample_job)

        assert result is not None
        assert isinstance(result, EditPlan)
        assert result.target_duration == 30
        assert len(result.operations) > 0
        assert result.source_path == "/tmp/video.mp4"

    @pytest.mark.asyncio
    async def test_generate_captions(self, planner, sample_job, mock_provider):
        """Test caption generation."""
        sample_job.research_result = ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        )

        mock_provider.set_mock_response(
            "creative",
            '["Caption 1", "Caption 2", "Caption 3"]'
        )

        captions = await planner.generate_captions(sample_job, count=3)

        assert isinstance(captions, list)
        assert len(captions) >= 1

    @pytest.mark.asyncio
    async def test_generate_hashtags(self, planner, sample_job, mock_provider):
        """Test hashtag generation."""
        sample_job.research_result = ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        )

        mock_provider.set_mock_response(
            "creative",
            '["#lifestyle", "#wellness", "#tips", "#viral", "#reels"]'
        )

        hashtags = await planner.generate_hashtags(sample_job, count=5)

        assert isinstance(hashtags, list)
        assert len(hashtags) >= 1
        assert all(h.startswith("#") for h in hashtags)

    @pytest.mark.asyncio
    async def test_review_content_approve(self, planner, sample_job, mock_provider):
        """Test content review - approved."""
        sample_job.research_result = ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        )

        mock_provider.set_mock_response(
            "review",
            '{"approved": true, "feedback": "Content looks good", "score": 0.9}'
        )

        result = await planner.review_content(sample_job)

        assert result is not None
        assert result.get("approved") is True
        assert result.get("score", 0) > 0.5

    @pytest.mark.asyncio
    async def test_review_content_reject(self, planner, sample_job, mock_provider):
        """Test content review - rejected."""
        sample_job.research_result = ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        )

        mock_provider.set_mock_response(
            "review",
            '{"approved": false, "feedback": "Content violates guidelines", "score": 0.2}'
        )

        result = await planner.review_content(sample_job)

        assert result is not None
        assert result.get("approved") is False

    @pytest.mark.asyncio
    async def test_plan_research_error_handling(self, planner, sample_job, mock_provider):
        """Test error handling in research planning."""
        # Make provider return error for research prompts
        mock_provider.set_mock_response("research", '{"error": "API failed"}')

        # Should fall back to default
        result = await planner.plan_research(sample_job)

        assert result is not None
        # Should have default structure
        assert "sources_to_find" in result


class TestContentPlanner:
    """Test ContentPlanner class."""

    @pytest.fixture
    def planner(self, test_config, mock_provider):
        """Create a ContentPlanner instance."""
        return ContentPlanner(test_config, mock_provider)

    @pytest.mark.asyncio
    async def test_create_content_plan(self, planner, sample_job, mock_provider):
        """Test creating full content plan."""
        mock_provider.set_mock_response(
            "planning",
            '{"research_plan": {"sources": ["source1.com"]}, "edit_plan": {"duration": 30}, "captions": ["cap1"], "hashtags": ["#tag"]}'
        )

        plan = await planner.create_content_plan(sample_job)

        assert plan is not None
        assert "research_plan" in plan
        assert "edit_plan" in plan
        assert "captions" in plan
        assert "hashtags" in plan

    @pytest.mark.asyncio
    async def test_build_research_prompt(self, planner, sample_job):
        """Test building research prompt."""
        prompt = planner._build_research_prompt(sample_job)

        assert isinstance(prompt, str)
        assert "lifestyle" in prompt.lower()
        assert "tips" in prompt.lower()
        assert "testuser" in prompt.lower()

    @pytest.mark.asyncio
    async def test_build_edit_prompt(self, planner, sample_job):
        """Test building edit prompt."""
        sample_job.research_result = ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        )

        prompt = planner._build_edit_prompt(sample_job)

        assert isinstance(prompt, str)
        assert "research" in prompt.lower()
        assert "edit" in prompt.lower()

    @pytest.mark.asyncio
    async def test_build_caption_prompt(self, planner, sample_job):
        """Test building caption prompt."""
        sample_job.research_result = ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        )

        prompt = planner._build_caption_prompt(sample_job, count=3)

        assert isinstance(prompt, str)
        assert "caption" in prompt.lower()

    @pytest.mark.asyncio
    async def test_build_hashtag_prompt(self, planner, sample_job):
        """Test building hashtag prompt."""
        sample_job.research_result = ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        )

        prompt = planner._build_hashtag_prompt(sample_job, count=5)

        assert isinstance(prompt, str)
        assert "hashtag" in prompt.lower()

    @pytest.mark.asyncio
    async def test_build_review_prompt(self, planner, sample_job):
        """Test building review prompt."""
        sample_job.research_result = ResearchResult(
            sources_found=3,
            sources_analyzed=2,
            top_sources=[{"url": "https://example.com", "title": "Video", "score": 0.9}],
            hashtags_suggested=["#lifestyle"],
            captions_generated=["Caption 1"],
        )

        prompt = planner._build_review_prompt(sample_job)

        assert isinstance(prompt, str)
        assert "review" in prompt.lower()
        assert "approve" in prompt.lower() or "reject" in prompt.lower()

    def test_get_system_prompt_research(self, planner):
        """Test getting system prompt for research."""
        prompt = planner._get_system_prompt(AIModelType.RESEARCH)
        assert isinstance(prompt, str)
        assert len(prompt) > 0

    def test_get_system_prompt_planning(self, planner):
        """Test getting system prompt for planning."""
        prompt = planner._get_system_prompt(AIModelType.PLANNING)
        assert isinstance(prompt, str)
        assert len(prompt) > 0

    def test_get_system_prompt_creative(self, planner):
        """Test getting system prompt for creative."""
        prompt = planner._get_system_prompt(AIModelType.CREATIVE)
        assert isinstance(prompt, str)
        assert len(prompt) > 0

    def test_get_system_prompt_review(self, planner):
        """Test getting system prompt for review."""
        prompt = planner._get_system_prompt(AIModelType.REVIEW)
        assert isinstance(prompt, str)
        assert len(prompt) > 0

    def test_parse_json_response_valid(self, planner):
        """Test parsing valid JSON response."""
        response = '{"key": "value", "count": 5}'
        result = planner._parse_json_response(response)

        assert result is not None
        assert result["key"] == "value"
        assert result["count"] == 5

    def test_parse_json_response_invalid(self, planner):
        """Test parsing invalid JSON response."""
        response = 'not valid json'
        result = planner._parse_json_response(response)

        assert result is None

    def test_parse_json_response_with_markdown(self, planner):
        """Test parsing JSON response wrapped in markdown."""
        response = '```json\n{"key": "value"}\n```'
        result = planner._parse_json_response(response)

        assert result is not None
        assert result["key"] == "value"

    def test_extract_list_from_response(self, planner):
        """Test extracting list from response."""
        response = '["item1", "item2", "item3"]'
        result = planner._extract_list_from_response(response)

        assert result is not None
        assert len(result) == 3
        assert "item1" in result

    def test_extract_list_from_response_text(self, planner):
        """Test extracting list from text response."""
        response = "1. First item\n2. Second item\n3. Third item"
        result = planner._extract_list_from_response(response)

        assert result is not None
        assert len(result) >= 2


class TestPlannerIntegration:
    """Integration tests for planner with different providers."""

    @pytest.mark.asyncio
    async def test_planner_with_different_model_types(self, test_config, mock_provider):
        """Test planner uses correct model types."""
        planner = WorkflowPlanner(test_config, mock_provider)
        job = OrchestratorJob(
            account_token_id="acc",
            target_account="user",
            content_keywords=["test"],
        )

        # Track which model types are used
        used_models = []

        original_complete = mock_provider.complete

        async def tracking_complete(request):
            used_models.append(request.model_type)
            return await original_complete(request)

        mock_provider.complete = tracking_complete

        await planner.plan_research(job)
        await planner.generate_captions(job, count=1)
        await planner.generate_hashtags(job, count=1)

        # Check model types were used
        assert AIModelType.RESEARCH in used_models
        assert AIModelType.CREATIVE in used_models


if __name__ == "__main__":
    pytest.main([__file__, "-v"])