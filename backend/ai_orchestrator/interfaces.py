"""Provider-independent AI interface for the AI Orchestrator.

This module defines the abstract interface and implementations for AI providers.
Supports Anthropic, OpenAI, and Mock providers with a unified API.
"""

import time
import json
import logging
from abc import ABC, abstractmethod
from typing import Optional, Dict, Any, List, AsyncGenerator
from dataclasses import dataclass

from .models import (
    AIProviderType,
    AIModelType,
    AIProviderConfig,
    AIRequest,
    AIResponse,
)
from .config import get_provider_config


logger = logging.getLogger(__name__)

# Module-level placeholders for optional dependencies.
# These allow tests to mock the provider clients via patch().
try:
    import anthropic
except ImportError:
    anthropic = None  # type: ignore

try:
    from openai import AsyncOpenAI
except ImportError:
    AsyncOpenAI = None  # type: ignore


@dataclass
class ProviderCapabilities:
    """Capabilities of an AI provider."""
    supports_streaming: bool = False
    supports_json_mode: bool = False
    supports_function_calling: bool = False
    max_context_tokens: int = 8192
    max_output_tokens: int = 4096


class AIProvider(ABC):
    """Abstract base class for AI providers."""

    @property
    @abstractmethod
    def provider_type(self) -> AIProviderType:
        """Return the provider type."""
        pass

    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities:
        """Return provider capabilities."""
        pass

    @abstractmethod
    async def complete(self, request: AIRequest) -> AIResponse:
        """Complete a request synchronously."""
        pass

    @abstractmethod
    async def stream(self, request: AIRequest) -> AsyncGenerator[str, None]:
        """Stream a response (optional)."""
        pass

    @abstractmethod
    def estimate_tokens(self, text: str) -> int:
        """Estimate token count for text."""
        pass

    @abstractmethod
    def validate_config(self) -> bool:
        """Validate provider configuration."""
        pass


