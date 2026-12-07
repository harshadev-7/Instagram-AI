"""Tests for accounts module database layer."""

import pytest
import tempfile
import os
from datetime import datetime
from pathlib import Path

from backend.accounts import (
    AccountProfile,
    AccountStatus,
    InstagramAccount,
)
from backend.accounts.database import AccountsDatabase


@pytest.fixture
def temp_db():
    """Create a temporary database for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test_accounts.db")
        db = AccountsDatabase(db_path)
        yield db


class TestAccountsDatabase:
    """Tests for AccountsDatabase functionality."""

    def test_database_initialization(self, temp_db):
        """Test database initializes with schema."""
        # Database should be initialized
        assert temp_db.db_path.exists()

    def test_add_account(self, temp_db):
        """Test adding an account to the database."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.PENDING_AUTH,
        )

        added = temp_db.add(account)
        assert added.id is not None
        assert len(added.id) > 0

    def test_get_by_id(self, temp_db):
        """Test retrieving an account by ID."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
        )
        added = temp_db.add(account)

        retrieved = temp_db.get_by_id(added.id)
        assert retrieved is not None
        assert retrieved.handle == "testuser"
        assert retrieved.display_name == "Test User"

    def test_get_by_handle(self, temp_db):
        """Test retrieving an account by handle."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            account_status=AccountStatus.CONNECTED,
        )
        temp_db.add(account)

        retrieved = temp_db.get_by_handle("testuser")
        assert retrieved is not None
        assert retrieved.handle == "testuser"

    def test_get_by_handle_with_at_prefix(self, temp_db):
        """Test retrieving an account by handle with @ prefix."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
        )
        temp_db.add(account)

        # Should find with @ prefix
        retrieved = temp_db.get_by_handle("@testuser")
        assert retrieved is not None

    def test_get_by_ig_user_id(self, temp_db):
        """Test retrieving an account by Instagram user ID."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            instagram_user_id="123456789012345",
        )
        temp_db.add(account)

        retrieved = temp_db.get_by_ig_user_id("123456789012345")
        assert retrieved is not None
        assert retrieved.instagram_user_id == "123456789012345"

    def test_get_not_found(self, temp_db):
        """Test retrieving a non-existent account."""
        result = temp_db.get_by_id("nonexistent-id")
        assert result is None

        result = temp_db.get_by_handle("nonexistent")
        assert result is None

    def test_list_all(self, temp_db):
        """Test listing all accounts."""
        for i in range(3):
            account = InstagramAccount(
                handle=f"user{i}",
                display_name=f"User {i}",
            )
            temp_db.add(account)

        all_accounts = temp_db.list_all()
        assert len(all_accounts) == 3

    def test_list_active(self, temp_db):
        """Test listing active accounts only."""
        # Add connected account
        active_account = InstagramAccount(
            handle="activeuser",
            display_name="Active User",
            account_status=AccountStatus.CONNECTED,
        )
        temp_db.add(active_account)

        # Add disconnected account
        inactive_account = InstagramAccount(
            handle="inactiveuser",
            display_name="Inactive User",
            account_status=AccountStatus.UNCONNECTED,
        )
        temp_db.add(inactive_account)

        active_accounts = temp_db.list_active()
        assert len(active_accounts) == 1
        assert active_accounts[0].handle == "activeuser"

    def test_list_by_status(self, temp_db):
        """Test listing accounts by status."""
        for status in [AccountStatus.CONNECTED, AccountStatus.UNCONNECTED, AccountStatus.ERROR]:
            account = InstagramAccount(
                handle=f"user_{status.value}",
                display_name=f"User {status.value}",
                account_status=status,
            )
            temp_db.add(account)

        connected = temp_db.list_by_status(AccountStatus.CONNECTED)
        assert len(connected) == 1
        assert connected[0].handle == "user_connected"

    def test_update_account(self, temp_db):
        """Test updating an account."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
        )
        added = temp_db.add(account)

        # Update
        added.display_name = "Updated Name"
        added.account_status = AccountStatus.CONNECTED
        added.instagram_user_id = "12345"
        updated = temp_db.update(added)

        # Retrieve and verify
        retrieved = temp_db.get_by_id(updated.id)
        assert retrieved.display_name == "Updated Name"
        assert retrieved.account_status == AccountStatus.CONNECTED
        assert retrieved.instagram_user_id == "12345"

    def test_update_without_id_raises(self, temp_db):
        """Test updating an account without ID raises error."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
        )

        with pytest.raises(ValueError, match="Cannot update account without id"):
            temp_db.update(account)

    def test_delete_account(self, temp_db):
        """Test deleting an account."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
        )
        added = temp_db.add(account)

        result = temp_db.delete(added.id)
        assert result is True

        # Verify deletion
        retrieved = temp_db.get_by_id(added.id)
        assert retrieved is None

    def test_delete_nonexistent(self, temp_db):
        """Test deleting a non-existent account."""
        result = temp_db.delete("nonexistent-id")
        assert result is False

    def test_clear_all(self, temp_db):
        """Test clearing all accounts."""
        for i in range(5):
            account = InstagramAccount(
                handle=f"user{i}",
                display_name=f"User {i}",
            )
            temp_db.add(account)

        count = temp_db.clear_all()
        assert count == 5

        all_accounts = temp_db.list_all()
        assert len(all_accounts) == 0

    def test_token_encryption_decryption(self, temp_db):
        """Test that tokens are encrypted and can be decrypted."""
        # Generate a test key
        from cryptography.fernet import Fernet
        test_key = Fernet.generate_key()

        # Save key to expected location
        key_file = temp_db.ENCRYPTION_KEY_FILE
        Path(key_file).parent.mkdir(parents=True, exist_ok=True)
        Path(key_file).write_bytes(test_key)

        # Create account with token
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            access_token="my_secret_token_12345",
            refresh_token="my_secret_refresh_token",
            account_status=AccountStatus.CONNECTED,
        )
        added = temp_db.add(account)

        # Retrieve - token should be encrypted in DB
        retrieved = temp_db.get_by_id(added.id)
        assert retrieved.access_token is not None

        # Get decrypted tokens
        decrypted = temp_db.get_decrypted_tokens(retrieved)
        assert decrypted['access_token'] == "my_secret_token_12345"
        assert decrypted['refresh_token'] == "my_secret_refresh_token"

    def test_token_persistence(self, temp_db):
        """Test that token expiry is persisted correctly."""
        test_datetime = datetime(2026, 12, 2, 15, 30, 0)
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            token_expires_at=test_datetime,
        )

        added = temp_db.add(account)

        # Retrieve and verify
        retrieved = temp_db.get_by_id(added.id)
        assert retrieved.token_expires_at == test_datetime

    def test_unique_handle_constraint(self, temp_db):
        """Test that handle must be unique."""
        account1 = InstagramAccount(
            handle="testuser",
            display_name="User 1",
        )
        temp_db.add(account1)

        account2 = InstagramAccount(
            handle="testuser",
            display_name="User 2",
        )

        with pytest.raises(Exception):  # sqlite3.IntegrityError
            temp_db.add(account2)

    def test_config_json_persistence(self, temp_db):
        """Test that config JSON is persisted correctly."""
        account = InstagramAccount(
            handle="testuser",
            display_name="Test User",
            config={
                "timezone": "America/New_York",
                "notification_settings": {"email": True, "sms": False}
            },
        )

        added = temp_db.add(account)

        # Retrieve and verify
        retrieved = temp_db.get_by_id(added.id)
        assert retrieved.config["timezone"] == "America/New_York"
        assert retrieved.config["notification_settings"]["email"] is True