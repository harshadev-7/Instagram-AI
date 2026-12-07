"""Tests for AI Orchestrator interfaces (AI providers)."""

import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from backend.ai_orchestrator.interfaces import (
    AIProvider,
    AIProviderFactory,
    MockAIProvider,
    AnthropicProvider,
    OpenAIProvider,
    ProviderCapabilities,
    complete_with_provider,
    stream_with_provider,
)
from backend.ai_orchestrator.models import (
    AIProviderType,
    AIModelType,
    AIProviderConfig,
    AIRequest,
    AIResponse,
)


class TestMockAIProvider:
    """Test MockAIProvider."""

    @pytest.fixture
    def provider(self):
        """Create a mock provider."""
        config = AIProviderConfig(
            provider_type=AIProviderType.MOCK,
            api_key="",
            default_model="mock",
            models={},
        )
        return MockAIProvider(config)

    @pytest.mark.asyncio
    async def test_complete_research(self, provider):
        """Test completing a research request."""
        request = AIRequest(
            prompt="Research trending content",
            model_type=AIModelType.RESEARCH,
        )

        response = await provider.complete(request)

        assert response.success is True
        assert response.provider == AIProviderType.MOCK
        assert "sources_found" in response.content
        assert response.tokens_used > 0
        assert response.latency_ms >= 0

    @pytest.mark.asyncio
    async def test_complete_planning(self, provider):
        """Test completing a planning request."""
        request = AIRequest(
            prompt="Create editing plan",
            model_type=AIModelType.PLANNING,
        )

        response = await provider.complete(request)

        assert response.success is True
        assert "workflow_plan" in response.content

    @pytest.mark.asyncio
    async def test_complete_creative(self, provider):
        """Test completing a creative request."""
        request = AIRequest(
            prompt="Generate caption",
            model_type=AIModelType.CREATIVE,
        )

        response = await provider.complete(request)

        assert response.success is True
        assert len(response.content) > 0

    @pytest.mark.asyncio
    async def test_complete_review(self, provider):
        """Test completing a review request."""
        request = AIRequest(
            prompt="Review content",
            model_type=AIModelType.REVIEW,
        )

        response = await provider.complete(request)

        assert response.success is True
        assert "approved" in response.content

    @pytest.mark.asyncio
    async def test_complete_general(self, provider):
        """Test completing a general request."""
        request = AIRequest(
            prompt="General question",
            model_type=AIModelType.GENERAL,
        )

        response = await provider.complete(request)

        assert response.success is True
        assert "mock response" in response.content.lower()

    @pytest.mark.asyncio
    async def test_custom_mock_response(self, provider):
        """Test custom mock response."""
        provider.set_mock_response("specific prompt", '{"custom": "response"}')

        request = AIRequest(
            prompt="This is a specific prompt for testing",
            model_type=AIModelType.GENERAL,
        )

        response = await provider.complete(request)

        assert response.success is True
        assert "custom" in response.content

    @pytest.mark.asyncio
    async def test_stream(self, provider):
        """Test streaming response."""
        request = AIRequest(
            prompt="Stream test",
            model_type=AIModelType.GENERAL,
        )

        chunks = []
        async for chunk in provider.stream(request):
            chunks.append(chunk)

        assert len(chunks) > 0
        full_content = "".join(chunks)
        assert "mock response" in full_content.lower()

    def test_estimate_tokens(self, provider):
        """Test token estimation."""
        # Roughly 4 chars per token
        assert provider.estimate_tokens("test") == 1
        assert provider.estimate_tokens("this is a longer text") == 5  # 21 chars / 4 = 5

    def test_validate_config(self, provider):
        """Test config validation."""
        assert provider.validate_config() is True

    def test_provider_type(self, provider):
        """Test provider type property."""
        assert provider.provider_type == AIProviderType.MOCK

    def test_capabilities(self, provider):
        """Test provider capabilities."""
        caps = provider.capabilities
        assert caps.supports_streaming is True
        assert caps.supports_json_mode is True
        assert caps.supports_function_calling is True
        assert caps.max_context_tokens == 100000
        assert caps.max_output_tokens == 10000

    def test_call_count(self, provider):
        """Test call counting."""
        assert provider.get_call_count() == 0

        request = AIRequest(prompt="Test", model_type=AIModelType.GENERAL)

        asyncio.run(provider.complete(request))
        assert provider.get_call_count() == 1

        asyncio.run(provider.complete(request))
        assert provider.get_call_count() == 2


class TestAIProviderFactory:
    """Test AIProviderFactory."""

    def setup_method(self):
        """Reset factory before each test."""
        AIProviderFactory.reset()

    def test_create_mock(self):
        """Test creating mock provider."""
        provider = AIProviderFactory.create(AIProviderType.MOCK)
        assert isinstance(provider, MockAIProvider)

    def test_create_anthropic(self):
        """Test creating anthropic provider (without package)."""
        with patch('backend.ai_orchestrator.interfaces.anthropic') as mock_anthropic:
            mock_anthropic.AsyncAnthropic = MagicMock()
            provider = AIProviderFactory.create(AIProviderType.ANTHROPIC)
            assert isinstance(provider, AnthropicProvider)

    def test_create_openai(self):
        """Test creating openai provider (without package)."""
        with patch('backend.ai_orchestrator.interfaces.AsyncOpenAI') as mock_openai:
            mock_openai = MagicMock()
            provider = AIProviderFactory.create(AIProviderType.OPENAI)
            assert isinstance(provider, OpenAIProvider)

    def test_unknown_provider(self):
        """Test unknown provider raises error."""
        with pytest.raises(ValueError, match="Unknown provider type"):
            AIProviderFactory.create("invalid_provider")

    def test_get_singleton(self):
        """Test getting singleton provider."""
        provider1 = AIProviderFactory.get(AIProviderType.MOCK)
        provider2 = AIProviderFactory.get(AIProviderType.MOCK)

        assert provider1 is provider2

    def test_reset(self):
        """Test factory reset."""
        provider1 = AIProviderFactory.get(AIProviderType.MOCK)
        AIProviderFactory.reset()
        provider2 = AIProviderFactory.get(AIProviderType.MOCK)

        assert provider1 is not provider2


