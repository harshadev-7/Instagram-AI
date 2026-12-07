"""Provider-independent AI interface for content research.

This module provides an abstract interface for AI research providers,
allowing pluggable implementations for different LLM services.
"""

from abc import ABC, abstractmethod
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class ResearchProviderInfo(BaseModel):
    """Information about an AI research provider."""
    provider_name: str
    model_name: str
    supports_system_prompt: bool = True
    supports_temperature: bool = True
    supports_max_tokens: bool = True
    max_context_tokens: int = 16000
    cost_per_1k_input_tokens: float = 0.0
    cost_per_1k_output_tokens: float = 0.0
    rate_limit_requests_per_minute: int = 60


class AIResearchResult(BaseModel):
    """Result from an AI research operation."""
    success: bool
    content: str
    tokens_used: int
    provider_ref: Optional[str] = None
    model_used: Optional[str] = None
    finish_reason: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cached: bool = False
    error_message: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AIResearchProvider(ABC):
    """Abstract base class for AI research providers.

    Provides a provider-independent interface for content research
    operations across different LLM services.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 4000,
        timeout: int = 120,
        **kwargs
    ):
        """Initialize the AI research provider.

        Args:
            api_key: API key for the provider.
            model: Model name to use.
            temperature: Sampling temperature (0-1).
            max_tokens: Maximum tokens for responses.
            timeout: Request timeout in seconds.
            **kwargs: Additional provider-specific configuration.
        """
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self._client = None
        self._initialized = False

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Get the provider name."""
        pass

    @property
    @abstractmethod
    def info(self) -> ResearchProviderInfo:
        """Get provider information."""
        pass

    def initialize(self) -> None:
        """Initialize the provider client.

        Override this method to set up the API client.
        """
        self._initialized = True

    def is_initialized(self) -> bool:
        """Check if the provider is initialized.

        Returns:
            True if initialized, False otherwise.
        """
        return self._initialized

    def _ensure_initialized(self) -> None:
        """Ensure the provider is initialized."""
        if not self._initialized:
            self.initialize()

    @abstractmethod
    def _format_messages(self, system_prompt: str, user_prompt: str) -> List[Dict[str, Any]]:
        """Format messages for the provider's API.

        Args:
            system_prompt: System-level instructions.
            user_prompt: User-level content.

        Returns:
            List of message dictionaries.
        """
        pass

    @abstractmethod
    def _parse_response(self, response: Any) -> AIResearchResult:
        """Parse the provider's response.

        Args:
            response: Raw response from the provider.

        Returns:
            AIResearchResult instance.
        """
        pass

    def research_sources(
        self,
        account_profile: Dict[str, Any],
        available_sources: List[Dict[str, Any]],
        context: Optional[str] = None
    ) -> AIResearchResult:
        """Research and prioritize content sources.

        Args:
            account_profile: Account research profile data.
            available_sources: List of available content sources.
            context: Additional context for research.

        Returns:
            AIResearchResult with prioritized sources.
        """
        self._ensure_initialized()

        system_prompt = self._build_system_prompt()
        user_prompt = self._build_user_prompt(account_profile, available_sources, context)

        messages = self._format_messages(system_prompt, user_prompt)

        try:
            response = self._make_request(messages)
            return self._parse_response(response)
        except Exception as e:
            logger.error(f"Research request failed: {e}")
            return AIResearchResult(
                success=False,
                content="",
                tokens_used=0,
                error_message=str(e)
            )

    def analyze_source(
        self,
        source_data: Dict[str, Any],
        account_profile: Dict[str, Any]
    ) -> AIResearchResult:
        """Analyze a content source for Instagram adaptation.

        Args:
            source_data: Content source data.
            account_profile: Account research profile.

        Returns:
            AIResearchResult with analysis and adaptation suggestions.
        """
        self._ensure_initialized()

        system_prompt = self._build_analysis_prompt()
        user_prompt = self._build_analysis_user_prompt(source_data, account_profile)

        messages = self._format_messages(system_prompt, user_prompt)

        try:
            response = self._make_request(messages)
            return self._parse_response(response)
        except Exception as e:
            logger.error(f"Source analysis failed: {e}")
            return AIResearchResult(
                success=False,
                content="",
                tokens_used=0,
                error_message=str(e)
            )

    def generate_caption(
        self,
        source_analysis: Dict[str, Any],
        account_profile: Dict[str, Any]
    ) -> AIResearchResult:
        """Generate Instagram caption for adapted content.

        Args:
            source_analysis: Analysis of the source content.
            account_profile: Account research profile.

        Returns:
            AIResearchResult with caption and hashtags.
        """
        self._ensure_initialized()

        system_prompt = self._build_caption_prompt()
        user_prompt = self._build_caption_user_prompt(source_analysis, account_profile)

        messages = self._format_messages(system_prompt, user_prompt)

        try:
            response = self._make_request(messages)
            return self._parse_response(response)
        except Exception as e:
            logger.error(f"Caption generation failed: {e}")
            return AIResearchResult(
                success=False,
                content="",
                tokens_used=0,
                error_message=str(e)
            )

    def discover_trends(
        self,
        niche: str,
        regions: List[str],
        timeframe_days: int = 7
    ) -> AIResearchResult:
        """Discover trending topics in a niche.

        Args:
            niche: Content niche to research.
            regions: Target regions to consider.
            timeframe_days: Number of days to look back.

        Returns:
            AIResearchResult with trend data.
        """
        self._ensure_initialized()

        system_prompt = self._build_trends_prompt()
        user_prompt = self._build_trends_user_prompt(niche, regions, timeframe_days)

        messages = self._format_messages(system_prompt, user_prompt)

        try:
            response = self._make_request(messages)
            return self._parse_response(response)
        except Exception as e:
            logger.error(f"Trend discovery failed: {e}")
            return AIResearchResult(
                success=False,
                content="",
                tokens_used=0,
                error_message=str(e)
            )

    @abstractmethod
    def _make_request(self, messages: List[Dict[str, Any]]) -> Any:
        """Make the actual API request to the provider.

        Args:
            messages: Formatted messages.

        Returns:
            Raw response from the provider.
        """
        pass

    def _build_system_prompt(self) -> str:
        """Build the system prompt for source research.

        Returns:
            System prompt string.
        """
        return """You are an Instagram content strategist specializing in repurposing viral content
for Reel creation while respecting fair use principles. Your task is to:

1. Analyze available content sources and prioritize those most suitable for adaptation
2. Suggest how existing content can be transformed into engaging Instagram Reels
3. Maintain attribution and respect original creator rights
4. Focus on educational, entertaining, and informative content
5. Consider copyright and fair use guidelines

Return your analysis as a valid JSON object with the following structure:
{
    "prioritized_sources": [{"uuid": "...", "priority": 1, "reason": "..."}],
    "adaptation_suggestions": [...],
    "rights_considerations": {...}
}
"""

    def _build_user_prompt(
        self,
        account_profile: Dict[str, Any],
        available_sources: List[Dict[str, Any]],
        context: Optional[str] = None
    ) -> str:
        """Build the user prompt for source research.

        Args:
            account_profile: Account research profile.
            available_sources: List of available sources.
            context: Additional context.

        Returns:
            User prompt string.
        """
        import json

        profile_str = json.dumps(account_profile, indent=2, default=str)
        sources_str = json.dumps(available_sources, indent=2, default=str)

        prompt = f"""Account Profile:
{profile_str}

Available Sources:
{sources_str}
"""

        if context:
            prompt += f"""
Additional Context:
{context}
"""

        prompt += """
Analyze and prioritize these sources for Instagram Reel adaptation.
Return a JSON object with prioritized_sources containing uuid, priority (1-4), and reason fields.
"""

        return prompt

    def _build_analysis_prompt(self) -> str:
        """Build the system prompt for source analysis."""
        return """You are analyzing a content source for Instagram Reel adaptation.
Provide a detailed analysis covering:

1. Content type and format suitability for vertical video
2. Engagement potential based on metrics and trends
3. Adaptation recommendations for Instagram Reels
4. Hashtag suggestions relevant to the content
5. Caption ideas that drive engagement
6. Rights considerations and adaptation approaches

Return your analysis as a JSON object with:
{
    "content_type": "...",
    "adaptation_feasibility": "high|medium|low",
    "engagement_factors": [...],
    "adaptation_approach": "...",
    "hashtag_suggestions": [...],
    "caption_suggestions": [...],
    "rights_approach": "..."
}
"""

    def _build_analysis_user_prompt(
        self,
        source_data: Dict[str, Any],
        account_profile: Dict[str, Any]
    ) -> str:
        """Build the user prompt for source analysis."""
        import json

        source_str = json.dumps(source_data, indent=2, default=str)
        profile_str = json.dumps(account_profile, indent=2, default=str)

        return f"""Source Data:
{source_str}

Account Profile:
{profile_str}

Provide a detailed analysis for Instagram Reel adaptation.
Return a JSON object with the analysis results."""

    def _build_caption_prompt(self) -> str:
        """Build the system prompt for caption generation."""
        return """Generate an engaging Instagram caption for a Reel adaptation.
Consider:
- Hook-first writing (first line grabs attention)
- Conversational tone that matches the account
- Relevant emojis and formatting
- 3-10 high-impact hashtags
- Clear call-to-action

Return a JSON object with:
{
    "caption": "...",
    "hashtags": [...]
}
"""

    def _build_caption_user_prompt(
        self,
        source_analysis: Dict[str, Any],
        account_profile: Dict[str, Any]
    ) -> str:
        """Build the user prompt for caption generation."""
        import json

        analysis_str = json.dumps(source_analysis, indent=2, default=str)
        profile_str = json.dumps(account_profile, indent=2, default=str)

        return f"""Source Analysis:
{analysis_str}

Account Profile:
{profile_str}

Generate a caption and hashtag suggestions.
Return a JSON object with caption and hashtags fields."""

    def _build_trends_prompt(self) -> str:
        """Build the system prompt for trend discovery."""
        return """You are researching current trends in the specified niche.
Identify:
1. Top trending topics and hashtags
2. Popular content formats
3. Emerging themes
4. Seasonal considerations
5. Audience interests and pain points

Return a JSON object with:
{
    "trends": [{"topic": "...", "popularity": "high|medium|low", "example_content": "..."}],
    "hashtag_trends": [...],
    "content_formats": [...],
    "audience_interests": [...]
}
"""

    def _build_trends_user_prompt(
        self,
        niche: str,
        regions: List[str],
        timeframe_days: int
    ) -> str:
        """Build the user prompt for trend discovery."""
        import json

        regions_str = json.dumps(regions)

        return f"""Niche: {niche}

Regions: {regions_str}

Timeframe: Last {timeframe_days} days

Research current trends and audience interests in this niche.
Return a JSON object with trends data."""


