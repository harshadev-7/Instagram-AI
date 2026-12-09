"""Comment ingestion from Instagram Graph API.

This module provides the CommentIngestion class for fetching comments
from Instagram posts using the official Graph API.

All network calls are MOCKED for development/testing - no real API calls.
"""

from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
import logging
import json
import hashlib
import time
from pathlib import Path
from dataclasses import dataclass, field

import httpx

from .models import Comment, CommentStatus
from .config import CommentConfig
from backend.common.resilience import (
    ErrorClassifier,
    RetryConfig,
    RateLimitInfo,
    parse_retry_after,
    extract_rate_limit_headers,
    get_retry_delay,
    should_retry,
    SafeLogger,
)

logger = logging.getLogger(__name__)


@dataclass
class GraphAPIResponse:
    """Mock Graph API response structure."""
    data: List[Dict[str, Any]]
    paging: Dict[str, Any] = field(default_factory=dict)
    summary: Dict[str, Any] = field(default_factory=dict)
    headers: Dict[str, str] = field(default_factory=dict)
    status_code: int = 200


@dataclass
class AccountCheckpoint:
    """Checkpoint for a specific account's ingestion state."""
    account_id: str
    media_id: str
    cursor_after: Optional[str] = None
    cursor_before: Optional[str] = None
    last_comment_id: Optional[str] = None
    last_comment_timestamp: Optional[datetime] = None
    total_fetched: int = 0
    last_sync: Optional[datetime] = None


