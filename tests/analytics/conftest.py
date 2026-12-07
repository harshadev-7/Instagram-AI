"""Shared fixtures for analytics tests."""

import pytest
from backend.analytics.insights_client import InsightsClient


@pytest.fixture
def client():
    """Create a test client with mock credentials."""
    return InsightsClient(
        access_token="test_token_123",
        account_id="account_123",
        timeout=30,
    )