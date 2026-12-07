"""Content researcher module for Instagram content opportunity discovery.

This module provides the main ContentResearcher class for discovering,
analyzing, and prioritizing content opportunities from permitted sources.
"""

from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Callable
from datetime import datetime
from pathlib import Path
import uuid
import logging

from .models import (
    AccountResearchProfile,
    ContentResearchSource,
    ContentResearchJob,
    ResearchStatus,
    ContentCategory,
)
from .database import ContentResearchDatabase
from .config import ContentResearchConfig


logger = logging.getLogger(__name__)


class ContentResearcher:
    """Engine for researching content opportunities.

    Discovers, analyzes, and prioritizes content opportunities from
    permitted sources for Instagram accounts with rights-respecting workflows.
    """

    def __init__(
        self,
        database: Optional[ContentResearchDatabase] = None,
        config: Optional[ContentResearchConfig] = None,
        ai_researcher_callback: Optional[Callable] = None
    ):
        """Initialize the content researcher.

        Args:
            database: ContentResearchDatabase instance.
            config: ContentResearchConfig instance.
            ai_researcher_callback: Optional callback for AI research functionality.
        """
        self.database = database or ContentResearchDatabase()
        self.config = config or ContentResearchConfig()
        self.ai_researcher = ai_researcher_callback
        self._source_callbacks: Dict[str, Callable] = {}

    def register_source_callback(self, platform: str, callback: Callable) -> None:
        """Register a callback for fetching sources from a platform.

        Args:
            platform: Platform name (e.g., "youtube", "tiktok").
            callback: Function that returns list of source dicts.
        """
        self._source_callbacks[platform] = callback

    def get_profile(self, account_token_id: str) -> Optional[AccountResearchProfile]:
        """Get an account research profile.

        Args:
            account_token_id: Account token identifier.

        Returns:
            AccountResearchProfile or None if not found.
        """
        return self.database.get_account_profile(account_token_id)

    def create_profile(self, profile_data: Dict[str, Any]) -> AccountResearchProfile:
        """Create a new account research profile.

        Args:
            profile_data: Dictionary with profile data.

        Returns:
            Created AccountResearchProfile instance.
        """
        profile = AccountResearchProfile(**profile_data)
        self.database.insert_account_profile(profile)
        return profile

    def update_profile(
        self,
        account_token_id: str,
        updates: Dict[str, Any]
    ) -> bool:
        """Update an account research profile.

        Args:
            account_token_id: Account token identifier.
            updates: Dictionary of fields to update.

        Returns:
            True if updated successfully.
        """
        return self.database.update_account_profile(account_token_id, updates)

    def create_research_job(
        self,
        account_token_id: str,
        target_account: str,
        content_category: Optional[ContentCategory] = None,
        content_keywords: Optional[List[str]] = None,
        search_terms: Optional[List[str]] = None,
        max_results: int = 10,
        research_profile: Optional[AccountResearchProfile] = None
    ) -> ContentResearchJob:
        """Create a new content research job.

        Args:
            account_token_id: Account token identifier.
            target_account: Target Instagram account.
            content_category: Content category to research.
            content_keywords: Keywords to search for.
            search_terms: Additional search terms.
            max_results: Maximum results to return.
            research_profile: Optional research profile data.

        Returns:
            Created ContentResearchJob instance.
        """
        job = ContentResearchJob(
            account_token_id=account_token_id,
            target_account=target_account,
            content_category=content_category,
            content_keywords=content_keywords or [],
            search_terms=search_terms or [],
            max_results=max_results,
            research_profile=research_profile
        )

        job = self._enrich_job_with_config(job)
        job_id = self.database.insert_job(job)
        job.id = job_id

        logger.info(f"Created research job {job.job_uuid} for account {target_account}")
        return job

    def _enrich_job_with_config(self, job: ContentResearchJob) -> ContentResearchJob:
        """Enrich job with AI provider configuration from config."""
        if self.config.ai_default_provider:
            job.ai_provider = self.config.ai_default_provider
        if self.config.ai_default_model:
            job.ai_model = self.config.ai_default_model
        return job

    def discover_sources(
        self,
        profile: AccountResearchProfile,
        sources_to_analyze: List[Dict[str, Any]]
    ) -> List[ContentResearchSource]:
        """Discover and score content sources.

        Args:
            profile: Account research profile.
            sources_to_analyze: List of source dictionaries to analyze.

        Returns:
            List of ContentResearchSource instances with scores.
        """
        sources = []

        for source_data in sources_to_analyze:
            source = ContentResearchSource(
                source_uuid=str(uuid.uuid4()),
                platform=source_data.get('platform', 'other'),
                account_id=source_data.get('account_id'),
                source_url=source_data.get('url'),
                posted_at=source_data.get('posted_at'),
                original_id=source_data.get('id'),
                target_account=profile.target_account,
                metrics=source_data.get('metrics'),
                suggested_hashtags=source_data.get('hashtags', []),
                hashtag_count=len(source_data.get('hashtags', [])),
                suggestion_text=source_data.get('suggestion_text'),
                rights_verified=source_data.get('rights_verified', False),
                requires_permission=source_data.get('requires_permission', True),
                notes=source_data.get('notes', '')
            )

            # Calculate scores
            source.calculate_research_score()

            # Determine priority
            if profile.content_niche.lower():
                niche_match = source.target_account.lower().find(profile.content_niche.lower())
                source.relevance_score = max(source.relevance_score,
                                            0.5 if niche_match >= 0 else 0.3)

            sources.append(source)

        # Sort by research score
        sources.sort(key=lambda s: s.research_score, reverse=True)

        return sources

    def analyze_sources(
        self,
        sources: List[ContentResearchSource],
        profile: AccountResearchProfile
    ) -> List[ContentResearchSource]:
        """Analyze sources using AI (if available).

        Args:
            sources: List of sources to analyze.
            profile: Account research profile.

        Returns:
            Analyzed sources with enriched data.
        """
        if not self.ai_researcher:
            logger.warning("No AI researcher available for source analysis")
            return sources

        for source in sources:
            try:
                # Use AI to enhance source analysis
                result = self.ai_researcher.analyze_source(
                    source_data=source.model_dump(exclude_none=True),
                    account_profile=profile.model_dump(exclude_none=True)
                )

                if result.success and result.content:
                    import json
                    try:
                        analysis = json.loads(result.content)
                        source.trend_signals = source.trend_signals or type(source.trend_signals)()
                        if 'trend_score' in analysis:
                            source.trend_signals.trend_score = float(analysis.get('trend_score', 0))
                        source.suggested_hashtags = analysis.get('hashtag_suggestions',
                                                                source.suggested_hashtags)
                        source.suggestion_text = analysis.get('adaptation_approach',
                                                          source.suggestion_text)
                        source.relevance_score = min(1.0, source.relevance_score + 0.2)
                    except (json.JSONDecodeError, TypeError):
                        pass

            except Exception as e:
                logger.error(f"Error analyzing source {source.source_uuid}: {e}")

        return sources

    def generate_captions(
        self,
        sources: List[ContentResearchSource],
        profile: AccountResearchProfile
    ) -> List[ContentResearchSource]:
        """Generate captions for sources.

        Args:
            sources: List of sources to caption.
            profile: Account research profile.

        Returns:
            Sources with generated captions.
        """
        if not self.ai_researcher:
            return sources

        for source in sources:
            try:
                result = self.ai_researcher.generate_caption(
                    source_data=source.model_dump(exclude_none=True),
                    account_profile=profile.model_dump(exclude_none=True)
                )

                if result.success and result.content:
                    import json
                    try:
                        caption_data = json.loads(result.content)
                        source.suggestion_text = caption_data.get('caption', source.suggestion_text)
                        source.suggested_hashtags = caption_data.get('hashtags',
                                                                    source.suggested_hashtags)
                    except (json.JSONDecodeError, TypeError):
                        pass

            except Exception as e:
                logger.error(f"Error generating caption for source {source.source_uuid}: {e}")

        return sources

    def run_research_job(self, job: ContentResearchJob) -> ContentResearchJob:
        """Execute a content research job.

        Args:
            job: ContentResearchJob to execute.

        Returns:
            Updated job with results.
        """
        job.mark_in_progress()
        self.database.update_job(job.job_uuid, {'status': 'in_progress'})

        try:
            # Get the account profile
            if job.research_profile:
                profile = job.research_profile
            else:
                profile = self.get_profile(job.account_token_id)

            if not profile:
                raise ValueError(f"No profile found for account {job.account_token_id}")

            # Discover sources from registered callbacks
            all_sources = []
            for platform in profile.preferred_sources:
                if platform in self._source_callbacks:
                    try:
                        callback_results = self._source_callbacks[platform]()
                        all_sources.extend(callback_results)
                    except Exception as e:
                        logger.error(f"Error fetching sources from {platform}: {e}")

            # Filter sources by max_results
            sources_to_analyze = all_sources[:profile.max_sources_per_session]

            # Discover and score sources
            discovered_sources = self.discover_sources(profile, sources_to_analyze)

            # Analyze sources with AI
            if self.ai_researcher and profile.include_trending:
                discovered_sources = self.analyze_sources(discovered_sources, profile)

            # Generate captions
            discovered_sources = self.generate_captions(discovered_sources, profile)

            # Filter by minimum scores
            filtered_sources = [
                s for s in discovered_sources
                if s.research_score >= self.config.min_research_score
                and s.relevance_score >= self.config.min_relevance_score
            ]

            # Sort and limit results
            filtered_sources.sort(key=lambda s: s.research_score, reverse=True)
            job.results = filtered_sources[:job.max_results]

            # Update metrics
            if job.results:
                job.results = [r for r in job.results if r.research_score > 0]

            job.mark_completed(job.results)
            self.database.update_job(job.job_uuid, {
                'status': 'completed',
                'progress_percent': 100,
                'results': [json_serialize(s) for s in job.results] if job.results else None,
                'completed_at': datetime.now().isoformat()
            })

            logger.info(f"Completed research job {job.job_uuid} with {len(job.results)} results")

        except Exception as e:
            job.mark_failed(str(e))
            self.database.update_job(job.job_uuid, {
                'status': 'failed',
                'progress_percent': 0,
                'error_message': str(e),
                'completed_at': datetime.now().isoformat()
            })
            logger.error(f"Research job {job.job_uuid} failed: {e}")

        return job

    def discover_trends(
        self,
        profile: AccountResearchProfile
    ) -> Dict[str, Any]:
        """Discover trending topics using AI.

        Args:
            profile: Account research profile.

        Returns:
            Dictionary with trend data.
        """
        if not self.ai_researcher:
            return {}

        try:
            result = self.ai_researcher.discover_trends(
                niche=profile.content_niche,
                regions=profile.target_regions,
                timeframe_days=7
            )

            if result.success and result.content:
                import json
                try:
                    return json.loads(result.content)
                except json.JSONDecodeError:
                    return {}

        except Exception as e:
            logger.error(f"Error discovering trends: {e}")

        return {}

    def get_pending_jobs(self, limit: int = 10) -> List[ContentResearchJob]:
        """Get pending research jobs.

        Args:
            limit: Maximum number of jobs to return.

        Returns:
            List of pending jobs.
        """
        return self.database.get_pending_jobs(limit)

    def get_jobs_for_account(self, account_token_id: str) -> List[ContentResearchJob]:
        """Get research jobs for an account.

        Args:
            account_token_id: Account token identifier.

        Returns:
            List of jobs for the account.
        """
        return self.database.get_jobs_by_account(account_token_id)

    def delete_job(self, job_uuid: str) -> bool:
        """Delete a research job.

        Args:
            job_uuid: Job UUID to delete.

        Returns:
            True if deleted, False if not found.
        """
        return self.database.delete_job(job_uuid)

    def get_stats(self) -> Dict[str, int]:
        """Get research statistics.

        Returns:
            Dictionary with job counts by status.
        """
        return self.database.get_job_stats()


def json_serialize(obj: Any) -> str:
    """Serialize an object to JSON string, handling Pydantic models."""
    import json
    if hasattr(obj, 'model_dump'):
        return json.dumps(obj.model_dump(exclude_none=True))
    return json.dumps(str(obj))


def deserialize_source(json_str: str) -> ContentResearchSource:
    """Deserialize a JSON string to ContentResearchSource."""
    import json
    data = json.loads(json_str)
    # Handle platform enum
    if isinstance(data.get('platform'), str):
        from .models import ContentSourcePlatform
        try:
            data['platform'] = ContentSourcePlatform(data['platform'])
        except ValueError:
            pass
    return ContentResearchSource(**data)


def deserialize_job(json_str: str) -> ContentResearchJob:
    """Deserialize a JSON string to ContentResearchJob."""
    import json
    data = json.loads(json_str)
    # Handle status enum
    if isinstance(data.get('status'), str):
        try:
            data['status'] = ResearchStatus(data['status'])
        except ValueError:
            pass
    return ContentResearchJob(**data)