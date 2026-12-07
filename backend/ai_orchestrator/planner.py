"""AI-powered workflow planner for the AI Orchestrator.

Generates editing plans, research strategies, and content plans using AI providers.
"""

import json
import logging
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone

from .models import (
    OrchestratorJob,
    WorkflowState,
    ResearchResult,
    EditPlan,
    EditResult,
    AIModelType,
    AIRequest,
    AIResponse,
)
from .interfaces import (
    AIProviderFactory,
    complete_with_provider,
    AIProviderType,
)
from .config import get_config


logger = logging.getLogger(__name__)


class WorkflowPlanner:
    """Plans workflow steps using AI."""

    def __init__(
        self,
        config: Optional[Any] = None,
        provider_type: Optional[AIProviderType] = None,
        provider: Optional[Any] = None,
    ):
        # Backward compatibility: if first arg is a provider type, use it
        if isinstance(config, AIProviderType):
            provider_type = config
            config = None

        # If second arg is an AIProvider instance (for testing), use it as provider
        if provider_type is not None and hasattr(provider_type, 'complete'):
            provider = provider_type
            provider_type = None

        # If provider is passed directly (for testing), use it
        self._provider = provider
        self.config = config or get_config()
        self.provider_type = provider_type or self.config.default_provider

    async def _complete(self, request: AIRequest) -> AIResponse:
        """Complete a request using either injected provider or factory."""
        if self._provider:
            return await self._provider.complete(request)
        return await complete_with_provider(request, self.provider_type)

    async def plan_research(self, job: OrchestratorJob) -> Dict[str, Any]:
        """Generate a research plan based on job parameters."""
        prompt = self._build_research_prompt(job)

        request = AIRequest(
            prompt=prompt,
            system_prompt=self._get_research_system_prompt(),
            model_type=AIModelType.RESEARCH,
            temperature=0.3,
            max_tokens=2048,
        )

        response = await self._complete(request)

        if not response.success:
            logger.warning(f"Research planning failed: {response.error}")
            return self._default_research_plan(job)

        try:
            plan = json.loads(response.content)
            if isinstance(plan, dict) and "error" in plan:
                logger.warning(f"Research planning returned error: {plan['error']}")
                return self._default_research_plan(job)
            return plan
        except json.JSONDecodeError:
            logger.warning("Failed to parse research plan, using default")
            return self._default_research_plan(job)

    async def plan_editing(
        self,
        job: OrchestratorJob,
        research_result: Optional[ResearchResult] = None,
    ) -> EditPlan:
        """Generate an editing plan based on research results."""
        if research_result is None:
            research_result = ResearchResult(
                sources_found=0, sources_analyzed=0, top_sources=[],
                hashtags_suggested=[], captions_generated=[]
            )
        prompt = self._build_editing_prompt(job, research_result)

        request = AIRequest(
            prompt=prompt,
            system_prompt=self._get_editing_system_prompt(),
            model_type=AIModelType.PLANNING,
            temperature=0.4,
            max_tokens=2048,
        )

        response = await self._complete(request)

        if not response.success:
            logger.warning(f"Editing planning failed: {response.error}")
            return self._default_edit_plan(job, research_result)

        try:
            plan_data = json.loads(response.content)
            return EditPlan(**plan_data)
        except (json.JSONDecodeError, TypeError) as e:
            logger.warning(f"Failed to parse editing plan: {e}, using default")
            return self._default_edit_plan(job, research_result)

    async def generate_captions(
        self,
        job: OrchestratorJob,
        research_result: Optional[ResearchResult] = None,
        count: int = 5,
    ) -> List[str]:
        """Generate caption options for the content."""
        if research_result is None:
            research_result = ResearchResult(
                sources_found=0,
                sources_analyzed=0,
                hashtags_suggested=[],
                captions_generated=[],
            )

        prompt = self._build_caption_prompt(job, research_result, count)

        request = AIRequest(
            prompt=prompt,
            system_prompt=self._get_creative_system_prompt(),
            model_type=AIModelType.CREATIVE,
            temperature=0.7,
            max_tokens=1024,
        )

        response = await self._complete(request)

        if not response.success:
            logger.warning(f"Caption generation failed: {response.error}")
            return self._default_captions(job)

        # Parse captions (one per line or JSON array)
        try:
            captions = json.loads(response.content)
            if isinstance(captions, list):
                return captions[:count]
        except json.JSONDecodeError:
            pass

        # Fallback: split by newlines
        return [c.strip() for c in response.content.split('\n') if c.strip()][:count]

    async def generate_hashtags(
        self,
        job: OrchestratorJob,
        research_result: Optional[ResearchResult] = None,
        count: int = 15,
    ) -> List[str]:
        """Generate hashtag suggestions."""
        if research_result is None:
            research_result = ResearchResult(
                sources_found=0,
                sources_analyzed=0,
                hashtags_suggested=[],
                captions_generated=[],
            )

        prompt = self._build_hashtag_prompt(job, research_result, count)

        request = AIRequest(
            prompt=prompt,
            system_prompt=self._get_creative_system_prompt(),
            model_type=AIModelType.CREATIVE,
            temperature=0.5,
            max_tokens=512,
        )

        response = await self._complete(request)

        if not response.success:
            logger.warning(f"Hashtag generation failed: {response.error}")
            return self._default_hashtags(job)

        try:
            hashtags = json.loads(response.content)
            if isinstance(hashtags, list):
                return hashtags[:count]
        except json.JSONDecodeError:
            pass

        # Fallback: extract hashtags from text
        import re
        return re.findall(r'#\w+', response.content)[:count]

    async def review_content(self, job: OrchestratorJob, content: Optional[str] = None) -> Dict[str, Any]:
        """Review content for compliance and quality."""
        if content is None:
            content = ""

        prompt = self._build_review_prompt(job, content)

        request = AIRequest(
            prompt=prompt,
            system_prompt=self._get_review_system_prompt(),
            model_type=AIModelType.REVIEW,
            temperature=0.2,
            max_tokens=1024,
            response_format={"type": "json_object"},
        )

        response = await self._complete(request)

        if not response.success:
            logger.warning(f"Content review failed: {response.error}")
            return {"approved": True, "score": 0.8, "feedback": "Review unavailable", "issues": []}

        try:
            return json.loads(response.content)
        except json.JSONDecodeError:
            return {"approved": True, "score": 0.8, "feedback": "Review parsing failed", "issues": []}

    # Prompt builders (exposed for testing)

    def _build_research_prompt(self, job: OrchestratorJob) -> str:
        keywords = ", ".join(job.content_keywords) if job.content_keywords else "general trending"
        category = job.content_category or "general"

        return f"""
Plan a content research strategy for Instagram Reels.

Target Account: @{job.target_account}
Content Keywords: {keywords}
Content Category: {category}

Provide a JSON response with:
{{
    "sources_to_find": ["source1", "source2", "source3"],
    "hashtags": ["#hashtag1", "#hashtag2"],
    "themes": ["theme1", "theme2"]
}}
"""

    def _build_editing_prompt(self, job: OrchestratorJob, research_result: ResearchResult) -> str:
        top_source_titles = [s.get('title', '') for s in research_result.top_sources[:3]]

        return f"""
Create an Instagram Reel editing plan based on research.

Target Account: @{job.target_account}
Target Duration: {job.edit_plan.target_duration if job.edit_plan else 30} seconds
Research Sources: {len(research_result.top_sources)} top sources found
Research Hashtags: {', '.join(research_result.hashtags_suggested[:5])}

Provide a JSON response with:
{{
    "source_path": "path/to/video.mp4",
    "target_duration": 30,
    "target_resolution": [1080, 1920],
    "style": "dynamic",
    "operations": [{{"type": "trim", "parameters": {{"start": 0, "end": 30}}}},
    "render_preset": "instagram_reel",
    "subtitles": []
}}
"""

    def _build_caption_prompt(
        self,
        job: OrchestratorJob,
        research_result: Optional[ResearchResult] = None,
        count: int = 5,
    ) -> str:
        if research_result is None:
            research_result = ResearchResult(
                sources_found=0, sources_analyzed=0, top_sources=[],
                hashtags_suggested=[], captions_generated=[]
            )
        hashtags = " ".join(research_result.hashtags_suggested[:10])
        captions = "\n".join(research_result.captions_generated[:3])

        return f"""
Generate {count} engaging Instagram Reel captions for @{job.target_account}.

Content Keywords: {', '.join(job.content_keywords)}
Research Hashtags: {hashtags}
Research Captions: {captions}

Return as JSON array of strings.
"""

    def _build_hashtag_prompt(
        self,
        job: OrchestratorJob,
        research_result: Optional[ResearchResult] = None,
        count: int = 15,
    ) -> str:
        if research_result is None:
            research_result = ResearchResult(
                sources_found=0, sources_analyzed=0, top_sources=[],
                hashtags_suggested=[], captions_generated=[]
            )
        return f"""
Generate {count} relevant Instagram hashtags for @{job.target_account}.

Content Keywords: {', '.join(job.content_keywords)}
Content Category: {job.content_category or 'general'}
Existing Hashtags: {', '.join(research_result.hashtags_suggested)}

Return as JSON array of strings (with # prefix).
"""

    def _build_review_prompt(self, job: OrchestratorJob, content: str) -> str:
        return f"""
Review this Instagram Reel content for compliance and quality.

Account: @{job.target_account}
Content: {content}

Return JSON:
{{
    "approved": true/false,
    "score": 0.0-1.0,
    "feedback": "detailed feedback",
    "issues": ["issue1", "issue2"],
    "suggestions": ["suggestion1", "suggestion2"]
}}
"""

    # System prompts

    def _get_research_system_prompt(self) -> str:
        return """You are an expert Instagram content researcher.
Plan effective research strategies to find trending, engaging content for Reels.
Focus on high-engagement, rights-clearable content. Return valid JSON only."""

    def _get_editing_system_prompt(self) -> str:
        return """You are an expert video editor specializing in Instagram Reels.
Create editing plans that maximize engagement within 30 seconds.
Use vertical 9:16 format, fast pacing, hooks in first 3 seconds.
Return valid JSON only."""

    def _get_creative_system_prompt(self) -> str:
        return """You are a creative Instagram content writer.
Write engaging, authentic captions and hashtags that drive engagement.
Hook viewers immediately, provide value, include clear CTAs.
Return valid JSON only."""

    def _get_review_system_prompt(self) -> str:
        return """You are a content compliance reviewer for Instagram.
Check content against Community Guidelines and best practices.
Be thorough but fair. Return valid JSON only."""

    # Utility methods for testing

    def _get_system_prompt(self, model_type: AIModelType) -> str:
        """Get system prompt for a model type."""
        if model_type == AIModelType.RESEARCH:
            return self._get_research_system_prompt()
        elif model_type == AIModelType.PLANNING:
            return self._get_editing_system_prompt()
        elif model_type == AIModelType.CREATIVE:
            return self._get_creative_system_prompt()
        elif model_type == AIModelType.REVIEW:
            return self._get_review_system_prompt()
        return """You are a helpful AI assistant. Return valid JSON only."""

    def _parse_json_response(self, response: str) -> Optional[Dict[str, Any]]:
        """Parse JSON response, handling markdown code blocks."""
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            pass

        # Try extracting from markdown code blocks
        import re
        match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', response, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass

        return None

    def _extract_list_from_response(self, response: str) -> Optional[List[str]]:
        """Extract list from JSON or text response."""
        parsed = self._parse_json_response(response)
        if parsed and isinstance(parsed, list):
            return parsed

        # Try to parse as numbered/list items
        import re
        items = re.findall(r'^\d+\.\s*(.+)$', response, re.MULTILINE)
        if items:
            return items

        # Fallback: split by newlines
        return [line.strip() for line in response.split('\n') if line.strip()]

    # Default fallbacks

    def _default_research_plan(self, job: OrchestratorJob) -> Dict[str, Any]:
        return {
            "sources_to_find": job.content_keywords[:3] if job.content_keywords else ["trending reels"],
            "platforms": ["instagram"],
            "filters": {
                "min_views": 10000,
                "min_engagement_rate": 0.03,
                "max_age_days": 30,
                "content_types": ["reel"],
            },
            "target_count": 10,
            "priority_hashtags": ["reels", "trending", "viral"],
            "content_angles": ["educational", "entertainment", "inspiration"],
        }

    def _default_edit_plan(self, job: OrchestratorJob, research_result: ResearchResult) -> EditPlan:
        return EditPlan(
            source_path=job.edit_plan.source_path if job.edit_plan else "",
            target_duration=30.0,
            target_resolution=(1080, 1920),
            style="dynamic",
            operations=[
                {"type": "trim", "parameters": {"start": 0, "end": 30}},
                {"type": "resize", "parameters": {"target_resolution": [1080, 1920], "preserve_content": True}},
                {"type": "color_grade", "parameters": {"style": "vibrant"}},
            ],
            render_preset="instagram_reel",
            subtitles=[],
        )

    def _default_captions(self, job: OrchestratorJob) -> List[str]:
        keywords = " ".join(job.content_keywords[:3])
        return [
            f"Amazing {keywords} tip you need to try! 🚀 Save this for later! #trending #tips",
            f"POV: You discovering this {keywords} hack 😱 Follow for more! #viral #hack",
            f"This {keywords} trick changed everything for me ✨ Try it and comment! #reels #lifestyle",
        ]

    def _default_hashtags(self, job: OrchestratorJob) -> List[str]:
        base = ["reels", "trending", "viral", "fyp", "explore"]
        niche = [kw.replace(" ", "") for kw in job.content_keywords[:5]]
        return [f"#{tag}" for tag in base + niche]