class MockGraphAPIClient:
    """Mock Instagram Graph API client for development and testing.

    This client simulates the Instagram Graph API v19.0 behavior:
    - Pagination with cursor-based navigation
    - Rate limit headers (x-app-usage, x-business-use-case)
    - Incremental sync via since/until parameters
    - Bounded retries with exponential backoff
    - Dedup by Graph comment id
    - Multi-account support with per-account tokens/checkpoints
    """

    def __init__(self, config: CommentConfig):
        self.config = config
        self._safe_logger = SafeLogger(logger)
        self._retry_config = RetryConfig(
            max_attempts=config.max_retries,
            initial_delay=1.0,
            max_delay=60.0,
            multiplier=2.0,
            jitter=0.5,
        )
        self._rate_limit_info = RateLimitInfo()

        # Mock data store (in production, this would be real API)
        self._mock_comments: Dict[str, List[Dict[str, Any]]] = {}
        self._account_tokens: Dict[str, str] = {}  # account_id -> access_token

    def set_mock_comments(self, media_id: str, comments: List[Dict[str, Any]]) -> None:
        """Set mock comments for a media ID (for testing)."""
        self._mock_comments[media_id] = comments

    def set_account_token(self, account_id: str, access_token: str) -> None:
        """Set access token for an account."""
        self._account_tokens[account_id] = access_token

    def get_account_token(self, account_id: str) -> Optional[str]:
        """Get access token for an account."""
        return self._account_tokens.get(account_id)

    def _generate_mock_response(
        self,
        media_id: str,
        limit: int,
        after: Optional[str],
        since: Optional[datetime],
        until: Optional[datetime],
    ) -> GraphAPIResponse:
        """Generate a mock Graph API response with pagination."""
        all_comments = self._mock_comments.get(media_id, [])

        # Filter by time range if provided
        filtered = []
        for c in all_comments:
            ts_str = c.get('timestamp', '')
            try:
                ts = datetime.fromisoformat(ts_str.replace('Z', '+00:00'))
            except ValueError:
                ts = datetime.now()

            if since and ts < since:
                continue
            if until and ts > until:
                continue
            filtered.append(c)

        # Sort by timestamp descending (newest first)
        filtered.sort(key=lambda x: x.get('timestamp', ''), reverse=True)

        # Pagination: find start index from 'after' cursor
        start_idx = 0
        if after:
            for i, c in enumerate(filtered):
                if c.get('id') == after:
                    start_idx = i + 1
                    break

        # Slice for limit
        page_data = filtered[start_idx:start_idx + limit]

        # Build paging info
        paging = {}
        if start_idx > 0:
            paging['cursors'] = {'before': filtered[start_idx - 1].get('id')}
            paging['previous'] = f"https://graph.facebook.com/v19.0/{media_id}/comments?before={filtered[start_idx - 1].get('id')}"
        if start_idx + len(page_data) < len(filtered):
            next_cursor = filtered[start_idx + len(page_data)].get('id')
            paging['cursors'] = paging.get('cursors', {})
            paging['cursors']['after'] = next_cursor
            paging['next'] = f"https://graph.facebook.com/v19.0/{media_id}/comments?after={next_cursor}"

        # Mock rate limit headers
        headers = {
            'x-app-usage': json.dumps({'remaining': 95, 'limit': 100}),
            'x-business-use-case': json.dumps([{'remaining': 45, 'limit': 50}]),
        }

        return GraphAPIResponse(
            data=page_data,
            paging=paging,
            summary={'total_count': len(filtered)},
            headers=headers,
            status_code=200,
        )

    def _simulate_rate_limit(self, attempt: int) -> GraphAPIResponse:
        """Simulate a rate limit response for testing."""
        headers = {
            'x-app-usage': json.dumps({'remaining': 0, 'limit': 100}),
            'x-business-use-case': json.dumps([{'remaining': 0, 'limit': 50}]),
            'Retry-After': '5',
        }
        return GraphAPIResponse(
            data=[],
            paging={},
            summary={'total_count': 0},
            headers=headers,
            status_code=429,
        )

    def _simulate_server_error(self) -> GraphAPIResponse:
        """Simulate a server error response."""
        return GraphAPIResponse(
            data=[],
            paging={},
            summary={'total_count': 0},
            headers={},
            status_code=503,
        )

    def fetch_comments(
        self,
        media_id: str,
        account_id: str = "default",
        limit: int = 100,
        before: Optional[str] = None,
        after: Optional[str] = None,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        fields: Optional[List[str]] = None,
    ) -> GraphAPIResponse:
        """Fetch comments for a media post with pagination and rate limiting.

        This is a MOCK implementation - no real network calls.

        Args:
            media_id: Instagram media ID
            account_id: Instagram account ID (for multi-account support)
            limit: Maximum number of comments to return per page
            before: Cursor for previous page
            after: Cursor for next page
            since: Only fetch comments after this datetime
            until: Only fetch comments before this datetime
            fields: Specific fields to request

        Returns:
            GraphAPIResponse with data, paging, and headers
        """
        # Simulate API call delay
        import time
        time.sleep(self.config.api_request_delay_seconds)

        # Check rate limits before calling
        if self._rate_limit_info.app_usage_remaining <= 0:
            self._safe_logger.warning(
                "Rate limit exhausted, would wait for reset",
                account_id=account_id,
                media_id=media_id,
            )

        # In a real implementation, this would make an HTTP request
        # For mock, we generate response directly
        response = self._generate_mock_response(media_id, limit, after, since, until)

        # Update rate limit info from response headers
        self._rate_limit_info = extract_rate_limit_headers(response.headers)

        return response

    def fetch_all_comments_paginated(
        self,
        media_id: str,
        account_id: str = "default",
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        max_total: Optional[int] = None,
        page_limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Fetch all comments for a media using pagination.

        Args:
            media_id: Instagram media ID
            account_id: Instagram account ID
            since: Only fetch comments after this datetime
            until: Only fetch comments before this datetime
            max_total: Maximum total comments to fetch (None = no limit)
            page_limit: Comments per page

        Returns:
            List of all comment dicts
        """
        all_comments = []
        after = None
        total_fetched = 0

        while True:
            # Check if we've hit max_total
            if max_total and total_fetched >= max_total:
                break

            # Calculate remaining limit for this page
            remaining = max_total - total_fetched if max_total else page_limit
            current_limit = min(page_limit, remaining)

            # Fetch page with retry logic
            response = self._fetch_with_retry(
                media_id=media_id,
                account_id=account_id,
                limit=current_limit,
                after=after,
                since=since,
                until=until,
            )

            if response.status_code != 200:
                self._safe_logger.error(
                    "Failed to fetch comments after retries",
                    media_id=media_id,
                    status_code=response.status_code,
                )
                break

            # Add comments
            page_data = response.data
            all_comments.extend(page_data)
            total_fetched += len(page_data)

            # Check for next page
            paging = response.paging
            if 'cursors' in paging and 'after' in paging['cursors']:
                after = paging['cursors']['after']
            else:
                break

            # Small delay between pages
            time.sleep(self.config.api_request_delay_seconds)

        return all_comments

    def _fetch_with_retry(
        self,
        media_id: str,
        account_id: str,
        limit: int,
        after: Optional[str],
        since: Optional[datetime],
        until: Optional[datetime],
    ) -> GraphAPIResponse:
        """Fetch comments with bounded retries and exponential backoff."""
        last_response = None

        for attempt in range(1, self._retry_config.max_attempts + 1):
            try:
                response = self.fetch_comments(
                    media_id=media_id,
                    account_id=account_id,
                    limit=limit,
                    after=after,
                    since=since,
                    until=until,
                )
                last_response = response

                # Check if we should retry
                should_retry_flag, error_class = should_retry(
                    response.status_code,
                    retryable_codes=self._retry_config.retryable_codes,
                )

                if not should_retry_flag:
                    return response

                # Get retry delay
                if response.headers.get('Retry-After'):
                    delay = parse_retry_after(response.headers.get('Retry-After'))
                else:
                    delay = get_retry_delay(self._retry_config, attempt)

                self._safe_logger.warning(
                    f"Retry {attempt}/{self._retry_config.max_attempts} after {delay}s",
                    media_id=media_id,
                    error_class=error_class.value,
                    status_code=response.status_code,
                )

                time.sleep(delay)

            except Exception as e:
                self._safe_logger.error(
                    f"Attempt {attempt} failed with exception",
                    media_id=media_id,
                    error=str(e)[:100],
                )
                if attempt < self._retry_config.max_attempts:
                    delay = get_retry_delay(self._retry_config, attempt)
                    time.sleep(delay)
                else:
                    raise

        return last_response or GraphAPIResponse(
            data=[],
            paging={},
            summary={'total_count': 0},
            headers={},
            status_code=500,
        )


class LiveGraphAPIClient(MockGraphAPIClient):
    """Live Instagram Graph API client for comment ingestion and replies."""

    FB_GRAPH_BASE = "https://graph.facebook.com/v27.0"
    IG_GRAPH_BASE = "https://graph.instagram.com/v27.0"

    def _base_url_for_token(self, token: str) -> str:
        return self.IG_GRAPH_BASE if token.startswith("IG") else self.FB_GRAPH_BASE

    def _resolve_token(self, account_id: str) -> str:
        token = self.get_account_token(account_id) or self.config.instagram_access_token
        if not token:
            raise ValueError(f"No access token configured for account '{account_id}'")
        return token

    def fetch_recent_media(
        self,
        ig_user_id: str,
        account_id: str = "default",
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        """Fetch recent published media IDs/permalinks for an Instagram Business/Creator account."""
        token = self._resolve_token(account_id)
        base = self._base_url_for_token(token)
        url = f"{base}/{ig_user_id}/media"
        params = {
            "fields": "id,caption,media_type,media_product_type,permalink,timestamp,comments_count",
            "limit": limit,
            "access_token": token,
        }
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(url, params=params)
        self._rate_limit_info = extract_rate_limit_headers(dict(resp.headers))
        if resp.status_code != 200:
            raise RuntimeError(f"Failed to fetch media ({resp.status_code}): {resp.text}")
        return resp.json().get("data", [])

    def fetch_comments(
        self,
        media_id: str,
        account_id: str = "default",
        limit: int = 100,
        before: Optional[str] = None,
        after: Optional[str] = None,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        fields: Optional[List[str]] = None,
    ) -> GraphAPIResponse:
        """Fetch live comments from Graph API GET /{media-id}/comments."""
        token = self._resolve_token(account_id)
        base = self._base_url_for_token(token)
        url = f"{base}/{media_id}/comments"
        requested_fields = ",".join(fields or ["id", "text", "username", "timestamp", "like_count"])
        params: Dict[str, Any] = {
            "fields": requested_fields,
            "limit": min(limit, 100),
            "access_token": token,
        }
        if after:
            params["after"] = after
        if before:
            params["before"] = before

        with httpx.Client(timeout=30.0) as client:
            resp = client.get(url, params=params)

        headers = dict(resp.headers)
        self._rate_limit_info = extract_rate_limit_headers(headers)

        if resp.status_code != 200:
            return GraphAPIResponse(
                data=[],
                paging={},
                summary={"error": resp.text},
                headers=headers,
                status_code=resp.status_code,
            )

        payload = resp.json()
        rows = payload.get("data", [])
        if since or until:
            filtered = []
            for row in rows:
                ts_raw = row.get("timestamp")
                if not ts_raw:
                    filtered.append(row)
                    continue
                try:
                    ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                    if since and ts < (since if since.tzinfo else ts.tzinfo and since.replace(tzinfo=ts.tzinfo) or since):
                        continue
                    if until and ts > (until if until.tzinfo else ts.tzinfo and until.replace(tzinfo=ts.tzinfo) or until):
                        continue
                except ValueError:
                    pass
                filtered.append(row)
            rows = filtered

        return GraphAPIResponse(
            data=rows,
            paging=payload.get("paging", {}),
            summary=payload.get("summary", {"total_count": len(rows)}),
            headers=headers,
            status_code=200,
        )

    def reply_to_comment(
        self,
        comment_id: str,
        message: str,
        account_id: str = "default",
    ) -> str:
        """Post a live reply to an Instagram comment via POST /{comment-id}/replies."""
        token = self._resolve_token(account_id)
        base = self._base_url_for_token(token)
        url = f"{base}/{comment_id}/replies"
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                url,
                data={"message": message, "access_token": token},
            )
        if resp.status_code != 200:
            raise RuntimeError(f"Failed to post reply ({resp.status_code}): {resp.text}")
        return resp.json().get("id", "")


class CommentIngestion:
    """Ingests comments from Instagram Graph API.

    This class handles:
    - Fetching comments for media posts
    - Rate limiting and retry logic
    - Incremental sync (only new comments)
    - Deduplication by Graph comment id
    - Multi-account support with per-account checkpoints
    - Error handling and logging
    """

    def __init__(self, config: Optional[CommentConfig] = None, live_mode: bool = False):
        """Initialize the comment ingestion service.

        Args:
            config: Configuration for Instagram API access
            live_mode: When True, uses LiveGraphAPIClient instead of MockGraphAPIClient
        """
        from zoneinfo import ZoneInfo
        self.config = config or CommentConfig()
        self._safe_logger = SafeLogger(logger)

        # Validate configuration
        if not self.config.instagram_access_token:
            self._safe_logger.warning("No Instagram access token configured")

        # Initialize Graph API client (mock by default for safe tests)
        self._graph_client = LiveGraphAPIClient(self.config) if live_mode else MockGraphAPIClient(self.config)

        # Session tracking for incremental sync (per account)
        self._checkpoints: Dict[str, AccountCheckpoint] = {}  # key: f"{account_id}:{media_id}"

        # Deduplication tracking
        self._seen_comment_ids: set = set()

    def enable_live_api(self, access_token: Optional[str] = None) -> None:
        """Switch ingestion client to LiveGraphAPIClient."""
        if access_token:
            self.config.instagram_access_token = access_token
        self._graph_client = LiveGraphAPIClient(self.config)

    def set_mock_comments(self, media_id: str, comments: List[Dict[str, Any]]) -> None:
        """Set mock comments for testing."""
        self._graph_client.set_mock_comments(media_id, comments)

    def set_account_token(self, account_id: str, access_token: str) -> None:
        """Set access token for an account."""
        self._graph_client.set_account_token(account_id, access_token)

    def parse_comment(self, comment_data: Dict[str, Any], media_id: str, account_id: str = "default") -> Comment:
        """Parse raw API comment data into a Comment model.

        Args:
            comment_data: Raw comment from Graph API
            media_id: Parent media ID
            account_id: Instagram account ID

        Returns:
            Parsed Comment model
        """
        timestamp_str = comment_data.get('timestamp', '')
        try:
            # Instagram timestamps are ISO 8601
            timestamp = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
        except ValueError:
            timestamp = datetime.now()

        return Comment(
            id=comment_data.get('id'),
            media_id=media_id,
            parent_media_permalink=f"https://www.instagram.com/p/{media_id}/",
            text=comment_data.get('text', ''),
            author_username=comment_data.get('from', {}).get('username', ''),
            author_id=comment_data.get('from', {}).get('id', ''),
            timestamp=timestamp,
            account_id=account_id,
            like_count=comment_data.get('like_count', 0),
            is_reply=comment_data.get('parent', {}).get('id') is not None,
            parent_comment_id=comment_data.get('parent', {}).get('id'),
            raw_data=comment_data,
            status=CommentStatus.INGESTED,
        )

    def _get_checkpoint_key(self, account_id: str, media_id: str) -> str:
        """Generate checkpoint key for account+media."""
        return f"{account_id}:{media_id}"

    def _load_checkpoint(self, account_id: str, media_id: str) -> AccountCheckpoint:
        """Load checkpoint for account+media."""
        key = self._get_checkpoint_key(account_id, media_id)
        if key in self._checkpoints:
            return self._checkpoints[key]

        # Try loading from disk
        checkpoint_path = Path(self.config.data_directory) / f"checkpoint_{key}.json"
        if checkpoint_path.exists():
            try:
                with open(checkpoint_path, 'r') as f:
                    data = json.load(f)
                checkpoint = AccountCheckpoint(
                    account_id=data.get('account_id', account_id),
                    media_id=data.get('media_id', media_id),
                    cursor_after=data.get('cursor_after'),
                    cursor_before=data.get('cursor_before'),
                    last_comment_id=data.get('last_comment_id'),
                    last_comment_timestamp=datetime.fromisoformat(data['last_comment_timestamp']) if data.get('last_comment_timestamp') else None,
                    total_fetched=data.get('total_fetched', 0),
                    last_sync=datetime.fromisoformat(data['last_sync']) if data.get('last_sync') else None,
                )
                self._checkpoints[key] = checkpoint
                return checkpoint
            except Exception as e:
                self._safe_logger.warning("Failed to load checkpoint", key=key, error=str(e))

        # Return new checkpoint
        return AccountCheckpoint(account_id=account_id, media_id=media_id)

    def _save_checkpoint(self, checkpoint: AccountCheckpoint) -> None:
        """Save checkpoint to memory and disk."""
        key = self._get_checkpoint_key(checkpoint.account_id, checkpoint.media_id)
        self._checkpoints[key] = checkpoint

        checkpoint_path = Path(self.config.data_directory) / f"checkpoint_{key}.json"
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)

        data = {
            'account_id': checkpoint.account_id,
            'media_id': checkpoint.media_id,
            'cursor_after': checkpoint.cursor_after,
            'cursor_before': checkpoint.cursor_before,
            'last_comment_id': checkpoint.last_comment_id,
            'last_comment_timestamp': checkpoint.last_comment_timestamp.isoformat() if checkpoint.last_comment_timestamp else None,
            'total_fetched': checkpoint.total_fetched,
            'last_sync': checkpoint.last_sync.isoformat() if checkpoint.last_sync else None,
        }

        with open(checkpoint_path, 'w') as f:
            json.dump(data, f, default=str)

    def _is_duplicate(self, comment_id: str) -> bool:
        """Check if comment has already been seen."""
        if comment_id in self._seen_comment_ids:
            return True
        self._seen_comment_ids.add(comment_id)
        return False

    def ingest_media_comments(
        self,
        media_id: str,
        account_id: str = "default",
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        max_comments: int = 100,
    ) -> List[Comment]:
        """Ingest all comments for a specific media post with incremental sync.

        Args:
            media_id: Instagram media ID
            account_id: Instagram account ID
            since: Only fetch comments after this datetime (defaults to checkpoint)
            until: Only fetch comments before this datetime
            max_comments: Maximum number of comments to fetch

        Returns:
            List of Comment models
        """
        from zoneinfo import ZoneInfo

        # Load checkpoint for incremental sync
        checkpoint = self._load_checkpoint(account_id, media_id)

        # Determine since time from checkpoint if not provided
        if since is None:
            since = checkpoint.last_comment_timestamp
            if since is None:
                since = datetime.now(ZoneInfo("UTC")) - timedelta(hours=1)

        self._safe_logger.info(
            "Starting comment ingestion",
            media_id=media_id,
            account_id=account_id,
            since=since.isoformat() if since else None,
            max_comments=max_comments,
        )

        # Fetch all comments with pagination
        raw_comments = self._graph_client.fetch_all_comments_paginated(
            media_id=media_id,
            account_id=account_id,
            since=since,
            until=until,
            max_total=max_comments,
            page_limit=self.config.max_comments_per_request,
        )

        # Parse and deduplicate
        comments = []
        new_comments_count = 0

        for raw in raw_comments:
            comment_id = raw.get('id')
            if not comment_id:
                continue

            # Dedup by Graph comment id
            if self._is_duplicate(comment_id):
                self._safe_logger.debug("Skipping duplicate comment", comment_id=comment_id)
                continue

            comment = self.parse_comment(raw, media_id, account_id)
            comments.append(comment)
            new_comments_count += 1

            # Update checkpoint with latest comment
            if (checkpoint.last_comment_timestamp is None or
                    comment.timestamp > checkpoint.last_comment_timestamp):
                checkpoint.last_comment_timestamp = comment.timestamp
                checkpoint.last_comment_id = comment_id

        # Update checkpoint
        checkpoint.total_fetched += new_comments_count
        checkpoint.last_sync = datetime.now(ZoneInfo("UTC"))
        self._save_checkpoint(checkpoint)

        self._safe_logger.info(
            "Completed comment ingestion",
            media_id=media_id,
            account_id=account_id,
            total_fetched=len(raw_comments),
            new_comments=new_comments_count,
            duplicates_skipped=len(raw_comments) - new_comments_count,
        )

        return comments

    def ingest_all_new_comments(
        self,
        media_ids: List[str],
        account_id: str = "default",
        since: Optional[datetime] = None,
    ) -> Dict[str, List[Comment]]:
        """Ingest new comments from multiple media posts.

        Args:
            media_ids: List of Instagram media IDs
            account_id: Instagram account ID
            since: Only fetch comments after this datetime (defaults to last sync)

        Returns:
            Dictionary mapping media_id to list of Comment models
        """
        from zoneinfo import ZoneInfo

        if since is None:
            # Use the earliest checkpoint time across all media
            since = datetime.now(ZoneInfo("UTC")) - timedelta(hours=1)

        all_comments = {}

        for media_id in media_ids:
            try:
                comments = self.ingest_media_comments(
                    media_id=media_id,
                    account_id=account_id,
                    since=since,
                    max_comments=self.config.max_comments_per_request,
                )
                all_comments[media_id] = comments

                self._safe_logger.info(
                    "Fetched comments for media",
                    media_id=media_id,
                    account_id=account_id,
                    count=len(comments),
                )
            except Exception as e:
                self._safe_logger.error(
                    "Error fetching comments",
                    media_id=media_id,
                    account_id=account_id,
                    error=str(e)[:100],
                )
                all_comments[media_id] = []

        return all_comments

    def get_checkpoint(self, account_id: str, media_id: str) -> Optional[AccountCheckpoint]:
        """Get the current checkpoint for an account+media."""
        return self._load_checkpoint(account_id, media_id)

    def reset_checkpoint(self, account_id: str, media_id: str) -> None:
        """Reset checkpoint for an account+media (full re-sync)."""
        key = self._get_checkpoint_key(account_id, media_id)
        if key in self._checkpoints:
            del self._checkpoints[key]

        checkpoint_path = Path(self.config.data_directory) / f"checkpoint_{key}.json"
        if checkpoint_path.exists():
            checkpoint_path.unlink()

    def get_stats(self) -> Dict[str, Any]:
        """Get ingestion statistics."""
        return {
            "last_sync": max(
                (cp.last_sync for cp in self._checkpoints.values() if cp.last_sync),
                default=None
            ).isoformat() if self._checkpoints else None,
            "total_checkpoints": len(self._checkpoints),
            "seen_comment_ids": len(self._seen_comment_ids),
            "config": {
                "max_comments_per_request": self.config.max_comments_per_request,
                "api_request_delay_seconds": self.config.api_request_delay_seconds,
                "max_retries": self.config.max_retries,
            },
            "rate_limit": self._rate_limit_info.to_dict(),
        }


# For backward compatibility - the original fetch_comments method
def fetch_comments_legacy(
    media_id: str,
    limit: int = 100,
    before: Optional[str] = None,
    after: Optional[str] = None,
    fields: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Legacy scaffold method - returns empty response structure."""
    return {
        "data": [],
        "paging": {},
        "summary": {"total_count": 0}
    }