class OpenAIResearchProvider(AIResearchProvider):
    """OpenAI-compatible LLM provider for content research."""

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def info(self) -> ResearchProviderInfo:
        return ResearchProviderInfo(
            provider_name="openai",
            model_name=self.model,
            supports_system_prompt=True,
            supports_temperature=True,
            supports_max_tokens=True,
            max_context_tokens=16000,
            cost_per_1k_input_tokens=0.0015,
            cost_per_1k_output_tokens=0.002,
            rate_limit_requests_per_minute=60
        )

    def initialize(self) -> None:
        """Initialize the OpenAI client."""
        try:
            import openai
            self._client = openai.OpenAI(api_key=self.api_key)
            self._initialized = True
        except ImportError:
            raise ImportError(
                "openai package not installed. "
                "Install with: pip install openai"
            )

    def _format_messages(self, system_prompt: str, user_prompt: str) -> List[Dict[str, Any]]:
        """Format messages for OpenAI API."""
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

    def _make_request(self, messages: List[Dict[str, Any]]) -> Any:
        """Make request to OpenAI API."""
        if not self._client:
            self.initialize()

        response = self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            timeout=self.timeout
        )
        return response

    def _parse_response(self, response: Any) -> AIResearchResult:
        """Parse OpenAI response."""
        choice = response.choices[0]
        usage = response.usage

        output_tokens = usage.prompt_tokens if hasattr(usage, 'prompt_tokens') else 0
        completion_tokens = usage.completion_tokens if hasattr(usage, 'completion_tokens') else 0

        cost = (output_tokens * self.info.cost_per_1k_input_tokens / 1000 +
                completion_tokens * self.info.cost_per_1k_output_tokens / 1000)

        return AIResearchResult(
            success=choice.finish_reason != "length",
            content=choice.message.content,
            tokens_used=output_tokens + completion_tokens,
            provider_ref=response.id,
            model_used=self.model,
            finish_reason=choice.finish_reason,
            input_tokens=output_tokens,
            output_tokens=completion_tokens,
            cost_usd=cost
        )


