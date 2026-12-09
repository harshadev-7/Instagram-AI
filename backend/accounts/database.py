"""Database layer for Instagram account management.

This module provides SQLite persistence for account data with
encrypted token storage and migration support.
"""

import sqlite3
import json
import base64
import os
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Iterator
from contextlib import contextmanager
from cryptography.fernet import Fernet

from .models import InstagramAccount, AccountStatus, AccountProfile, AccountValidationResult


class AccountsDatabase:
    """Database for storing Instagram account information.

    Note: Access tokens are encrypted before storage using a key provided
    via environment variable or generated file.
    """

    ENCRYPTION_KEY_FILE = "data/.account_key"

    def __init__(self, db_path: str = "data/accounts.db"):
        """Initialize the accounts database.

        Args:
            db_path: Path to SQLite database file.
        """
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # Scope encryption key file to the database's own directory so test DBs never overwrite data/.account_key
        self.ENCRYPTION_KEY_FILE = str(self.db_path.parent / ".account_key")
        self._encryption_key = self._get_or_create_key()
        self._init_db()

    def _get_or_create_key(self) -> bytes:
        """Get or create encryption key for token storage.

        Returns:
            Encryption key bytes.
        """
        # Try environment variable first
        env_key = os.environ.get("ACCOUNTS_ENCRYPTION_KEY")
        if env_key:
            return env_key.encode() if isinstance(env_key, str) else env_key

        # Try key file
        key_file = Path(self.ENCRYPTION_KEY_FILE)
        if key_file.exists():
            return key_file.read_bytes()

        # Generate new key
        key = Fernet.generate_key()
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_bytes(key)
        key_file.chmod(0o600)  # Restrict permissions
        return key

    def _encrypt_token(self, token: str) -> str:
        """Encrypt a token for storage.

        Args:
            token: Plain text token.

        Returns:
            Encrypted token as base64 string.
        """
        from cryptography.fernet import Fernet
        f = Fernet(self._encryption_key)
        return f.encrypt(token.encode()).decode()

    def _decrypt_token(self, encrypted_token: str) -> str:
        """Decrypt a stored token.

        Args:
            encrypted_token: Base64 encrypted token.

        Returns:
            Decrypted plain text token.
        """
        from cryptography.fernet import Fernet
        f = Fernet(self._encryption_key)
        return f.decrypt(encrypted_token.encode()).decode()

    def _init_db(self) -> None:
        """Initialize the database schema with migrations."""
        with self._get_connection() as conn:
            # Create migrations table if not exists
            conn.execute('''
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    description TEXT
                )
            ''')

            # Check current migration version
            current_version = self._get_current_version(conn)

            # Apply migrations
            if current_version < 1:
                self._apply_migration_v1(conn)

    def _get_current_version(self, conn: sqlite3.Connection) -> int:
        """Get current migration version.

        Args:
            conn: Database connection.

        Returns:
            Current migration version.
        """
        result = conn.execute(
            "SELECT MAX(version) FROM schema_migrations"
        ).fetchone()
        return result[0] if result and result[0] is not None else 0

    def _apply_migration_v1(self, conn: sqlite3.Connection) -> None:
        """Apply migration v1 - initial accounts table.

        Args:
            conn: Database connection.
        """
        conn.execute('''
            CREATE TABLE IF NOT EXISTS instagram_accounts (
                id TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
                handle TEXT UNIQUE NOT NULL,
                display_name TEXT NOT NULL,
                instagram_user_id TEXT UNIQUE,
                account_status TEXT NOT NULL DEFAULT 'unconnected',
                access_token TEXT,  -- encrypted
                refresh_token TEXT,  -- encrypted
                token_expires_at TIMESTAMP,
                last_validated_at TIMESTAMP,
                connection_error TEXT,
                permissions TEXT,  -- JSON array
                account_type TEXT,
                media_count INTEGER,
                follower_count INTEGER,
                config TEXT,  -- JSON
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_accounts_handle
            ON instagram_accounts(handle)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_accounts_status
            ON instagram_accounts(account_status)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_accounts_ig_id
            ON instagram_accounts(instagram_user_id)
        ''')

        conn.execute('''
            INSERT INTO schema_migrations (version, description)
            VALUES (1, 'Initial accounts schema')
        ''')
        conn.commit()

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        """Get a database connection.

        Yields:
            SQLite connection object.
        """
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _row_to_model(self, row: sqlite3.Row) -> InstagramAccount:
        """Convert database row to InstagramAccount model.

        Args:
            row: Database row.

        Returns:
            InstagramAccount instance.
        """
        data = dict(row)

        # Parse JSON fields
        if data.get('permissions'):
            data['permissions'] = json.loads(data['permissions'])
        else:
            data['permissions'] = []

        if data.get('config'):
            data['config'] = json.loads(data['config'])
        else:
            data['config'] = {}

        # Parse datetime fields
        for field in ['token_expires_at', 'last_validated_at', 'created_at', 'updated_at']:
            if data.get(field):
                data[field] = datetime.fromisoformat(data[field].replace('Z', '+00:00').replace('+00:00', ''))

        # Account status
        if data.get('account_status'):
            data['account_status'] = AccountStatus(data['account_status'])

        return InstagramAccount(**data)

    def _model_to_row(self, account: InstagramAccount) -> dict:
        """Convert InstagramAccount model to database row dict.

        Args:
            account: InstagramAccount instance.

        Returns:
            Dictionary with row data.
        """
        return {
            'id': account.id,
            'handle': account.handle,
            'display_name': account.display_name,
            'instagram_user_id': account.instagram_user_id,
            'account_status': account.account_status.value if account.account_status else 'unconnected',
            'access_token': self._encrypt_token(account.access_token) if account.access_token else None,
            'refresh_token': self._encrypt_token(account.refresh_token) if account.refresh_token else None,
            'token_expires_at': account.token_expires_at.isoformat() if account.token_expires_at else None,
            'last_validated_at': account.last_validated_at.isoformat() if account.last_validated_at else None,
            'connection_error': account.connection_error,
            'permissions': json.dumps(account.permissions) if account.permissions else None,
            'account_type': account.account_type,
            'media_count': account.media_count,
            'follower_count': account.follower_count,
            'config': json.dumps(account.config) if account.config else None,
            'created_at': account.created_at.isoformat() if account.created_at else datetime.now().isoformat(),
            'updated_at': account.updated_at.isoformat() if account.updated_at else datetime.now().isoformat(),
        }

    def add(self, account: InstagramAccount) -> InstagramAccount:
        """Add a new account to the database.

        Args:
            account: InstagramAccount instance.

        Returns:
            The added account with id set.
        """
        row = self._model_to_row(account)

        with self._get_connection() as conn:
            if account.id is None:
                # Exclude id column to trigger DEFAULT expression
                cursor = conn.execute('''
                    INSERT INTO instagram_accounts (
                        handle, display_name, instagram_user_id,
                        account_status, access_token, refresh_token,
                        token_expires_at, last_validated_at, connection_error,
                        permissions, account_type, media_count, follower_count,
                        config, created_at, updated_at
                    ) VALUES (
                        :handle, :display_name, :instagram_user_id,
                        :account_status, :access_token, :refresh_token,
                        :token_expires_at, :last_validated_at, :connection_error,
                        :permissions, :account_type, :media_count, :follower_count,
                        :config, :created_at, :updated_at
                    )
                ''', row)
            else:
                cursor = conn.execute('''
                    INSERT INTO instagram_accounts (
                        id, handle, display_name, instagram_user_id,
                        account_status, access_token, refresh_token,
                        token_expires_at, last_validated_at, connection_error,
                        permissions, account_type, media_count, follower_count,
                        config, created_at, updated_at
                    ) VALUES (
                        :id, :handle, :display_name, :instagram_user_id,
                        :account_status, :access_token, :refresh_token,
                        :token_expires_at, :last_validated_at, :connection_error,
                        :permissions, :account_type, :media_count, :follower_count,
                        :config, :created_at, :updated_at
                    )
                ''', row)
            conn.commit()

            # Get the generated id using last_insert_rowid()
            generated_id = conn.execute(
                'SELECT id FROM instagram_accounts WHERE rowid = last_insert_rowid()'
            ).fetchone()[0]
            account = account.model_copy(update={"id": generated_id})

        return account

    def update(self, account: InstagramAccount) -> InstagramAccount:
        """Update an existing account.

        Args:
            account: InstagramAccount instance with id set.

        Returns:
            The updated account.
        """
        if account.id is None:
            raise ValueError("Cannot update account without id")

        row = self._model_to_row(account)

        with self._get_connection() as conn:
            conn.execute('''
                UPDATE instagram_accounts SET
                    handle = :handle,
                    display_name = :display_name,
                    instagram_user_id = :instagram_user_id,
                    account_status = :account_status,
                    access_token = :access_token,
                    refresh_token = :refresh_token,
                    token_expires_at = :token_expires_at,
                    last_validated_at = :last_validated_at,
                    connection_error = :connection_error,
                    permissions = :permissions,
                    account_type = :account_type,
                    media_count = :media_count,
                    follower_count = :follower_count,
                    config = :config,
                    updated_at = :updated_at
                WHERE id = :id
            ''', row)
            conn.commit()

        return account

    def get_by_id(self, id: str) -> Optional[InstagramAccount]:
        """Get an account by ID.

        Args:
            id: Account ID.

        Returns:
            InstagramAccount or None.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM instagram_accounts WHERE id = ?', (id,)
            ).fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def get_by_handle(self, handle: str) -> Optional[InstagramAccount]:
        """Get an account by handle.

        Args:
            handle: Instagram handle (without @).

        Returns:
            InstagramAccount or None.
        """
        # Normalize handle (remove @ prefix if present)
        normalized = handle.lstrip('@').lower()

        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM instagram_accounts WHERE handle = ? OR handle = ?',
                (normalized, normalized)
            ).fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def get_by_ig_user_id(self, ig_user_id: str) -> Optional[InstagramAccount]:
        """Get an account by Instagram user ID.

        Args:
            ig_user_id: Instagram user ID.

        Returns:
            InstagramAccount or None.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM instagram_accounts WHERE instagram_user_id = ?', (ig_user_id,)
            ).fetchone()
            if row:
                return self._row_to_model(row)
        return None

    def list_all(self) -> List[InstagramAccount]:
        """List all accounts.

        Returns:
            List of InstagramAccount instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute('SELECT * FROM instagram_accounts').fetchall()
            return [self._row_to_model(row) for row in rows]

    def list_active(self) -> List[InstagramAccount]:
        """List all connected and active accounts.

        Returns:
            List of active InstagramAccount instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                '''SELECT * FROM instagram_accounts
                   WHERE account_status = ? OR account_status = ?''',
                (AccountStatus.CONNECTED.value, AccountStatus.TOKEN_REFRESHING.value)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def list_by_status(self, status: AccountStatus) -> List[InstagramAccount]:
        """List accounts by status.

        Args:
            status: Account status to filter by.

        Returns:
            List of matching InstagramAccount instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM instagram_accounts WHERE account_status = ?',
                (status.value,)
            ).fetchall()
            return [self._row_to_model(row) for row in rows]

    def delete(self, id: str) -> bool:
        """Delete an account by ID.

        Args:
            id: Account ID.

        Returns:
            True if deleted, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.execute(
                'DELETE FROM instagram_accounts WHERE id = ?', (id,)
            )
            conn.commit()
            return cursor.rowcount > 0

    def clear_all(self) -> int:
        """Delete all accounts.

        Returns:
            Number of deleted accounts.
        """
        with self._get_connection() as conn:
            cursor = conn.execute('DELETE FROM instagram_accounts')
            conn.commit()
            return cursor.rowcount

    def get_decrypted_tokens(self, account: InstagramAccount) -> dict:
        """Get decrypted tokens for an account.

        Args:
            account: InstagramAccount instance.

        Returns:
            Dictionary with access_token and refresh_token (if available).
        """
        result = {}
        if account.access_token:
            try:
                result['access_token'] = self._decrypt_token(account.access_token)
            except Exception as exc:
                if str(account.access_token).startswith('gAAAAA'):
                    raise ValueError(
                        "Stored access token could not be decrypted with the current key; reconnect account."
                    ) from exc
                result['access_token'] = account.access_token

        if account.refresh_token:
            try:
                result['refresh_token'] = self._decrypt_token(account.refresh_token)
            except Exception as exc:
                if str(account.refresh_token).startswith('gAAAAA'):
                    raise ValueError(
                        "Stored refresh token could not be decrypted with the current key; reconnect account."
                    ) from exc
                result['refresh_token'] = account.refresh_token

        return result