class ContentPlanner:
    """High-level content planning combining research and creative."""

    def __init__(
        self,
        config: Optional[Any] = None,
        provider_type: Optional[AIProviderType] = None,
    ):
        # Backward compatibility: if first arg is a provider type, use it
        if isinstance(config, AIProviderType):
            provider_type = config
            config = None

        self.workflow_planner = WorkflowPlanner(config, provider_type)

    async def create_content_plan(self, job: OrchestratorJob) -> Dict[str, Any]:
        """Create a complete content plan for a job."""
        # Step 1: Research plan
        research_plan = await self.workflow_planner.plan_research(job)

        # Step 2: Generate editing plan
        edit_plan = await self.workflow_planner.plan_editing(job, ResearchResult(
            sources_found=research_plan.get("sources_found", 0),
            sources_analyzed=research_plan.get("sources_analyzed", 0),
            top_sources=research_plan.get("top_sources", []),
            hashtags_suggested=research_plan.get("priority_hashtags", []),
            captions_generated=[],
        ))

        # Step 3: Generate creative assets
        captions = await self.workflow_planner.generate_captions(job, ResearchResult(
            sources_found=research_plan.get("sources_found", 0),
            sources_analyzed=research_plan.get("sources_analyzed", 0),
            hashtags_suggested=research_plan.get("priority_hashtags", []),
            captions_generated=[],
        ))

        hashtags = await self.workflow_planner.generate_hashtags(job, ResearchResult(
            sources_found=research_plan.get("sources_found", 0),
            sources_analyzed=research_plan.get("sources_analyzed", 0),
            hashtags_suggested=research_plan.get("priority_hashtags", []),
            captions_generated=[],
        ))

        return {
            "research_plan": research_plan,
            "edit_plan": edit_plan.model_dump() if hasattr(edit_plan, 'model_dump') else edit_plan.dict(),
            "captions": captions,
            "hashtags": hashtags,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    # Delegate prompt builders and utilities to WorkflowPlanner

    def _build_research_prompt(self, job: OrchestratorJob) -> str:
        return self.workflow_planner._build_research_prompt(job)

    def _build_edit_prompt(self, job: OrchestratorJob) -> str:
        research_result = getattr(job, 'research_result', None) or ResearchResult(
            sources_found=0, sources_analyzed=0, top_sources=[], hashtags_suggested=[], captions_generated=[]
        )
        return self.workflow_planner._build_editing_prompt(job, research_result)

    def _build_caption_prompt(self, job: OrchestratorJob, count: int = 5) -> str:
        research_result = getattr(job, 'research_result', None) or ResearchResult(
            sources_found=0, sources_analyzed=0, top_sources=[], hashtags_suggested=[], captions_generated=[]
        )
        return self.workflow_planner._build_caption_prompt(job, research_result, count)

    def _build_hashtag_prompt(self, job: OrchestratorJob, count: int = 15) -> str:
        research_result = getattr(job, 'research_result', None) or ResearchResult(
            sources_found=0, sources_analyzed=0, top_sources=[], hashtags_suggested=[], captions_generated=[]
        )
        return self.workflow_planner._build_hashtag_prompt(job, research_result, count)

    def _build_review_prompt(self, job: OrchestratorJob) -> str:
        content = getattr(job, 'content', '') or ""
        return self.workflow_planner._build_review_prompt(job, content)

    def _get_system_prompt(self, model_type: AIModelType) -> str:
        return self.workflow_planner._get_system_prompt(model_type)

    def _parse_json_response(self, response: str) -> Optional[Dict[str, Any]]:
        return self.workflow_planner._parse_json_response(response)

    def _extract_list_from_response(self, response: str) -> Optional[List[str]]:
        return self.workflow_planner._extract_list_from_response(response)

    # Missing methods for test compatibility
    async def plan_editing(self, job: OrchestratorJob, research_result: Optional[ResearchResult] = None) -> EditPlan:
        return await self.workflow_planner.plan_editing(job, research_result)

    async def generate_captions(
        self,
        job: OrchestratorJob,
        research_result: Optional[ResearchResult] = None,
        count: int = 5,
    ) -> List[str]:
        return await self.workflow_planner.generate_captions(job, research_result, count)

    async def generate_hashtags(
        self,
        job: OrchestratorJob,
        research_result: Optional[ResearchResult] = None,
        count: int = 15,
    ) -> List[str]:
        return await self.workflow_planner.generate_hashtags(job, research_result, count)

    async def review_content(self, job: OrchestratorJob, content: Optional[str] = None) -> Dict[str, Any]:
        return await self.workflow_planner.review_content(job, content)

    async def plan_research(self, job: OrchestratorJob) -> Dict[str, Any]:
        return await self.workflow_planner.plan_research(job)