class AnthropicResearchProvider(AIResearchProvider):
    """Anthropic Claude provider for content research."""

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def info(self) -> ResearchProviderInfo:
        return ResearchProviderInfo(
            provider_name="anthropic",
            model_name=self.model,
            supports_system_prompt=True,
            supports_temperature=True,
            supports_max_tokens=True,
            max_context_tokens=200000,
            cost_per_1k_input_tokens=0.003,
            cost_per_1k_output_tokens=0.0015,
            rate_limit_requests_per_minute=60
        )

    def initialize(self) -> None:
        """Initialize the Anthropic client."""
        try:
            import anthropic
            self._client = anthropic.Anthropic(api_key=self.api_key)
            self._initialized = True
        except ImportError:
            raise ImportError(
                "anthropic package not installed. "
                "Install with: pip install anthropic"
            )

    def _format_messages(self, system_prompt: str, user_prompt: str) -> List[Dict[str, Any]]:
        """Format messages for Anthropic API."""
        # Anthropic uses separate system parameter
        return [{"role": "user", "content": user_prompt}]

    def _make_request(self, messages: List[Dict[str, Any]]) -> Any:
        """Make request to Anthropic API."""
        if not self._client:
            self.initialize()

        response = self._client.messages.create(
            model=self.model,
            system=messages[0]['content'] if messages[0]['role'] == 'system' else "",
            messages=[m for m in messages if m['role'] == 'user'],
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            timeout=self.timeout
        )
        return response

    def _parse_response(self, response: Any) -> AIResearchResult:
        """Parse Anthropic response."""
        usage = response.usage
        output_tokens = usage.input_tokens if hasattr(usage, 'input_tokens') else 0
        completion_tokens = usage.output_tokens if hasattr(usage, 'output_tokens') else 0

        cost = (output_tokens * self.info.cost_per_1k_input_tokens / 1000 +
                completion_tokens * self.info.cost_per_1k_output_tokens / 1000)

        return AIResearchResult(
            success=True,
            content=response.content[0].text if response.content else "",
            tokens_used=output_tokens + completion_tokens,
            provider_ref=response.id,
            model_used=self.model,
            finish_reason="stop",
            input_tokens=output_tokens,
            output_tokens=completion_tokens,
            cost_usd=cost
        )


def create_provider(
    provider_name: str,
    api_key: str,
    model: str,
    **kwargs
) -> AIResearchProvider:
    """Factory function to create an AI research provider.

    Args:
        provider_name: Name of the provider ("openai", "anthropic").
        api_key: API key for the provider.
        model: Model name to use.
        **kwargs: Additional provider-specific configuration.

    Returns:
        AIResearchProvider instance.

    Raises:
        ValueError: If provider name is not recognized.
    """
    providers = {
        "openai": OpenAIResearchProvider,
        "anthropic": AnthropicResearchProvider,
    }

    if provider_name not in providers:
        raise ValueError(
            f"Unknown provider: {provider_name}. "
            f"Available providers: {list(providers.keys())}"
        )

    return providers[provider_name](api_key=api_key, model=model, **kwargs)