class TestConvenienceFunctions:
    """Test convenience functions."""

    @pytest.mark.asyncio
    async def test_complete_with_provider(self):
        """Test complete_with_provider function."""
        request = AIRequest(
            prompt="Test prompt",
            model_type=AIModelType.CREATIVE,
        )

        response = await complete_with_provider(request, AIProviderType.MOCK)

        assert response.success is True
        assert response.provider == AIProviderType.MOCK

    @pytest.mark.asyncio
    async def test_stream_with_provider(self):
        """Test stream_with_provider function."""
        request = AIRequest(
            prompt="Stream test",
            model_type=AIModelType.GENERAL,
        )

        chunks = []
        async for chunk in stream_with_provider(request, AIProviderType.MOCK):
            chunks.append(chunk)

        assert len(chunks) > 0


class TestAnthropicProvider:
    """Test AnthropicProvider (without actual API calls)."""

    @pytest.fixture
    def provider(self):
        """Create anthropic provider with mocked client."""
        with patch('backend.ai_orchestrator.interfaces.anthropic') as mock_anthropic:
            mock_client = AsyncMock()
            mock_anthropic.AsyncAnthropic.return_value = mock_client

            config = AIProviderConfig(
                provider_type=AIProviderType.ANTHROPIC,
                api_key="test-key",
                default_model="claude-3-5-sonnet",
                models={},
            )
            provider = AnthropicProvider(config)
            provider._client = mock_client
            return provider

    @pytest.mark.asyncio
    async def test_complete_success(self, provider):
        """Test successful completion."""
        # Mock response
        mock_response = MagicMock()
        mock_response.content = [MagicMock(type="text", text="Test response")]
        mock_response.usage = MagicMock(input_tokens=10, output_tokens=20)
        provider._client.messages.create = AsyncMock(return_value=mock_response)

        request = AIRequest(
            prompt="Test",
            model_type=AIModelType.CREATIVE,
        )

        response = await provider.complete(request)

        assert response.success is True
        assert response.content == "Test response"
        assert response.tokens_used == 30
        assert response.provider == AIProviderType.ANTHROPIC

    @pytest.mark.asyncio
    async def test_complete_error(self, provider):
        """Test completion error handling."""
        provider._client.messages.create = AsyncMock(side_effect=Exception("API Error"))

        request = AIRequest(prompt="Test", model_type=AIModelType.GENERAL)

        response = await provider.complete(request)

        assert response.success is False
        assert response.error == "API Error"

    def test_validate_config(self, provider):
        """Test config validation."""
        assert provider.validate_config() is True

    def test_validate_config_no_key(self):
        """Test config validation without API key."""
        config = AIProviderConfig(
            provider_type=AIProviderType.ANTHROPIC,
            api_key="",
            default_model="claude",
            models={},
        )
        provider = AnthropicProvider(config)
        provider._client = None

        assert provider.validate_config() is False


class TestOpenAIProvider:
    """Test OpenAIProvider (without actual API calls)."""

    @pytest.fixture
    def provider(self):
        """Create openai provider with mocked client."""
        with patch('backend.ai_orchestrator.interfaces.AsyncOpenAI') as mock_openai_class:
            mock_client = AsyncMock()
            mock_openai_class.return_value = mock_client

            config = AIProviderConfig(
                provider_type=AIProviderType.OPENAI,
                api_key="test-key",
                default_model="gpt-4o",
                models={},
            )
            provider = OpenAIProvider(config)
            provider._client = mock_client
            return provider

    @pytest.mark.asyncio
    async def test_complete_success(self, provider):
        """Test successful completion."""
        mock_response = MagicMock()
        mock_response.choices = [MagicMock(message=MagicMock(content="Test response"))]
        mock_response.usage = MagicMock(total_tokens=30)
        provider._client.chat.completions.create = AsyncMock(return_value=mock_response)

        request = AIRequest(
            prompt="Test",
            model_type=AIModelType.CREATIVE,
        )

        response = await provider.complete(request)

        assert response.success is True
        assert response.content == "Test response"
        assert response.tokens_used == 30
        assert response.provider == AIProviderType.OPENAI

    @pytest.mark.asyncio
    async def test_complete_error(self, provider):
        """Test completion error handling."""
        provider._client.chat.completions.create = AsyncMock(side_effect=Exception("API Error"))

        request = AIRequest(prompt="Test", model_type=AIModelType.GENERAL)

        response = await provider.complete(request)

        assert response.success is False
        assert response.error == "API Error"

    def test_validate_config(self, provider):
        """Test config validation."""
        assert provider.validate_config() is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])