class MockAIProvider(AIProvider):
    """Mock AI provider for testing and development."""

    def __init__(self, config: Optional[AIProviderConfig] = None):
        self._config = config or get_provider_config(AIProviderType.MOCK)
        self._call_count = 0
        self._responses: Dict[str, str] = {}

    @property
    def provider_type(self) -> AIProviderType:
        return AIProviderType.MOCK

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_streaming=True,
            supports_json_mode=True,
            supports_function_calling=True,
            max_context_tokens=100000,
            max_output_tokens=10000,
        )

    def set_mock_response(self, prompt_contains: str, response: str) -> None:
        """Set a mock response for prompts containing specific text."""
        self._responses[prompt_contains] = response

    def get_call_count(self) -> int:
        """Get the number of calls made."""
        return self._call_count

    async def complete(self, request: AIRequest) -> AIResponse:
        """Return a mock response."""
        self._call_count += 1

        # Check for custom mock responses
        for key, response in self._responses.items():
            if key.lower() in request.prompt.lower():
                return AIResponse(
                    content=response,
                    model_used=self._config.default_model,
                    provider=self.provider_type,
                    tokens_used=len(response.split()),
                    latency_ms=1,
                    success=True,
                )

        # Default mock responses based on model type
        if request.model_type == AIModelType.RESEARCH:
            content = self._mock_research_response(request.prompt)
        elif request.model_type == AIModelType.PLANNING:
            content = self._mock_planning_response(request.prompt)
        elif request.model_type == AIModelType.CREATIVE:
            content = self._mock_creative_response(request.prompt)
        elif request.model_type == AIModelType.REVIEW:
            content = self._mock_review_response(request.prompt)
        else:
            content = self._mock_general_response(request.prompt)

        return AIResponse(
            content=content,
            model_used=self._config.default_model,
            provider=self.provider_type,
            tokens_used=len(content.split()),
            latency_ms=1,
            success=True,
        )

    async def stream(self, request: AIRequest) -> AsyncGenerator[str, None]:
        """Stream mock response word by word."""
        response = await self.complete(request)
        words = response.content.split()
        for i, word in enumerate(words):
            yield word + (" " if i < len(words) - 1 else "")

    def estimate_tokens(self, text: str) -> int:
        """Rough token estimation: ~4 chars per token."""
        return max(1, len(text) // 4)

    def validate_config(self) -> bool:
        """Mock provider always valid."""
        return True

    def _mock_research_response(self, prompt: str) -> str:
        return json.dumps({
            "sources_found": 5,
            "sources_analyzed": 3,
            "top_sources": [
                {"url": "https://example.com/video1", "title": "Trending Reel 1", "score": 0.95},
                {"url": "https://example.com/video2", "title": "Trending Reel 2", "score": 0.88},
                {"url": "https://example.com/video3", "title": "Trending Reel 3", "score": 0.82},
            ],
            "trend_data": {"hashtags": ["#trending", "#viral", "#reels"], "themes": ["lifestyle", "tips"]},
            "hashtags_suggested": ["#trending", "#viral", "#reels", "#lifestyle"],
            "captions_generated": ["Check out this amazing tip! #trending", "You won't believe this hack #viral"],
        })

    def _mock_planning_response(self, prompt: str) -> str:
        return json.dumps({
            "workflow_plan": {
                "steps": ["research", "edit", "review", "publish"],
                "estimated_duration_seconds": 30,
            },
            "source_path": "/tmp/video.mp4",
            "target_duration": 30,
            "target_resolution": [1080, 1920],
            "style": "dynamic",
            "operations": [{"type": "trim", "parameters": {"start": 0, "end": 30}}],
            "render_preset": "instagram_reel",
            "subtitles": [],
        })

    def _mock_creative_response(self, prompt: str) -> str:
        return (
            "Amazing content alert! 🚀 Just discovered this incredible tip that will change your life! "
            "Save this reel and try it today! #trending #viral #lifestyle #tips"
        )

    def _mock_review_response(self, prompt: str) -> str:
        return json.dumps({
            "approved": True,
            "score": 0.92,
            "feedback": "Content looks great, meets all guidelines",
            "issues": [],
            "suggestions": ["Consider adding more hashtags"],
        })

    def _mock_general_response(self, prompt: str) -> str:
        return "This is a mock response from the AI provider for testing purposes."


class AnthropicProvider(AIProvider):
    """Anthropic (Claude) AI provider."""

    def __init__(self, config: Optional[AIProviderConfig] = None):
        self._config = config or get_provider_config(AIProviderType.ANTHROPIC)
        self._client = None
        self._initialize_client()

    def _initialize_client(self) -> None:
        """Initialize the Anthropic client."""
        try:
            import anthropic
            self._client = anthropic.AsyncAnthropic(
                api_key=self._config.api_key,
                base_url=self._config.base_url,
            )
        except ImportError:
            logger.warning("anthropic package not installed, provider will not work")
            self._client = None

    @property
    def provider_type(self) -> AIProviderType:
        return AIProviderType.ANTHROPIC

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_streaming=True,
            supports_json_mode=True,
            supports_function_calling=True,
            max_context_tokens=200000,
            max_output_tokens=8192,
        )

    async def complete(self, request: AIRequest) -> AIResponse:
        """Complete a request using Anthropic API."""
        if not self._client:
            raise RuntimeError("Anthropic client not initialized. Install anthropic package.")

        model = self._get_model(request.model_type)
        start_time = time.time()

        try:
            messages = []
            if request.system_prompt:
                messages.append({"role": "system", "content": request.system_prompt})
            messages.append({"role": "user", "content": request.prompt})

            response = await self._client.messages.create(
                model=model,
                messages=messages,
                temperature=request.temperature,
                max_tokens=min(request.max_tokens, self.capabilities.max_output_tokens),
                **request.metadata,
            )

            latency_ms = int((time.time() - start_time) * 1000)

            # Extract content
            content = ""
            for block in response.content:
                if block.type == "text":
                    content += block.text

            # Safely get raw_response - handle both real objects and mocks
            raw_response = None
            if hasattr(response, 'model_dump'):
                try:
                    dumped = response.model_dump()
                    if isinstance(dumped, dict):
                        raw_response = dumped
                except Exception:
                    pass

            return AIResponse(
                content=content,
                model_used=model,
                provider=self.provider_type,
                tokens_used=response.usage.input_tokens + response.usage.output_tokens if response.usage else 0,
                latency_ms=latency_ms,
                success=True,
                raw_response=raw_response,
            )

        except Exception as e:
            logger.error(f"Anthropic API error: {e}")
            return AIResponse(
                content="",
                model_used=model,
                provider=self.provider_type,
                tokens_used=0,
                latency_ms=int((time.time() - start_time) * 1000),
                success=False,
                error=str(e),
            )

    async def stream(self, request: AIRequest) -> AsyncGenerator[str, None]:
        """Stream response from Anthropic."""
        if not self._client:
            raise RuntimeError("Anthropic client not initialized")

        model = self._get_model(request.model_type)
        messages = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.prompt})

        stream = await self._client.messages.create(
            model=model,
            messages=messages,
            temperature=request.temperature,
            max_tokens=min(request.max_tokens, self.capabilities.max_output_tokens),
            stream=True,
            **request.metadata,
        )

        async for chunk in stream:
            if chunk.type == "content_block_delta" and chunk.delta.type == "text_delta":
                yield chunk.delta.text

    def estimate_tokens(self, text: str) -> int:
        """Estimate tokens using rough heuristic."""
        # Anthropic uses similar tokenization to OpenAI
        return max(1, len(text) // 4)

    def validate_config(self) -> bool:
        """Validate Anthropic configuration."""
        return bool(self._config.api_key and self._client)

    def _get_model(self, model_type: AIModelType) -> str:
        """Get model name for model type."""
        return self._config.models.get(model_type, self._config.default_model)


class OpenAIProvider(AIProvider):
    """OpenAI AI provider."""

    def __init__(self, config: Optional[AIProviderConfig] = None):
        self._config = config or get_provider_config(AIProviderType.OPENAI)
        self._client = None
        self._initialize_client()

    def _initialize_client(self) -> None:
        """Initialize the OpenAI client."""
        try:
            from openai import AsyncOpenAI
            self._client = AsyncOpenAI(
                api_key=self._config.api_key,
                base_url=self._config.base_url,
            )
        except ImportError:
            logger.warning("openai package not installed, provider will not work")
            self._client = None

    @property
    def provider_type(self) -> AIProviderType:
        return AIProviderType.OPENAI

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_streaming=True,
            supports_json_mode=True,
            supports_function_calling=True,
            max_context_tokens=128000,
            max_output_tokens=4096,
        )

    async def complete(self, request: AIRequest) -> AIResponse:
        """Complete a request using OpenAI API."""
        if not self._client:
            raise RuntimeError("OpenAI client not initialized. Install openai package.")

        model = self._get_model(request.model_type)
        start_time = time.time()

        try:
            messages = []
            if request.system_prompt:
                messages.append({"role": "system", "content": request.system_prompt})
            messages.append({"role": "user", "content": request.prompt})

            response = await self._client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=request.temperature,
                max_tokens=min(request.max_tokens, self.capabilities.max_output_tokens),
                response_format=request.response_format,
                **request.metadata,
            )

            latency_ms = int((time.time() - start_time) * 1000)

            content = response.choices[0].message.content or ""

            # Safely get raw_response - handle both real objects and mocks
            raw_response = None
            if hasattr(response, 'model_dump'):
                try:
                    dumped = response.model_dump()
                    if isinstance(dumped, dict):
                        raw_response = dumped
                except Exception:
                    pass

            return AIResponse(
                content=content,
                model_used=model,
                provider=self.provider_type,
                tokens_used=response.usage.total_tokens if response.usage else 0,
                latency_ms=latency_ms,
                success=True,
                raw_response=raw_response,
            )

        except Exception as e:
            logger.error(f"OpenAI API error: {e}")
            return AIResponse(
                content="",
                model_used=model,
                provider=self.provider_type,
                tokens_used=0,
                latency_ms=int((time.time() - start_time) * 1000),
                success=False,
                error=str(e),
            )

    async def stream(self, request: AIRequest) -> AsyncGenerator[str, None]:
        """Stream response from OpenAI."""
        if not self._client:
            raise RuntimeError("OpenAI client not initialized")

        model = self._get_model(request.model_type)
        messages = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.prompt})

        stream = await self._client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=request.temperature,
            max_tokens=min(request.max_tokens, self.capabilities.max_output_tokens),
            stream=True,
            **request.metadata,
        )

        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    def estimate_tokens(self, text: str) -> int:
        """Estimate tokens using rough heuristic."""
        return max(1, len(text) // 4)

    def validate_config(self) -> bool:
        """Validate OpenAI configuration."""
        return bool(self._config.api_key and self._client)

    def _get_model(self, model_type: AIModelType) -> str:
        """Get model name for model type."""
        return self._config.models.get(model_type, self._config.default_model)


class AIProviderFactory:
    """Factory for creating AI providers."""

    _providers: Dict[AIProviderType, AIProvider] = {}

    @classmethod
    def create(cls, provider_type: AIProviderType, config: Optional[AIProviderConfig] = None) -> AIProvider:
        """Create a provider instance."""
        if provider_type == AIProviderType.MOCK:
            return MockAIProvider(config)
        elif provider_type == AIProviderType.ANTHROPIC:
            return AnthropicProvider(config)
        elif provider_type == AIProviderType.OPENAI:
            return OpenAIProvider(config)
        else:
            raise ValueError(f"Unknown provider type: {provider_type}")

    @classmethod
    def get(cls, provider_type: AIProviderType) -> AIProvider:
        """Get or create a singleton provider instance."""
        if provider_type not in cls._providers:
            cls._providers[provider_type] = cls.create(provider_type)
        return cls._providers[provider_type]

    @classmethod
    def reset(cls) -> None:
        """Reset all provider instances (useful for testing)."""
        cls._providers.clear()


async def complete_with_provider(
    request: AIRequest,
    provider_type: Optional[AIProviderType] = None,
) -> AIResponse:
    """Convenience function to complete a request with a provider."""
    from .config import get_config

    config = get_config()
    provider_type = provider_type or config.default_provider
    provider = AIProviderFactory.get(provider_type)
    return await provider.complete(request)


async def stream_with_provider(
    request: AIRequest,
    provider_type: Optional[AIProviderType] = None,
) -> AsyncGenerator[str, None]:
    """Convenience function to stream a request with a provider."""
    from .config import get_config

    config = get_config()
    provider_type = provider_type or config.default_provider
    provider = AIProviderFactory.get(provider_type)
    async for chunk in provider.stream(request):
        yield chunk